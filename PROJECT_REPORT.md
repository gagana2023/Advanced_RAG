# Ablation Study of Advanced RAG Techniques for Kubernetes Operations

**Project status: evaluation harness updated on 25 October 2026.**

## 1. Abstract

This project asks which retrieval and answer correction techniques improve a Kubernetes operations assistant, and what their added complexity costs. It implements dense retrieval, local sparse retrieval, Reciprocal Rank Fusion (RRF), cross-encoder reranking, HyDE, corrective RAG (CRAG), and an answer reflection loop. A FastAPI service also routes operational questions to documentation retrieval, Text2SQL, or both. LangGraph pauses SQL execution for human approval.

The evaluation protocol now covers the same 288 supported questions for every profile, records per-question latency and model usage, and separates hybrid retrieval from reranking with a 2x2 factorial comparison. The campaign also includes full-size HyDE, CRAG, Self-RAG, and all-features profiles. Results remain local artifacts and should not be interpreted until every profile has a completed, comparable run.

## 2. Research question and objectives

> Which additions to a dense top-5 RAG baseline improve evidence retrieval and answer quality on Kubernetes questions, and which are worth their latency and operational cost?

The study is designed to compare the same questions and corpus under feature profiles. Its core outcomes are evidence relevance and coverage, answer support, and answer relevancy. Text2SQL, caching, authentication, and guardrails make the prototype usable for operations questions, but they are not isolated by the current RAG evaluation harness.

| Baseline failure mode | Candidate technique | Intended effect |
|---|---|---|
| Exact terms lost in semantic search | Sparse TF-IDF and RRF | Recover lexical matches such as Kubernetes error names |
| Relevant evidence buried in the candidate list | Cross-encoder reranking | Put more useful chunks in the final top five |
| Short or indirect wording | HyDE | Retrieve with hypothetical answer text |
| Retrieved evidence is weak | CRAG | Grade the evidence and search the web below a threshold |
| Initial answer is weak | Reflection loop | Critique and regenerate an answer, up to two retries |

These are hypotheses to test. The report does not assume that adding a stage necessarily improves quality.

## 3. Data and testbed

| Asset | Current repository or workspace state | Role |
|---|---|---|
| Signal corpus | 54 intended documents: 52 Kubernetes documentation files and two synthetic operations documents, in PDF, DOCX, HTML, and TXT | Grounded answers and expected source filenames |
| Noise corpus | 863 HTML distractor files in this workspace's gitignored `seed/docs/noisy_data/`; absent from a fresh clone | Makes retrieval harder when seeded |
| Operational database | Synthetic PostgreSQL data for `clusters`, `nodes`, `deployments`, `pods`, `incidents`, `alerts`, and `oncall_logs` | Text2SQL and combined questions |
| Golden set | 297 entries in `eval/seed_questions.yaml`: 284 RAG, four web-fallback, five SQL, and four combined RAG/SQL | Questions, expected sources, answer keywords, and feature labels |

The corpus design discusses approximately 95% noise by **document count** when the full local noise directory is used. The default seeder samples 150 noise files with seed 42, alongside the 54 intended signal documents; that default is about 74% noise by document count. A fresh clone has no noise files. Retrieval works on chunks, so neither document ratio establishes the actual indexed chunk ratio. The seeder also accepts `.md`, so it currently includes the signal corpus's `ATTRIBUTION.md` as an additional ingestible file. See [corpus notes](seed/docs/README.md), [seeder](scripts/seed_db.py), and [document processor](app/services/document_processor.py).

The Kubernetes source material has separate CC BY 4.0 attribution; the two operations documents were written for this repository. See [ATTRIBUTION.md](seed/docs/true_data/ATTRIBUTION.md).

The 297 goldens contain 261 entries labeled `baseline` and smaller targeted groups for the advanced features. Most are therefore general retrieval checks rather than balanced, equally sized tests of each technique. Their `golden_answer_keywords` are joined into a short Ragas reference; they are not full human-written reference answers. The `expected_baseline` and `expected_with_feature` fields express intended behavior, not measured outcomes. See [golden schema](eval/schema.py) and [question set](eval/seed_questions.yaml).

## 4. Implemented system

