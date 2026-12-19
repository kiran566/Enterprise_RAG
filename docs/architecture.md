# Enterprise-Grade RAG System — Design Document (Stage 0)

> **Status:** Stage 0 Blueprint (Pre-Implementation)
> **Workspace:** `c:\Users\Kiran\Desktop\Enterprise_RAG`
> **Golden Rule:** Keep the system modular and introduce infrastructure only at the stage where it solves a concrete problem.

---

## 1. High-Level System Topology

The system is intentionally split into **two decoupled planes** plus a **cross-cutting observability & evaluation plane**:

1. **Offline Data Plane (Write Path):** Turns messy enterprise documents into validated, access-controlled, indexed knowledge.
2. **Online Query Plane (Read Path):** Turns an authenticated user query into a grounded, cited, low-latency answer.
3. **Evaluation & Observability Plane:** Measures every change against a golden dataset so improvements are proven, not guessed.

```mermaid
flowchart TB
    User["Authenticated User / Client"] --> API["FastAPI Gateway"]

    subgraph Online ["Online Query Plane (Read Path)"]
        API --> Auth["Auth and RBAC Guard"]
        Auth --> Cache{"Redis Cache"}
        Cache -- "Hit" --> Resp["Cited Answer Response"]
        Cache -- "Miss" --> QueryPipe["Query Understanding Pipeline"]
        QueryPipe --> Hybrid["Hybrid Retriever (Dense + Sparse)"]
        Hybrid --> Rerank["Cross-Encoder Reranker"]
        Rerank --> Context["Context Compression and Budgeting"]
        Context --> LLM["LLM Generator (OpenAI-compat / Groq)"]
        LLM --> Resp
        Resp --> CacheWrite["Store in Redis"]
    end

    subgraph Offline ["Offline Data Plane (Write Path)"]
        Upload["Document Upload"] --> Parse["Ingestion and OCR Parser"]
        Parse --> Meta["Metadata Extractor and Validator"]
        Meta --> Chunk["Chunking Engine"]
        Chunk --> Embed["Embedding Service (Local / API)"]
        Embed --> Qdrant[("Qdrant Vector DB")]
        Meta --> PG[("PostgreSQL Metadata Store")]
        Chunk --> PG
    end

    Hybrid <--> Qdrant
    Hybrid <--> PG
    Auth <--> PG
    Rerank -. "Optional parent lookup" .-> PG

    subgraph Eval ["Observability and Evaluation Plane"]
        Trace["LangSmith Traces and Metrics"]
        EvalRun["RAGAS and Custom Metrics"]
    end

    Online -. "Traces" .-> Trace
    Offline -. "Pipeline logs" .-> Trace
    EvalRun -. "Scores" .-> Online
```

---

## 2. Offline Ingestion & Indexing Data Flow

This path runs asynchronously (latency target: seconds to minutes per document, never blocking a query worker).

```mermaid
flowchart LR
    A["Raw File (PDF / DOCX / TXT / Scan)"] --> B["SHA-256 Dedup Check"]
    B -- "Already exists" --> Skip["Return Existing doc_id"]
    B -- "New or updated" --> C{"Digital Text or Scanned?"}
    C -- "Digital PDF / DOCX" --> D["Layout-Aware Parser (PyMuPDF / Docling)"]
    C -- "Scanned / Image PDF" --> E["OCR Engine (Tesseract)"]
    D --> F["Clean, Normalize, Strip Headers/Footers"]
    E --> F
    F --> G["Extract and Validate Metadata (Pydantic)"]
    G --> H["Persist Document Record (PostgreSQL)"]
    G --> I["Chunking Strategy (Parent / Child / Semantic)"]
    I --> J["Generate Dense Embeddings (Batch + Cache)"]
    I --> K["Build Sparse Representation (BM25 / Sparse Vector)"]
    J --> L["Upsert Vectors and ACL Payload (Qdrant)"]
    K --> L
    L --> M["Invalidate Affected Redis Cache Keys"]
    M --> N["Mark Document Status = INDEXED (PostgreSQL)"]
```

