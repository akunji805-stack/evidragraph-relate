"""Paper ingestion pipeline: PDF/Text -> Structured Claims & Evidence -> Relate .rl store."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx
from pypdf import PdfReader

from src.config import DEFAULT_GEMINI_MODEL, DEFAULT_LLM_PROVIDER, DEFAULT_OPENAI_MODEL, EMBEDDING_DIM
from src.db import RelateManager
from src.embeddings import embed_text
from src.seed_data import ingest_structured_paper


def extract_pages_from_pdf(pdf_bytes: bytes) -> List[Tuple[int, str]]:
    """Extract (1-based page_number, text) pairs from a PDF file."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: List[Tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages.append((idx, txt))
    return pages


def _slugify(text: str, prefix: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]
    short = clean[:28] if clean else "item"
    return f"{prefix}_{short}_{digest}"


def _detect_methods_deterministic(full_text: str) -> List[Dict[str, str]]:
    lower = full_text.lower()
    catalog = [
        ("method_did", "Difference-in-Differences", "Quasi-Experimental", ["difference-in-differences", "diff-in-diff", "staggered did", "parallel trends"]),
        ("method_rct", "Randomized Controlled Trial (RCT)", "Experimental", ["randomized controlled trial", "randomized experiment", "random assignment", "treatment and control"]),
        ("method_iv", "Instrumental Variables (IV)", "Quasi-Experimental", ["instrumental variable", "two-stage least squares", "2sls", "first stage"]),
        ("method_event_study", "Event Study & Bunching", "Quasi-Experimental", ["event study", "bunching estimator", "dynamic treatment"]),
        ("method_rdd", "Regression Discontinuity (RDD)", "Quasi-Experimental", ["regression discontinuity", "running variable", "bandwidth"]),
        ("method_structural", "Structural Task-Based Model", "Macroeconomic Theory & Calibration", ["structural model", "general equilibrium", "calibrated model"]),
    ]
    found = []
    for mid, name, cat, kws in catalog:
        if any(kw in lower for kw in kws):
            found.append({"id": mid, "name": name, "category": cat})
    if not found:
        found.append({"id": "method_empirical", "name": "Empirical Regression Analysis", "category": "Empirical"})
    return found


def _detect_topics_deterministic(full_text: str) -> List[Dict[str, str]]:
    lower = full_text.lower()
    topics = []
    checks = [
        ("topic_min_wage", "Minimum Wage", "Labor Economics", ["minimum wage", "low-wage"]),
        ("topic_employment", "Labor Employment", "Labor Economics", ["employment", "unemployment", "workers", "jobs"]),
        ("topic_ai_prod", "Generative AI Productivity", "Labor & Innovation Economics", ["generative ai", "chatgpt", "llm", "artificial intelligence", "productivity"]),
        ("topic_carbon", "Carbon Pricing", "Environmental Economics", ["carbon tax", "carbon pricing", "emissions", "climate"]),
        ("topic_inflation", "Prices & Inflation", "Macroeconomics", ["inflation", "consumer prices", "price pass-through"]),
        ("topic_macro_growth", "Macroeconomic Growth", "Macroeconomics", ["gdp", "total factor productivity", "tfp", "economic growth"]),
    ]
    for tid, name, sub, kws in checks:
        if any(kw in lower for kw in kws):
            topics.append({"id": tid, "name": name, "subfield": sub})
    if not topics:
        topics.append({"id": "topic_econ_policy", "name": "Economic Policy", "subfield": "Economics"})
    return topics[:3]


