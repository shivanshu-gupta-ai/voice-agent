# SkyOwl Nova Sonic Voice Agent using Twilio Phone Number

Standalone **speech-to-speech** voice agent for SkyOwl Airlines using:

- **[Strands `BidiAgent`](https://strandsagents.com/docs/user-guide/concepts/bidirectional-streaming/agent/)** — bidirectional streaming framework
- **[Amazon Nova Sonic](https://docs.aws.amazon.com/nova/latest/userguide/speech.html)** — Bedrock speech-to-speech model
- **Twilio Media Streams** — PSTN phone call audio bridge

Aligned with the AWS sample: [agentcore-samples / strands-ws](https://github.com/awslabs/agentcore-samples/tree/main/06-workshops/01-AgentCore-runtime/06-bi-directional-streaming/02-strands-ws).

---

## System architecture

```mermaid
flowchart TB
    subgraph External["External"]
        Caller["📞 Caller (PSTN)"]
        Browser["🌐 Browser client"]
        Twilio["Twilio Voice Platform"]
    end

    subgraph Edge["AWS Edge"]
        CF["CloudFront<br/>(HTTPS + WSS)"]
        WAF["AWS WAF"]
    end

    subgraph Compute["AWS Compute"]
        ALB["Application Load Balancer<br/>(idle timeout 3600s)"]
        ECS["ECS Fargate<br/>FastAPI + BidiAgent"]
    end

    subgraph Data["AWS Data & AI"]
        Bedrock["Amazon Bedrock<br/>Nova Sonic<br/>(bidirectional stream)"]
        DDB["DynamoDB<br/>Reservations + Flights"]
        SM["Secrets Manager<br/>Twilio API keys"]
        CW["CloudWatch Logs"]
    end

    subgraph Build["AWS Build (deploy only)"]
        CB["CodeBuild"]
        ECR["Amazon ECR"]
        S3["S3 (build source)"]
    end

    Caller <-->|"PSTN audio"| Twilio
    Browser <-->|"WSS /ws"| CF
    Twilio -->|"POST /incoming-call<br/>(TwiML request)"| CF
    Twilio <-->|"WSS /media-stream<br/>(mu-law 8kHz JSON)"| CF

    CF --> WAF
    WAF --> ALB
    ALB --> ECS

    ECS <-->|"InvokeModelWithBidirectionalStream<br/>PCM 16kHz"| Bedrock
    ECS -->|"GetItem / UpdateItem"| DDB
    ECS -.->|"runtime secrets"| SM
    ECS --> CW

    CB --> ECR
    S3 --> CB
    ECR --> ECS
```

---

## Inbound phone call flow (Twilio + TwiML + WSS)

This is the primary production path. Twilio handles PSTN; your app handles AI via Media Streams.

```mermaid
sequenceDiagram
    autonumber
    actor Caller as Caller (PSTN)
    participant Twilio as Twilio Voice
    participant CF as CloudFront
    participant ALB as ALB
    participant App as FastAPI (ECS)
    participant Bridge as Twilio Bridge<br/>TwilioBidiInput/Output
    participant Agent as Strands BidiAgent
    participant Nova as Amazon Bedrock<br/>Nova Sonic
    participant DDB as DynamoDB

    Caller->>Twilio: Dials TWILIO_PHONE_NUMBER
    Twilio->>CF: POST /incoming-call<br/>(form-encoded webhook)
    CF->>ALB: Forward HTTP
    ALB->>App: POST /incoming-call

    Note over App: Returns TwiML XML
    App-->>Twilio: TwiML:<br/>Say greeting (Polly)<br/>Connect Stream wss://{host}/media-stream

    Twilio->>CF: WSS upgrade /media-stream
    CF->>ALB: Forward WebSocket
    ALB->>App: WebSocket /media-stream
    App->>Bridge: run_twilio_session()

    Twilio->>App: {"event":"start","streamSid":"MZ..."}
    App->>Agent: create_agent() + agent.run()

    loop Bidirectional audio (entire call)
        Twilio->>App: {"event":"media","track":"inbound","payload":"<mu-law b64>"}
        App->>Bridge: twilio_payload_to_nova_audio_b64()<br/>mu-law 8kHz → PCM 16kHz
        Bridge->>Agent: BidiAudioInputEvent
        Agent->>Nova: Bidirectional audio stream
        Nova-->>Agent: PCM audio + tool calls
        opt Tool invocation
            Agent->>DDB: lookup_reservation / change_seat / etc.
            DDB-->>Agent: reservation data
        end
        Agent->>Bridge: BidiAudioStreamEvent
        Bridge->>App: nova_audio_b64_to_twilio_payload()<br/>PCM 16kHz → mu-law 8kHz
        App->>Twilio: {"event":"media","track":"outbound","payload":"<mu-law b64>"}
        Twilio->>Caller: Plays AI voice
        opt Barge-in (caller speaks over agent)
            Agent->>Bridge: BidiInterruptionEvent
            Bridge->>Twilio: {"event":"clear","streamSid":"MZ..."}
        end
    end

    Twilio->>App: {"event":"stop"}
    App->>Agent: agent.stop()
```

### TwiML returned on `/incoming-call`

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say language="en-US" voice="Polly.Joanna-Generative">
    Thanks for calling SkyOwl Airlines. Connecting you to SkyOwl.
  </Say>
  <Connect>
    <Stream url="wss://{PUBLIC_HOST}/media-stream" />
  </Connect>
</Response>
```

`PUBLIC_HOST` is set from ngrok (local) or CloudFront domain (production). Twilio opens the WebSocket to that URL and streams raw audio — no Conversation Relay, no separate STT/TTS.

---

## Outbound phone call flow

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer / API client
    participant App as FastAPI
    participant Twilio as Twilio REST API
    participant PSTN as Recipient phone

    Dev->>App: POST /outbound-call<br/>(or: make call)
    App->>Twilio: calls.create(<br/>  to=OUTBOUND_TO_NUMBER,<br/>  from=TWILIO_PHONE_NUMBER,<br/>  twiml=&lt;same TwiML as inbound&gt;)
    Twilio->>PSTN: Rings recipient
    PSTN->>Twilio: Answers
    Note over Twilio,App: Same flow as inbound from step 5 onward<br/>(TwiML → WSS /media-stream → Nova Sonic)
```

---

## Browser voice flow (`/ws`)

For local testing without a phone. Uses JSON events, not Twilio Media Streams.

```mermaid
sequenceDiagram
    autonumber
    actor User as Browser (strands-client.html)
    participant App as FastAPI /ws
    participant Agent as Strands BidiAgent
    participant Nova as Amazon Bedrock Nova Sonic

    User->>App: WSS connect /ws
    User->>App: {"type":"config","voice":"tiffany","model_id":"amazon.nova-2-sonic-v1:0",...}
    App->>Agent: create_agent_from_config()
    App-->>User: {"type":"system","message":"Configuration applied..."}

    loop Conversation
        User->>App: {"type":"bidi_audio_input","audio":"<pcm b64>",...}
        App->>Agent: BidiAudioInputEvent
        Agent->>Nova: Bidirectional stream
        Nova-->>Agent: Audio + reasoning
        Agent-->>App: BidiAudioStreamEvent (chunked if large)
        App-->>User: {"type":"bidi_audio_stream","audio":"<pcm b64>",...}
    end
```

Run with `make dev` + `make client`.

---

## Audio codec path (Twilio ↔ Nova Sonic)

```mermaid
flowchart LR
    subgraph TwilioSide["Twilio Media Streams"]
        T1["Inbound mu-law 8kHz<br/>base64 in JSON"]
        T2["Outbound mu-law 8kHz<br/>base64 in JSON"]
    end

    subgraph AppCodec["audio_codec.py"]
        C1["base64 decode"]
        C2["ulaw2lin → PCM 8kHz"]
        C3["ratecv upsample → PCM 16kHz"]
        C4["ratecv downsample → PCM 8kHz"]
        C5["lin2ulaw → mu-law"]
        C6["base64 encode"]
    end

    subgraph NovaSide["Nova Sonic (Bedrock)"]
        N1["PCM 16kHz mono<br/>bidirectional stream"]
    end

    T1 --> C1 --> C2 --> C3 --> N1
    N1 --> C4 --> C5 --> C6 --> T2
```

---

## AWS services reference

| Service             | Role in this project                                               |
| ------------------- | ------------------------------------------------------------------ |
| **Amazon Bedrock**  | Nova Sonic speech-to-speech (`InvokeModelWithBidirectionalStream`) |
| **ECS Fargate**     | Runs FastAPI container (`nova-voice` service)                      |
| **ECR**             | Stores Docker image (`:nova-voice` tag)                            |
| **CloudFront**      | Public HTTPS/WSS endpoint for Twilio webhooks and Media Streams    |
| **ALB**             | Routes HTTP + WebSocket to ECS tasks                               |
| **AWS WAF**         | Rate limiting on CloudFront                                        |
| **DynamoDB**        | `SkyOwlNovaReservations`, `SkyOwlNovaFlights` for agent tools      |
| **Secrets Manager** | `TWILIO_API_KEY`, `TWILIO_API_SECRET`, `TWILIO_AUTH_TOKEN`         |
| **CloudWatch Logs** | ECS container logs (`/ecs/SkyOwlNova-nova-voice`)                  |
| **S3**              | ALB + CloudFront access logs; CodeBuild source zip                 |
| **CodeBuild**       | Builds and pushes container (no local Docker required)             |
| **IAM**             | ECS task role: Bedrock invoke + DynamoDB read/write                |

**Not used** (unlike the Conversation Relay reference project): Bedrock AgentCore Runtime, AgentCore Memory, Gateway/MCP, separate TAC server.

---

## API endpoints

| Endpoint           | Method    | Purpose                                              |
| ------------------ | --------- | ---------------------------------------------------- |
| `/incoming-call`   | GET, POST | Twilio voice webhook → returns TwiML with `<Stream>` |
| `/media-stream`    | WebSocket | Twilio Media Streams audio bridge                    |
| `/ws`              | WebSocket | Browser config-first voice client                    |
| `/outbound-call`   | POST      | Initiate outbound call via Twilio REST API           |
| `/health`, `/ping` | GET       | Health checks (ALB + AgentCore compat)               |
| `/invocations`     | POST      | AgentCore protocol stub (points clients to `/ws`)    |

---

## Prerequisites

- Python **3.12+**
- AWS CLI configured (`aws sts get-caller-identity`)
- **Nova Sonic** model access enabled in Bedrock (us-east-1)
- Twilio account + voice phone number
- Node.js **18+** (for CDK deploy)
- ngrok (local phone testing only)

---

## Quick start (local browser test)

```bash
git clone <your-repo-url>
cd skyowl-nova-sonic-voice
cp .env.example .env
# Fill AWS creds in ~/.aws/credentials; set TWILIO_* for phone calls

python3 -m venv .venv && source .venv/bin/activate
make install
make seed

# Terminal 1
make dev

# Terminal 2
make client
```

Open http://localhost:8000, click **Start Conversation**, and say: _"My confirmation code is ABC123, last name Smith."_

---

## Local phone test (ngrok)

**Terminal 1:**

```bash
make dev
```

**Terminal 2:**

```bash
make run-ngrok
```

This tunnels port 8080, sets `PUBLIC_HOST` in `.env`, and updates the Twilio webhook to `https://<ngrok-host>/incoming-call`.

> Switching the webhook moves your Twilio number away from the old Conversation Relay app (`/twiml`). Only one project owns the number at a time.

Manual webhook update:

```bash
make setup-twilio HOST=abc123.ngrok-free.app
```

---

## Outbound call

```bash
# .env: OUTBOUND_TO_NUMBER=+1XXXXXXXXXX, PUBLIC_HOST set (ngrok or CloudFront)
make call
# or
make call TO=+1XXXXXXXXXX
```

---

## Production deployment (AWS)

One-command deploy (recommended):

```bash
cp .env.example .env
# Required in .env:
#   PROJECT_NAME, AWS_REGION, DEPLOYMENT_MODE=production
#   TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_API_KEY, TWILIO_API_SECRET
#   TWILIO_PHONE_NUMBER, NOVA_MODEL_ID, NOVA_VOICE_ID

make install
make deploy-production
```

`deploy-production` runs, in order:

| Step | Command               | What it does                                                             |
| ---- | --------------------- | ------------------------------------------------------------------------ |
| 1    | `make sync-secrets`   | Deploy CDK Secrets stack; upload Twilio creds to Secrets Manager         |
| 2    | `make setup-aws`      | Deploy DynamoDB tables (CDK Data stack); seed demo data                  |
| 3    | `make build-push-ecr` | Zip source → S3 → CodeBuild → push image to ECR (`:nova-voice`)          |
| 4    | `make run-cloudfront` | Deploy ECS + ALB + CloudFront; force ECS redeploy; update Twilio webhook |

### Step-by-step (manual)

```bash
make sync-secrets      # Secrets Manager: SkyOwlNova/app-secrets
make setup-aws         # DynamoDB + seed
make build-push-ecr    # Container image → ECR
make run-cloudfront    # Full stack + webhook update
```

### CDK stacks deployed

| Stack                         | Resources                                                     |
| ----------------------------- | ------------------------------------------------------------- |
| `SkyOwlNova-Secrets`          | Secrets Manager secret for Twilio API credentials             |
| `SkyOwlNova-Data`             | DynamoDB `SkyOwlNovaReservations`, `SkyOwlNovaFlights`        |
| `SkyOwlNova-ServerCloudFront` | VPC, ECS Fargate, ALB, CloudFront, WAF, ECR pull, autoscaling |

### Post-deploy outputs

After `make run-cloudfront`, check:

```bash
aws cloudformation describe-stacks \
  --stack-name SkyOwlNova-ServerCloudFront \
  --query "Stacks[0].Outputs" --output table
```

Key outputs:

- `CloudFrontDomain` — set as `PUBLIC_HOST` / Twilio webhook host
- `IncomingCallUrl` — `https://{domain}/incoming-call`
- `MediaStreamUrl` — `wss://{domain}/media-stream`

### Update Twilio webhook manually

```bash
make setup-twilio HOST=d1234abcd.cloudfront.net
```

Or in Twilio Console → Phone Numbers → Voice Configuration:

```
Webhook URL:  https://<cloudfront-domain>/incoming-call
HTTP Method:  POST
```

### Redeploy after code changes

```bash
make build-push-ecr
make run-cloudfront   # rebuilds image reference + forces ECS rollout
```

### Tear down

```bash
make destroy-aws
```

---

## Environment variables

| Variable              | Required | Description                                        |
| --------------------- | -------- | -------------------------------------------------- |
| `PROJECT_NAME`        | Yes      | CDK prefix (default: `SkyOwlNova`)                 |
| `AWS_REGION`          | Yes      | Bedrock + infra region (default: `us-east-1`)      |
| `NOVA_MODEL_ID`       | Yes      | e.g. `amazon.nova-2-sonic-v1:0`                    |
| `NOVA_VOICE_ID`       | Yes      | e.g. `tiffany`, `matthew`, `ruth`                  |
| `TWILIO_ACCOUNT_SID`  | Yes      | Twilio account                                     |
| `TWILIO_AUTH_TOKEN`   | Yes      | Webhook updates + validation                       |
| `TWILIO_API_KEY`      | Yes      | REST API (outbound calls)                          |
| `TWILIO_API_SECRET`   | Yes      | REST API secret                                    |
| `TWILIO_PHONE_NUMBER` | Yes      | E.164 format, e.g. `+15551234567`                  |
| `PUBLIC_HOST`         | Auto     | ngrok or CloudFront domain (used in TwiML WSS URL) |
| `OUTBOUND_TO_NUMBER`  | Optional | Default outbound call target                       |
| `DEPLOYMENT_MODE`     | Optional | `production` enables stricter CDK settings         |
| `PORT`                | Optional | Server port (default: `8080`)                      |

Copy `.env.example` to `.env`. **Never commit `.env`** — it is gitignored.

---

## Test data (DynamoDB seed)

| Code   | Name     | Loyalty  |
| ------ | -------- | -------- |
| ABC123 | Smith    | Platinum |
| DEF456 | Williams | Gold     |
| PQR789 | Johnson  | Guest    |

---

## Project layout

```
app/
  main.py           FastAPI — /ws, /media-stream, Twilio, AgentCore endpoints
  agent.py          Config-first WebSocket session (AWS sample pattern)
  agent_factory.py  Env-based agent for Twilio / local mic
  twilio_bridge.py  TwilioBidiInput / TwilioBidiOutput for Media Streams
  ws_utils.py       Large audio event chunking
  audio_codec.py    mu-law 8kHz ↔ PCM 16kHz
  tools.py          SkyOwl @tool functions (DynamoDB)
  prompts.py        Default system prompt
client/
  strands-client.html  Browser voice UI (from AWS sample)
  client.py            Serves UI on :8000
infra/platform/        AWS CDK (DynamoDB, Secrets, ECS, CloudFront)
scripts/               Deploy, seed, ngrok, Twilio webhook helpers
```

---

## Pre-flight checklist (production)

- [ ] Nova Sonic model access enabled in Bedrock (us-east-1)
- [ ] ECS task role allows Bedrock `InvokeModelWithBidirectionalStream` + DynamoDB
- [ ] `PUBLIC_HOST` / `TWILIO_VOICE_PUBLIC_DOMAIN` = CloudFront domain
- [ ] ALB idle timeout ≥ 120s (configured: 3600s)
- [ ] CloudFront allows WebSocket upgrade on `/media-stream`
- [ ] Twilio webhook points to `/incoming-call` on this project's host
- [ ] Secrets rotated if previously exposed

---

## Push to GitHub

```bash
cd skyowl-nova-sonic-voice
git init
git add .
git commit -m "Initial commit: SkyOwl Nova Sonic voice agent"
git branch -M main
git remote add origin https://github.com/<your-org>/skyowl-nova-sonic-voice.git
git push -u origin main
```

Before pushing, confirm secrets are not staged:

```bash
git status          # .env should NOT appear
cat .gitignore      # .env, cdk.out, node_modules, .venv are ignored
```

---

## References

- [AWS strands-ws sample](https://github.com/awslabs/agentcore-samples/tree/main/06-workshops/01-AgentCore-runtime/06-bi-directional-streaming/02-strands-ws)
- [Strands Bidi Quickstart](https://strandsagents.com/docs/user-guide/concepts/bidirectional-streaming/quickstart/)
- [Nova Sonic on Strands](https://strandsagents.com/docs/user-guide/concepts/bidirectional-streaming/models/nova_sonic/)
- [Twilio Media Streams](https://www.twilio.com/docs/voice/twiml/stream)
- [Amazon Nova Sonic](https://docs.aws.amazon.com/nova/latest/userguide/speech.html)
