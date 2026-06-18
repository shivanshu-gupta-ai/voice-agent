#!/usr/bin/env python3
"""Local microphone test — Strands BidiAgent + Nova Sonic (no Twilio)."""

import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from strands.experimental.bidi.io import BidiAudioIO

from app.agent_factory import create_agent

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))


async def main() -> None:
    agent = create_agent()
    audio_io = BidiAudioIO()
    try:
        await agent.run(inputs=[audio_io.input()], outputs=[audio_io.output()])
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        await agent.stop()


if __name__ == "__main__":
    asyncio.run(main())