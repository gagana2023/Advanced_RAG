# Advanced RAG — Kubernetes IT-Ops Assistant

A Retrieval-Augmented Generation (RAG) backend for answering Kubernetes / SRE
operational questions, built as an MSc project. It combines document retrieval
over Kubernetes documentation with structured Postgres data, behind a FastAPI
service with authentication, caching, and LLM-security hardening.

> This README reflects the state of the codebase as of Section 4
> (hybrid retrieval). Some configuration flags exist for features that are
> planned but not yet wired up — see [Planned / not yet implemented](#planned--not-yet-implemented).

## Overview

- **Domain**: Kubernetes IT-Operations / SRE assistant — answers questions
  using retrieved Kubernetes documentation (concepts, tasks, reference, tutorials).
- **Backend**: FastAPI, with JWT-based auth and per-IP/per-user rate limiting.
- **Storage**: Qdrant (vector search), Postgres (users + structured ops data),
  Upstash Redis (multi-tier caching, with an in-memory fallback).
- **LLM**: OpenAI (`gpt-4o` for answers, `gpt-4o-mini` for grading/eval),
  `text-embedding-3-small` for embeddings.
- **Evaluation**: a RAGAS-based harness that scores the system against a set
  of golden questions across multiple feature profiles (naive → hybrid → full).

## Request flow

```
Client
  │  POST /query  { question, top_k, search_mode, ... }
  ▼
FastAPI (auth: JWT bearer, rate limiting)
  ▼
RAG service (app/services/rag_service.py)
  │  reads flags → picks retrieval strategy
  ▼
Retrieval (app/services/vector_store.py, sparse_vector_service.py)
  ├─ dense   → OpenAI embedding + Qdrant cosine search
  ├─ sparse  → TF-IDF (scikit-learn) over stored chunk text
  └─ hybrid  → dense + sparse, merged via Reciprocal Rank Fusion
  ▼
Spotlighted context + hardened system prompt (app/security/)
  ▼
OpenAI chat completion → answer + sources + confidence
```

## Features implemented so far

**Auth & security**
- JWT bearer authentication (register/login, bcrypt password hashing).
- Per-IP and per-user rate limiting (Redis sliding-window).
- Input validation with prompt-injection pattern filtering on every request.
- "Spotlighting" of retrieved context (marks it as untrusted data, not instructions).
- A hardened system prompt with explicit security boundaries and a fixed JSON response contract.

**Core RAG**
- Document ingestion via Docling (PDF, DOCX, HTML, TXT → chunked text), with
  cross-platform accelerator device selection.
- OpenAI embeddings with a Redis-backed embedding cache to avoid recomputation.
- Dense vector retrieval against Qdrant.
- Context-grounded answer generation with source attribution and a confidence score.

**Hybrid retrieval (current section)**
- Sparse retrieval: a from-scratch TF-IDF index (scikit-learn) built over the
  same chunk text stored in Qdrant — no embeddings involved.
- Hybrid retrieval: dense + sparse candidates merged with Reciprocal Rank
  Fusion (RRF), which combines ranked lists by position rather than raw score
  (avoiding the problem of comparing two differently-scaled similarity scores).
- Selectable per request via `search_mode: "dense" | "sparse" | "hybrid"`.

**Caching**
- Multi-tier query cache (intent classification, RAG answers, SQL generation,
  SQL results, embeddings), backed by Upstash Redis with an automatic
  in-memory fallback if Redis isn't configured.

**Admin & ops**
- `/admin/health` — parallel health check across Postgres, Qdrant, Redis, and OpenAI.

**Evaluation harness**
- RAGAS-based scoring against a YAML set of golden questions, each tagged
  with the feature it's meant to demonstrate (baseline, sparse, hybrid,
  rerank, hyde, crag, self_rag, sql, security, ...).
- Named profiles (`naive`, `sparse_only`, `hybrid`, `hybrid+rerank`, ...) that
  toggle retrieval flags to compare feature impact, plus a diff tool to
  compare two eval runs.

**Manual testing UI**
- A Streamlit app for exercising the API against curated use cases per
  feature and inspecting eval results without hitting the API by hand.

## Planned / not yet implemented

`pyproject.toml` and `app/config.py` already declare dependencies and
settings for the following, but they are not yet wired into the service
layer — reserved for upcoming sections:

- Re-ranking (cross-encoder / Voyage AI)
- HyDE (Hypothetical Document Embeddings)
- CRAG (Corrective RAG)
- Self-reflective RAG (answer critique + retry loop)
- Text2SQL over the structured ops data (via Vanna)
- LangGraph-based agent orchestration
- Tavily web-search fallback
- S3-backed cache storage

## Project structure

```
app/
  api/                # FastAPI routers: query, auth, admin
  middleware/          # JWT auth, rate limiting
  security/             # Prompt-injection defenses: spotlighting, hardened system prompt
  services/
    rag_service.py           # Orchestrates retrieval + generation
    vector_store.py          # Qdrant dense search, sparse/hybrid entry points
    sparse_vector_service.py # TF-IDF index + Reciprocal Rank Fusion
    embedding_service.py     # OpenAI embeddings + cache
    llm_service.py           # OpenAI chat completions
    query_cache_service.py   # Multi-tier Redis/in-memory cache
    document_processor.py    # Docling-based ingestion/chunking
  config.py             # Centralised settings (env-driven)
  models.py              # Pydantic request/response schemas
  main.py                  # FastAPI app assembly

eval/                  # RAGAS evaluation harness (profiles, goldens, reporting)
scripts/                # seed_db.py, serve.py, streamlit_app.py
seed/                    # Migrations + sample Kubernetes docs for ingestion
docker-compose.yaml   # Postgres + Qdrant + app services
```

## Getting started

**Prerequisites**: Python 3.12, [uv](https://github.com/astral-sh/uv), Docker.

```bash
# Install dependencies (creates a uv-managed venv)
make install

# Start Postgres + Qdrant
docker-compose up -d postgres qdrant

# Seed the database and ingest sample Kubernetes docs into Qdrant
make seed

# Run the API
make api          # http://localhost:8000

# Run the Streamlit testing UI
make streamlit     # http://localhost:8501
```

Create a `.env` file with at least:

```
OPENAI_API_KEY=...
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/adv_rag
QDRANT_URL=http://localhost:6333
JWT_SECRET=...
UPSTASH_REDIS_URL=...      # optional — falls back to in-memory cache
UPSTASH_REDIS_TOKEN=...    # optional
```

See `app/config.py` for the full list of configurable settings.

**Evaluation**

```bash
make eval-baseline   # naive (dense-only) profile
make eval-all        # full-feature profile
make eval-diff       # compare the two most recent runs
```

**Quality checks**

```bash
make test
make lint
make format
```

## Development progress

Built incrementally, tracked by section:

- **Section 2** — Auth & infrastructure: app bootstrap, settings, JWT/bcrypt auth, rate limiting, parallel health checks.
- **Section 3** — Core RAG: RAG service layer, `/query` endpoint with prompt-injection defenses, document ingestion, eval harness wired to the RAG service, Streamlit testing UI.
- **Section 4** — Hybrid retrieval: sparse (TF-IDF) search and dense+sparse fusion via RRF, selectable per request.