def _deterministic_extract_paper(
    pages: List[Tuple[int, str]],
    *,
    title: Optional[str] = None,
    authors: Optional[str] = None,
    year: Optional[int] = None,
    domain: str = "Economics",
    source_file: str = "uploaded_document",
) -> Dict[str, Any]:
    """Deterministic fallback extractor that works without any external API key."""
    full_text = "\n\n".join(txt for _, txt in pages)
    first_page_lines = [ln.strip() for ln in pages[0][1].splitlines() if ln.strip()] if pages else []
    resolved_title = title or (first_page_lines[0][:140] if first_page_lines else "Uploaded Research Paper")
    resolved_authors = authors or (first_page_lines[1][:120] if len(first_page_lines) > 1 else "Uploaded Author(s)")

    year_match = re.search(r"\b(19\d{2}|20[0-2]\d)\b", full_text[:1500])
    resolved_year = year or (int(year_match.group(1)) if year_match else 2025)

    paper_id = _slugify(f"{resolved_title}_{resolved_year}", "paper")
    methods = _detect_methods_deterministic(full_text)
    topics = _detect_topics_deterministic(full_text)

    # Extract high-signal empirical sentences as Claims + Evidence
    signal_words = (
        "we find", "results show", "evidence indicates", "estimate", "increase",
        "decrease", "reduce", "significant", "effect", "impact", "suggest",
    )
    claims: List[Dict[str, Any]] = []
    seen_sentences = set()

    for page_num, page_text in pages:
        sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", page_text))
        for sent in sentences:
            s_clean = sent.strip()
            if len(s_clean) < 55 or len(s_clean) > 360:
                continue
            low = s_clean.lower()
            if any(sig in low for sig in signal_words) and s_clean not in seen_sentences:
                seen_sentences.add(s_clean)
                polarity = "negative" if any(w in low for w in ("reduce", "decrease", "decline", "negative", "loss")) else "positive"
                cid = _slugify(f"{paper_id}_{len(claims)}_{s_clean[:40]}", "claim")
                eid = _slugify(f"{cid}_ev", "ev")
                claims.append({
                    "id": cid,
                    "statement": s_clean,
                    "polarity": polarity,
                    "effect_direction": "empirical_finding",
                    "confidence": 0.78,
                    "topics": topics,
                    "evidences": [{
                        "id": eid,
                        "quote": s_clean,
                        "page": page_num,
                        "section": f"Page {page_num}",
                        "metric_summary": "Extracted from document text",
                    }],
                })
                if len(claims) >= 3:
                    break
        if len(claims) >= 3:
            break

    if not claims and pages:
        snippet = re.sub(r"\s+", " ", pages[0][1])[:260].strip()
        cid = _slugify(f"{paper_id}_0", "claim")
        claims.append({
            "id": cid,
            "statement": snippet,
            "polarity": "neutral",
            "effect_direction": "summary_finding",
            "confidence": 0.7,
            "topics": topics,
            "evidences": [{
                "id": _slugify(f"{cid}_ev", "ev"),
                "quote": snippet,
                "page": pages[0][0],
                "section": "Opening Text",
                "metric_summary": "",
            }],
        })

    ds_name = f"{resolved_title[:36]} Dataset"
    return {
        "id": paper_id,
        "title": resolved_title,
        "authors": resolved_authors,
        "year": resolved_year,
        "venue": "Uploaded Paper",
        "domain": domain,
        "doi": "",
        "abstract": re.sub(r"\s+", " ", full_text[:450]).strip(),
        "source_file": source_file,
        "methods": methods,
        "datasets": [{
            "id": _slugify(ds_name, "ds"),
            "name": ds_name,
            "coverage": "Extracted from uploaded source",
            "period": str(resolved_year),
        }],
        "cites": [],
        "claims": claims,
    }


