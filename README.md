# EvidraGraph

Evidence-first multidisciplinary research intelligence and contradiction graph powered by **Relate by Neo4j**.

## Use case

Researchers, economists, and policy analysts spend weeks manually cross-checking PDFs to understand *which empirical claims agree or contradict*, *which identification methods and datasets produced those results*, and *where untested research gaps exist*. Standard vector-only RAG pipelines retrieve isolated text snippets and drop methodological lineage.

**EvidraGraph** models research papers as a connected, evidence-first knowledge graph (starting with an Economics corpus covering Minimum Wage, Generative AI & Labor Productivity, and Carbon Pricing, and extensible to any discipline via PDF/text upload). Every claim links directly to its source paper, empirical method, dataset, topic, page-level verbatim quote, and cross-paper `SUPPORTS` / `CONTRADICTS` edges.

## How it uses Relate

- **Mode:** `single file` (`data/research_graph.rl`)
- **Why this mode:** A single `.rl` file embeds the entire Relate graph engine and vector index inside a portable artifact committed directly to this repository. Judges can clone the repo, run one command, and immediately inspect, traverse, and query the live graph without running Neo4j Server, Docker, or any external database.
- **What the graph models:**
  - **Nodes:** `Paper`, `Claim` (with 128-dim `FLOAT32` `vector()` embeddings), `Evidence` (page, section, verbatim quote, metric summary, `vector()` embedding), `Method` (e.g., Difference-in-Differences, RCT, Instrumental Variables, Event Study, Structural Model), `Dataset`, `Topic`
  - **Relationships:**
    - `(:Paper)-[:STATES]->(:Claim)`
    - `(:Claim)-[:EVIDENCED_BY]->(:Evidence)-[:FROM_PAPER]->(:Paper)`
    - `(:Paper)-[:USES_METHOD]->(:Method)`
    - `(:Paper)-[:USES_DATASET]->(:Dataset)`
    - `(:Claim)-[:TESTS_TOPIC]->(:Topic)`
    - `(:Claim)-[:SUPPORTS {reason, methodological_diff}]->(:Claim)`
    - `(:Claim)-[:CONTRADICTS {reason, methodological_diff}]->(:Claim)`
    - `(:Paper)-[:CITES]->(:Paper)`
- **Relate capabilities used:**
  - Embedded in-process `relate-db` Python DB-API 2.0 (`relate.connect`) on a dedicated thread-affine worker
  - Transactional writes (`conn.autocommit = False`, `conn.commit()`, `conn.rollback()`) and `conn.flush()`
  - Native `CREATE VECTOR INDEX` + `vector.similarity.cosine()` hybrid retrieval inside Cypher
  - `conn.classify()` read-only safety gate and `ResultSummary` phase timing (`parse_ms`, `plan_ms`, `execute_ms`, `elapsed_ms`)
  - `conn.memory_usage()` live Relate memory telemetry

## Setup and run

### Prerequisites
- Python **3.10+** (tested on Python 3.14)

### 1. Clone and install
```bash
git clone https://github.com/akunji805-stack/evidragraph-relate.git
cd evidragraph-relate
python -m venv .venv
```

Activate the virtual environment and install dependencies:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the web application (Zero-Key Mode out of the box)
```bash
python -m uvicorn src.app:app --reload
```
Open **http://127.0.0.1:8000** in your browser.

Everything works immediately with **no API keys required**:
- **Knowledge Graph Explorer:** Interactive force-directed graph of the pre-loaded Economics corpus (`data/research_graph.rl`) with topic filters and node provenance inspector.
- **Evidence-First GraphRAG:** Hybrid Relate vector similarity + multi-hop Cypher traversal returning citation-verified answers and contradiction alerts.
- **Contradictions & Gaps:** Pure Cypher analytics showing why studies disagree (Method/Dataset comparisons), unreplicated fragile claims, and untested `Topic × Method` research gaps.
- **Papers & Ingest:** Upload a PDF/TXT paper or paste text to extract claims and commit transactionally to `data/research_graph.rl`.
- **Relate Cypher Lab:** Run live openCypher queries directly against `data/research_graph.rl`.

### 3. Optional: Bring Your Own Key (BYOK) for LLM Synthesis & PDF Extraction
EvidraGraph supports judge-supplied API keys for **Google Gemini** (`gemini-2.5-flash`, default) or **OpenAI** (`gpt-4o-mini`).
- **In the UI:** Click **🔑 Key: Zero-Key Mode** in the top-right header and paste your Gemini or OpenAI key (stored only in your browser tab's `sessionStorage`).
- **Or via environment variables:** Copy `.env.example` to `.env` and set `LLM_PROVIDER` plus `GEMINI_API_KEY` or `OPENAI_API_KEY`. Never commit `.env` or real API keys.

### 4. Inspect directly from the CLI
```bash
python -m src.cli stats
python -m src.cli contradictions
python -m src.cli gaps
python -m src.cli ask "Does raising the minimum wage reduce employment?"
python -m src.cli cypher "MATCH (p:Paper)-[:USES_METHOD]->(m:Method) RETURN p.title, m.name LIMIT 10"
```

### 5. Run automated tests
```bash
pytest -v
```

## Where the data lives

- Persistent Relate single-file database: [`data/research_graph.rl`](data/research_graph.rl)
- Curated Economics seed corpus: [`data/seed_papers.json`](data/seed_papers.json)
- Rebuild command (optional): `python -m src.cli seed`

## Third-party tools & AI disclosure

- Built with `relate-db`, FastAPI, Uvicorn, `pypdf`, and `httpx`.
- AI coding assistance (Gemini / Antigravity) was used to scaffold, implement, and test code under human direction and verification.
