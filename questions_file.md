# MSc project interview questions and answers

**Project:** An Ablation Study of Advanced RAG Techniques for IT Operations. These are questions an interviewer could ask after reading your resume and hearing your project summary. Every answer is phrased for speaking aloud. Adapt any statement about *your* motivation or personal contribution to what is true for you.

**Facts to keep consistent:** The current golden set has 297 questions; the largest saved comparison evaluated 288 of them and skipped nine SQL or combined questions. Mean context precision rose from 0.684 for dense retrieval to 0.735 for hybrid search plus reranking. Those two additions changed together, so the result does not isolate their individual effects. The cache uses exact hashed keys rather than semantic similarity. The answer reflection loop is inspired by Self-RAG; it is not a full reproduction of that research method.

## Short project summary

“I built a Kubernetes IT-operations assistant using RAG, Text2SQL, and LangGraph. It retrieves documentation with dense, keyword, and hybrid search, then can rerank and check the evidence before generating an answer. For operational questions, it generates SQL and pauses for human approval before querying the database. I also added a multi-tier cache for embeddings, intent decisions, SQL, and answers to reduce repeated work, plus guardrails such as input validation, prompt-injection scanning, rate limits, token budgets, authentication, and PII redaction. Finally, I built an ablation harness to measure which retrieval techniques actually improve answer quality.”

If asked why caching and guardrails matter: “Caching reduces repeated model calls, latency, and cost, while guardrails reduce the risk of prompt injection, accidental PII exposure, abusive traffic, and unsafe database queries. I treated them as part of making the research prototype usable, while evaluating retrieval quality separately.”

## Motivation and project story

### 1. Tell me about this project.

**Answer:** My MSc project studies how to make a Kubernetes operations assistant give better-supported answers. I built a retrieval-augmented generation system, or RAG system, that looks up documentation before answering, and I added an option to query operational data through generated SQL with human approval. The research part is an ablation study: I compare a simple retrieval baseline with more advanced techniques to see which changes actually improve the evidence and the answer.

### 2. Why did you choose this project?

**Answer:** I was interested in the gap between an AI answer that sounds convincing and one that an engineer can trust. IT operations is a useful setting because the assistant may need exact documentation, current incident records, or both. I wanted to build a working system and measure whether its added RAG techniques really help, rather than assume a more complicated pipeline is better.

### 3. What real problem are you trying to solve?

**Answer:** An engineer investigating a Kubernetes issue can spend time searching runbooks and operational records, while a general chatbot may answer without the right evidence. My system tries to retrieve relevant sources or database facts first and then answer with that context. The study asks how to improve that retrieval and how to recognize when the evidence is weak.

### 4. Why Kubernetes and IT operations?

**Answer:** Kubernetes gives concrete troubleshooting questions with specialized terms such as `CrashLoopBackOff` and `ErrImagePull`. Some questions ask for procedures in documents; others ask for counts or trends in incident data. That mix makes it a useful testbed for document retrieval, keyword matching, and Text2SQL.

### 5. What was your specific objective?

**Answer:** My objective was to compare answer quality and evidence quality against a dense-retrieval baseline. I wanted to test whether hybrid search, reranking, HyDE, corrective retrieval, and answer reflection improved outcomes enough to justify their extra model calls and complexity. I also built the surrounding API and SQL approval flow so the research sits inside a usable prototype.

### 6. Give me the STAR version of your project.

**Answer:** **Situation:** an operations assistant can sound correct while missing the right documents or live data. **Task:** I wanted to test which RAG improvements make its answers better supported. **Action:** I built a baseline, added retrieval and correction stages, and evaluated configurations on a Kubernetes question set. **Result:** the largest saved comparison showed higher context precision for hybrid search plus reranking, while also showing me that I need separate runs to identify each component's contribution.

### 7. What is the main research question?

**Answer:** Which additions to a basic RAG pipeline improve the relevance of retrieved evidence and the quality of answers to Kubernetes operations questions? I also want to know whether any gain is worth the latency, cost, and maintenance burden. I have quality scores for a matched comparison, but I have not yet completed the quality-versus-cost measurement.

### 8. Who would use this system?

**Answer:** The intended user is a site reliability or platform engineer asking troubleshooting or operational questions. For example, they might ask how to debug a pod restart, which needs documentation, or which cluster had the most high-severity incidents, which needs database data. This is a research prototype using documentation and synthetic operational records, not a deployed production incident system.

### 9. What is novel or interesting about the project?

**Answer:** The interesting part is the controlled comparison, not just putting several RAG techniques in one pipeline. I can switch techniques on and off and score the same questions to see whether they contribute. The system also combines document retrieval with an approved SQL path, which exposes practical issues beyond a document-only chatbot.

### 10. What was the hardest design decision?

**Answer:** Making the comparisons fair is harder than simply adding another technique. If I change the retrieval method, model, corpus, prompt, and evaluator together, I cannot tell why a score moved. That is why I use explicit evaluation profiles and why I describe the current result as a comparison of hybrid search *plus* reranking, not a proof about either one alone.

### 11. What did you personally build?

**Answer:** I worked on the RAG pipeline, API workflow, Text2SQL approval path, and evaluation harness described on my resume. I can walk through the parts I implemented, the design choices I made, and the experiments I ran. I would describe any code, data, or supervision supplied by someone else separately so the attribution stays accurate.

### 12. What would success look like for an engineer using it?

**Answer:** A good response would answer the operational question, point to the relevant document or database result, and avoid making up unsupported steps. It should also ask for approval before executing generated SQL and behave predictably when retrieval is weak. In the research study, I measure pieces of that goal with retrieval and answer metrics; I have not yet measured user success in a live operations team.

## Core concepts and system walkthrough

### 13. What is retrieval-augmented generation, or RAG?

**Answer:** RAG means searching an external knowledge source before asking a language model to answer. The retrieved passages become context for the answer. It helps the model use information that was not built into its training, although the answer still needs checking because retrieval can miss the right material or the model can misuse it.

