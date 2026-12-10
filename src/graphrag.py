"""Evidence-First GraphRAG assistant backed by Relate vector + Cypher traversal."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

import httpx

from src.config import DEFAULT_GEMINI_MODEL, DEFAULT_LLM_PROVIDER, DEFAULT_OPENAI_MODEL, EMBEDDING_DIM
from src.db import RelateManager
from src.embeddings import embed_text


def retrieve_evidence_subgraph(
    mgr: RelateManager,
    question: str,
    top_k: int = 5,
) -> Dict[str, Any]:
    """Run hybrid Relate vector similarity + keyword boost + multi-hop graph expansion."""
    q_vec = embed_text(question)
    q_tokens = [
        t for t in re.findall(r"[a-z0-9]+", question.lower()) if len(t) > 2
    ]

    # Step 1: Vector similarity search over Claim nodes in Relate,
    # then traverse Paper, Evidence, Method, Dataset, Topic, and Support/Contradict edges.
    cypher = """
    MATCH (p:Paper)-[:STATES]->(c:Claim)
    WITH p, c, vector.similarity.cosine(c.emb, vector($q_vec, $dim, FLOAT32)) AS vec_score
    OPTIONAL MATCH (c)-[:EVIDENCED_BY]->(e:Evidence)
    OPTIONAL MATCH (p)-[:USES_METHOD]->(m:Method)
    OPTIONAL MATCH (p)-[:USES_DATASET]->(d:Dataset)
    OPTIONAL MATCH (c)-[:TESTS_TOPIC]->(t:Topic)
    RETURN p.id AS paper_id,
           p.title AS paper_title,
           p.authors AS authors,
           p.year AS year,
           p.venue AS venue,
           c.id AS claim_id,
           c.statement AS claim_statement,
           c.polarity AS polarity,
           c.effect_direction AS effect_direction,
           c.confidence AS confidence,
           vec_score,
           collect(DISTINCT {
               id: e.id,
               quote: e.quote,
               page: e.page,
               section: e.section,
               metric_summary: e.metric_summary
           }) AS evidences,
           collect(DISTINCT m.name) AS methods,
           collect(DISTINCT d.name) AS datasets,
           collect(DISTINCT t.name) AS topics
    ORDER BY vec_score DESC
    LIMIT 25
    """
    candidates = mgr.query(cypher, {"q_vec": q_vec, "dim": EMBEDDING_DIM})
    rows = candidates["rows"]

    # Hybrid re-ranking: combine Relate cosine similarity with exact lexical hits
    scored: List[Dict[str, Any]] = []
    for row in rows:
        searchable = " ".join([
            str(row.get("paper_title") or ""),
            str(row.get("claim_statement") or ""),
            " ".join(row.get("topics") or []),
            " ".join(row.get("methods") or []),
            " ".join(str(ev.get("quote") or "") for ev in (row.get("evidences") or [])),
        ]).lower()
        hits = sum(1 for tok in q_tokens if tok in searchable)
        lexical_bonus = min(0.35, hits * 0.08)
        hybrid_score = round(float(row["vec_score"]) + lexical_bonus, 4)
        row["hybrid_score"] = hybrid_score
        scored.append(row)

    scored.sort(key=lambda r: r["hybrid_score"], reverse=True)
    top_claims = scored[:top_k]
    claim_ids = [r["claim_id"] for r in top_claims]

    # Step 2: Expand 1-hop SUPPORTS and CONTRADICTS links for retrieved claims
    relations_cypher = """
    MATCH (c1:Claim)-[r:SUPPORTS|CONTRADICTS]->(c2:Claim)
    WHERE c1.id IN $claim_ids OR c2.id IN $claim_ids
    MATCH (p1:Paper)-[:STATES]->(c1)
    MATCH (p2:Paper)-[:STATES]->(c2)
    RETURN type(r) AS rel_type,
           c1.id AS source_claim_id,
           c1.statement AS source_claim,
           p1.title AS source_paper,
           p1.year AS source_year,
           c2.id AS target_claim_id,
           c2.statement AS target_claim,
           p2.title AS target_paper,
           p2.year AS target_year,
           r.reason AS reason,
           r.methodological_diff AS methodological_diff
    """
    rel_res = mgr.query(relations_cypher, {"claim_ids": claim_ids}) if claim_ids else {"rows": []}

    # Step 3: Fetch visualizable subgraph for the retrieved claims
    graph_cypher = """
    MATCH (p:Paper)-[rs:STATES]->(c:Claim)
    WHERE c.id IN $claim_ids
    OPTIONAL MATCH (c)-[re:EVIDENCED_BY]->(e:Evidence)
    OPTIONAL MATCH (p)-[rm:USES_METHOD]->(m:Method)
    OPTIONAL MATCH (p)-[rd:USES_DATASET]->(d:Dataset)
    OPTIONAL MATCH (c)-[rt:TESTS_TOPIC]->(t:Topic)
    OPTIONAL MATCH (c)-[rc:SUPPORTS|CONTRADICTS]-(c2:Claim)
    RETURN p, rs, c, re, e, rm, m, rd, d, rt, t, rc, c2
    """
    graph_res = (
        mgr.query(graph_cypher, {"claim_ids": claim_ids}, include_graph=True)
        if claim_ids
        else {"graph": {"nodes": [], "relationships": []}}
    )

    return {
        "claims": top_claims,
        "claim_relations": rel_res["rows"],
        "subgraph": graph_res.get("graph") or {"nodes": [], "relationships": []},
        "query_summary": candidates["summary"],
    }


def _build_deterministic_answer(question: str, context: Dict[str, Any]) -> str:
    """Synthesize a structured, evidence-grounded answer without external LLM calls."""
    claims = context["claims"]
    relations = context["claim_relations"]

    if not claims:
        return (
            "No matching claims were found in the Relate knowledge graph for this query. "
            "Try uploading a relevant paper or broadening your question."
        )

    lines: List[str] = [
        f"### Evidence-First Synthesis (Relate Graph Mode)",
        f"Based on **{len(claims)}** highest-ranked claims retrieved via Relate vector similarity and multi-hop graph traversal:\n",
    ]

    for idx, c in enumerate(claims, start=1):
        methods = ", ".join(c.get("methods") or ["Unspecified"])
        datasets = ", ".join(c.get("datasets") or ["Unspecified"])
        evs = [e for e in (c.get("evidences") or []) if e and e.get("quote")]
        cite_tag = f"[{c['authors'].split(',')[0]} ({c['year']})"
        if evs:
            cite_tag += f", p. {evs[0].get('page', '?')}"
        cite_tag += "]"

        lines.append(
            f"{idx}. **{c['claim_statement']}** {cite_tag}  \n"
            f"   *Paper:* {c['paper_title']} ({c['year']}) · *Method:* {methods} · *Dataset:* {datasets}"
        )
        if evs:
            ev0 = evs[0]
            lines.append(f"   > \"{ev0['quote']}\" *(Page {ev0.get('page', '?')}, {ev0.get('section', 'Body')})*")

    contradictions = [r for r in relations if r["rel_type"] == "CONTRADICTS"]
    supports = [r for r in relations if r["rel_type"] == "SUPPORTS"]

    if contradictions:
        lines.append("\n### Contradiction & Methodological Tension Alerts")
        for con in contradictions:
            lines.append(
                f"- **{con['source_paper']} ({con['source_year']})** contradicts **{con['target_paper']} ({con['target_year']})**: "
                f"{con['reason']}  \n"
                f"  *Why they differ:* {con.get('methodological_diff', 'Different sample or empirical strategy.')}"
            )

    if supports:
        lines.append("\n### Cross-Paper Replication & Support")
        for sup in supports:
            lines.append(
                f"- **{sup['source_paper']} ({sup['source_year']})** supports **{sup['target_paper']} ({sup['target_year']})**: "
                f"{sup['reason']}"
            )

    return "\n".join(lines)


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2},
    }
    resp = httpx.post(url, params={"key": api_key}, json=payload, timeout=45.0)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_openai(prompt: str, api_key: str, model: str) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are EvidraGraph, an Evidence-First academic research assistant. "
                    "Answer ONLY using the provided Relate Knowledge Graph claims, quotes, methods, and contradictions. "
                    "Cite every factual statement with [FirstAuthor (Year), p. Page]. Explicitly highlight contradictions and methodological differences."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    resp = httpx.post(url, headers=headers, json=payload, timeout=45.0)
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"]


def answer_question(
    mgr: RelateManager,
    question: str,
    *,
    api_key: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    top_k: int = 5,
) -> Dict[str, Any]:
    """Answer a research question with verified Relate graph provenance."""
    context = retrieve_evidence_subgraph(mgr, question, top_k=top_k)

    chosen_provider = (provider or os.getenv("LLM_PROVIDER") or DEFAULT_LLM_PROVIDER).lower().strip()
    resolved_key = (api_key or "").strip()
    if not resolved_key:
        resolved_key = (
            os.getenv("GEMINI_API_KEY", "").strip()
            if chosen_provider == "gemini"
            else os.getenv("OPENAI_API_KEY", "").strip()
        )

    mode = "graph_deterministic"
    llm_error: Optional[str] = None
    if resolved_key:
        compact_context = json.dumps(
            {
                "claims": context["claims"],
                "claim_relations": context["claim_relations"],
            },
            indent=2,
        )
        prompt = (
            f"Research Question: {question}\n\n"
            f"Retrieved Relate Knowledge Graph Context:\n{compact_context}\n\n"
            "Instructions:\n"
            "1. Synthesize a clear, scholarly answer strictly grounded in the retrieved claims and quotes.\n"
            "2. Attach inline citations like [Author (Year), p. Page] to every empirical claim.\n"
            "3. Include a short 'Contradictions & Methodological Nuances' section explaining why studies agree or disagree.\n"
            "4. Do NOT invent claims or citations outside the provided graph."
        )
        try:
            if chosen_provider == "openai":
                chosen_model = model or DEFAULT_OPENAI_MODEL
                answer_text = _call_openai(prompt, resolved_key, chosen_model)
            else:
                chosen_model = model or DEFAULT_GEMINI_MODEL
                answer_text = _call_gemini(prompt, resolved_key, chosen_model)
            mode = f"byok_llm ({chosen_provider}:{chosen_model})"
        except Exception as exc:
            llm_error = str(exc)
            answer_text = _build_deterministic_answer(question, context)
            mode = "graph_deterministic (llm_fallback)"
    else:
        answer_text = _build_deterministic_answer(question, context)

    contradiction_alerts = [
        r for r in context["claim_relations"] if r["rel_type"] == "CONTRADICTS"
    ]

    return {
        "question": question,
        "mode": mode,
        "llm_error": llm_error,
        "answer": answer_text,
        "citations": context["claims"],
        "claim_relations": context["claim_relations"],
        "contradiction_alerts": contradiction_alerts,
        "subgraph": context["subgraph"],
        "verification": {
            "grounded_claims": len(context["claims"]),
            "evidence_quotes": sum(len(c.get("evidences") or []) for c in context["claims"]),
            "contradictions_detected": len(contradiction_alerts),
            "query_elapsed_ms": context["query_summary"]["elapsed_ms"],
        },
    }
