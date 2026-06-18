#!/usr/bin/env python3
"""Backward-compatible wrapper — use scripts/call.py."""

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "call.py"), run_name="__main__")