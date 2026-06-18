"""
SkyOwl Nova Sonic — Strands BidiAgent speech-to-speech server.

Aligned with awslabs/agentcore-samples strands-ws sample:
  WS /ws              config-first browser client (chunked audio output)
  WS /media-stream    Twilio Media Streams bridge
  GET /ping           AgentCore health check
  POST /invocations   AgentCore protocol stub
"""

import json
import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from twilio.rest import Client

from app.agent import handle_websocket_session
from app.twilio_bridge import run_twilio_session
from app.ws_utils import split_large_event

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

app = FastAPI(title="SkyOwl Nova Sonic Voice", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PORT = int(os.getenv("PORT", "8080"))
# PUBLIC_HOST for local/ngrok; TWILIO_VOICE_PUBLIC_DOMAIN when injected by ECS/CDK (reference pattern)
PUBLIC_HOST = os.getenv("PUBLIC_HOST") or os.getenv("TWILIO_VOICE_PUBLIC_DOMAIN") or ""


def _twilio_client() -> Client:
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    key = os.environ.get("TWILIO_API_KEY") or os.environ["TWILIO_API_SID"]
    secret = os.environ["TWILIO_API_SECRET"]
    return Client(key, secret, sid)


def _host(request: Request) -> str:
    return PUBLIC_HOST or (request.headers.get("host") or f"localhost:{PORT}")


def _incoming_twiml(host: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say language="en-US" voice="Polly.Joanna-Generative">
    Thanks for calling SkyOwl Airlines. Connecting you to SkyOwl.
  </Say>
  <Connect>
    <Stream url="wss://{host}/media-stream" />
  </Connect>
</Response>"""


@app.get("/")
async def root():
    return {
        "service": "SkyOwl Nova Sonic Voice",
        "framework": "Strands BidiAgent",
        "model": os.getenv("NOVA_MODEL_ID", "amazon.nova-2-sonic-v1:0"),
        "reference": "awslabs/agentcore-samples/02-strands-ws",
        "endpoints": {
            "twilio_inbound": "/incoming-call",
            "twilio_media": "/media-stream",
            "browser_ws": "/ws",
            "health": "/ping",
            "outbound": "/outbound-call",
        },
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ping")
async def ping():
    """Health check endpoint required by AgentCore Runtime."""
    return JSONResponse({"status": "Healthy", "time_of_last_update": int(time.time())})


@app.post("/invocations")
async def invocations(request: dict):
    """AgentCore Runtime protocol stub — directs clients to WebSocket."""
    return JSONResponse(
        {
            "message": "This agent requires WebSocket connection for bidirectional audio streaming.",
            "websocket_endpoint": "/ws",
            "instructions": "Connect to /ws and send a 'config' event with voice settings.",
            "config_event_format": {
                "type": "config",
                "voice": os.getenv("NOVA_VOICE_ID", "tiffany"),
                "model_id": os.getenv("NOVA_MODEL_ID", "amazon.nova-2-sonic-v1:0"),
                "input_sample_rate": 16000,
                "output_sample_rate": 16000,
                "system_prompt": "<SkyOwl airline assistant prompt>",
            },
            "available_voices": ["tiffany", "matthew", "ruth", "gregory", "joanna"],
        }
    )


@app.api_route("/incoming-call", methods=["GET", "POST"])
async def incoming_call(request: Request):
    return PlainTextResponse(_incoming_twiml(_host(request)), media_type="text/xml")


@app.post("/outbound-call")
async def outbound_call(request: Request):
    to = os.getenv("OUTBOUND_TO_NUMBER")
    from_num = os.getenv("TWILIO_PHONE_NUMBER")
    if not to or not from_num:
        return {"error": "Set OUTBOUND_TO_NUMBER and TWILIO_PHONE_NUMBER in .env"}
    call = _twilio_client().calls.create(
        to=to,
        from_=from_num,
        twiml=_incoming_twiml(_host(request)),
    )
    return {"status": "calling", "sid": call.sid, "to": to}


@app.websocket("/media-stream")
async def media_stream(websocket: WebSocket):
    try:
        await run_twilio_session(websocket)
    except WebSocketDisconnect:
        logger.info("Twilio media stream disconnected")


@app.websocket("/ws")
async def browser_voice(websocket: WebSocket):
    """Browser client — config-first Strands bidi JSON protocol (AWS sample pattern)."""
    await websocket.accept()

    async def chunked_send_json(event_dict):
        chunks = split_large_event(event_dict)
        for idx, chunk in enumerate(chunks):
            await websocket.send_json(chunk)
            if len(chunks) > 1:
                chunk_size = len(json.dumps(chunk).encode("utf-8"))
                logger.info("Forwarded chunk %d/%d to client (%d bytes)", idx + 1, len(chunks), chunk_size)

    await handle_websocket_session(websocket, send_output=chunked_send_json)


def cli() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=PORT, reload=False)


if __name__ == "__main__":
    cli()