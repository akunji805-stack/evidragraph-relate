"""Vercel serverless entrypoint exposing the FastAPI application."""

import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("VERCEL", "1")

from src.app import app as _fastapi_app  # noqa: E402


async def app(scope, receive, send):
    if scope["type"] == "http" and scope.get("path") in ("/api/index", "/api/index.py"):
        scope = dict(scope, path="/", raw_path=b"/")
    await _fastapi_app(scope, receive, send)
