"""Deterministic local text embeddings for zero-API-key Relate vector search.

Uses a lightweight character n-gram + word token feature hashing projection into
a normalized 128-dimensional FLOAT32 unit vector. This guarantees that Relate's
native VECTOR INDEX and vector.similarity.cosine() work completely offline
without requiring external embedding API keys, while remaining deterministic
across ingestion and query time.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import List

from src.config import EMBEDDING_DIM

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "he", "in", "is", "it", "its", "of", "on", "that", "the", "to", "was",
    "were", "will", "with", "we", "this", "these", "those", "or", "not",
    "but", "can", "into", "more", "than", "their", "they", "which", "when",
    "what", "how", "why", "who", "does", "do", "did", "about", "between",
}

# Domain synonym expansion improves recall across related academic terminology.
_SYNONYMS = {
    "wage": ["wages", "pay", "earnings", "income", "minimum"],
    "minimum": ["wage", "floor", "pay"],
    "employment": ["jobs", "unemployment", "labor", "workers", "hiring"],
    "unemployment": ["employment", "jobs", "layoffs", "jobless"],
    "labor": ["employment", "workforce", "workers", "jobs"],
    "ai": ["artificial", "intelligence", "automation", "llm", "generative"],
    "automation": ["ai", "robots", "technology", "displacement"],
    "productivity": ["efficiency", "output", "performance", "growth"],
    "carbon": ["emissions", "climate", "co2", "ets", "tax"],
    "climate": ["carbon", "emissions", "environmental"],
    "inflation": ["prices", "cpi", "monetary", "rates"],
    "monetary": ["interest", "rates", "central", "bank", "inflation"],
    "did": ["difference", "differences", "quasi"],
    "rct": ["randomized", "controlled", "trial", "experiment"],
    "iv": ["instrumental", "variables", "instrument"],
}


def _tokenize(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    tokens: List[str] = []
    for w in words:
        if len(w) <= 1 or w in _STOPWORDS:
            continue
        tokens.append(w)
        # Add stemmed prefix for longer words to bridge morphological variants
        if len(w) > 5:
            tokens.append(w[:5])
        for syn in _SYNONYMS.get(w, ()):
            tokens.append(f"syn:{syn}")
        # Add character trigrams for subword robustness
        if len(w) >= 4:
            for i in range(len(w) - 2):
                tokens.append(f"c3:{w[i:i+3]}")
    return tokens


def embed_text(text: str, dim: int = EMBEDDING_DIM) -> List[float]:
    """Produce a normalized L2 unit vector of length `dim` for `text`."""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        vec[0] = 1.0
        return vec

    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
        idx = val % dim
        sign = 1.0 if ((val >> 16) & 1) == 0 else -1.0
        weight = 1.5 if not tok.startswith("c3:") else 0.35
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [float(v / norm) for v in vec]
