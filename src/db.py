"""Thread-safe embedded Relate database manager.

Relate connections are thread-affine (threadsafety = 1). This module owns a
dedicated single-worker ThreadPoolExecutor so FastAPI async routes, background
tasks, and CLI callers can share one persistent `.rl` connection safely.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

import relate

from src.config import DEFAULT_DB_PATH, EMBEDDING_DIM

T = TypeVar("T")


def _json_safe(value: Any) -> Any:
    """Convert Relate objects and nested structures into JSON-serializable types."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, relate.Vector):
        return {"coordinate_type": value.coordinate_type, "dimension": len(value.values)}
    if isinstance(value, relate.Node):
        props = {
            k: _json_safe(v)
            for k, v in value.properties.items()
            if k != "emb"
        }
        return {
            "id": value.id,
            "element_id": value.element_id,
            "labels": list(value.labels),
            "properties": props,
        }
    if isinstance(value, relate.Relationship):
        props = {k: _json_safe(v) for k, v in value.properties.items()}
        return {
            "id": value.id,
            "element_id": value.element_id,
            "type": value.type,
            "start_node": value.start_node,
            "end_node": value.end_node,
            "start_node_element_id": value.start_node_element_id,
            "end_node_element_id": value.end_node_element_id,
            "properties": props,
        }
    if isinstance(value, relate.Path):
        return {
            "nodes": [_json_safe(n) for n in value.nodes],
            "relationships": [_json_safe(r) for r in value.relationships],
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


class RelateManager:
    """Manages a single embedded Relate database connection on a dedicated thread."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relate-db")
        self._conn: Optional[relate.Connection] = None

    def _get_conn(self) -> relate.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = relate.connect(str(self.db_path))
        return self._conn

    def run(self, fn: Callable[[relate.Connection], T]) -> T:
        """Execute `fn(conn)` synchronously on the dedicated Relate thread."""
        def _task() -> T:
            conn = self._get_conn()
            return fn(conn)

        return self._executor.submit(_task).result()

    def ensure_schema(self) -> None:
        """Create constraints and vector/property indexes if they do not exist."""
        def _init(conn: relate.Connection) -> None:
            ddl_statements = [
                "CREATE CONSTRAINT paper_id IF NOT EXISTS FOR (p:Paper) REQUIRE p.id IS UNIQUE",
                "CREATE CONSTRAINT claim_id IF NOT EXISTS FOR (c:Claim) REQUIRE c.id IS UNIQUE",
                "CREATE CONSTRAINT evidence_id IF NOT EXISTS FOR (e:Evidence) REQUIRE e.id IS UNIQUE",
                "CREATE CONSTRAINT method_id IF NOT EXISTS FOR (m:Method) REQUIRE m.id IS UNIQUE",
                "CREATE CONSTRAINT dataset_id IF NOT EXISTS FOR (d:Dataset) REQUIRE d.id IS UNIQUE",
                "CREATE CONSTRAINT topic_id IF NOT EXISTS FOR (t:Topic) REQUIRE t.id IS UNIQUE",
                "CREATE VECTOR INDEX claim_emb IF NOT EXISTS FOR (c:Claim) ON (c.emb)",
                "CREATE VECTOR INDEX evidence_emb IF NOT EXISTS FOR (e:Evidence) ON (e.emb)",
            ]
            for stmt in ddl_statements:
                conn.execute(stmt)
            conn.flush()

        self.run(_init)

    def query(
        self,
        cypher: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        include_graph: bool = False,
    ) -> Dict[str, Any]:
        """Execute a Cypher statement and return rows, optional graph entities, and summary."""
        def _exec(conn: relate.Connection) -> Dict[str, Any]:
            cur = conn.execute(cypher, params or {})
            raw_rows = cur.fetchall()
            columns = cur.keys()
            rows = [{k: _json_safe(row[k]) for k in row.keys()} for row in raw_rows]
            graph_payload = None
            if include_graph:
                # Re-extract graph entities cleanly via cur.graph() isn't needed after fetchall,
                # so walk raw_rows directly with collect_graph_entities.
                from relate.result_graph import collect_graph_entities

                nodes_map, rels_map = collect_graph_entities(raw_rows)
                graph_payload = {
                    "nodes": [_json_safe(n) for n in nodes_map.values()],
                    "relationships": [_json_safe(r) for r in rels_map.values()],
                }
            summary = cur.consume()
            if summary.query_type in ("w", "rw", "s"):
                conn.flush()
            return {
                "columns": columns,
                "rows": rows,
                "graph": graph_payload,
                "summary": {
                    "query_type": summary.query_type,
                    "elapsed_ms": round(summary.elapsed_ms, 3),
                    "parse_ms": round(summary.parse_ms, 3),
                    "plan_ms": round(summary.plan_ms, 3),
                    "execute_ms": round(summary.execute_ms, 3),
                    "bookmark": summary.bookmark,
                    "counters": dict(summary.counters),
                },
            }

        return self.run(_exec)

    def classify(self, cypher: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Classify a Cypher query without executing it."""
        def _cls(conn: relate.Connection) -> Dict[str, Any]:
            summary = conn.classify(cypher, params or {})
            return {
                "query_type": summary.query_type,
                "notifications": list(summary.notifications or []),
            }

        return self.run(_cls)

    def run_transaction(self, fn: Callable[[relate.Connection], T]) -> T:
        """Run a multi-statement write unit inside an explicit Relate transaction."""
        def _tx(conn: relate.Connection) -> T:
            prev_autocommit = conn.autocommit
            conn.autocommit = False
            try:
                result = fn(conn)
                conn.commit()
                conn.flush()
                return result
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.autocommit = prev_autocommit

        return self.run(_tx)

    def stats(self) -> Dict[str, Any]:
        """Return node/edge counts and Relate memory usage."""
        def _stats(conn: relate.Connection) -> Dict[str, Any]:
            mem = conn.memory_usage()
            label_rows = conn.execute(
                "MATCH (n) RETURN labels(n)[0] AS label, count(n) AS count ORDER BY count DESC"
            ).data()
            rel_rows = conn.execute(
                "MATCH ()-[r]->() RETURN type(r) AS rel_type, count(r) AS count ORDER BY count DESC"
            ).data()
            total_nodes = sum(r["count"] for r in label_rows)
            total_rels = sum(r["count"] for r in rel_rows)
            return {
                "db_path": str(self.db_path),
                "storage_mode": "single file (.rl)",
                "total_nodes": total_nodes,
                "total_relationships": total_rels,
                "nodes_by_label": {r["label"]: r["count"] for r in label_rows if r["label"]},
                "relationships_by_type": {r["rel_type"]: r["count"] for r in rel_rows if r["rel_type"]},
                "memory_used_bytes": mem.used,
                "memory_limit_bytes": mem.limit,
                "embedding_dim": EMBEDDING_DIM,
            }

        return self.run(_stats)

    def close(self) -> None:
        """Flush and close the underlying Relate connection."""
        def _close() -> None:
            if self._conn is not None and not self._conn.closed:
                self._conn.flush()
                self._conn.close()
                self._conn = None

        try:
            self._executor.submit(_close).result(timeout=5)
        finally:
            self._executor.shutdown(wait=True)
