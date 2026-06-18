"""Custom Strands Bidi I/O channels for Twilio Media Streams."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from fastapi import WebSocket
from strands.experimental.bidi.agent.agent import BidiAgent
from strands.experimental.bidi.types.events import (
    BidiAudioInputEvent,
    BidiAudioStreamEvent,
    BidiInterruptionEvent,
    BidiOutputEvent,
)

from app.agent_factory import create_agent
from app.audio_codec import NOVA_SAMPLE_RATE, nova_audio_b64_to_twilio_payload, twilio_payload_to_nova_audio_b64

logger = logging.getLogger(__name__)


class TwilioBidiInput:
    """Reads Twilio mu-law chunks from a queue → BidiAudioInputEvent."""

    def __init__(self, audio_queue: asyncio.Queue[str | None]) -> None:
        self._queue = audio_queue

    async def start(self, agent: BidiAgent) -> None:
        return

    async def stop(self) -> None:
        await self._queue.put(None)

    async def __call__(self) -> BidiAudioInputEvent:
        payload = await self._queue.get()
        if payload is None:
            await asyncio.sleep(0.05)
            return BidiAudioInputEvent(audio="", format="pcm", sample_rate=16000, channels=1)
        audio_b64 = twilio_payload_to_nova_audio_b64(payload)
        return BidiAudioInputEvent(
            audio=audio_b64,
            format="pcm",
            sample_rate=16000,
            channels=1,
        )


class TwilioBidiOutput:
    """Streams Nova Sonic audio + handles barge-in → Twilio Media Stream."""

    def __init__(
        self,
        websocket: WebSocket,
        stream_sid_getter: Callable[[], str],
        sample_rate: int = NOVA_SAMPLE_RATE,
    ) -> None:
        self._ws = websocket
        self._get_stream_sid = stream_sid_getter
        self._sample_rate = sample_rate

    async def start(self, agent: BidiAgent) -> None:
        return

    async def stop(self) -> None:
        return

    async def __call__(self, event: BidiOutputEvent) -> None:
        if isinstance(event, BidiAudioStreamEvent):
            stream_sid = self._get_stream_sid()
            if not stream_sid:
                return
            payload = nova_audio_b64_to_twilio_payload(event["audio"], self._sample_rate)
            await self._ws.send_text(
                json.dumps(
                    {
                        "event": "media",
                        "streamSid": stream_sid,
                        "media": {"track": "outbound", "payload": payload},
                    }
                )
            )
        elif isinstance(event, BidiInterruptionEvent):
            stream_sid = self._get_stream_sid()
            if stream_sid:
                await self._ws.send_text(json.dumps({"event": "clear", "streamSid": stream_sid}))
                logger.info("Twilio clear sent (barge-in: %s)", event.get("reason"))


async def run_twilio_session(websocket: WebSocket) -> None:
    """Bridge one Twilio Media Stream call to a Strands BidiAgent session."""
    await websocket.accept()
    audio_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=200)
    stream_sid = {"value": ""}

    twilio_input = TwilioBidiInput(audio_queue)
    twilio_output = TwilioBidiOutput(websocket, lambda: stream_sid["value"])
    agent = create_agent()

    async def twilio_reader() -> None:
        try:
            while True:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                event = data.get("event")
                if event == "start":
                    stream_sid["value"] = data.get("streamSid", "")
                    logger.info("Twilio stream started: %s", stream_sid["value"])
                elif event == "media" and data.get("media", {}).get("track") == "inbound":
                    payload = data["media"]["payload"]
                    if audio_queue.full():
                        try:
                            audio_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    await audio_queue.put(payload)
                elif event == "stop":
                    logger.info("Twilio stream stopped")
                    await audio_queue.put(None)
                    break
        except Exception as exc:
            logger.info("Twilio reader ended: %s", exc)
            await audio_queue.put(None)

    reader = asyncio.create_task(twilio_reader())
    try:
        await agent.run(inputs=[twilio_input], outputs=[twilio_output])
    finally:
        reader.cancel()
        try:
            await agent.stop()
        except Exception:
            pass

