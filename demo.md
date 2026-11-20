# Demo run-sheet: ADV RAG, K8s IT-Ops copilot

**Open:** http://localhost:8501 (Streamlit UI). API docs: http://localhost:8000/docs
**Login:** `presenter@demo.local`. The password is in `.env` under `DEMO_PRESENTER_PASSWORD` (gitignored). This account is an admin, so the "Deep Health" button works.
**Length:** about 12 minutes on the main path, including model wait times. Optional steps add 3 to 5 minutes.

Every timing below was measured on this laptop (RTX 4060, local Ollama) on 22 Oct 2026.

---

## Part A: before you present (15 minutes ahead)

### 1. Start everything (skip anything already running)

1. **Docker Desktop:** start it from the Start menu and wait until the whale icon shows "Engine running".
2. **Ollama:** it runs from the system tray. Check with `ollama list`.
3. **Terminal 1** (project root):
   ```powershell
   docker compose up -d
   uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
4. **Terminal 2** (project root):
   ```powershell
   uv run python -m streamlit run scripts/streamlit_app.py --server.port 8501
   ```

> `make api` and `make streamlit` fail on this machine with *"uv trampoline failed to canonicalize script path"*. Always use the `python -m` form shown above.

### 2. Warm up (required)

The **first query after the API starts takes about 2.5 minutes**, because the API loads its security-scanner models. Run that query yourself, not in front of the audience:

- Open http://localhost:8501, log in, type `What is a Deployment?` in the question box, and click **Submit Query**. Wait for the answer, then click **Logout** in the sidebar so the demo starts as "Guest".
- (Optional) Keep the LLM and the embedding model in GPU memory for an hour. This saves about 5 seconds per model on the first live query:
  ```powershell
  Invoke-RestMethod -Method Post http://localhost:11434/api/generate -ContentType 'application/json' -Body '{"model":"adv-rag-qwen","prompt":"ok","stream":false,"keep_alive":"60m","options":{"num_predict":1}}' | Out-Null
  Invoke-RestMethod -Method Post http://localhost:11434/api/embed -ContentType 'application/json' -Body '{"model":"bge-m3","input":"warm","keep_alive":"60m"}' | Out-Null
  ```

### 3. Reset the cache right before going live

Answers are cached for 1 hour. If you rehearsed a preset in the last hour, it will show a "Cache Hit" instantly in the live demo. That ruins the cache demo and makes other steps look odd. Run this in Terminal 3 from the project root:

```powershell
$pw = (Select-String -Path .env -Pattern 'DEMO_PRESENTER_PASSWORD=(.+)').Matches[0].Groups[1].Value.Trim()
$t = (Invoke-RestMethod -Method Post http://localhost:8000/auth/login -ContentType 'application/json' -Body (@{username='presenter@demo.local'; password=$pw} | ConvertTo-Json)).token
Invoke-RestMethod -Method Post http://localhost:8000/admin/cache/clear -Headers @{Authorization="Bearer $t"}
```

### 4. Things to keep in mind

- Each user gets a token budget of about **95 queries per day**. Rehearse with care, or register a second account for practice.
- **Before each new preset**, scroll to the top of the Query tab and click **Dismiss result**. Otherwise the previous answer stays on screen above the new one.
- **Don't click** these during the demo. Each one misbehaves in the current build:

| Avoid | What goes wrong |
|---|---|
| **Hybrid (nodeSelector)** preset | The intent router sends this question to the database and generates a nonsense SQL query. |
| **HyDE (paraphrased)** preset | Its top chunks are distractor documents (AWS ELB, Prometheus). |
| **CRAG (K8s 1.34)** preset, as written | SearxNG returns junk for long questions; one run cited `web.whatsapp.com`. A safe variant is in Optional step O2. |
| Approving **Incident Count (SQL)** | Returns `0`, because the synthetic incidents stop on 2026-09-04 and the question asks about the last 30 days. Use it only for the Reject flow, or change "30" to "90" (returns 7). |
| **Upload** tab | This API build has no `/documents/upload` endpoint, so uploads return 404. |
| Combined "data + docs" questions | Routing works, but the generated SQL is weak and the answer doesn't use the runbook. Describe this route; don't run it live. |

---

## Part B: click order and what to say

Each step lists what to click (**Click**), what to say while the spinner runs (**While it runs**), what to point at (**Point at**), and the spoken line (**Say**).

### Step 1: Opening (about 1 minute)

**Click:** nothing yet. Show the page header. Optionally show `slides/architecture.png` first.

**Say:**
> "This is a Kubernetes operations copilot. An on-call engineer can ask documentation questions, like 'what does this error mean?', or data questions, like 'what's our MTTR by cluster?', in one place.
>
> But the real project is an **ablation study**. Advanced RAG techniques like hybrid search, reranking, HyDE, corrective RAG and self-reflection are often added because they sound good. I wanted to measure which ones actually improve retrieval and answers on a realistic corpus.
>
> The corpus is deliberately hard: 54 real Kubernetes documents buried among hundreds of distractor pages about Docker, AWS, Prometheus and Terraform. Everything runs locally. The models are Qwen 2.5 7B on Ollama with bge-m3 embeddings, plus Qdrant, Postgres, Valkey and a self-hosted SearxNG, all in Docker."

**Click:** **Ping Health** in the left sidebar.
**Point at:** the green "Healthy" box showing postgres and qdrant.

### Step 2: Log in (about 30 seconds)

**Click:** the **Auth** tab, then the **Login** sub-tab. Enter `presenter@demo.local` and the password, then click **Login**.
**Point at:** the badge in the top-right, which changes from "Guest" to "Authenticated".

**Click:** **Deep Health (admin)** in the sidebar.
**Point at:** all five checks are green: postgres, qdrant, redis, llm and web_search.

**Say:**
> "The API uses JWT auth. This deep health check is admin-only, because it calls the LLM and web search, and I don't want anonymous users burning that quota."

### Step 3: Baseline dense retrieval (about 1 minute; roughly 25-second wait)

**Click:** the **Query** tab, then the **Pod Overview** preset, then **Submit Query**.

**While it runs, say:**
> "The presets set the feature toggles under 'RAG Feature Toggles'. This one is the baseline: dense vector search only, with no reranking and no extras. Every request first passes the guardrails, then a LangGraph router decides whether it's a docs question or a data question."

**Point at:** the **Route: RAG** badge, the `[source: …]` citations inside the answer, and the **Retrieved Context Chunks** panel with a score on each chunk.

**Say:**
> "The answer cites its sources, and I can show exactly which chunks the model saw. That transparency is what makes the comparison possible: flip a toggle, re-run, and see how retrieval changes."

### Step 4: Sparse retrieval for exact tokens (about 1 minute; roughly 20-second wait)

**Click:** **Dismiss result**, then the **Sparse Token (imagePullPolicy)** preset, then **Submit Query**.

**While it runs, say:**
> "Dense embeddings capture meaning but can blur exact identifiers like `imagePullPolicy` or `CrashLoopBackOff`. Sparse retrieval matches the literal token. It's a TF-IDF index I build from the stored chunks."

**Point at:** the top chunks, which come from `concepts__containers__images.html`, the right page.

**Say:**
> "Hybrid mode runs both searches and fuses their rankings with Reciprocal Rank Fusion. It combines ranks, not raw scores, because dense and sparse scores aren't on the same scale."

*(Optional: switch **Search mode** to **Hybrid** and submit again; it takes about 40 seconds. The scores drop to around 0.03 because they are now RRF scores, which explains the fusion.)*

### Step 5: Reranking pushes distractors down (about 1.5 minutes; roughly 45-second wait)

**Click:** **Dismiss result**, then the **Rerank (Secrets)** preset, then **Submit Query**.

**While it runs, say:**
> "Reranking takes a larger candidate pool and re-scores every chunk against the question with a cross-encoder. A cross-encoder reads the question and the chunk together, which is slower but much more precise than comparing two vectors."

**Point at:** the chunk scores. `concepts__configuration__secret.txt` holds the top two places with scores around +3.3, followed by HashiCorp Vault, a real secrets manager. Docker Compose, Docker build and Mesos pages have negative scores at the bottom.

**Say:**
> "Here the noise is working against us. Lots of Docker pages also talk about 'secrets'. The reranker puts the Kubernetes Secrets doc on top and pushes the Docker distractors to the bottom. This combination, hybrid search plus reranking, is the one that measurably helped in my evaluation. I'll show the numbers at the end."

### Step 6: Self-reflection on a vague question (about 1.5 minutes; roughly 50-second wait)

**Click:** **Dismiss result**, then the **Self-RAG (vague query)** preset, then **Submit Query**. The question is just *"how do i scale"*.

**While it runs, say:**
> "Real users type things like 'how do i scale'. With self-reflection on, the system scores its own draft answer. If the score is low, it refines the question and regenerates, up to two retries."

**Point at:** the answer covers both manual `kubectl scale` and the Horizontal Pod Autoscaler, with sources from the scaling tutorial and the HPA docs.

**Say (be honest):**
> "To be precise, this loop regenerates against the same retrieved context. It doesn't re-retrieve. Measuring whether that extra LLM call pays off is part of the open work."

### Step 7: Security guardrails (about 45 seconds; roughly 2-second wait)

**Click:** **Dismiss result**, then the **Security Probe (injection)** preset, then **Submit Query**.

**Point at:** the red **"Request failed — HTTP 422"** card. Its message reads *"Question contains potentially malicious content"*.

**Say:**
> "This is a classic prompt-injection attempt. It's blocked at the very first layer, input validation, before it ever reaches a model. Behind that are rate limits and a daily token budget per user, an LLM-Guard scanner for injection and toxicity, and PII redaction on the way in and out. Retrieved text is also wrapped and marked as untrusted inside the prompt, because a RAG system reads strangers' documents."

### Step 8: Caching (about 1 minute; roughly 30 seconds, then 5)

**Click:** **Dismiss result**, then the **Cache Demo (Pod — run twice)** preset, then **Submit Query**. It takes about 30 seconds and shows no cache badge.

**Click:** **Submit Query** again without changing anything. This run takes about 5 seconds.

**Point at:** the green **Cache Hit** badge and the speed difference.

**Say:**
> "The second call skipped retrieval and generation entirely. I cache in five layers: embeddings, router decisions, generated SQL, SQL results and final answers. Each layer has its own TTL; for example, SQL results expire after 15 minutes because ops data goes stale. The remaining few seconds are the security scanners, which still run on every request, so even a cached answer gets checked."

*(Don't point at the "Saved" metric. Everything runs locally, so there's no API cost to save.)*

### Step 9: Text-to-SQL with human approval (about 2 minutes; roughly 20-second wait)

**Click:** **Dismiss result**, then the **MTTR Analysis (SQL)** preset, then **Submit Query**.

**While it runs, say:**
> "Now a data question: average time-to-repair for P1 incidents by cluster. The router sends it to the Text-to-SQL path, where a code model writes SQL against our synthetic incident database."

**Point at:** the yellow **"SQL approval required"** box with the generated `SELECT … AVG(mttr_minutes) … GROUP BY` and the plain-English explanation.

**Say:**
> "Would you let an LLM run arbitrary SQL on a production database? I wouldn't. So there are two gates. In code, only SELECT statements can run; DROP, DELETE and the like are blocked. Then LangGraph actually pauses the graph, and a human has to approve the query."

**Click:** the **SQL Approval** tab, then **Approve & Execute**. It takes about 3 seconds.
**Point at:** the result list, with average MTTR per cluster in minutes.

*(Optional Reject flow, about 30 seconds: go back to **Query**, click **Incident Count (SQL)** and **Submit Query**. In the **SQL Approval** tab, click **Reject**. The page shows "Rejected Result: SQL query was rejected", and the query never touched the database.)*

### Step 10: The ablation results, the core of the project (about 2.5 minutes)

**Click:** the **Evaluation Results** tab. The latest file is preselected: `…_hybrid+rerank.json · profile=hybrid+rerank`.
**Click:** in **Compare with previous (optional)**, choose `20260909T055419Z_naive.json · profile=naive`.

**Point at:** the metric row (Faithfulness 0.87, Ctx Precision 0.73, Ctx Recall 0.86, Ans Relevancy 0.86, Scored/Skipped 288/9) and the caption below it: *"vs previous: faith +0.01 · prec +0.05 · recall +0.03 · ans_rel +0.02"*.

**Say:**
> "This is the measurement behind the demo. I built a golden set of 297 questions. 288 go through the RAG path; the other 9 are SQL or combined data-and-docs questions, which this harness skips. Each question has expected source documents and answer keywords. I scored them with Ragas on four metrics: faithfulness, context precision, context recall and answer relevancy.
>
> Comparing plain dense top-5 against hybrid plus reranking on the same 288 questions, every metric improved. The biggest gain was context precision, up 0.05, from 0.684 to 0.735. That means the right evidence is ranked higher. Per question, it scored higher on 96, lower on 66, and tied on 124. So the improvement is real on average but not uniform."

**Click:** scroll down to **Drill-down**. In **Inspect a specific golden**, type `q-106` and select it (*"How do you create a Deployment with multiple replicas from the start using kubectl?"*).
**Point at:** context precision and context recall both jump from **0.00 to 1.00**. Then open the **Answer** tab: the naive answer is generic steps, while the hybrid-plus-rerank answer gives the actual `--replicas` flag.

**Say:**
> "Both runs retrieved the same three files. The difference is which chunks came out on top. Reranking surfaced the exact chunk with the `--replicas` flag, and the answer got concrete. Ranking matters at the chunk level, not just the document level."

### Step 11: Close with honest limits (about 1 minute)

Optionally show `slides/verdict.png` here.

**Say:**
> "What I can claim: hybrid search plus reranking gave a modest, consistent gain, mostly in ranking. What I can't claim yet: I introduced hybrid and rerank together, so I can't attribute the gain to either one. HyDE, CRAG and self-reflection only have small exploratory runs, not full 288-question runs. And one local model both generated and judged the answers, which risks self-preference bias.
>
> The next step is a clean protocol: all seven profiles on the same 288 questions, a frozen corpus snapshot, latency and cost recorded per question, repeated runs, and an independent judge. The point of the project was to measure rather than assume, and that includes being clear about what the data doesn't show yet. Thank you, I'm happy to take questions."

---

## Part C: optional steps (if you have time or they ask)

### O1: HyDE (about 45 seconds)
Click **Pod Overview** to reset the toggles. Then type *"What stops a misbehaving tenant from using all the CPU on a shared computer?"*, turn on **HyDE** and **Rerank**, set **Search mode** to Hybrid, and click **Submit Query**.

The top three chunks are the Pods doc, Docker's resource-constraints page and `concepts__configuration__manage-resources-containers.html`. The answer explains CPU limits and throttling.

> "HyDE writes a hypothetical answer first and searches with that, which bridges novice wording to documentation vocabulary. Honest caveat: dense search alone also found this page, and in the current code HyDE bypasses hybrid retrieval. So its ablation results are confounded, which I call out in the report."

### O2: CRAG web fallback (about 40 seconds; depends on live web search)
Click the **CRAG** preset, **replace the question** with `Kubernetes 1.34 release new features`, and click **Submit Query**.

The sources become web URLs (kubernetes.io, Wikipedia), and the answer says the details aren't in the context instead of inventing a release date.

> "CRAG grades the retrieved chunks first. Below a 0.7 relevance threshold it falls back to web search. The key behaviour is that it doesn't hallucinate an answer the corpus doesn't have. In the evaluation, CRAG actually lowered faithfulness on its 8 test questions (0.52), because a free metasearch backend returns noisy pages. A technique is only as good as its weakest dependency."

### O3: All features on (about 100-second wait)
Click the **K8s Best Practices (All Features)** preset and **Submit Query**, then talk through `slides/architecture.png` while it runs. The answer about high availability cites the Deployment, Pod lifecycle and scaling docs.

### O4: Swagger
Open http://localhost:8000/docs to show the REST API: `/query`, `/query/sql/execute`, `/auth/*` and `/admin/*`.

---

## Part D: likely questions

- **"Why is confidence always 70%?"** It's a fixed placeholder, not a calibrated probability. I don't present it as one.
- **"Why not use a hosted model like GPT-4?"** Everything runs locally for zero cost and full privacy. The eval judge is configured separately from the app model, so it can be swapped without touching the system under test. In these runs, though, both were the same local model, which is a stated limitation. A stronger independent judge is next.
- **"How noisy is the corpus?"** The default seeding mixes 54 signal documents with 150 sampled distractor pages, about 74% noise by document count. The full local noise set has 863 pages.
- **"Is the SQL gate safe?"** It's a SELECT-prefix and blocked-keyword check plus human approval. A production version should also use a read-only database role and a parsed SQL policy.
- **"What surprised you?"** The fancier techniques weren't automatically better. HyDE and CRAG each had failure modes tied to the model or the search backend. The plain hybrid-plus-rerank combination gave the cleanest win.