### Key Failure & Recovery Invariants
- **Idempotency:** Uploading the exact same file twice must not duplicate chunks or vectors. Enforced via `content_hash` (SHA-256) in PostgreSQL and deterministic chunk UUIDs in Qdrant.
- **Transactional consistency:** Never mark a document `INDEXED` in PostgreSQL until Qdrant upserts succeed. On partial failure, mark `FAILED` with error details and delete orphan vectors by `document_id`.
- **Re-indexing safety:** Updating a document increments `version`, inserts new vectors, and removes stale vectors (`version < current`) so queries never see mixed versions.

---

## 3. Online Query & Generation Data Flow

This path is latency-sensitive (target P95: under 3–5 seconds before streaming first token much faster).

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI + Auth/RBAC
    participant R as Redis Cache
    participant Q as Query Pipeline
    participant V as Qdrant (Dense + Sparse)
    participant PG as PostgreSQL
    participant RR as Cross-Encoder Reranker
    participant L as LLM Generator

    C->>API: POST /api/v1/query (question, filters, JWT)
    API->>API: Resolve user roles and allowed departments
    API->>R: Check query / semantic cache (scoped by ACL hash!)
    alt Cache Hit
        R-->>API: Cached Answer + Citations
        API-->>C: 200 OK (cache_hit = true)
    else Cache Miss
        API->>Q: Rewrite / expand / classify query
        Q->>V: Hybrid search (Dense + Sparse + RRF) with mandatory ACL pre-filter
        V-->>Q: Top-N candidate chunks (e.g. N=50)
        Q->>RR: Score (query, chunk) pairs
        RR-->>Q: Reranked Top-K chunks (e.g. K=6)
        Q->>PG: Optional fetch parent chunk / latest doc metadata
        PG-->>Q: Enriched context + citation fields
        Q->>Q: Compress, deduplicate, order, enforce token budget
        Q->>L: Grounded prompt + strict citation instructions
        L-->>API: Streamed tokens + inline [doc_id:page] citations
        API->>R: Cache response keyed by (query, ACL scope, index_version)
        API-->>C: Streamed Answer + Structured Sources
    end