def _llm_extract_paper(
    pages: List[Tuple[int, str]],
    *,
    api_key: str,
    provider: str,
    model: Optional[str],
    title_hint: Optional[str],
    domain: str,
    source_file: str,
) -> Dict[str, Any]:
    """Use BYOK Gemini or OpenAI to extract structured claims, quotes, methods, and datasets."""
    numbered_excerpt = "\n\n".join(
        f"[PAGE {p}]\n{txt[:3000]}" for p, txt in pages[:8]
    )[:18000]

    schema_prompt = f"""Extract a structured research knowledge graph JSON from this academic paper.
Return ONLY valid JSON matching this exact schema (no markdown fences):
{{
  "title": "string",
  "authors": "comma-separated string",
  "year": 2024,
  "venue": "string",
  "domain": "{domain}",
  "abstract": "2-sentence summary",
  "methods": [{{"name": "e.g. Difference-in-Differences", "category": "Quasi-Experimental | Experimental | Structural | Empirical"}}],
  "datasets": [{{"name": "dataset name", "coverage": "sample/scope", "period": "years"}}],
  "claims": [
    {{
      "statement": "concise falsifiable empirical claim",
      "polarity": "positive | negative | mixed | neutral",
      "effect_direction": "short_snake_case_tag",
      "confidence": 0.85,
      "topics": [{{"name": "Topic Name", "subfield": "Subfield"}}],
      "evidences": [
        {{
          "quote": "exact verbatim or near-verbatim quote from the paper",
          "page": 1,
          "section": "section name",
          "metric_summary": "key numeric finding"
        }}
      ]
    }}
  ]
}}

Title hint (if helpful): {title_hint or "Unknown"}

Paper text by page:
{numbered_excerpt}
"""

    if provider == "openai":
        chosen_model = model or DEFAULT_OPENAI_MODEL
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": chosen_model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": schema_prompt}],
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        raw_json = resp.json()["choices"][0]["message"]["content"]
    else:
        chosen_model = model or DEFAULT_GEMINI_MODEL
        resp = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:generateContent",
            params={"key": api_key},
            json={
                "contents": [{"parts": [{"text": schema_prompt}]}],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        raw_json = resp.json()["candidates"][0]["content"]["parts"][0]["text"]

    parsed = json.loads(raw_json)
    paper_id = _slugify(f"{parsed.get('title', source_file)}_{parsed.get('year', 2025)}", "paper")
    parsed["id"] = paper_id
    parsed["source_file"] = source_file
    parsed["doi"] = parsed.get("doi", "")

    for m in parsed.get("methods", []):
        m["id"] = _slugify(m["name"], "method")
    for d in parsed.get("datasets", []):
        d["id"] = _slugify(d["name"], "ds")
    for idx, c in enumerate(parsed.get("claims", [])):
        cid = _slugify(f"{paper_id}_{idx}_{c['statement'][:40]}", "claim")
        c["id"] = cid
        for t in c.get("topics", []):
            t["id"] = _slugify(t["name"], "topic")
        for eidx, ev in enumerate(c.get("evidences", [])):
            ev["id"] = _slugify(f"{cid}_ev_{eidx}", "ev")
    return parsed


def _auto_link_claims(mgr: RelateManager, new_paper: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Link newly ingested claims to semantically close existing claims in Relate."""
    linked: List[Dict[str, Any]] = []
    for claim in new_paper.get("claims", []):
        q_vec = embed_text(claim["statement"])
        matches = mgr.query(
            """
            MATCH (p:Paper)-[:STATES]->(other:Claim)
            WHERE p.id <> $new_pid AND other.id <> $cid
            WITH other, p, vector.similarity.cosine(other.emb, vector($q_vec, $dim, FLOAT32)) AS sim
            WHERE sim >= 0.45
            RETURN other.id AS other_id,
                   other.statement AS other_statement,
                   other.polarity AS other_polarity,
                   p.title AS other_paper,
                   sim
            ORDER BY sim DESC
            LIMIT 2
            """,
            {"new_pid": new_paper["id"], "cid": claim["id"], "q_vec": q_vec, "dim": EMBEDDING_DIM},
        )["rows"]

        for m in matches:
            pol_a = (claim.get("polarity") or "neutral").lower()
            pol_b = (m.get("other_polarity") or "neutral").lower()
            if {pol_a, pol_b} == {"positive", "negative"} or {pol_a, pol_b} == {"positive_or_null", "negative"}:
                rel_type = "CONTRADICTS"
                reason = f"Opposing empirical polarity ({pol_a} vs {pol_b}) on related topic (cosine={m['sim']:.2f})."
            else:
                rel_type = "SUPPORTS"
                reason = f"Consistent empirical direction (cosine={m['sim']:.2f})."

            mgr.query(
                f"""
                MATCH (c1:Claim {{id: $c1}}), (c2:Claim {{id: $c2}})
                MERGE (c1)-[r:{rel_type}]->(c2)
                SET r.reason = $reason,
                    r.methodological_diff = 'Auto-linked via Relate vector similarity during ingestion'
                """,
                {"c1": claim["id"], "c2": m["other_id"], "reason": reason},
            )
            linked.append({
                "source_claim": claim["id"],
                "target_claim": m["other_id"],
                "target_paper": m["other_paper"],
                "type": rel_type,
                "similarity": round(float(m["sim"]), 3),
            })
    return linked


def ingest_paper(
    mgr: RelateManager,
    *,
    pdf_bytes: Optional[bytes] = None,
    raw_text: Optional[str] = None,
    title: Optional[str] = None,
    authors: Optional[str] = None,
    year: Optional[int] = None,
    domain: str = "Economics",
    source_file: str = "uploaded_paper",
    api_key: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Ingest a PDF or raw text paper into the persistent Relate graph store."""
    if pdf_bytes:
        pages = extract_pages_from_pdf(pdf_bytes)
    elif raw_text:
        pages = [(1, raw_text.strip())]
    else:
        raise ValueError("Either pdf_bytes or raw_text must be provided.")

    if not pages:
        raise ValueError("No readable text could be extracted from the uploaded document.")

    chosen_provider = (provider or os.getenv("LLM_PROVIDER") or DEFAULT_LLM_PROVIDER).lower().strip()
    resolved_key = (api_key or "").strip()
    if not resolved_key:
        resolved_key = (
            os.getenv("GEMINI_API_KEY", "").strip()
            if chosen_provider == "gemini"
            else os.getenv("OPENAI_API_KEY", "").strip()
        )

    extraction_mode = "deterministic_local"
    llm_error: Optional[str] = None
    if resolved_key:
        try:
            paper_doc = _llm_extract_paper(
                pages,
                api_key=resolved_key,
                provider=chosen_provider,
                model=model,
                title_hint=title,
                domain=domain,
                source_file=source_file,
            )
            if title:
                paper_doc["title"] = title
            if authors:
                paper_doc["authors"] = authors
            if year:
                paper_doc["year"] = year
            extraction_mode = f"byok_llm ({chosen_provider})"
        except Exception as exc:
            llm_error = str(exc)
            paper_doc = _deterministic_extract_paper(
                pages, title=title, authors=authors, year=year, domain=domain, source_file=source_file
            )
            extraction_mode = "deterministic_local (llm_fallback)"
    else:
        paper_doc = _deterministic_extract_paper(
            pages, title=title, authors=authors, year=year, domain=domain, source_file=source_file
        )

    mgr.run_transaction(lambda conn: ingest_structured_paper(conn, paper_doc))
    auto_links = _auto_link_claims(mgr, paper_doc)

    return {
        "status": "ingested",
        "extraction_mode": extraction_mode,
        "llm_error": llm_error,
        "paper": {
            "id": paper_doc["id"],
            "title": paper_doc["title"],
            "authors": paper_doc["authors"],
            "year": paper_doc["year"],
            "claims_added": len(paper_doc.get("claims", [])),
            "methods": [m["name"] for m in paper_doc.get("methods", [])],
            "datasets": [d["name"] for d in paper_doc.get("datasets", [])],
        },
        "auto_linked_relations": auto_links,
        "stats": mgr.stats(),
    }
