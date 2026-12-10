"""Populate and persist the EvidraGraph Relate database from seed_papers.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import relate

from src.config import DEFAULT_DB_PATH, EMBEDDING_DIM, SEED_PAPERS_PATH
from src.db import RelateManager
from src.embeddings import embed_text


def ingest_structured_paper(conn: relate.Connection, paper: Dict[str, Any]) -> None:
    """Upsert a single structured paper and all connected nodes/edges in Relate."""
    conn.execute(
        """
        MERGE (p:Paper {id: $id})
        SET p.title = $title,
            p.authors = $authors,
            p.year = $year,
            p.venue = $venue,
            p.domain = $domain,
            p.doi = $doi,
            p.abstract = $abstract,
            p.source_file = $source_file
        """,
        {
            "id": paper["id"],
            "title": paper["title"],
            "authors": paper.get("authors", "Unknown"),
            "year": int(paper.get("year", 2025)),
            "venue": paper.get("venue", "Preprint / Uploaded PDF"),
            "domain": paper.get("domain", "Economics"),
            "doi": paper.get("doi", ""),
            "abstract": paper.get("abstract", ""),
            "source_file": paper.get("source_file", "seed_corpus"),
        },
    )

    for method in paper.get("methods", []):
        conn.execute(
            """
            MERGE (m:Method {id: $mid})
            SET m.name = $name, m.category = $category
            WITH m
            MATCH (p:Paper {id: $pid})
            MERGE (p)-[:USES_METHOD]->(m)
            """,
            {
                "mid": method["id"],
                "name": method["name"],
                "category": method.get("category", "Empirical"),
                "pid": paper["id"],
            },
        )

    for ds in paper.get("datasets", []):
        conn.execute(
            """
            MERGE (d:Dataset {id: $did})
            SET d.name = $name, d.coverage = $coverage, d.period = $period
            WITH d
            MATCH (p:Paper {id: $pid})
            MERGE (p)-[:USES_DATASET]->(d)
            """,
            {
                "did": ds["id"],
                "name": ds["name"],
                "coverage": ds.get("coverage", ""),
                "period": ds.get("period", ""),
                "pid": paper["id"],
            },
        )

    for claim in paper.get("claims", []):
        claim_vec = embed_text(
            f"{paper['title']} {claim['statement']} {claim.get('effect_direction', '')}"
        )
        conn.execute(
            """
            MERGE (c:Claim {id: $cid})
            SET c.statement = $statement,
                c.polarity = $polarity,
                c.effect_direction = $effect_direction,
                c.confidence = $confidence,
                c.emb = vector($vec, $dim, FLOAT32)
            WITH c
            MATCH (p:Paper {id: $pid})
            MERGE (p)-[:STATES]->(c)
            """,
            {
                "cid": claim["id"],
                "statement": claim["statement"],
                "polarity": claim.get("polarity", "neutral"),
                "effect_direction": claim.get("effect_direction", "unspecified"),
                "confidence": float(claim.get("confidence", 0.8)),
                "vec": claim_vec,
                "dim": EMBEDDING_DIM,
                "pid": paper["id"],
            },
        )

        for topic in claim.get("topics", []):
            conn.execute(
                """
                MERGE (t:Topic {id: $tid})
                SET t.name = $name, t.subfield = $subfield
                WITH t
                MATCH (c:Claim {id: $cid})
                MERGE (c)-[:TESTS_TOPIC]->(t)
                """,
                {
                    "tid": topic["id"],
                    "name": topic["name"],
                    "subfield": topic.get("subfield", "Economics"),
                    "cid": claim["id"],
                },
            )

        for ev in claim.get("evidences", []):
            ev_vec = embed_text(f"{claim['statement']} {ev['quote']} {ev.get('metric_summary', '')}")
            conn.execute(
                """
                MERGE (e:Evidence {id: $eid})
                SET e.quote = $quote,
                    e.page = $page,
                    e.section = $section,
                    e.metric_summary = $metric_summary,
                    e.emb = vector($vec, $dim, FLOAT32)
                WITH e
                MATCH (c:Claim {id: $cid}), (p:Paper {id: $pid})
                MERGE (c)-[:EVIDENCED_BY]->(e)
                MERGE (e)-[:FROM_PAPER]->(p)
                """,
                {
                    "eid": ev["id"],
                    "quote": ev["quote"],
                    "page": int(ev.get("page", 1)),
                    "section": ev.get("section", "Body"),
                    "metric_summary": ev.get("metric_summary", ""),
                    "vec": ev_vec,
                    "dim": EMBEDDING_DIM,
                    "cid": claim["id"],
                    "pid": paper["id"],
                },
            )


def link_citations_and_claim_relations(
    conn: relate.Connection,
    papers: list[Dict[str, Any]],
    claim_relations: list[Dict[str, Any]],
) -> None:
    """Create CITES, SUPPORTS, and CONTRADICTS relationships between papers and claims."""
    for paper in papers:
        for cited_id in paper.get("cites", []):
            conn.execute(
                """
                MATCH (p1:Paper {id: $p1}), (p2:Paper {id: $p2})
                MERGE (p1)-[:CITES]->(p2)
                """,
                {"p1": paper["id"], "p2": cited_id},
            )

    for rel in claim_relations:
        rel_type = rel["type"].upper()
        if rel_type not in ("SUPPORTS", "CONTRADICTS"):
            continue
        conn.execute(
            f"""
            MATCH (c1:Claim {{id: $src}}), (c2:Claim {{id: $dst}})
            MERGE (c1)-[r:{rel_type}]->(c2)
            SET r.reason = $reason,
                r.methodological_diff = $methodological_diff
            """,
            {
                "src": rel["source"],
                "dst": rel["target"],
                "reason": rel.get("reason", ""),
                "methodological_diff": rel.get("methodological_diff", ""),
            },
        )


def build_seed_database(
    db_path: Path | str = DEFAULT_DB_PATH,
    seed_path: Path | str = SEED_PAPERS_PATH,
    reset: bool = False,
) -> Dict[str, Any]:
    """Initialize schema and load seed Economics papers into the Relate store."""
    db_path = Path(db_path)
    if reset and db_path.exists():
        db_path.unlink()

    payload = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    papers = payload.get("papers", [])
    claim_relations = payload.get("claim_relations", [])

    mgr = RelateManager(db_path)
    try:
        mgr.ensure_schema()

        def _populate(conn: relate.Connection) -> None:
            for paper in papers:
                ingest_structured_paper(conn, paper)
            link_citations_and_claim_relations(conn, papers, claim_relations)

        mgr.run_transaction(_populate)
        return mgr.stats()
    finally:
        mgr.close()


if __name__ == "__main__":
    stats = build_seed_database(reset=True)
    print(json.dumps(stats, indent=2))