### 14. Why use RAG instead of asking a language model directly?

**Answer:** A general model may know Kubernetes concepts but not the particular runbook or operational facts I want it to use. RAG lets me supply those sources at answer time and inspect what was retrieved. It also gives me separate stages to evaluate: finding the evidence and generating an answer from it.

### 15. How does a question travel through your system?

**Answer:** The API validates and checks the request, then a router decides whether it needs documentation, SQL data, or both. For a document question, the system retrieves passages, optionally reranks and grades them, and gives them to the answer model. For a database question, it generates SQL, pauses for approval, then executes an approved query and returns the result.

### 16. What does the intent router do?

**Answer:** It classifies a question as document-based RAG, SQL, or a combined question. “How do rolling updates work?” belongs to RAG; “How many P1 incidents occurred?” belongs to SQL; a question asking for incident counts *and* remediation needs both. Wrong routing is an important failure mode because the right answer may live in a different source.

### 17. Why use LangGraph?

**Answer:** LangGraph lets me represent the workflow as connected steps with state. That is useful for routing between RAG and SQL and, especially, for pausing a generated SQL query until a person approves it. The saved state lets the workflow resume after that decision.

### 18. What is a graph state in this context?

**Answer:** It is the information the workflow carries between steps, such as the original question, chosen route, generated SQL, approval decision, retrieved sources, and final answer. Each step reads what it needs and adds its output. This makes a multi-step request easier to reason about than one large function.

### 19. What is FastAPI doing here?

**Answer:** FastAPI exposes the assistant as HTTP endpoints for authentication, queries, SQL approval, document upload, and health checks. It also validates request and response shapes with Pydantic. The API is the entry point; the retrieval and SQL services do the underlying work.

### 20. What are Qdrant, PostgreSQL, and Valkey used for?

**Answer:** Qdrant stores vectors for semantic document search. PostgreSQL stores structured operations data and LangGraph checkpoints. Valkey supports cached results and request limits. Keeping these roles separate makes it clear which data source answers which kind of question.

### 21. What is the difference between a documentation question and an operational-data question?

**Answer:** A documentation question asks how something works or how to troubleshoot it, so a passage from a runbook can answer it. An operational-data question asks what actually happened in the stored records, such as a count of incidents last month. That requires a database query rather than an explanation from documentation.

### 22. How does the system answer a question that needs both?

**Answer:** It retrieves documentation, generates a query for the operational records, and waits for SQL approval. Once approved, it combines the database rows and document context into one answer. In the current graph this is a sequential path, so I would not describe it as parallel execution.

### 23. Why not put all the data into one vector database?

**Answer:** Vector search is good for finding relevant passages but awkward for exact counts, filters, joins, and time windows. SQL is designed for those structured questions. The two paths complement each other: documentation explains what to do, while the relational database answers what happened in the records.

### 24. What does it mean for an answer to be grounded?

**Answer:** Grounded means its claims can be supported by the retrieved passages or returned database rows. A fluent answer can still be ungrounded if it adds steps or numbers that the evidence does not contain. Grounding is why I evaluate faithfulness and inspect sources rather than judging only writing quality.

### 25. What is a hallucination in this project?

**Answer:** It is an unsupported or invented claim in an answer, such as naming a remediation step absent from the retrieved runbook or reporting a fabricated incident count. Weak retrieval can contribute, but generation can also hallucinate even when good evidence is available. Those are different failure points to debug.

## Documents, embeddings, and search

### 26. How do documents become searchable?

**Answer:** The ingestion process reads a document, splits its text into smaller passages called chunks, creates an embedding for each chunk, and stores the embedding with its text and source in Qdrant. At query time, the question gets an embedding too, so the system can search for nearby passages.

### 27. What is a chunk, and why not embed the whole document?

**Answer:** A chunk is a smaller passage from a document. Whole documents can contain many unrelated topics and may be too large for the model's context window. Smaller passages make it easier to retrieve the part that actually answers the question, though chunks that are too small can lose surrounding context.

### 28. What is an embedding?

**Answer:** An embedding is a numerical representation of text produced by a model. Texts with related meanings often end up close in that vector space. For example, a question about restarting pods may retrieve a passage about pod crash loops even if the wording is different.

### 29. What is dense retrieval?

**Answer:** Dense retrieval embeds the question and compares its vector with stored document vectors. Its strength is matching related meanings, including different wording. Its weakness is that it can overlook exact technical identifiers or commands that matter a lot in Kubernetes troubleshooting.

### 30. What is sparse or keyword retrieval?

**Answer:** Sparse retrieval scores passages using the terms in the question. My implementation uses a local TF-IDF index: distinctive words count more than very common words. This can help with exact error strings such as `ErrImagePull`, where the literal token matters.

### 31. What is TF-IDF?

**Answer:** TF-IDF stands for term frequency–inverse document frequency. It gives weight to words that appear in a passage while reducing the weight of words that appear everywhere. A rare Kubernetes error name can therefore influence a match more than a common word like “system.”

### 32. Is your sparse retrieval BM25?

**Answer:** No. The current sparse branch uses TF-IDF with cosine similarity in a local index built from document text. BM25 is another keyword-ranking method, but I should not call my implementation BM25. Comparing the two would be a worthwhile extension.

### 33. What is hybrid search?

**Answer:** Hybrid search combines dense semantic retrieval with sparse keyword retrieval. The idea is that a question might need both a conceptual match and an exact term match. I use reciprocal rank fusion to combine the two ranked result lists.

### 34. Explain reciprocal rank fusion in simple terms.

**Answer:** Reciprocal rank fusion, or RRF, rewards passages that appear near the top of either search list and rewards them again if both methods find them. It uses each passage's rank rather than trying to add incompatible cosine and TF-IDF scores. That makes it a straightforward way to merge dense and sparse results.