```mermaid
flowchart LR
    U[User] --> API[FastAPI /query]
    API --> IN[Input checks, auth, rate and token limits]
    IN --> G{LangGraph intent route}
    G -->|RAG| R[RAG service]
    G -->|SQL| S[Generate SELECT]
    G -->|combined| RR[Retrieve documents]
    RR --> S
    S --> H[SQL approval interrupt]
    H -->|approved| DB[(PostgreSQL)]
    DB --> A[Answer]
    H -->|rejected| A
    R --> Q[(Qdrant dense vectors)]
    R --> T[Local TF-IDF index and RRF]
    R --> W[SearxNG or Tavily fallback]
    Q --> A
    T --> A
    W --> A
    A --> OUT[Pydantic response; output moderation on /query]
    OUT --> U
```

The API is in [query.py](app/api/query.py); the graph is in [graph.py](app/core/graph.py). The graph's RAG branch calls the RAG service during answer generation. Its combined branch retrieves documents, then generates SQL and pauses before execution. This is a sequential combined path, not parallel RAG and SQL execution. SQL uses schema introspection and checks for a `SELECT` prefix plus blocked keywords before execution ([sql_service.py](app/services/sql_service.py)). That string check is narrower than a parsed SQL policy or a database read-only role.

### Retrieval and generation

1. **Dense baseline:** embed the question and query Qdrant for the top five chunks.
2. **Sparse and hybrid:** scroll Qdrant payloads into a cached, local TF-IDF index. Hybrid search gets dense and sparse candidates and combines their ranks with RRF. Qdrant stores the dense vectors; the sparse index is **not** a Qdrant sparse-vector collection ([vector_store.py](app/services/vector_store.py), [sparse_vector_service.py](app/services/sparse_vector_service.py)).
3. **Reranking:** retrieve a larger candidate pool, then use a local cross-encoder or Voyage AI to select the final top five ([reranking.py](app/services/reranking.py)).
4. **HyDE:** generate up to three hypothetical answers, embed them and the original question, run dense searches, and deduplicate the results ([hyde.py](app/services/hyde.py)). This replaces only the query of the dense leg: in hybrid mode the HyDE dense list is still fused with the sparse leg by RRF. Until October 2026 HyDE replaced the whole retrieval branch, which silently switched hybrid search off whenever HyDE was on.
5. **CRAG:** grade retrieved chunks and use configured web search if the score is below 0.7, or if retrieval returned no chunks ([crag.py](app/services/crag.py)).
6. **Answer reflection:** score an answer and optionally regenerate against the same retrieved context, with at most two retries. It can refine the question given to the generator, but it does not re-run retrieval or decide to skip retrieval ([rag_service.py](app/services/rag_service.py), [self_reflective.py](app/services/self_reflective.py)).

The answer prompt wraps retrieved text as untrusted context and requests source citations. The API returns source filenames and a fixed confidence value from the RAG service; this confidence is not a calibrated probability.

### Supporting capabilities

- **Caching:** five SHA-256-keyed tiers for embeddings, intent, SQL generation, SQL results, and final answers. TTLs are seven days, 24 hours, 24 hours, 15 minutes, and one hour respectively. The configured backend is Valkey through an Upstash-compatible HTTP proxy; an in-memory fallback is used when it is unavailable ([query_cache_service.py](app/services/query_cache_service.py), [docker-compose.yml](docker-compose.yml)).
- **Security:** request validation, JWT, rate and token limits, `llm-guard` input scanning, moderation and PII redaction, a hardened prompt, and retrieved-context spotlighting are present. The input scanner allows a request if loading or scanning fails. The separate `validate_with_retry` output module is not called in the current API or RAG generation path; API response construction still uses Pydantic. The SQL approval-resume endpoint does not apply the `/query` output moderation step. These are implemented defenses with known gaps, not a verified nine-layer security guarantee ([input_guard.py](app/security/input_guard.py), [output_validator.py](app/security/output_validator.py), [query.py](app/api/query.py)).
- **Local deployment:** Docker Compose starts PostgreSQL, Qdrant, Valkey, its HTTP proxy, and SearxNG. FastAPI and the Streamlit interface run on the host ([Makefile](Makefile), [streamlit_app.py](scripts/streamlit_app.py)). Chat, embedding, and evaluation judge models can be configured separately through [settings](app/config.py).

## 5. Evaluation design

[Profiles](eval/profiles.py) set the retrieval mode and feature flags at `top_k=5`:

