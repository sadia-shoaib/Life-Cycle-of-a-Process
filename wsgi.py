"""Vercel entrypoint: expose the Flask WSGI app from backend/ as `app`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from app import app  # noqa: E402,F401