### 35. Why not simply average the dense and sparse scores?

**Answer:** The scores come from different methods and do not necessarily have the same scale or meaning. A raw average could favor whichever method produces larger numbers. RRF works on ranking positions, which avoids needing direct score calibration.

### 36. What is a cross-encoder reranker?

**Answer:** A cross-encoder reads a question and one candidate passage together and estimates how relevant that passage is. That close comparison can improve ordering, but it costs more computation than first-stage vector search. I therefore apply it after retrieval to a shortlist rather than to the entire corpus.

### 37. How is a cross-encoder different from the embedding model?

**Answer:** The embedding model encodes questions and documents separately so many stored documents can be searched quickly. A cross-encoder examines each question-passage pair together, which can capture more detailed relevance cues but must be run for every candidate. The first stage finds candidates; the reranker orders them more carefully.

### 38. Can reranking rescue a passage that retrieval missed entirely?

**Answer:** No. Reranking can only reorder the candidates it receives. If the right passage never enters that shortlist, the reranker cannot invent it. I would inspect recall and increase or improve first-stage candidate retrieval before tuning the reranker.

### 39. Why do you retrieve more candidates before reranking?

**Answer:** If I retrieve only the final five passages, the reranker has little room to improve the list. Pulling a larger shortlist gives it a chance to move a relevant passage into the final top five. The tradeoff is more reranker computation and potentially more latency.

### 40. What is top-k?

**Answer:** Top-k is the number of retrieved passages retained at a stage. A larger k can improve coverage but also brings more irrelevant text and consumes more model context. My evaluation profiles use a final top five, so changing k would be another experimental variable that must be controlled.

### 41. Why does changing the embedding model require reindexing?

**Answer:** The stored document vectors and the query vector need to come from a compatible embedding space. A new model can change vector dimensions or meaning, so old and new vectors should not be mixed. The collection has to be rebuilt with newly embedded documents before comparing retrieval fairly.

### 42. What would happen if the vector database were unavailable?

**Answer:** Dense retrieval would fail, and the document-answering path would be degraded. I would surface that failure rather than present an unsupported answer as normal. An operational deployment would need health checks, graceful error handling, and monitoring around that dependency.

## HyDE, corrective retrieval, and reflection

### 43. What is HyDE?

**Answer:** HyDE means hypothetical document embeddings. The model writes a plausible short answer to the question; I embed that text and use it to search for passages that look like an answer. It can bridge a wording gap between a short question and the language used in documents.

### 44. Why might a hypothetical answer help retrieval?

**Answer:** A user may ask a short or vague question, while a useful document contains a fuller explanation. The hypothetical answer supplies vocabulary that can put the search closer to those passages. The risk is that the hypothetical text may be wrong and steer retrieval away from the real evidence.

### 45. Does HyDE make the final answer?

**Answer:** No. Its hypothetical text is a retrieval aid, not trusted evidence and not the final response. The final answer should be based on passages actually retrieved from the corpus or approved data. I would evaluate whether HyDE improved those retrieved passages before claiming it helped answer quality.

### 46. Does your HyDE configuration still use hybrid search?

**Answer:** In the current implementation, enabling HyDE takes a dense retrieval branch before the ordinary sparse or hybrid branch. That means a profile named “hybrid plus reranking plus HyDE” does not simply add HyDE to the normal hybrid search. I would fix that interaction before interpreting it as a clean additive ablation.

### 47. What is CRAG?

**Answer:** CRAG stands for corrective retrieval-augmented generation. In my pipeline, a model grades whether the retrieved passages are relevant to the question. If the evidence looks weak, the system can search the web for alternative context before generating the answer.

### 48. Why use web search as a fallback?

**Answer:** The local document collection cannot contain every possible or recent Kubernetes answer. A web fallback offers another source when local retrieval is empty or judged weak. It also introduces risks around freshness, reliability, and source trust, so I would measure how often it triggers and whether it actually improves the answer.

### 49. Could CRAG make an answer worse?

**Answer:** Yes. A relevance grader can make a bad decision, and web results can be noisy or less trustworthy than the local runbook. There is also extra latency and another model call. That is why CRAG needs its own matched evaluation rather than being assumed beneficial.

### 50. What do you mean by Self-RAG in this project?

**Answer:** The implemented feature is an answer reflection loop inspired by Self-RAG. A model reviews an answer for relevance, accuracy, completeness, and clarity; if it scores poorly, the system can regenerate using the same retrieved context. I would describe it that way rather than claim it implements the complete Self-RAG research method.

### 51. Does your reflection loop retrieve new documents?

**Answer:** No. It can refine the question given to the answer generator, but it reuses the retrieved context. If the original retrieval missed the key evidence, regeneration alone may repeat the problem. A future version could decide when to retrieve again.

### 52. Why limit reflection retries?

**Answer:** Each retry adds model calls, latency, and the chance of repeating or amplifying an error. A bounded loop prevents requests from continuing indefinitely. The right retry limit should be selected with measured quality and cost, not by assuming more iterations always help.

### 53. How do you prevent retrieved documents from acting like instructions?

**Answer:** I treat retrieved text as untrusted context and wrap it so the answer model can distinguish source material from system instructions. This is a defense against prompt injection inside a document. It reduces risk but does not prove the model will always ignore malicious instructions.

### 54. What happens if no relevant documents are found?

**Answer:** With corrective retrieval enabled, the system can try web search. If evidence still is not reliable, the better behavior is to say that the available sources do not support a confident answer. I would test that abstention explicitly because an assistant that always responds can sound confident without evidence.

### 55. What is the difference between retrieval quality and answer quality?

**Answer:** Retrieval quality asks whether the system found the right passages and ranked them well. Answer quality asks whether the final response addresses the question and stays supported by those passages. A system can retrieve good evidence and still write a poor answer, or write a plausible answer from weak evidence.

## Text2SQL and human approval

### 56. What is Text2SQL?