```

> [!IMPORTANT]
> **Security Rule:** Every cache key and every vector search MUST be scoped by the caller's Access Control (ACL) permissions. Otherwise, an executive's cached answer could leak restricted HR/Finance data to an unauthorized user.

---

## 4. Component Boundaries & Data Contracts

To keep the codebase clean and independently testable, components communicate strictly through **Pydantic schemas** — never raw ad-hoc dicts.

| Boundary | Producer → Consumer | Contract / Key Fields |
|---|---|---|
| Raw Upload → Parser | API → Ingestion Service | `file_bytes`, `filename`, `mime_type`, `content_hash`, `uploaded_by` |
| Parser → Metadata | Ingestion → Metadata Service | `ParsedDocument`: `raw_pages[]` (`page_num`, `text`, `tables[]`, `images[]`, `ocr_used`, `confidence`) |
| Metadata → Chunking | Metadata → Chunking Engine | `DocumentMetadata`: `document_id`, `title`, `doc_type`, `author`, `created_at`, `department`, `category`, `access_roles[]`, `version` |
| Chunking → Embedding | Chunking → Embedding Service | `DocumentChunk`: `chunk_id`, `document_id`, `parent_id`, `text`, `page_num`, `section_title`, `token_count`, `metadata` |
| Embedding → Qdrant | Embedding → Vector Store | `point_id` (`chunk_id`), `dense_vector`, `sparse_vector`, `payload` (filterable metadata + `access_roles` + `text`) |
| Query → Retriever | Query Service → Retriever | `RetrievalRequest`: `original_query`, `rewritten_queries[]`, `filters`, `acl_roles[]`, `strategy`, `top_k` |
| Retriever → Reranker | Retriever → Reranker | `list[RetrievedChunk]`: `chunk`, `dense_score`, `sparse_score`, `rrf_score`, `rank` |
| Reranker → Context Builder | Reranker → Generator | `BuiltContext`: `selected_chunks[]`, `formatted_prompt_context`, `total_tokens`, `citation_map` |
| Generator → API Client | Generator → FastAPI | `QueryResponse`: `answer`, `citations[]` (`document_id`, `filename`, `page_num`, `quote`), `confidence`, `latency_ms`, `token_usage`, `cache_hit` |

### Why Both PostgreSQL AND Qdrant?
- **PostgreSQL (Source of Truth):** ACID transactions, relational integrity, document versioning, audit logs, users/roles, parent chunks, ingestion job statuses, and rich SQL reporting.
- **Qdrant (Search Engine):** Fast HNSW approximate nearest neighbor (ANN) vector search, native sparse vector support, built-in Reciprocal Rank Fusion (RRF), and indexed payload pre-filtering.
- **Redis (Speed Layer):** Sub-millisecond key-value lookups for embedding cache, exact/semantic query cache, and rate limiting. Ephemeral — losing Redis slows the app down, never loses data.

---

## 5. API Architecture Blueprint (Target for Stage 12)

All routes live under `/api/v1` and will be introduced incrementally as modules mature.

| Method | Endpoint | Purpose | Key Notes |
|---|---|---|---|
| `GET` | `/api/v1/health` | Liveness & readiness probe | Checks Postgres, Qdrant, Redis |
| `POST` | `/api/v1/documents/upload` | Upload file(s) & create record | Deduplicates via SHA-256, returns `202 Accepted` |
| `POST` | `/api/v1/documents/{doc_id}/ingest` | Trigger or retry ingestion | Idempotent; tracks status `PENDING -> PROCESSING -> INDEXED / FAILED` |
| `GET` | `/api/v1/documents` | List documents with filters | Filter by `department`, `category`, `status`, paginated |
| `GET` | `/api/v1/documents/{doc_id}` | Get document metadata & chunks | Includes chunk count, OCR flag, version |
| `DELETE` | `/api/v1/documents/{doc_id}` | Soft/hard delete document | Deletes from Postgres, Qdrant, and invalidates Redis keys |
| `POST` | `/api/v1/retrieve` | Debug retrieval-only endpoint | Crucial for testing dense/sparse/hybrid/rerank independently |
| `POST` | `/api/v1/query` | Full RAG question-answering | Supports `stream: true` (SSE) and conversation history |
| `POST` | `/api/v1/eval/run` | Trigger evaluation suite (admin) | Runs golden dataset against chosen config |

---

## 6. Technology Selection & Trade-off Matrix

| Layer | Chosen Tool | Why We Chose It | Alternative Considered | Introduced In |
|---|---|---|---|---|
| Language & Validation | Python 3.11+, Pydantic v2 | Strong typing, AI ecosystem, strict runtime data contracts | Marshmallow, dataclasses | Stage 1–2 |
| API Framework | FastAPI (async) | Native async I/O, automatic OpenAPI docs, SSE streaming | Flask, Django | Stage 12 (contracts early) |
| PDF / Layout Parsing | PyMuPDF (`fitz`) + Docling | PyMuPDF is blazing fast for digital PDFs & OCR detection; Docling preserves complex tables/layout | pdfplumber, Unstructured API | Stage 1 |
| OCR | Tesseract OCR | Mature, free, local, controllable preprocessing pipeline | AWS Textract, Azure Doc Intel | Stage 1 |
| Metadata DB | PostgreSQL (SQLAlchemy 2.0 + Alembic) | ACID source of truth, JSONB flexibility, schema migrations | SQLite (ok for Stage 2 demo), MongoDB | Stage 2 |
| Embeddings | Sentence Transformers (local, e.g., `BAAI/bge-small-en-v1.5` or `bge-m3`) | Zero API cost while learning, full control over normalization & batching; swappable to OpenAI API | OpenAI `text-embedding-3-small` | Stage 4 |
| Vector DB | Qdrant | Native dense + sparse vectors, fast payload pre-filtering, local Docker image, built-in RRF | Chroma (simpler, weaker prod filtering), pgvector, Pinecone | Stage 4 |
| Sparse Retrieval | BM25 (`rank-bm25`) → Qdrant Sparse Vectors | Start transparent with in-memory BM25 to understand math, then scale to Qdrant native sparse | Elasticsearch / OpenSearch | Stage 5 |
| Reranking | Cross-Encoder (e.g., `BAAI/bge-reranker-base` / `ms-marco-MiniLM-L-6-v2`) | Dramatic precision lift over bi-encoders at low cost for Top-50 → Top-6 | Cohere Rerank API | Stage 7 |
| LLM Provider | Groq / OpenAI-compatible API | Fast inference, low cost, provider-agnostic interface | Local Ollama (great privacy fallback) | Stage 6 & 8 |
| Orchestration | Plain Python first → LangChain (targeted) → LangGraph | Understand raw mechanics before abstractions; LangGraph earns its keep for stateful self-correcting loops | Heavy LangChain from Day 1 (hides bugs!) | Stage 8 & 11 |
| Evaluation | RAGAS + Custom IR Metrics (Recall@K, MRR, nDCG) | Separates retrieval quality from generation faithfulness | Manual "vibe checking" | Stage 3 & 9 |
| Observability | LangSmith + structured JSON logging (`structlog`) | Full span traces per query stage + prompt/config comparisons | Arize Phoenix, Langfuse | Stage 9 |
| Caching | Redis | Fast TTL & prefix invalidation for embeddings, retrieval, and semantic cache | In-memory LRU (doesn't share across workers) | Stage 10 |
| Deployment | Docker + Docker Compose | Reproducible local stack (Qdrant, Postgres, Redis, API) | Bare-metal installs | Infra early, API Stage 12 |

---

## 7. Project Folder Structure

Notice we separate **business logic (`src/rag_system`)**, **evaluation (`evals/`)**, **infrastructure (`docker/`)**, and **tests (`tests/`)**. We will create directories incrementally as each stage arrives — no empty boilerplate soup on Day 1.

```text
Enterprise_RAG/
├── .env.example                 # Template for secrets & config (never commit .env!)
├── .gitignore                   # Ignore .env, venv, data/raw, caches, model weights
├── pyproject.toml               # Dependencies, linter (ruff), pytest config
├── docker-compose.yml           # Qdrant, PostgreSQL, Redis (and API in Stage 12)
├── Dockerfile                   # Production API image (Stage 12)
├── README.md                    # Project overview & quickstart
│
├── docs/
│   ├── architecture.md          # Living copy of system design
│   ├── experiment_log.md        # Quantitative results across Stages 3-11
│   └── stage_notes/             # Personal learning notes per stage
│
├── data/                        # Git-ignored local sample corpus
│   ├── raw/                     # Original PDFs, DOCX, scanned PDFs, TXT
│   ├── processed/               # Intermediate parsed outputs for inspection
│   └── golden/                  # Evaluation dataset (questions, ground truth, citations)
│
├── src/
│   └── enterprise_rag/
│       ├── __init__.py
│       ├── core/                # Config (pydantic-settings), logging, custom exceptions
│       ├── schemas/             # Shared Pydantic contracts (docs, metadata, chunks, query)
│       ├── db/                  # PostgreSQL models, session, Alembic migrations (Stage 2)
│       ├── ingestion/           # Loaders, scanned detection, OCR, cleaners, dedup (Stage 1)
│       ├── metadata/            # Extraction, normalization, ACL rules (Stage 2)
│       ├── chunking/            # Fixed, recursive, sentence, semantic, parent-child, structure (Stage 3)
│       ├── embeddings/          # Local/API embedders, batching, caching wrapper (Stage 4)
│       ├── vectorstore/         # Qdrant client, collection setup, upsert, delete, filters (Stage 4)
│       ├── retrieval/           # Dense, BM25/sparse, hybrid, RRF, ACL pre-filter (Stage 5)
│       ├── query/               # Rewriter, expansion, multi-query, HyDE, classifier (Stage 6)
│       ├── reranking/           # Cross-encoder reranker, compression, token budget (Stage 7)
│       ├── generation/          # Prompt templates, LLM client, citations, streaming (Stage 8)
│       ├── cache/               # Redis client, embedding/query/semantic cache, invalidation (Stage 10)
│       ├── workflows/           # LangGraph adaptive/self-correcting RAG graph (Stage 11)
│       └── api/                 # FastAPI app, routers, auth/RBAC middleware, deps (Stage 12)
│
├── scripts/                     # One-off CLI scripts for experiments & benchmarks
│   ├── run_ingestion.py
│   ├── compare_chunkers.py
│   └── benchmark_cache.py
│
├── evals/                       # Offline evaluation harness (Stage 3+)
│   ├── ir_metrics.py            # Hit Rate, Recall@K, MRR, nDCG
│   ├── ragas_eval.py            # Faithfulness, Answer Relevancy, Precision/Recall
│   └── reports/                 # Saved JSON/Markdown comparison outputs
│
└── tests/
    ├── unit/                    # Fast, no external services required
    └── integration/             # Tests against real Qdrant / Postgres / Redis containers
