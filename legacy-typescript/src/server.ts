import Fastify from "fastify";
import fastifyFormBody from "@fastify/formbody";
import fastifyWs from "@fastify/websocket";
import { randomUUID } from "node:crypto";
import { defaultProvider } from "@aws-sdk/credential-provider-node";
import { S2SBidirectionalStreamClient, StreamSession } from "./nova-client";
import { mulaw } from "alawmulaw";
import { Twilio, twiml } from "twilio";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { SKYOWL_SYSTEM_PROMPT } from "./prompts";
import { NOVA_MODEL_ID } from "./consts";

const helloAudioBytes = readFileSync(join(__dirname, "../assets/hello.pcm"));

const accountSid = process.env.TWILIO_ACCOUNT_SID;
const apiSid = process.env.TWILIO_API_KEY ?? process.env.TWILIO_API_SID;
const apiSecret = process.env.TWILIO_API_SECRET;
const fromNumber = process.env.TWILIO_PHONE_NUMBER ?? process.env.TWILIO_FROM_NUMBER;
const publicHost = process.env.PUBLIC_HOST;

if (!accountSid || !apiSid || !apiSecret) {
  console.error("Missing TWILIO_ACCOUNT_SID, TWILIO_API_KEY (or TWILIO_API_SID), TWILIO_API_SECRET");
  process.exit(1);
}

const twClient = new Twilio(apiSid, apiSecret, { accountSid });

const bedrockClient = new S2SBidirectionalStreamClient({
  requestHandlerConfig: { maxConcurrentStreams: 10 },
  clientConfig: {
    region: process.env.AWS_REGION ?? "us-east-1",
    credentials: defaultProvider(),
  },
});

const sessionMap: Record<string, StreamSession> = {};
const PORT = Number(process.env.PORT ?? 3000);

function hostFromRequest(req: { headers: { host?: string } }): string {
  return publicHost ?? req.headers.host ?? `localhost:${PORT}`;
}

function incomingTwiml(host: string): string {
  return `<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say language="en-US" voice="Polly.Matthew-Generative">
    Thanks for calling SkyOwl Airlines. Connecting you to SkyOwl, your voice assistant.
  </Say>
  <Connect>
    <Stream url="wss://${host}/media-stream" />
  </Connect>
</Response>`;
}

const fastify = Fastify({ logger: true });
fastify.register(fastifyFormBody);
fastify.register(fastifyWs);

fastify.get("/", async () => ({
  service: "SkyOwl Nova Sonic Voice",
  model: NOVA_MODEL_ID,
  endpoints: ["/incoming-call", "/outbound-call", "/media-stream", "/health"],
}));

fastify.get("/health", async () => ({ status: "ok" }));

fastify.all("/incoming-call", async (request, reply) => {
  reply.type("text/xml").send(incomingTwiml(hostFromRequest(request)));
});

fastify.all("/outbound-call", async (request, reply) => {
  if (!fromNumber) {
    reply.code(400).send({ error: "Set TWILIO_PHONE_NUMBER for outbound calls" });
    return;
  }
  const to = process.env.OUTBOUND_TO_NUMBER;
  if (!to) {
    reply.code(400).send({ error: "Set OUTBOUND_TO_NUMBER e.g. +916355284382" });
    return;
  }
  const host = hostFromRequest(request);
  await twClient.calls.create({
    from: fromNumber,
    to,
    twiml: incomingTwiml(host),
  });
  reply.send({ status: "calling", to });
});

fastify.register(async (app) => {
  app.get("/media-stream", { websocket: true }, (connection) => {
    const sessionId = randomUUID();
    const session = bedrockClient.createStreamSession(sessionId);
    sessionMap[sessionId] = session;
    bedrockClient.initiateSession(sessionId);

    let streamSid = "";

    connection.on("message", async (message: Buffer) => {
      try {
        const data = JSON.parse(message.toString());

        switch (data.event) {
          case "connected":
            await session.setupPromptStart();
            break;
          case "start":
            await session.setupSystemPrompt(undefined, SKYOWL_SYSTEM_PROMPT);
            await session.setupStartAudio();
            streamSid = data.streamSid;
            session.streamSid = streamSid;
            await session.streamAudio(helloAudioBytes);
            break;
          case "media": {
            if (!streamSid) break;
            const audioInput = Buffer.from(data.media.payload, "base64");
            const pcmSamples = mulaw.decode(audioInput);
            await session.streamAudio(Buffer.from(pcmSamples.buffer));
            break;
          }
          default:
            break;
        }
      } catch (err) {
        fastify.log.error({ err }, "media-stream message error");
        connection.close();
      }
    });

    connection.on("close", () => {
      delete sessionMap[sessionId];
      session.close().catch(() => undefined);
    });

    session.onEvent("audioOutput", (data) => {
      const buffer = Buffer.from(data.content, "base64");
      const pcmSamples = new Int16Array(
        buffer.buffer,
        buffer.byteOffset,
        buffer.length / Int16Array.BYTES_PER_ELEMENT
      );
      const mulawSamples = mulaw.encode(pcmSamples);
      const payload = Buffer.from(mulawSamples).toString("base64");
      connection.send(
        JSON.stringify({
          event: "media",
          streamSid,
          media: { track: "outbound", payload },
        })
      );
    });

    session.onEvent("contentEnd", (data) => {
      if (data.stopReason === "INTERRUPTED" && streamSid) {
        connection.send(JSON.stringify({ event: "clear", streamSid }));
      }
    });

    session.onEvent("error", (data) => {
      fastify.log.error({ data }, "Nova Sonic session error");
    });
  });
});

fastify.listen({ port: PORT, host: "0.0.0.0" }, (err) => {
  if (err) {
    console.error(err);
    process.exit(1);
  }
  console.log(`SkyOwl Nova Sonic server listening on :${PORT}`);
  if (publicHost) console.log(`Public host: ${publicHost}`);
});