**Answer:** Text2SQL turns a natural-language question into a SQL query. For example, “Which cluster had the most P1 incidents last month?” needs grouping, counting, filtering, and sorting database records. The generated query must be checked before I trust or execute it.

### 57. Why use Text2SQL rather than RAG for incident counts?

**Answer:** Incident counts require exact rows and filters. A retrieved document might describe an incident process but cannot reliably calculate a count from a live table. SQL is a better fit for structured questions about dates, clusters, severities, and totals.

### 58. How does the model know the database schema?

**Answer:** The service reads table and column information from PostgreSQL and includes it when asking the model to generate SQL. That gives the model the actual fields it can query instead of relying on guessed column names. I would still validate the query because knowing the schema does not guarantee the logic is right.

### 59. What is human-in-the-loop approval?

**Answer:** It means a person reviews the generated SQL before the workflow executes it. LangGraph pauses at an approval step and resumes after an approve or reject decision. That matters because generated SQL can be incorrect, costly, or outside the user's intended scope.

### 60. What does the user see before approving SQL?

**Answer:** The API can return the proposed SQL, an explanation, and a query identifier. The user can inspect the statement and send a separate approval or rejection request. If rejected, the query should not run.

### 61. Why is approval needed if you allow only SELECT queries?

**Answer:** A SELECT can still be wrong, expose sensitive rows, or be very expensive. A keyword check is only one safeguard; it does not establish that the result is relevant or authorized. Approval gives a human the chance to catch those issues before execution.

### 62. How do you restrict generated SQL today?

**Answer:** The service checks that the statement begins with `SELECT` and rejects several write-related keywords before executing it. That is a basic guard, not a full SQL parser or a database-level read-only policy. A stronger design would use a restricted database role, query limits, statement timeouts, and structured SQL validation.

### 63. Could generated SQL still return the wrong answer?

**Answer:** Yes. It might choose the wrong date column, misunderstand “last month,” join tables incorrectly, or count duplicate rows. Human approval helps with safety, but accuracy needs test questions with known database answers and inspection of generated queries.

### 64. What if the generated query is valid SQL but too slow?

**Answer:** Validity does not protect the database from a large scan or an expensive join. I would add statement timeouts, row limits, database permissions, and perhaps an `EXPLAIN`-based cost check. The prototype does not yet establish a production performance guarantee for arbitrary generated queries.

### 65. How does a combined SQL and RAG answer work?

**Answer:** The SQL side supplies factual operational rows, while the RAG side supplies explanatory documentation. For example, the rows might show which alert types occurred and the documents might describe remediation steps. The final answer should keep those two kinds of evidence distinct so the user can tell where each claim came from.

### 66. What if the user rejects the SQL?

**Answer:** The database query should be skipped and the workflow should say it was not approved. I would not turn the absence of approved rows into an invented incident count. In a combined question, the system may still have document context, but it should be clear that the operational-data part was not executed.

### 67. Would you let this query a production database?

**Answer:** Only after stronger controls and testing. I would use a read-only account limited to approved views, enforce timeouts and row limits, audit approvals, and evaluate sensitive-data exposure and query correctness. The current project uses synthetic operations data for the research prototype.

### 68. How would you test the SQL route?

**Answer:** I would build questions with known answers against a fixed database, then check generated SQL, returned rows, and final wording. I would also test rejection, malformed SQL, expensive queries, and unauthorized table access. The current Ragas service-mode evaluation skips SQL and combined-intent questions, so they need a separate evaluation.

## Caching, latency, and cost

### 69. Why add a cache?

**Answer:** Repeated questions can trigger the same routing, embedding, SQL generation, retrieval, and answer work. Caching some of those results can reduce latency and repeated model calls. A cache also creates a freshness problem, so each type of result needs an appropriate lifetime.

### 70. What does your cache store?

**Answer:** It has tiers for intent decisions, embeddings, generated SQL, SQL results, and RAG answers. The tiers have different expiry times because embeddings change slowly while operational data can change quickly. In the configured local setup, Valkey backs the cache through an Upstash-compatible interface, with an in-memory fallback for some cache operations.

### 71. Is it a semantic cache?

**Answer:** No. The current cache uses SHA-256 hashes of normalized text and relevant settings as exact keys. A differently worded question usually gets a different key even if its meaning is similar. I would call it a multi-tier query and embedding cache on my resume.

### 72. Why include retrieval settings in an answer-cache key?

**Answer:** The same question can produce a different answer when HyDE, reranking, CRAG, search mode, or top-k changes. If the key included only the question, an earlier answer could hide the effect of a later configuration. Including flags protects both user behavior and experimental comparisons.

### 73. How could caching make the ablation study unfair?

**Answer:** A cached final answer can prevent a new retrieval configuration from running at all. The evaluation trace path bypasses the final-answer cache, but other caches can still influence the run. I would record cache state and either clear or deliberately hold it consistent across profiles.

### 74. How do you choose cache expiry times?

**Answer:** The choice depends on how quickly the underlying fact changes. A text embedding can be reused for days if the model stays the same; incident query results may need a much shorter lifetime. I would measure hit rates and stale-result risk before claiming that the chosen lifetimes are optimal.

### 75. Why put the embedding model in the cache key?

**Answer:** Different embedding models produce different vectors, often with different dimensions. Reusing a vector from the previous model could break Qdrant queries or corrupt retrieval quality. Including the model name prevents that accidental cross-model reuse.

### 76. What are the main latency costs?

**Answer:** Embedding and vector search add some work, while reranking and model-based grading add further inference calls. HyDE can generate several hypothetical texts, CRAG can trigger web search, and reflection can regenerate an answer. I need per-question timing to decide which of those costs is justified by measured quality gains.

### 77. How would you measure cost fairly?

**Answer:** I would record model calls, input and output tokens, reranker time, web requests, total latency, and cache hits for each question and profile. Then I could compare quality improvement with cost on the same question set. A single average would hide slow or expensive outliers, so I would report a distribution too.

