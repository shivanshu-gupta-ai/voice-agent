"""Strands BidiAgent session handling — aligned with AWS strands-ws sample."""

import logging
import os
import traceback

from fastapi import WebSocket, WebSocketDisconnect
from strands.experimental.bidi.agent import BidiAgent
from strands.experimental.bidi.models import BidiNovaSonicModel

from app.prompts import SYSTEM_PROMPT
from app.tools import SKYOWL_TOOLS

logger = logging.getLogger(__name__)


def get_system_prompt() -> str:
    return SYSTEM_PROMPT


def create_agent_from_config(config: dict, system_prompt: str | None = None) -> BidiAgent:
    """Create a BidiAgent from a config dict (env defaults or client config event)."""
    effective_prompt = system_prompt if system_prompt else get_system_prompt()
    model = _create_model(config)
    return BidiAgent(
        model=model,
        tools=SKYOWL_TOOLS,
        system_prompt=effective_prompt,
    )


def create_agent_from_env() -> BidiAgent:
    """Create agent using environment variables (Twilio / local mic)."""
    config = {
        "voice": os.getenv("NOVA_VOICE_ID", "tiffany"),
        "input_sample_rate": 16000,
        "output_sample_rate": 16000,
        "model_id": os.getenv("NOVA_MODEL_ID", "amazon.nova-2-sonic-v1:0"),
        "region": os.getenv("AWS_REGION", "us-east-1"),
    }
    return create_agent_from_config(config)


async def handle_websocket_session(websocket: WebSocket, send_output=None):
    """
    Handle a WebSocket session: wait for config event, initialize agent, and run.

    Pattern from awslabs/agentcore-samples strands-ws sample; uses local SkyOwl tools
    instead of MCP Gateway ARNs.
    """
    agent = None
    output_fn = send_output or websocket.send_json

    logger.info("New WebSocket connection")
    logger.info("Waiting for config event from client...")

    try:
        config, api_key, system_prompt = await _wait_for_config(websocket)
        if config is None:
            return

        agent = _create_agent(config, api_key=api_key, system_prompt=system_prompt)
        logger.info("Agent initialized successfully")

        await websocket.send_json(
            {
                "type": "system",
                "message": "Configuration applied. Agent ready.",
            }
        )

        async def handle_websocket_input():
            while True:
                message = await websocket.receive_json()

                if message.get("type") == "config":
                    logger.info("Config event received after initialization - ignoring")
                    await websocket.send_json(
                        {
                            "type": "system",
                            "message": "Configuration can only be set once per session. Please reconnect to change settings.",
                        }
                    )
                    continue

                if message.get("type") == "text_input":
                    text = message.get("text", "")
                    logger.info("Received text input")
                    await agent.send(text)
                    continue

                return message

        await agent.run(inputs=[handle_websocket_input], outputs=[output_fn])

    except WebSocketDisconnect:
        logger.info("Client disconnected")
    except Exception as e:
        if "InvalidStateError" in type(e).__name__ or "CANCELLED" in str(e):
            logger.warning("Ignoring CRT cleanup error")
        else:
            logger.error("Session error: %s", type(e).__name__)
            traceback.print_exc()
            try:
                await output_fn({"type": "error", "message": str(e)})
            except Exception:
                pass
    finally:
        if agent is not None:
            try:
                await agent.stop()
            except Exception:
                pass
        logger.info("Connection closed")


async def _wait_for_config(
    websocket: WebSocket,
) -> tuple[dict | None, str | None, str | None]:
    """Wait for the initial config event from the client."""
    while True:
        message = await websocket.receive_json()

        if message.get("type") == "config":
            voice = message.get("voice", os.getenv("NOVA_VOICE_ID", "tiffany"))
            input_sr = message.get("input_sample_rate", 16000)
            output_sr = message.get("output_sample_rate", 16000)
            model_id = message.get("model_id", os.getenv("NOVA_MODEL_ID", "amazon.nova-2-sonic-v1:0"))
            region = message.get("region", os.getenv("AWS_REGION", "us-east-1"))

            logger.info("Received config event (model=%s, voice=%s)", model_id, voice)

            config = {
                "voice": voice,
                "input_sample_rate": input_sr,
                "output_sample_rate": output_sr,
                "model_id": model_id,
                "region": region,
            }
            return (
                config,
                message.get("api_key", None),
                message.get("system_prompt", None),
            )

        logger.warning("Expected config event, got unexpected message type")
        await websocket.send_json({"type": "system", "message": "Please send config event first"})


def _create_agent(
    config: dict,
    api_key: str | None = None,
    system_prompt: str | None = None,
) -> BidiAgent:
    effective_system_prompt = system_prompt if system_prompt else get_system_prompt()
    logger.info("Initializing agent (model=%s)", config["model_id"])
    model = _create_model(config, api_key=api_key)
    return BidiAgent(
        model=model,
        tools=SKYOWL_TOOLS,
        system_prompt=effective_system_prompt,
    )


def _create_model(config: dict, api_key: str | None = None):
    """Create the appropriate BidiModel based on model_id."""
    model_id = config["model_id"]

    if model_id.startswith("amazon.nova"):
        return BidiNovaSonicModel(
            client_config={"region": config.get("region", "us-east-1")},
            model_id=model_id,
            provider_config={
                "audio": {
                    "input_rate": config["input_sample_rate"],
                    "output_rate": config["output_sample_rate"],
                    "voice": config["voice"],
                    "channels": 1,
                    "format": "pcm",
                },
                "inference": {"temperature": 0.6, "top_p": 0.9, "max_tokens": 1024},
            },
        )

    if model_id.startswith("gpt-"):
        try:
            from strands.experimental.bidi.models.openai_realtime import BidiOpenAIRealtimeModel
        except ImportError as exc:
            raise RuntimeError(
                "OpenAI Realtime support not installed. Run: pip install 'strands-agents[bidi-openai]'"
            ) from exc

        openai_key = api_key or os.getenv("OPENAI_API_KEY")
        if not openai_key:
            raise RuntimeError("OpenAI API key is required. Provide it via config or OPENAI_API_KEY env var.")

        return BidiOpenAIRealtimeModel(
            model_id=model_id,
            provider_config={"audio": {"voice": config["voice"]}},
            client_config={"api_key": openai_key},
        )

    if model_id.startswith("gemini"):
        try:
            from strands.experimental.bidi.models.gemini_live import BidiGeminiLiveModel
        except ImportError as exc:
            raise RuntimeError(
                "Gemini Live support not installed. Run: pip install 'strands-agents[bidi-gemini]'"
            ) from exc

        google_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not google_key:
            raise RuntimeError("Google API key is required. Provide it via config or GOOGLE_API_KEY env var.")

        return BidiGeminiLiveModel(
            model_id=model_id,
            provider_config={
                "audio": {
                    "input_rate": config["input_sample_rate"],
                    "output_rate": config["output_sample_rate"],
                }
            },
            client_config={"api_key": google_key},
        )

    raise RuntimeError(f"Unsupported model_id: {model_id}")