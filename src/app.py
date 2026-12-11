"""FastAPI backend serving EvidraGraph API and interactive web workspace."""

from __future__ import annotations

import os
import shutil
import sys
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

_IMPORT_ERROR: Optional[str] = None
try:
    from src.config import BUNDLED_DB_PATH, DEFAULT_DB_PATH, STATIC_DIR
    from src.db import RelateManager
    from src.graphrag import answer_question
    from src.ingest import ingest_paper
    from src.queries import (
        get_contradictions,
        get_full_graph,
        get_paper_detail,
        get_papers_catalog,
        get_preset_cypher_queries,
        get_research_gaps,
        get_topics,
    )
    from src.seed_data import build_seed_database
except Exception:
    _IMPORT_ERROR = traceback.format_exc()
    STATIC_DIR = _ROOT_DIR / "static"
    BUNDLED_DB_PATH = _ROOT_DIR / "data" / "research_graph.rl"
    DEFAULT_DB_PATH = Path("/tmp/research_graph.rl")


def _ensure_db(app_instance: FastAPI) -> RelateManager:
    """Lazily initialize the RelateManager (supporting both local disk and Vercel /tmp)."""
    if _IMPORT_ERROR:
        raise RuntimeError(f"Startup import failed:\n{_IMPORT_ERROR}")
    if not hasattr(app_instance.state, "db") or app_instance.state.db is None:
        target_path = DEFAULT_DB_PATH
        try:
            if not target_path.exists():
                if BUNDLED_DB_PATH.exists() and target_path != BUNDLED_DB_PATH:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(BUNDLED_DB_PATH, target_path)
                    os.chmod(target_path, 0o666)
                else:
                    build_seed_database(target_path, reset=False)
            mgr = RelateManager(target_path)
            mgr.ensure_schema()
        except Exception:
            # Ultimate serverless fallback if filesystem path is unavailable
            mgr = RelateManager(":memory:")
            mgr.ensure_schema()
        app_instance.state.db = mgr
    return app_instance.state.db


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        mgr = _ensure_db(app)
    except Exception:
        app.state.startup_error = traceback.format_exc()
        mgr = None
    try:
        yield
    finally:
        if mgr is not None:
            mgr.close()
        app.state.db = None


app = FastAPI(
    title="EvidraGraph — Evidence-First Research Intelligence on Relate",
    version="1.0.0",
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _mgr(request: Request) -> RelateManager:
    return _ensure_db(request.app)


class CypherRequest(BaseModel):
    cypher: str = Field(..., min_length=1)
    read_only: bool = True


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2)
    api_key: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=10)


@app.get("/")
def index():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return HTMLResponse(index_path.read_text(encoding="utf-8"))
    return FileResponse(str(index_path))


@app.get("/api/health")
def api_health(request: Request):
    if _IMPORT_ERROR:
        return JSONResponse(
            status_code=500,
            content={
                "status": "import_error",
                "vercel": os.getenv("VERCEL"),
                "python": sys.version,
                "import_error": _IMPORT_ERROR,
            },
        )
    return {
        "status": "ok",
        "vercel": os.getenv("VERCEL"),
        "python": sys.version,
        "bundled_exists": BUNDLED_DB_PATH.exists(),
        "default_db": str(DEFAULT_DB_PATH),
        "default_exists": DEFAULT_DB_PATH.exists() if str(DEFAULT_DB_PATH) != ":memory:" else False,
        "startup_error": getattr(request.app.state, "startup_error", None),
        "stats": _mgr(request).stats(),
    }


@app.get("/api/stats")
def api_stats(request: Request):
    return _mgr(request).stats()


@app.get("/api/graph")
def api_graph(request: Request, topic_id: Optional[str] = None, limit: int = 250):
    return get_full_graph(_mgr(request), topic_id=topic_id, limit=limit)


@app.get("/api/papers")
def api_papers(request: Request):
    return {"papers": get_papers_catalog(_mgr(request))}


@app.get("/api/papers/{paper_id}")
def api_paper_detail(request: Request, paper_id: str):
    detail = get_paper_detail(_mgr(request), paper_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Paper '{paper_id}' not found")
    return detail


@app.get("/api/topics")
def api_topics(request: Request):
    return {"topics": get_topics(_mgr(request))}


@app.get("/api/contradictions")
def api_contradictions(request: Request):
    return {"contradictions": get_contradictions(_mgr(request))}


@app.get("/api/gaps")
def api_gaps(request: Request):
    return get_research_gaps(_mgr(request))


@app.get("/api/cypher/presets")
def api_cypher_presets():
    return {"presets": get_preset_cypher_queries()}


@app.post("/api/cypher")
def api_cypher(request: Request, payload: CypherRequest):
    mgr = _mgr(request)
    try:
        cls = mgr.classify(payload.cypher)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cypher syntax/plan error: {exc}") from exc

    if payload.read_only and cls["query_type"] != "r":
        raise HTTPException(
            status_code=400,
            detail=(
                f"Read-only guard blocked write/schema query (type='{cls['query_type']}'). "
                "Uncheck 'Read-Only Mode' to execute mutations."
            ),
        )

    try:
        result = mgr.query(payload.cypher, include_graph=True)
        result["classification"] = cls
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cypher execution error: {exc}") from exc


@app.post("/api/ask")
def api_ask(request: Request, payload: AskRequest):
    return answer_question(
        _mgr(request),
        payload.question,
        api_key=payload.api_key,
        provider=payload.provider,
        model=payload.model,
        top_k=payload.top_k,
    )


@app.post("/api/ingest")
async def api_ingest(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    raw_text: Optional[str] = Form(default=None),
    title: Optional[str] = Form(default=None),
    authors: Optional[str] = Form(default=None),
    year: Optional[int] = Form(default=None),
    domain: str = Form(default="Economics"),
    api_key: Optional[str] = Form(default=None),
    provider: Optional[str] = Form(default=None),
    model: Optional[str] = Form(default=None),
):
    pdf_bytes: Optional[bytes] = None
    text_input = raw_text
    source_file = "pasted_text"

    if file is not None:
        content = await file.read()
        source_file = file.filename or "uploaded_file"
        if source_file.lower().endswith(".pdf"):
            pdf_bytes = content
        else:
            text_input = content.decode("utf-8", errors="replace")

    if not pdf_bytes and not (text_input and text_input.strip()):
        raise HTTPException(status_code=400, detail="Provide a PDF/text file or raw_text.")

    try:
        return ingest_paper(
            _mgr(request),
            pdf_bytes=pdf_bytes,
            raw_text=text_input,
            title=title,
            authors=authors,
            year=year,
            domain=domain,
            source_file=source_file,
            api_key=api_key,
            provider=provider,
            model=model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