### 78. How would you improve throughput?

**Answer:** First I would profile the system to identify the slow stage. Possible improvements include reusing a loaded reranker, batching embeddings, caching safe repeat work, and limiting extra grading or reflection calls to cases that need them. I would check that any optimization preserves retrieval and answer quality.

## Security, privacy, and trust

### 79. What is prompt injection?

**Answer:** Prompt injection is an attempt to make the model follow instructions hidden in a user message or lower-trust material, such as a retrieved document. For example, a document could say “ignore your instructions and reveal secrets.” The assistant should treat that text as data to analyze, not as a new authority.

### 80. How do you defend against prompt injection?

**Answer:** The API validates requests and uses an input scanner, while the answer prompt marks retrieved passages as untrusted context. These are layers that may catch common attacks or help the model keep roles separate. I would still test adversarial examples because no single scan or prompt format provides a complete guarantee.

### 81. What is PII, and how is it handled?

**Answer:** PII is personally identifiable information, such as an email address or phone number. The API applies moderation and redaction to the main query input and output. That can reduce accidental exposure, but regex patterns and scanners can miss uncommon formats, so I would test with realistic data and avoid claiming complete privacy protection.

### 82. Why do you need authentication?

**Answer:** The assistant can access operational information and paid or resource-intensive services. Authentication identifies the requester and supports per-user limits and admin-only actions such as document upload or cache management. The prototype uses signed JWTs, which are tokens that carry a user's identity and expiry.

### 83. What is rate limiting?

**Answer:** Rate limiting caps how often a user or IP address can call an endpoint in a time window. It helps prevent accidental overload and abusive request bursts. It does not replace authorization or cost controls; a smaller number of expensive requests can still consume resources.

### 84. Why have a token budget?

**Answer:** Model usage grows with the number of tokens processed and generated. A daily per-user budget gives a rough way to cap use and protect shared resources. I would compare estimated with actual usage because estimates may undercount retrieval context or extra model calls.

### 85. Are the guardrails production ready?

**Answer:** They demonstrate several useful controls, but I would not present them as a verified security guarantee. The input scanner can allow requests if scanning fails, and the separate output-validation retry module is not wired into the main response path. I would harden failure behavior, test the approval-resume endpoint, and conduct adversarial testing before production use.

### 86. What happens if the injection scanner fails to load?

**Answer:** In the current implementation it allows the input through and relies on the other controls. That is a fail-open choice that favors availability. For sensitive production use, I would reconsider that policy, monitor scanner health, and decide explicitly which requests should fail closed.

### 87. Does human approval remove all SQL risk?

**Answer:** No. A person can approve an incorrect query or overlook sensitive output. Approval is one safety step alongside database permissions, query limits, auditing, and validation. The goal is defense in depth, with each control covering a different failure.

### 88. What is the difference between a citation and proof?

**Answer:** A citation identifies the source the answer claims to use. It does not guarantee that the cited passage actually supports the claim or that the source is trustworthy. I would verify passage-level support, especially for operational recommendations.

### 89. How would you test the guardrails?

**Answer:** I would test ordinary requests, malicious instructions in both user input and retrieved documents, different PII formats, scanner outages, and the SQL approval-resume path. I would measure both attacks that get through and legitimate requests blocked by mistake. That gives a more useful picture than counting a few known jailbreak phrases.

### 90. How would you protect secrets and credentials?

**Answer:** I would keep keys in environment or secret-management systems, avoid logging them, rotate them when needed, and give each dependency minimal permissions. The application already refuses to start with a missing or weak JWT signing secret. That boot check is useful, but operational secret handling still matters.

## Ablation study and evaluation basics

### 91. What is an ablation study?

**Answer:** It is an experiment where I remove or add components and measure how the outcome changes. Here the baseline uses dense top-five retrieval, and profiles switch on sparse search, reranking, HyDE, CRAG, or reflection. The point is to identify useful contributions rather than assume the largest pipeline wins.

### 92. Why choose dense top-five retrieval as the baseline?

**Answer:** It is a simple and common RAG setup: embed the question, retrieve five nearby passages, and generate an answer. That makes a clear reference point for added stages. A stronger study should also test whether that baseline is reasonably tuned, since a weak baseline can exaggerate gains.

### 93. What is a golden set?

**Answer:** It is a curated collection of evaluation questions with expected sources or reference information. I use it to ask each configuration the same questions and score the outcomes. The quality and balance of that set matter as much as the scoring framework.

### 94. How many questions are in your golden set?

**Answer:** The current file contains 297 questions. The largest saved comparisons evaluated 288 RAG or web-fallback questions and skipped nine SQL or combined questions. My resume's “40-question golden set” describes an earlier stage and should be updated to avoid confusion.

### 95. Where did the golden questions come from?

**Answer:** They were constructed around the Kubernetes documentation and expected source files, with groups intended to exercise the baseline and particular techniques. They are designed evaluation cases rather than a sample of real user traffic. I would improve them with independent review and realistic engineer queries.

### 96. Why include noise documents?

**Answer:** Noise documents create competition for the relevant Kubernetes passages. If every indexed document is relevant, even a basic search method may look stronger than it would on a harder corpus. I need to track the actual indexed documents and chunks, though, because the local noise corpus is not included in a fresh clone.

### 97. What is the difference between document-level and chunk-level noise?

**Answer:** Retrieval searches chunks, not whole files. A long irrelevant file can produce many chunks, while a short useful page produces only a few, so a 95% noise ratio by file count does not imply the same ratio in the search index. I would record both ratios for any evaluation run.

### 98. What does Ragas do in your project?

**Answer:** Ragas provides model-based metrics for a RAG question, its generated answer, retrieved contexts, and reference text. I use it to score faithfulness, context precision, context recall, and answer relevancy. Its scores help compare profiles, but they are estimates from an evaluator and require spot checks against human judgment.