| Profile | Dense | Sparse/RRF | Rerank | HyDE | CRAG | Reflection |
|---|---:|---:|---:|---:|---:|---:|
| `naive` | Yes | No | No | No | No | No |
| `sparse_only` | No | Sparse only | No | No | No | No |
| `hybrid` | Yes | Yes | No | No | No | No |
| `dense+rerank` | Yes | No | Yes | No | No | No |
| `hybrid+rerank` | Yes | Yes | Yes | No | No | No |
| `hybrid+rerank+hyde` | HyDE queries | Yes | Yes | Yes | No | No |
| `hybrid+rerank+crag` | Yes | Yes | Yes | No | Yes | No |
| `hybrid+rerank+self_rag` | Yes | Yes | Yes | No | No | Yes |
| `all` | HyDE queries | Yes | Yes | Yes | Yes | Yes |

`naive`, `hybrid`, `dense+rerank` and `hybrid+rerank` form a 2×2 design, so the effects of hybrid retrieval and reranking can be separated. Each `hybrid+rerank+<x>` profile adds exactly one technique to `hybrid+rerank`.

The [runner](eval/run_ragas.py) uses service mode. It evaluates RAG and web-fallback goldens, but skips SQL and combined-intent goldens: **288 evaluated and nine skipped** on the present 297-question set, assuming those calls succeed. API mode is declared but not implemented.

Each run has two phases. **Generation** sends every golden through the RAG path with the query cache off, after loading every model and index, and saves the answer, the retrieved contexts and a per-question trace: wall-clock time by pipeline stage, each LLM call with its token counts, embedding calls, reranked pairs, web searches, CRAG's grade and reflection retries ([telemetry](app/services/telemetry.py)). **Scoring** then sends the saved answers to the judge sequentially, in checkpointed batches of 20 ([Ragas adapter](eval/ragas_adapter.py)). Both phases resume after an interruption.

Since October 2026, RAG goldens go straight to the RAG path. Before that, the LLM intent router decided, and in the September 288-question runs it sent 15 RAG goldens to the SQL path (one) or the combined path (14), where most profile flags have no effect. `--routing router` reproduces the old behaviour.

Each result also records a run manifest: a SHA-256 hash over every indexed chunk with the corpus's signal/noise make-up, the Ollama model digests, the golden-set hash, the git revision, and a fixed-prompt GPU throughput probe taken before generation, every 50 questions during it, and after it ([manifest](eval/manifest.py)). Generation pauses while the laptop runs on battery, where the GPU is about 25% slower (38 against 51 tokens/s on the probe), and re-asks any question timed across a sleep or an unplug. The [campaign driver](eval/campaign.py) generates every profile first and then scores them in a fixed priority order. The [analysis](eval/analyze.py) refuses to compare runs whose corpus, models, goldens, judge or routing differ.

The four Ragas metrics are faithfulness, context precision, context recall, and answer relevancy. Additional local checks measure expected source overlap and forbidden keyword occurrences. A missing or nonfinite judge score is omitted from that metric's mean, so each metric can have a different denominator ([reporting.py](eval/reporting.py)).

## 6. Recorded results

> **Status, 24 October 2026:** a full campaign under the protocol in section 5 (tag `20261024-protocol`: all eight profiles, the same 288 questions, latency and cost per question) is running. Its analysis will be written to `eval/results/analysis/20261024-protocol.md`. A first attempt (`20261022-protocol`) was discarded: the laptop was put to sleep mid-run, which corrupted its latency data. In this campaign, the first Self-RAG generation was also discarded and is being re-run, because the laptop ran on battery for part of it. The results below are from the two September runs.

The two latest full-size local runs use the same 288 question IDs and skip the same nine SQL or combined questions. Both record `adv-rag-qwen` as the answer, grader, and Ragas judge model, and `bge-m3` as the application and judge embedding model, through a local OpenAI-compatible endpoint. The result files are local, gitignored artifacts: [dense baseline](eval/results/20260909T055419Z_naive.json) and [hybrid plus reranking](eval/results/20260909T101227Z_hybrid+rerank.json).

| Metric | `naive` mean (valid scores) | `hybrid+rerank` mean (valid scores) | Difference |
|---|---:|---:|---:|
| Faithfulness | 0.861 (286) | 0.872 (285) | +0.011 |
| Context precision | 0.684 (286) | 0.735 (286) | +0.051 |
| Context recall | 0.834 (287) | 0.860 (286) | +0.026 |
| Answer relevancy | 0.839 (287) | 0.858 (287) | +0.019 |
| Expected source overlap | 0.898 (288) | 0.907 (288) | +0.009 |

