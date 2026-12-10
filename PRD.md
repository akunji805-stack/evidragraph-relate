# EvidraGraph — Product Requirements Document (PRD)

**Tagline:** Evidence-First Multidisciplinary Research Intelligence & Contradiction Graph, powered by **Relate by Neo4j**.  
**Initial Domain:** Economics (Minimum Wage, AI & Labor Productivity, Carbon Pricing & Monetary Policy) — extensible to any academic discipline.  
**Target Event:** Relate by Neo4j Hackathon ("Context, connected").

---

## 1. Product Vision & Problem Statement

### The Problem
Researchers, economists, and policy analysts spend weeks reading dozens of PDFs to answer simple questions: *"What is the consensus on X, which methods and datasets support or contradict it, and what hasn't been studied yet?"*  
Standard LLM chatbots and vector-only RAG systems retrieve isolated text chunks—losing **methodological context**, **cross-paper contradictions**, and **verifiable claim-to-quote provenance**.

### The Solution
**EvidraGraph** embeds **Relate by Neo4j** as a portable, single-file property graph (`data/research_graph.rl`) inside a lightweight web & CLI research platform. Every paper is decomposed into **Claims**, **Evidence Quotes (with page numbers)**, **Econometric/Research Methods**, **Datasets**, and **Topics**, connected via typed relationships (`STATES`, `EVIDENCED_BY`, `SUPPORTS`, `CONTRADICTS`, `USES_METHOD`, `USES_DATASET`, `CITES`).

Judges and researchers can:
1. Explore and query the pre-built **persistent Economics Relate store** immediately with **zero API keys**.
2. Ask research questions and get **Evidence-First GraphRAG answers** where every sentence links to its underlying graph path (`Paper -> Claim -> Evidence Quote + Page -> Method + Dataset`).
3. Discover **Methodological Contradictions** and **Research Gaps** via deterministic multi-hop Cypher queries over Relate.
4. Upload new PDFs or text papers using their own LLM API key (**BYOK**) to expand the live `.rl` graph transactionally.

---

## 2. Why Relate by Neo4j? (Hackathon Core Alignment)

- **Mode:** Single-file persistent Relate database (`data/research_graph.rl`).
- **Why Single File:**
  - Ships directly inside the GitHub repository so judges can clone, inspect, and query the exact graph state immediately without running Docker or Neo4j Server.
  - Durable transactional persistence via Relate's embedded engine.
  - Supports in-process Cypher queries, multi-hop graph traversal, and vector/text retrieval from Python and the Relate CLI.
- **What the Graph Models:**
  - **Nodes:** `Paper`, `Claim`, `Evidence`, `Method`, `Dataset`, `Topic`
  - **Relationships:**
    - `(:Paper)-[:STATES]->(:Claim)`
    - `(:Claim)-[:EVIDENCED_BY]->(:Evidence)`
    - `(:Evidence)-[:FROM_PAPER]->(:Paper)`
    - `(:Paper)-[:USES_METHOD]->(:Method)`
    - `(:Paper)-[:USES_DATASET]->(:Dataset)`
    - `(:Claim)-[:TESTS_TOPIC]->(:Topic)`
    - `(:Claim)-[:SUPPORTS {reason}]->(:Claim)`
    - `(:Claim)-[:CONTRADICTS {reason, methodological_diff}]->(:Claim)`
    - `(:Paper)-[:CITES]->(:Paper)`

---

## 3. MVP Scope & Core Modules (Hackathon-Focused)

To maximize **Functionality & Completeness** and **Relate Connected Context**, the 9-module vision is unified into **4 deeply integrated, end-to-end working modules**:

| Module | Core Capability | Powered By |
| --- | --- | --- |
| **1. Research Library & Paper Ingestion** | Pre-loaded landmark Economics corpus + PDF/text upload & structured extraction (Claims, Quotes, Methods, Datasets) into `data/research_graph.rl` | `pypdf`, BYOK LLM Extractor (Gemini / OpenAI) + Deterministic Fallback |
| **2. Interactive Knowledge Graph & Cypher Lab** | Visual force-directed graph explorer, node/edge evidence inspector, and live Cypher query console against Relate | Relate Embedded DB + FastAPI + Interactive Graph Canvas UI |
| **3. Evidence-First GraphRAG Assistant** | Question answering backed by multi-hop Relate traversal, exact quote provenance, contradiction alerts, and zero-key Graph Synthesis mode + BYOK LLM mode | Relate Cypher + Embedding/Keyword Retrieval + BYOK LLM |
| **4. Contradiction & Research Gap Discovery** | Cypher-powered Contradiction Matrix (why studies disagree by Method/Dataset), Fragile Claims (single-dataset/unreplicated), and Method × Topic Gap Matrix | Pure Cypher Analytics on Relate |

> **Explicitly Out of Scope for Hackathon MVP:** User authentication, RBAC/permissions, multi-tenant cloud hosting, and monitoring—keeping setup to a single local command for judges.

---

## 4. Non-Functional & Hackathon Compliance Requirements

1. **Zero-Key First Experience:** Pre-loaded `data/research_graph.rl` works 100% locally (Graph Explorer, Cypher Lab, Gap & Contradiction Discovery, and Graph-Grounded Q&A) without requiring any external API key.
2. **BYOK (Bring Your Own Key):** Supports judge-supplied API keys via UI input or environment variables (`GEMINI_API_KEY` or `OPENAI_API_KEY`). No secrets committed to Git.
3. **CLI & Agent Reproducibility:** Provide a Python CLI / inspection script and clear README matching the Hackathon README Template (`Mode`, `Why this mode`, `What the graph models`, `Setup and run`, `Where the data lives`).
4. **Automated Verification:** Pytest suite verifying Relate `.rl` persistence, Cypher schema integrity, contradiction/gap queries, API endpoints, and ingestion flow.