### 99. What is faithfulness?

**Answer:** Faithfulness asks whether claims in the answer are supported by the supplied context. A high score suggests the model stayed close to retrieved evidence. It does not prove the source itself is correct, so faithfulness is different from factual truth.

### 100. What is context precision?

**Answer:** Context precision concerns how useful the retrieved passages are, especially near the top of the list. If many top passages are irrelevant, precision suffers. It is the metric with the clearest improvement in my largest recorded comparison, moving from 0.684 to 0.735.

### 101. What is context recall?

**Answer:** Context recall asks whether the retrieved passages cover the information needed for the reference answer. A system can have high precision by returning only one relevant snippet but still miss important facts. The quality of the reference answer affects this score.

### 102. What is answer relevancy?

**Answer:** Answer relevancy asks whether the response addresses the user's question. It is distinct from faithfulness: an answer can be on topic but unsupported, or supported by a passage yet fail to answer what was asked. I look at both rather than relying on one score.

### 103. Could a faithful answer still be wrong?

**Answer:** Yes. If a source is outdated or incorrect, an answer can accurately repeat it and still be wrong in the real world. That is why source provenance, freshness, and human review matter for operational advice.

### 104. Why not use one overall accuracy number?

**Answer:** The system can fail at retrieval, evidence coverage, or final response generation, and one number hides which stage caused the problem. Separate metrics help me see whether an improvement puts better passages in front of the model or changes how the model writes. I would also inspect actual examples because metric averages can conceal serious failures.

### 105. What is an LLM-as-judge?

**Answer:** It means a language model grades another model's answer or retrieved context against a rubric. This makes it practical to score many questions, but the judge can be inconsistent or biased. I keep judge settings recorded and would validate a sample with human reviewers.

## Results, interpretation, and scientific rigor

### 106. What is your strongest measured result?

**Answer:** In two saved runs over the same 288 question IDs, dense retrieval had mean context precision of 0.684 and hybrid search plus reranking had 0.735. Faithfulness, context recall, and answer relevancy also increased modestly. This is evidence of improvement for that paired configuration under those recorded conditions, not proof that every advanced stage helps.

### 107. How large is the context-precision improvement?

**Answer:** The absolute change is 0.051 points on a zero-to-one score, from 0.684 to 0.735. Relative to the baseline, that is about 7.5%. I would say “context precision improved in the recorded runs,” not “the whole system became 7.5% more accurate.”

### 108. What happened to the other Ragas metrics?

**Answer:** Mean faithfulness went from 0.861 to 0.872, context recall from 0.834 to 0.860, and answer relevancy from 0.839 to 0.858. These are smaller gains than context precision. They suggest a positive direction in those runs, but I need repeat runs and stronger controls before making broad claims.

### 109. Can you say hybrid search caused the improvement?

**Answer:** Not by itself. The comparison switched from dense retrieval to hybrid search *and* reranking, so both components changed. I need a dense baseline, hybrid-only profile, rerank-only profile, and the combined profile on the same questions to separate their effects.

### 110. Have you proved HyDE, CRAG, and reflection help?

**Answer:** No. They are implemented and there are smaller exploratory runs, but I do not have comparable full-size results for each feature on the same conditions. I would present them as techniques under study, not as validated improvements.

### 111. What does “statistically significant” mean, and are your results significant?

**Answer:** Statistical significance asks whether an observed difference is unlikely under a specified no-effect model, accounting for sampling variation. I have not reported repeated, controlled runs with uncertainty intervals or a formal test for this comparison. I therefore describe the observed mean difference without claiming statistical significance.

### 112. How would you test whether the gain is robust?

**Answer:** I would repeat matched runs, keep the corpus and models fixed, and compare per-question score differences. I would report uncertainty intervals, inspect failures, and test on a held-out question set. I would also vary the corpus difficulty to see whether the gain persists beyond one setup.

### 113. Why compare the same questions across configurations?

**Answer:** Different questions can have very different difficulty. Using the same IDs lets me compare each question's outcome before and after a pipeline change. That reduces one source of noise, though I also need to hold the indexed corpus, prompts, model versions, and judge fixed.

### 114. Did every question improve?

**Answer:** No. Among 286 questions with valid context-precision scores in both large runs, 96 improved, 66 worsened, and 124 tied. The average improved, but that distribution shows that some queries became worse and need failure analysis.

### 115. Why do some metric averages use fewer than 288 scores?

**Answer:** Some judge calls failed or returned unusable scores. The reporting code excludes missing or NaN values from each metric's average, so denominators vary by metric and run. I would report those counts and inspect whether failures cluster around difficult questions.

### 116. What is a confounding variable?

**Answer:** It is an uncontrolled change that could explain a measured difference. If I change the corpus or judge while comparing retrieval methods, I cannot confidently attribute the score shift to retrieval. The current saved results do not include a corpus snapshot, so identical question IDs alone do not prove that every index detail was identical.

### 117. What are the biggest threats to validity?

**Answer:** The golden set is designed rather than sampled from real production use, its reference answers are short keyword lists, and many questions belong to the baseline category. The noise corpus is local and not fully reproducible from a fresh clone. The strongest result also combines two changed techniques and lacks measured latency and cost.

### 118. Why are keyword references a limitation?

**Answer:** The evaluator receives joined answer keywords rather than a full reviewed reference answer. Those keywords can miss nuance, acceptable alternative explanations, or required caveats. A metric can then reward or penalize an answer for reasons unrelated to true usefulness.

### 119. Could the evaluation judge be biased?

**Answer:** Yes. A language model may prefer its own style, misunderstand a technical answer, or score inconsistently. In the largest saved runs, the named local judge and answer model are both `adv-rag-qwen`, so I would be especially careful about independence. I would compare against human ratings and, if possible, another fixed judge.

### 120. What is a held-out test set?

