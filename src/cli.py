"""Command-line interface to inspect and query EvidraGraph's persistent Relate store."""

from __future__ import annotations

import argparse
import json
import sys

from src.config import DEFAULT_DB_PATH
from src.db import RelateManager
from src.graphrag import answer_question
from src.queries import get_contradictions, get_research_gaps
from src.seed_data import build_seed_database


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="evidragraph",
        description="EvidraGraph CLI — Inspect & query the persistent Relate research graph",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("stats", help="Show Relate graph node/edge counts and memory usage")
    sub.add_parser("seed", help="Rebuild data/research_graph.rl from seed_papers.json")
    sub.add_parser("contradictions", help="List contradicting claims & methodological differences")
    sub.add_parser("gaps", help="Run Cypher research gap & fragile claim discovery")

    q_parser = sub.add_parser("cypher", help="Execute a Cypher query against data/research_graph.rl")
    q_parser.add_argument("query", help="Cypher query string")

    ask_parser = sub.add_parser("ask", help="Run Evidence-First GraphRAG Q&A")
    ask_parser.add_argument("question", help="Research question")
    ask_parser.add_argument("--provider", default=None, help="Optional LLM provider (gemini|openai)")
    ask_parser.add_argument("--api-key", default=None, help="Optional BYOK API key")

    args = parser.parse_args()

    if args.command == "seed":
        stats = build_seed_database(reset=True)
        print(json.dumps(stats, indent=2))
        return 0

    mgr = RelateManager(DEFAULT_DB_PATH)
    try:
        mgr.ensure_schema()
        if args.command == "stats":
            print(json.dumps(mgr.stats(), indent=2))
        elif args.command == "contradictions":
            print(json.dumps(get_contradictions(mgr), indent=2))
        elif args.command == "gaps":
            print(json.dumps(get_research_gaps(mgr), indent=2))
        elif args.command == "cypher":
            res = mgr.query(args.query)
            print(json.dumps(res, indent=2))
        elif args.command == "ask":
            res = answer_question(mgr, args.question, api_key=args.api_key, provider=args.provider)
            print(res["answer"])
            print("\n--- Verification ---")
            print(json.dumps(res["verification"], indent=2))
    finally:
        mgr.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
