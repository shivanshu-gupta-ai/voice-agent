"""Create Strands BidiAgent with Nova Sonic (env-based, for Twilio / local mic)."""

from strands.experimental.bidi import BidiAgent

from app.agent import create_agent_from_env


def create_agent() -> BidiAgent:
    return create_agent_from_env()