"""WebSocket helpers — large-event splitting (from AWS strands-ws sample)."""

import json
import logging

logger = logging.getLogger(__name__)

MAX_WS_MESSAGE_SIZE = 10000


def split_large_event(event_dict: dict, max_size: int = MAX_WS_MESSAGE_SIZE) -> list[dict]:
    """Split a large event into smaller chunks by dividing the audio field."""
    event_json = json.dumps(event_dict)
    event_size = len(event_json.encode("utf-8"))

    if event_size <= max_size:
        return [event_dict]

    event_type = event_dict.get("type", "unknown")

    if "audio" not in event_dict or not isinstance(event_dict["audio"], str):
        logger.warning("Event %s is large (%d bytes) but has no audio field to split", event_type, event_size)
        return [event_dict]

    audio_content = event_dict["audio"]
    template = {k: v for k, v in event_dict.items() if k != "audio"}
    template["audio"] = ""
    overhead = len(json.dumps(template).encode("utf-8"))
    max_content_size = max_size - overhead - 100
    alignment = 4
    max_content_size = (max_content_size // alignment) * alignment

    if max_content_size <= 0:
        logger.warning("Cannot split %s: overhead too large", event_type)
        return [event_dict]

    chunks = []
    for i in range(0, len(audio_content), max_content_size):
        chunk_audio = audio_content[i : i + max_content_size]
        remainder = len(chunk_audio) % 4
        if remainder != 0:
            chunk_audio += "=" * (4 - remainder)
        chunk_event = {k: v for k, v in event_dict.items() if k != "audio"}
        chunk_event["audio"] = chunk_audio
        chunks.append(chunk_event)

    logger.info("Split %s event (%d bytes) into %d chunks", event_type, event_size, len(chunks))
    return chunks