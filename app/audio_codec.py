"""Twilio mu-law 8kHz <-> Nova Sonic PCM 16kHz conversion."""

import audioop
import base64


TWILIO_SAMPLE_RATE = 8000
NOVA_SAMPLE_RATE = 16000


def twilio_payload_to_nova_audio_b64(mulaw_b64: str) -> str:
    """Decode Twilio base64 mu-law 8kHz → upsample → base64 PCM 16kHz mono."""
    mulaw_bytes = base64.b64decode(mulaw_b64)
    pcm_8k = audioop.ulaw2lin(mulaw_bytes, 2)
    pcm_16k, _ = audioop.ratecv(pcm_8k, 2, 1, TWILIO_SAMPLE_RATE, NOVA_SAMPLE_RATE, None)
    return base64.b64encode(pcm_16k).decode("utf-8")


def nova_audio_b64_to_twilio_payload(pcm_b64: str, sample_rate: int = NOVA_SAMPLE_RATE) -> str:
    """Decode Nova PCM → downsample to 8kHz → mu-law base64 for Twilio."""
    pcm = base64.b64decode(pcm_b64)
    if sample_rate != TWILIO_SAMPLE_RATE:
        pcm, _ = audioop.ratecv(pcm, 2, 1, sample_rate, TWILIO_SAMPLE_RATE, None)
    mulaw = audioop.lin2ulaw(pcm, 2)
    return base64.b64encode(mulaw).decode("utf-8")