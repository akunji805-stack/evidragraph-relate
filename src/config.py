"""Application configuration for EvidraGraph."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
BUNDLED_DB_PATH = DATA_DIR / "research_graph.rl"

if os.getenv("VERCEL") == "1" and not os.getenv("EVIDRAGRAPH_DB_PATH"):
    DEFAULT_DB_PATH = Path("/tmp/research_graph.rl")
else:
    DEFAULT_DB_PATH = Path(os.getenv("EVIDRAGRAPH_DB_PATH", str(BUNDLED_DB_PATH)))

SEED_PAPERS_PATH = DATA_DIR / "seed_papers.json"
STATIC_DIR = BASE_DIR / "static"

EMBEDDING_DIM = 128

DEFAULT_LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
