"""End-to-end tests for EvidraGraph on embedded Relate (.rl)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import src.app as app_mod
from src.app import (
    AskRequest,
    CypherRequest,
    api_ask,
    api_contradictions,
    api_cypher,
    api_gaps,
    api_graph,
    api_paper_detail,
    api_papers,
    api_stats,
    app,
    index,
)
from src.db import RelateManager
from src.graphrag import answer_question
from src.ingest import ingest_paper
from src.queries import get_contradictions, get_research_gaps
from src.seed_data import build_seed_database


def test_seed_persistence_and_reopen(tmp_path: Path) -> None:
    db_file = tmp_path / "test_research.rl"
    stats = build_seed_database(db_path=db_file, reset=True)
    assert db_file.exists()
    assert stats["nodes_by_label"]["Paper"] == 10
    assert stats["nodes_by_label"]["Claim"] == 10
    assert stats["relationships_by_type"]["CONTRADICTS"] == 4

    # Reopen the persisted .rl file and verify durability
    mgr = RelateManager(db_file)
    try:
        reopened_stats = mgr.stats()
        assert reopened_stats["total_nodes"] == stats["total_nodes"]
        assert reopened_stats["total_relationships"] == stats["total_relationships"]
    finally:
        mgr.close()


def test_contradictions_and_research_gaps(tmp_path: Path) -> None:
    db_file = tmp_path / "test_gaps.rl"
    build_seed_database(db_path=db_file, reset=True)
    mgr = RelateManager(db_file)
    try:
        contradictions = get_contradictions(mgr)
        assert len(contradictions) == 4
        assert any("Card" in c["target_authors"] or "Neumark" in c["source_authors"] for c in contradictions)

        gaps = get_research_gaps(mgr)
        assert len(gaps["untested_method_topic_pairs"]) > 0
        assert len(gaps["fragile_claims"]) > 0
        assert len(gaps["coverage_matrix"]) > 0
    finally:
        mgr.close()


def test_graphrag_zero_key(tmp_path: Path) -> None:
    db_file = tmp_path / "test_rag.rl"
    build_seed_database(db_path=db_file, reset=True)
    mgr = RelateManager(db_file)
    try:
        res = answer_question(
            mgr,
            "Does raising the minimum wage reduce fast-food employment?",
            api_key=None,
        )
        assert res["mode"] == "graph_deterministic"
        assert res["verification"]["grounded_claims"] >= 3
        assert res["verification"]["contradictions_detected"] >= 1
        assert len(res["subgraph"]["nodes"]) > 0
        assert "Card" in res["answer"] or "Neumark" in res["answer"] or "Cengiz" in res["answer"]
    finally:
        mgr.close()


def test_ingest_and_persist(tmp_path: Path) -> None:
    db_file = tmp_path / "test_ingest.rl"
    build_seed_database(db_path=db_file, reset=True)
    mgr = RelateManager(db_file)
    try:
        sample_text = (
            "Minimum Wages and Automation in Retail\n"
            "Alex Rivera, Sam Lee\n"
            "Using a Difference-in-Differences design on US retail establishments in 2024, "
            "we find that a 15% minimum wage increase accelerated self-checkout adoption by 12% "
            "while leaving overall store headcount statistically unchanged."
        )
        out = ingest_paper(
            mgr,
            raw_text=sample_text,
            title="Minimum Wages and Automation in Retail",
            authors="Alex Rivera, Sam Lee",
            year=2024,
            source_file="retail_automation.txt",
        )
        assert out["status"] == "ingested"
        assert out["paper"]["claims_added"] >= 1
        assert out["stats"]["nodes_by_label"]["Paper"] == 11
    finally:
        mgr.close()


def test_fastapi_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "test_api.rl"
    build_seed_database(db_path=db_file, reset=True)

    mgr = RelateManager(db_file)
    mgr.ensure_schema()
    app.state.db = mgr
    req = SimpleNamespace(app=app)
    try:
        home = index()
        assert home.status_code == 200
        assert b"EvidraGraph" in home.body

        stats = api_stats(req)
        assert stats["nodes_by_label"]["Paper"] == 10

        graph = api_graph(req)
        assert len(graph["nodes"]) >= 50
        assert len(graph["relationships"]) >= 80

        papers = api_papers(req)
        assert len(papers["papers"]) == 10

        detail = api_paper_detail(req, "card_krueger_1994")
        assert len(detail["evidences"]) >= 2

        contradictions = api_contradictions(req)
        assert len(contradictions["contradictions"]) == 4

        gaps = api_gaps(req)
        assert len(gaps["untested_method_topic_pairs"]) > 0

        cy = api_cypher(req, CypherRequest(cypher="MATCH (p:Paper) RETURN count(p) AS n", read_only=True))
        assert cy["rows"][0]["n"] == 10

        with pytest.raises(HTTPException) as exc_info:
            api_cypher(req, CypherRequest(cypher="CREATE (:Temp {x: 1})", read_only=True))
        assert exc_info.value.status_code == 400

        ask = api_ask(req, AskRequest(question="How does generative AI impact worker productivity?"))
        assert ask["verification"]["grounded_claims"] >= 2
    finally:
        mgr.close()