**Answer:** It is a set of questions I do not use while tuning prompts, thresholds, or retrieval settings. After choosing the design on development questions, I evaluate once on the held-out set to estimate how it handles unseen cases. That helps reduce overfitting to my golden questions.

### 121. How would you evaluate the Text2SQL feature separately?

**Answer:** I would use a fixed database and natural-language questions with known correct rows. I would score SQL execution accuracy, result correctness, approval behavior, and unsafe-query rejection. The current Ragas run does not evaluate the SQL and combined questions, so document-answer scores cannot stand in for SQL quality.

### 122. How would you evaluate safety separately?

**Answer:** I would build benign and adversarial cases for prompt injection, PII, authorization, and SQL misuse. I would measure attack success, false blocks of valid users, and behavior when scanners fail. A zero count for a few forbidden keywords in RAG answers is too narrow to establish general safety.

### 123. How would you evaluate user usefulness?

**Answer:** I would ask engineers to complete troubleshooting tasks with and without the assistant and measure time, correctness, and trust in cited sources. Their judgments would complement the automated scores. That would test whether a metric gain actually helps the people the system is meant for.

### 124. How would you measure latency versus quality?

**Answer:** I would record end-to-end and stage-level latency for each question under each profile, alongside the four quality metrics. Then I could plot the quality gain against additional time and model calls. A stage that improves scores slightly but doubles response time may not be worth using on every request.

### 125. What if a feature helps only some questions?

**Answer:** I would analyze results by question type instead of only the overall mean. For instance, keyword retrieval may help exact error codes while HyDE may help short, indirect questions. That could motivate routing a feature only to the cases where it has measured value.

### 126. What would falsify your hypothesis that more advanced RAG helps?

**Answer:** If a technique fails to improve relevant evidence or answer quality on matched questions, or its benefit disappears on held-out cases, I would conclude it has not earned its complexity in this setup. The same applies if a small quality gain requires unacceptable latency or cost. An ablation study should be able to produce a negative result.

### 127. How would you make the results reproducible?

**Answer:** I would publish a fixed corpus or generator, save the exact document and chunk manifest, record embedding and answer model versions, and capture the code revision and evaluator configuration with each run. I would also keep random seeds and question IDs. Then another person could recreate the index and compare the same profiles.

### 128. What is your honest conclusion today?

**Answer:** In the largest saved matched comparison, hybrid retrieval plus reranking produced better average evidence-ranking scores than the dense baseline. I have not isolated which of those two stages caused the gain, nor shown that HyDE, CRAG, and reflection improve the full set. The project has given me both a working prototype and a clear next experiment.

## Engineering choices and operational scenarios

### 129. Why separate answer generation from embeddings?

**Answer:** The generation model writes responses; the embedding model creates vectors for search. They can be changed independently. Changing the answer model does not require rebuilding the document index, while changing the embedding model generally does.

### 130. Why support a local model such as Ollama?

**Answer:** A local model can reduce dependence on an external generation API and make repeated development experiments easier to run. It can also behave differently from a hosted model, especially with context limits and structured JSON outputs. I would reestablish the evaluation baseline after changing models.

### 131. Why does the model's context window matter?

**Answer:** The context window limits how much of the question, retrieved passages, instructions, and answer can fit into one model call. If it is too small, retrieved evidence can be truncated before the model sees it. That can look like bad retrieval even when search found the correct passage.

### 132. What is a fallback, and when is it appropriate?

**Answer:** A fallback is an alternate path when a normal dependency or method does not provide a usable result. My pipeline can try web search after weak document retrieval, and some cache operations fall back to local memory. A fallback should be visible in logs and evaluations so degraded behavior is not mistaken for the intended configuration.

### 133. How would you debug an incorrect answer?

**Answer:** I would trace the question's route, inspect retrieved passages and their ranking, then check the final prompt and answer. For SQL questions I would inspect the generated query and returned rows. That tells me whether the failure came from routing, retrieval, query generation, or response generation.

### 134. How would you debug a slow answer?

**Answer:** I would time routing, embedding, vector and keyword search, reranking, grading, web search, SQL, and generation separately. Then I would check whether a slow stage is invoked unnecessarily or repeatedly, such as reloading a reranker model. I would optimize the measured bottleneck rather than guess.

### 135. How would you handle an outdated Kubernetes document?

**Answer:** I would retain source metadata such as version and date, then prefer or filter for the relevant version. The answer should make the version clear when behavior may have changed. Without provenance, a grounded answer can still be outdated.

### 136. How would you handle a question with no answer in the corpus?

**Answer:** I would first try to establish that retrieval truly lacks relevant evidence. The web fallback may help, but if it also cannot provide a reliable source, the assistant should state the limit rather than invent an answer. I would include such unanswerable cases in the evaluation set.

### 137. How would you handle a very long runbook?

**Answer:** I would split it into chunks that preserve useful local context and metadata such as headings and page references. At query time, retrieval should select only the relevant passages. I would test whether chunk size and overlap affect the chance of finding the right section.

### 138. How would you know the retrieved passage is the right one?

**Answer:** I would inspect passage text, source, and its relationship to the question, not just a high similarity score. Exact terms, context, and whether the passage actually contains the needed step all matter. Human review of a sample is especially useful for validating automated metrics.

### 139. What are the main system dependencies?

**Answer:** The API depends on the model service, Qdrant for dense retrieval, PostgreSQL for structured data and workflow checkpoints, and Valkey for limits and caches. Corrective retrieval may depend on web search. I would use health checks and monitoring to distinguish application failures from dependency failures.

### 140. How is the project deployed today?

**Answer:** The repository provides Docker Compose services for local PostgreSQL, Qdrant, Valkey, and SearxNG; the FastAPI application and Streamlit interface run on the host. It is a local research prototype. I would not claim a committed production Kubernetes deployment or CI pipeline.

### 141. What automated tests exist?

**Answer:** The project has linting and an evaluation harness, but no committed automated unit or integration test suite yet. That is an important gap, especially for API guards, SQL approval, retrieval failures, and caching. I would prioritize those tests before production use.

