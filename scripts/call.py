#!/usr/bin/env python3
"""
Place an outbound test call to Nova Sonic on AWS (or local dev).

Calls Twilio REST API directly — no browser client or local server needed.
TwiML connects the callee to wss://<PUBLIC_HOST>/media-stream on your deployment.

Usage:
  python scripts/call.py
  python scripts/call.py --to +916355284382
  make call
  make call TO=+916355284382
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from twilio.rest import Client

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def _public_host() -> str:
    host = (
        os.getenv("PUBLIC_HOST")
        or os.getenv("TWILIO_VOICE_PUBLIC_DOMAIN")
        or ""
    ).strip()
    host = host.removeprefix("https://").removeprefix("http://").rstrip("/")
    if not host:
        port = os.getenv("PORT", "8080")
        host = f"localhost:{port}"
    return host


def _twiml(host: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say language="en-US" voice="Polly.Joanna-Generative">
    Thanks for calling SkyOwl Airlines. Connecting you to SkyOwl.
  </Say>
  <Connect>
    <Stream url="wss://{host}/media-stream" />
  </Connect>
</Response>"""


def _twilio_client() -> Client:
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    key = os.environ.get("TWILIO_API_KEY") or os.environ["TWILIO_API_SID"]
    secret = os.environ["TWILIO_API_SECRET"]
    return Client(key, secret, sid)


def place_call(to: str, from_num: str, host: str) -> dict:
    call = _twilio_client().calls.create(
        to=to,
        from_=from_num,
        twiml=_twiml(host),
    )
    return {"sid": call.sid, "to": to, "from": from_num, "host": host}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Outbound test call → Nova Sonic (Twilio Media Streams)"
    )
    parser.add_argument(
        "--to",
        default=os.getenv("OUTBOUND_TO_NUMBER"),
        help="Callee E.164 number (default: OUTBOUND_TO_NUMBER from .env)",
    )
    parser.add_argument(
        "--from",
        dest="from_num",
        default=os.getenv("TWILIO_PHONE_NUMBER"),
        help="Caller ID (default: TWILIO_PHONE_NUMBER from .env)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Public host for Media Stream (default: PUBLIC_HOST / TWILIO_VOICE_PUBLIC_DOMAIN)",
    )
    args = parser.parse_args()

    if not args.to:
        print("Error: set OUTBOUND_TO_NUMBER in .env or pass --to +1XXXXXXXXXX", file=sys.stderr)
        return 1
    if not args.from_num:
        print("Error: set TWILIO_PHONE_NUMBER in .env or pass --from", file=sys.stderr)
        return 1

    host = (args.host or _public_host()).removeprefix("https://").removeprefix("http://").rstrip("/")
    is_local = host.startswith("localhost") or host.startswith("127.0.0.1")

    if is_local:
        print("Warning: PUBLIC_HOST is local — Twilio cannot reach localhost.", file=sys.stderr)
        print("Set PUBLIC_HOST to your CloudFront domain in .env, e.g.:", file=sys.stderr)
        print("  PUBLIC_HOST=d2zrq4gaz60tlj.cloudfront.net", file=sys.stderr)
        return 1

    for var in ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET"):
        if not os.getenv(var):
            print(f"Error: {var} is required in .env", file=sys.stderr)
            return 1

    print("SkyOwl Nova Sonic — outbound call")
    print(f"  From:  {args.from_num}")
    print(f"  To:    {args.to}")
    print(f"  Stream: wss://{host}/media-stream")
    print()

    try:
        result = place_call(args.to, args.from_num, host)
    except Exception as exc:
        print(f"Call failed: {exc}", file=sys.stderr)
        return 1

    print(f"Calling… SID: {result['sid']}")
    print("Answer the phone and try: \"Confirmation ABC123, last name Smith.\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())