On the 286 questions with valid context precision scores in both runs, hybrid plus reranking scored higher on 96, lower on 66, and tied on 124. That distribution gives more context than the mean alone. The recorded forbidden-keyword violation count was zero in both runs; it is not a general prompt-injection success rate.

**Interpretation:** this pair shows a modest quality improvement, most visibly in evidence ranking. Because hybrid search and reranking change together, it cannot attribute the gain to either one. The older local files include 31-question runs for several profiles and small feature-filtered runs for HyDE and CRAG. They are useful exploratory artifacts, but their aggregates must not be placed on the same chart as the 288-question pair. There is no 288-question `all` run in the workspace.

## 7. Limits and open work

1. **Incomplete ablation:** run all seven profiles on the same 288 supported questions, corpus snapshot, model versions, and judge; record the index manifest and code revision with each result. Repeat runs and report uncertainty. The current JSON records model settings but not a corpus hash, so identical question IDs do not prove an identical index.
2. **Confounded HyDE profiles:** make the HyDE query path explicitly choose dense, sparse, or hybrid retrieval before interpreting the `hybrid+rerank+hyde` and `all` labels as additive ablations.
3. **Evaluation reference quality:** replace keyword strings with reviewed reference answers and inspect source labels. Measure outcomes by feature group as well as overall; the present set is dominated by baseline-labeled questions.
4. **Trade-off results:** per-question wall latency, stage timings, LLM calls, input/output tokens, web-search usage, reflection retries, and a notional token-priced cost are now recorded. The remaining work is to interpret the completed campaign; local GPU time is reported separately because the system runs locally.
5. **SQL and safety coverage:** add a separate approved SQL/combined-path evaluation. Test the actual API defenses and failure paths, including SQL approval rejection, scanner errors, and output validation. No committed automated test suite currently exercises them.
6. **Reproducibility:** provide a redistributable noise corpus or generator and seed an explicit, repeatable chunk distribution. The default 150-file sample and a clean clone exercise different retrieval conditions.

## 8. Conclusion

The earlier 288-question pair suggested a context-precision gain from hybrid search plus reranking, but could not attribute it to either factor. The updated protocol addresses that confounding with the 2x2 design and adds measured latency/cost reporting plus full-size HyDE, CRAG, Self-RAG, and all-features runs. A final quality-versus-cost conclusion should be drawn only from `eval/results/analysis/20261024-protocol.md` after the campaign finishes.

## 9. Reproducing the evaluation

Install the Python 3.12 dependencies with `make install`, configure `.env` from `.env.example` (including a strong `JWT_SECRET`), start the Compose services, and seed the database and documents as described in [README.md](README.md). Record the selected noise sample and collection state before comparing profiles. Then run, for example:

```bash
uv run python -m eval.campaign --tag 20261024-protocol --detach   # all eight profiles, then the analysis
uv run python -m eval.analyze --tag 20261024-protocol             # re-run the analysis on its own
uv run python -m eval.run_ragas --profile hybrid --phase generate --tag test --limit 5   # one profile, five questions
```

Re-running the campaign with the same tag skips finished steps and resumes interrupted ones. `--detach` starts it in a process that outlives the terminal that launched it. If the machine sleeps or switches to battery during generation, the affected question is detected and re-run, so neither is counted as latency. Generation waits for AC power before timing anything. The analysis is written to `eval/results/analysis/<tag>.md`. `make eval` still runs only `naive` and `all`. Outputs are written to `eval/results/`, which is gitignored. The evaluation uses live model and service dependencies, so this report does not claim a fresh run was performed for this update.

## 10. References

- Project sources: [README.md](README.md), [evaluation profiles](eval/profiles.py), [golden set](eval/seed_questions.yaml), [evaluation runner](eval/run_ragas.py), [RAG implementation](app/services/rag_service.py), and [LangGraph implementation](app/core/graph.py).
- HyDE: [Precise Zero-Shot Dense Retrieval without Relevance Labels](https://arxiv.org/abs/2212.10496).
- CRAG: [Corrective Retrieval Augmented Generation](https://arxiv.org/abs/2401.15884).
- Self-RAG: [Learning to Retrieve, Generate, and Critique through Self-Reflection](https://arxiv.org/abs/2310.11511). The project's answer reflection loop is a simpler implementation of this idea.
- RRF: [Cormack, Clarke, and Buettcher (2009)](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf).