```

---

## 8. Experiment Log Template

Starting in **Stage 3**, every architectural experiment will be logged here so you can justify every choice with data (including in interviews):

| Exp ID | Stage | Chunking | Embedding | Retrieval | Top-N → Top-K | Reranker | Query Transform | Recall@5 | MRR | nDCG@5 | Faithfulness | P95 Latency | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `EXP-001` | 3 | Baseline Fixed-500 | `TBD` | Dense | 5 → 5 | None | None | — | — | — | — | — | First baseline |

---

## 9. Deployment & Container Architecture (Docker)

Every stateful service and application tier runs in its own isolated container on a single private Docker bridge network (`rag-network`).

```mermaid
flowchart TB
    Internet["Client / Browser / Frontend"] --> Proxy["Reverse Proxy (Nginx / Cloud Load Balancer)"]

    subgraph DockerNet ["Private Docker Network (rag-network)"]
        Proxy --> API["FastAPI Container (Port 8000)"]
        API --> Worker["Background Ingestion Worker (Optional Stage 12)"]
        API --> PG[("rag-postgres (5432)")]
        API --> QD[("rag-qdrant (6333 / 6334)")]
        API --> RD[("rag-redis (6379)")]
        Worker --> PG
        Worker --> QD
        Worker --> RD
    end

    PG --- V1[("Volume: postgres_data")]
    QD --- V2[("Volume: qdrant_data")]
    RD --- V3[("Volume: redis_data")]
    API -. "HTTPS" .-> LLM["External LLM API (Groq / OpenAI)"]
```

### Container Design Principles
1. **Service-name DNS:** Inside Docker, the API connects to `postgres:5432`, `qdrant:6333`, and `redis:6379` — *never* `localhost` (inside a container, `localhost` points to itself!).
2. **Named Volumes for Persistence:** Containers are disposable; deleting/upgrading a container never wipes your database because data lives in `postgres_data`, `qdrant_data`, and `redis_data`.
3. **Profiles for Low-RAM Dev:** On an 8 GB laptop, `docker-compose.yml` uses Compose profiles (`postgres`, `qdrant`, `redis`, `all`) plus `mem_limit` caps so we only run the services needed for the current stage.
4. **Same Topology, Cloud Scale:** When moving to production (e.g., AWS ECS / GCP Cloud Run / Kubernetes / DigitalOcean), the `api` container stays identical — you simply swap local container URLs via `.env` for managed Postgres, Qdrant Cloud, and managed Redis.
