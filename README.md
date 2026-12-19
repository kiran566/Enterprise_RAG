# Enterprise-Grade RAG System

A production-oriented Enterprise Retrieval-Augmented Generation (RAG) platform built step by step from scratch to master every layer of modern document intelligence.

## Documentation
- [System Design & Architecture](docs/architecture.md)
- [Experiment Log](docs/experiment_log.md)

## High-Level Flow
- **Offline (Write Path):** Raw Docs → Dedup → Parse / OCR → Metadata → Chunking → Embeddings → Qdrant + PostgreSQL
- **Online (Read Path):** User Query → Auth / RBAC → Redis Cache → Query Rewriting → Hybrid Search (Dense + Sparse + RRF) → Reranking → Context Builder → LLM with Citations

## Package Map (Built Stage by Stage)
| Package | Stage | Responsibility |
|---|---|---|
| `core/` | 1+ | Config, logging, shared exceptions |
| `schemas/` | 1+ | Pydantic data contracts between modules |
| `ingestion/` | 1 | PDF/DOCX/TXT parsing, OCR, cleaning, dedup |
| `metadata/` & `db/` | 2 | Metadata schemas, normalization, ACLs, PostgreSQL |
| `chunking/` | 3 | Fixed, recursive, sentence, semantic, parent-child, structure-aware |
| `embeddings/` & `vectorstore/` | 4 | Embedding generation, batching, Qdrant CRUD & filtering |
| `retrieval/` | 5 | Dense, sparse/BM25, hybrid, RRF, ACL pre-filtering |
| `query/` | 6 | Rewriting, expansion, multi-query, HyDE, decomposition |
| `reranking/` | 7 | Cross-encoder reranking, compression, token budgeting |
| `generation/` | 8 | Grounded prompts, LLM client, citations, streaming |
| `evals/` | 3 & 9 | IR metrics (Recall@K, MRR, nDCG) & RAGAS |
| `cache/` | 10 | Redis embedding, query, and semantic caching |
| `workflows/` | 11 | LangGraph stateful & self-correcting RAG |
| `api/` | 12 | FastAPI backend, auth/RBAC, Docker deployment |

## Roadmap Status
- [x] **Stage 0:** Architecture, high-level design & folder skeleton
- [ ] **Stage 1:** Document Ingestion and Parsing
- [ ] **Stage 2:** Metadata Extraction and PostgreSQL
- [ ] **Stage 3:** Chunking Strategies
- [ ] **Stage 4:** Embeddings and Qdrant Vector DB
- [ ] **Stage 5:** Retrieval Engineering (Dense / Sparse / Hybrid)
- [ ] **Stage 6:** Query Understanding and Rewriting
- [ ] **Stage 7:** Reranking and Context Optimization
- [ ] **Stage 8:** End-to-End RAG Generation
- [ ] **Stage 9:** Evaluation Framework (RAGAS + LangSmith)
- [ ] **Stage 10:** Redis Caching and Performance Optimization
- [ ] **Stage 11:** LangGraph Adaptive Workflows
- [ ] **Stage 12:** FastAPI, RBAC, and Docker Deployment