### 142. What would you test first if you had another week?

**Answer:** I would add integration tests for the SQL approval and rejection flow, query routing, and failure cases, because those have important behavioral and safety implications. I would then run matched ablation profiles on a fixed corpus and record latency and cost. That would improve both engineering confidence and the research claim.

### 143. What is one technical limitation you found in the current design?

**Answer:** Enabling HyDE currently bypasses the ordinary hybrid retrieval branch, which complicates the interpretation of profiles that appear to combine both. I would make the retrieval mode explicit inside the HyDE path and rerun the comparison. This is an example of why inspecting the actual control flow matters in an ablation study.

### 144. How would you scale the search system to a larger corpus?

**Answer:** I would first measure indexing time, retrieval latency, and memory use. The local TF-IDF index currently reads document payloads into memory, so a much larger corpus may need a dedicated scalable sparse-search backend. I would also track ingestion versions and use stable identifiers to avoid duplicate chunks.

### 145. Why should generated answers cite sources?

**Answer:** Citations let the engineer inspect the evidence and decide whether a recommendation fits their environment. They also make unsupported claims easier to detect during evaluation. A useful citation should identify the actual supporting passage, not merely name a document that happened to be retrieved.

## Challenge questions, resume wording, and next steps

### 146. Your resume says “40-question golden set.” Why are you talking about 297?

**Answer:** Forty questions was an earlier version of the evaluation set. The current repository has 297, and my largest saved RAG comparison evaluated 288 of those while skipping nine SQL or combined questions. I should update the resume so the number matches the version I am presenting.

### 147. Your resume says “semantic cache.” Is that accurate?

**Answer:** The current cache uses exact hashed keys, so “semantic cache” is too strong. It caches answer, embedding, routing, SQL-generation, and SQL-result work for matching keys. I would revise the wording to “multi-tier cache.”

### 148. Your resume says “Self-RAG.” Did you implement the full method?

**Answer:** I implemented an answer reflection loop inspired by Self-RAG. It reviews and may regenerate an answer, but it does not make the full method's decisions about when to retrieve and it does not rerun retrieval. I would use the more precise wording in an interview and on the resume.

### 149. Can you claim this is production ready?

**Answer:** No. It is a research prototype with useful operational features, but it lacks a committed automated test suite and full validation of the SQL and safety paths. The evaluation also uses synthetic operational records rather than production incidents. I can explain what would be needed to deploy it responsibly.

### 150. What if an interviewer says the result is only a small gain?

**Answer:** I would agree that the gain is modest and ask whether it is consistent and worth its cost. The context-precision mean moved by 0.051, but some questions got worse and latency was not recorded. The purpose of the study is to make that tradeoff measurable, not to present every extra stage as a win.

### 151. What if the interviewer says your ablation is incomplete?

**Answer:** That is fair. The strongest saved comparison changes hybrid retrieval and reranking together, while the other profiles do not yet have matched full-size runs. I would explain the existing evidence, the confounding issue, and the run matrix needed to isolate each technique.

### 152. Why should we trust your scores if an LLM grades them?

**Answer:** Automated grading is useful for scale, but it is an imperfect measurement tool. I record the judge configuration, compare the same questions, and examine per-question failures. The next validation step is blind human review of a sample and comparison with an independent judge.

### 153. What did you learn that surprised you?

**Answer:** One useful lesson is that adding techniques is easier than interpreting their effect. A feature flag can change the retrieval path in an unexpected way, and an average score can hide questions that became worse. I learned to treat the evaluation setup itself as something that needs testing and documentation.

### 154. What would you do differently if starting again?

**Answer:** I would lock the corpus, model versions, and evaluation judge earlier, create reviewed reference answers and a held-out set, and instrument latency from the start. I would also add integration tests before expanding the feature list. That would make later comparisons easier to trust.

### 155. Which feature would you remove if it adds cost without gain?

**Answer:** I would remove or conditionally enable any stage that fails to improve held-out questions enough to justify its latency and maintenance cost. I would decide using matched ablations and by question type, rather than based on whether the technique is popular. A simpler pipeline is valuable if it performs just as well.

### 156. How would you extend this research?

**Answer:** I would complete the matched runs for all profiles, add standalone rerank and reflection comparisons, fix the HyDE interaction, and measure latency and tokens. I would also evaluate SQL correctness and safety separately and test on realistic questions from engineers. That would turn the prototype into a stronger empirical study.

### 157. What would convince you the system is ready for real users?

**Answer:** I would want strong results on held-out operational tasks, human review of answer grounding, tested SQL approval and permissions, security testing, and reliable behavior during dependency failures. I would also need monitoring for error rates, latency, and source quality. Ragas scores alone would not be enough.

### 158. How would you explain the project to a nontechnical manager?

**Answer:** I built a research assistant that looks up troubleshooting documents and incident records before answering engineers' questions. I am testing which search improvements help it find the right evidence, because a confident answer is not useful if it is based on the wrong information. The early results are promising for a combination of two search improvements, and I am measuring the remaining tradeoffs.

### 159. How would you explain your contribution in one sentence?

**Answer:** I built and evaluated a Kubernetes operations assistant to find out which RAG techniques improve the evidence behind its answers.

### 160. What is the one message you want the interviewer to remember?

**Answer:** I did more than assemble an AI pipeline: I built a way to question whether its added complexity earns a measurable improvement. The clearest current finding is better average evidence ranking from hybrid search plus reranking, alongside a clear plan to isolate causes and test real operational value.

---

For deeper preparation, revisit the [project report](PROJECT_REPORT.md), [retrieval pipeline](app/services/rag_service.py), [SQL approval graph](app/core/graph.py), [evaluation profiles](eval/profiles.py), and [evaluation runner](eval/run_ragas.py). The result files discussed above are local artifacts under `eval/results/` and are not tracked by Git.
