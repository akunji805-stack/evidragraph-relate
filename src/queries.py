"""Core Cypher queries for Graph Explorer, Contradictions, and Research Gap Discovery."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.db import RelateManager


def get_full_graph(
    mgr: RelateManager,
    topic_id: Optional[str] = None,
    limit: int = 250,
) -> Dict[str, Any]:
    """Return nodes and relationships for interactive graph visualization."""
    if topic_id:
        cypher = """
        MATCH (t:Topic {id: $topic_id})<-[rt:TESTS_TOPIC]-(c:Claim)<-[rs:STATES]-(p:Paper)
        OPTIONAL MATCH (c)-[re:EVIDENCED_BY]->(e:Evidence)
        OPTIONAL MATCH (p)-[rm:USES_METHOD]->(m:Method)
        OPTIONAL MATCH (p)-[rd:USES_DATASET]->(d:Dataset)
        OPTIONAL MATCH (c)-[rc:SUPPORTS|CONTRADICTS]-(c2:Claim)
        RETURN t, rt, c, rs, p, re, e, rm, m, rd, d, rc, c2
        LIMIT $limit
        """
        res = mgr.query(cypher, {"topic_id": topic_id, "limit": limit}, include_graph=True)
    else:
        cypher = """
        MATCH (a)-[r]->(b)
        RETURN a, r, b
        LIMIT $limit
        """
        res = mgr.query(cypher, {"limit": limit}, include_graph=True)
    return res["graph"] or {"nodes": [], "relationships": []}


def get_papers_catalog(mgr: RelateManager) -> List[Dict[str, Any]]:
    """Return all papers with linked methods, datasets, claims, and citations."""
    cypher = """
    MATCH (p:Paper)
    OPTIONAL MATCH (p)-[:USES_METHOD]->(m:Method)
    OPTIONAL MATCH (p)-[:USES_DATASET]->(d:Dataset)
    OPTIONAL MATCH (p)-[:STATES]->(c:Claim)
    OPTIONAL MATCH (c)-[:TESTS_TOPIC]->(t:Topic)
    OPTIONAL MATCH (p)-[:CITES]->(cited:Paper)
    RETURN p.id AS id,
           p.title AS title,
           p.authors AS authors,
           p.year AS year,
           p.venue AS venue,
           p.domain AS domain,
           p.doi AS doi,
           p.abstract AS abstract,
           p.source_file AS source_file,
           collect(DISTINCT m.name) AS methods,
           collect(DISTINCT d.name) AS datasets,
           collect(DISTINCT t.name) AS topics,
           collect(DISTINCT c.id) AS claim_ids,
           count(DISTINCT cited) AS outgoing_citations
    ORDER BY p.year DESC, p.title ASC
    """
    return mgr.query(cypher)["rows"]


def get_paper_detail(mgr: RelateManager, paper_id: str) -> Optional[Dict[str, Any]]:
    """Return full provenance detail for a single paper."""
    cypher = """
    MATCH (p:Paper {id: $paper_id})
    OPTIONAL MATCH (p)-[:USES_METHOD]->(m:Method)
    OPTIONAL MATCH (p)-[:USES_DATASET]->(d:Dataset)
    OPTIONAL MATCH (p)-[:STATES]->(c:Claim)
    OPTIONAL MATCH (c)-[:EVIDENCED_BY]->(e:Evidence)
    OPTIONAL MATCH (c)-[:TESTS_TOPIC]->(t:Topic)
    RETURN p, collect(DISTINCT m) AS methods,
           collect(DISTINCT d) AS datasets,
           collect(DISTINCT c) AS claims,
           collect(DISTINCT e) AS evidences,
           collect(DISTINCT t) AS topics
    """
    res = mgr.query(cypher, {"paper_id": paper_id}, include_graph=True)
    if not res["rows"] or res["rows"][0]["p"] is None:
        return None
    row = res["rows"][0]
    return {
        "paper": row["p"]["properties"],
        "methods": [m["properties"] for m in row["methods"] if m],
        "datasets": [d["properties"] for d in row["datasets"] if d],
        "claims": [c["properties"] for c in row["claims"] if c],
        "evidences": [e["properties"] for e in row["evidences"] if e],
        "topics": [t["properties"] for t in row["topics"] if t],
        "graph": res["graph"],
    }


def get_topics(mgr: RelateManager) -> List[Dict[str, Any]]:
    """Return all topics ordered by claim count."""
    cypher = """
    MATCH (t:Topic)
    OPTIONAL MATCH (c:Claim)-[:TESTS_TOPIC]->(t)
    OPTIONAL MATCH (p:Paper)-[:STATES]->(c)
    RETURN t.id AS id, t.name AS name, t.subfield AS subfield,
           count(DISTINCT c) AS claim_count,
           count(DISTINCT p) AS paper_count
    ORDER BY paper_count DESC, t.name ASC
    """
    return mgr.query(cypher)["rows"]


def get_contradictions(mgr: RelateManager) -> List[Dict[str, Any]]:
    """Find contradicting claims along with methods, datasets, and evidence quotes."""
    cypher = """
    MATCH (c1:Claim)-[r:CONTRADICTS]->(c2:Claim)
    MATCH (p1:Paper)-[:STATES]->(c1)
    MATCH (p2:Paper)-[:STATES]->(c2)
    OPTIONAL MATCH (p1)-[:USES_METHOD]->(m1:Method)
    OPTIONAL MATCH (p2)-[:USES_METHOD]->(m2:Method)
    OPTIONAL MATCH (p1)-[:USES_DATASET]->(d1:Dataset)
    OPTIONAL MATCH (p2)-[:USES_DATASET]->(d2:Dataset)
    OPTIONAL MATCH (c1)-[:EVIDENCED_BY]->(e1:Evidence)
    OPTIONAL MATCH (c2)-[:EVIDENCED_BY]->(e2:Evidence)
    OPTIONAL MATCH (c1)-[:TESTS_TOPIC]->(t:Topic)
    RETURN c1.id AS source_claim_id,
           c1.statement AS source_claim,
           p1.id AS source_paper_id,
           p1.title AS source_paper_title,
           p1.authors AS source_authors,
           p1.year AS source_year,
           collect(DISTINCT m1.name) AS source_methods,
           collect(DISTINCT d1.name) AS source_datasets,
           collect(DISTINCT e1.quote)[0] AS source_quote,
           collect(DISTINCT e1.page)[0] AS source_page,
           c2.id AS target_claim_id,
           c2.statement AS target_claim,
           p2.id AS target_paper_id,
           p2.title AS target_paper_title,
           p2.authors AS target_authors,
           p2.year AS target_year,
           collect(DISTINCT m2.name) AS target_methods,
           collect(DISTINCT d2.name) AS target_datasets,
           collect(DISTINCT e2.quote)[0] AS target_quote,
           collect(DISTINCT e2.page)[0] AS target_page,
           collect(DISTINCT t.name) AS topics,
           r.reason AS reason,
           r.methodological_diff AS methodological_diff
    ORDER BY p1.year DESC
    """
    return mgr.query(cypher)["rows"]


def get_research_gaps(mgr: RelateManager) -> Dict[str, Any]:
    """Discover methodological gaps, fragile claims, and topic coverage matrix via Cypher."""
    # 1. Untested (Topic, Method) pairs: Topic exists & Method exists, but zero Papers connect them
    untested_cypher = """
    MATCH (t:Topic), (m:Method)
    WHERE NOT EXISTS {
        MATCH (p:Paper)-[:STATES]->(:Claim)-[:TESTS_TOPIC]->(t)
        WHERE (p)-[:USES_METHOD]->(m)
    }
    OPTIONAL MATCH (c:Claim)-[:TESTS_TOPIC]->(t)
    OPTIONAL MATCH (pm:Paper)-[:USES_METHOD]->(m)
    RETURN t.id AS topic_id,
           t.name AS topic,
           t.subfield AS subfield,
           m.id AS method_id,
           m.name AS method,
           m.category AS method_category,
           count(DISTINCT c) AS topic_claims,
           count(DISTINCT pm) AS method_papers
    ORDER BY topic_claims DESC, method_papers DESC, t.name ASC
    LIMIT 18
    """
    untested_pairs = mgr.query(untested_cypher)["rows"]

    # 2. Fragile claims: backed by a single paper/dataset and 0 incoming SUPPORTS edges
    fragile_cypher = """
    MATCH (p:Paper)-[:STATES]->(c:Claim)
    WHERE NOT EXISTS { MATCH (:Claim)-[:SUPPORTS]->(c) }
    OPTIONAL MATCH (p)-[:USES_DATASET]->(d:Dataset)
    OPTIONAL MATCH (p)-[:USES_METHOD]->(m:Method)
    OPTIONAL MATCH (c)-[:TESTS_TOPIC]->(t:Topic)
    OPTIONAL MATCH (other:Claim)-[:CONTRADICTS]-(c)
    RETURN c.id AS claim_id,
           c.statement AS statement,
           c.confidence AS confidence,
           p.id AS paper_id,
           p.title AS paper_title,
           p.year AS year,
           collect(DISTINCT m.name) AS methods,
           collect(DISTINCT d.name) AS datasets,
           collect(DISTINCT t.name) AS topics,
           count(DISTINCT other) AS contradiction_count
    ORDER BY contradiction_count DESC, c.confidence ASC
    """
    fragile_claims = mgr.query(fragile_cypher)["rows"]

    # 3. Topic x Method coverage matrix
    matrix_cypher = """
    MATCH (p:Paper)-[:STATES]->(:Claim)-[:TESTS_TOPIC]->(t:Topic)
    MATCH (p)-[:USES_METHOD]->(m:Method)
    RETURN t.name AS topic,
           m.name AS method,
           count(DISTINCT p) AS paper_count,
           collect(DISTINCT p.title) AS papers
    ORDER BY t.name ASC, paper_count DESC
    """
    coverage_matrix = mgr.query(matrix_cypher)["rows"]

    return {
        "untested_method_topic_pairs": untested_pairs,
        "fragile_claims": fragile_claims,
        "coverage_matrix": coverage_matrix,
    }


def get_preset_cypher_queries() -> List[Dict[str, str]]:
    """Curated Cypher examples for the interactive Cypher Lab."""
    return [
        {
            "name": "Contradiction Paths + Methods",
            "description": "Find all contradicting claims and compare the research methods used by each paper.",
            "cypher": (
                "MATCH (p1:Paper)-[:STATES]->(c1:Claim)-[r:CONTRADICTS]->(c2:Claim)<-[:STATES]-(p2:Paper)\n"
                "MATCH (p1)-[:USES_METHOD]->(m1:Method), (p2)-[:USES_METHOD]->(m2:Method)\n"
                "RETURN p1, c1, r, c2, p2, m1, m2"
            ),
        },
        {
            "name": "Untested Method x Topic Gaps",
            "description": "Identify Topic + Method combinations with zero papers in the Relate graph.",
            "cypher": (
                "MATCH (t:Topic), (m:Method)\n"
                "WHERE NOT EXISTS {\n"
                "  MATCH (p:Paper)-[:STATES]->(:Claim)-[:TESTS_TOPIC]->(t)\n"
                "  WHERE (p)-[:USES_METHOD]->(m)\n"
                "}\n"
                "RETURN t.name AS topic, m.name AS missing_method, m.category AS category\n"
                "ORDER BY topic, missing_method LIMIT 15"
            ),
        },
        {
            "name": "Evidence Provenance Trail",
            "description": "Trace Minimum Wage claims down to exact page-level evidence quotes and datasets.",
            "cypher": (
                "MATCH (p:Paper)-[:STATES]->(c:Claim)-[:TESTS_TOPIC]->(t:Topic {name: 'Minimum Wage'})\n"
                "MATCH (c)-[:EVIDENCED_BY]->(e:Evidence)\n"
                "MATCH (p)-[:USES_DATASET]->(d:Dataset)\n"
                "RETURN p.title AS paper, p.year AS year, d.name AS dataset, e.page AS page, e.quote AS quote"
            ),
        },
        {
            "name": "Citation Network",
            "description": "Explore which papers cite and build upon each other.",
            "cypher": (
                "MATCH (p1:Paper)-[r:CITES]->(p2:Paper)\n"
                "RETURN p1, r, p2"
            ),
        },
    ]
