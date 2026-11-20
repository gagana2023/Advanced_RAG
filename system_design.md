flowchart LR
    U([On-call engineer]) --> API[FastAPI<br/>POST /query]

    subgraph IN[Input guardrails]
        direction TB
        I1[JWT auth] --> I2[Rate limit<br/>+ token budget] --> I3[Input restructuring] --> I4[LLM-Guard scan] --> I5[PII redaction<br/>+ moderation]
    end

    API --> IN --> R{LangGraph<br/>intent router}

    R -->|docs| RAG[RAG pipeline]
    R -->|data| SQL[Generate SELECT]
    R -->|combined| RET[Retrieve docs] --> SQL

    SQL --> HITL[/Human approval<br/>pause/]
    HITL -->|approved| PG[(PostgreSQL<br/>ops data)]
    HITL -->|rejected| ANS

    RAG --> QD[(Qdrant<br/>dense vectors)]
    RAG --> SP[TF-IDF sparse index<br/>+ RRF]
    RAG -.fallback.-> WEB[SearxNG / Tavily<br/>web search]

    QD --> ANS[Answer + citations]
    SP --> ANS
    WEB --> ANS
    PG --> ANS

    ANS --> OUT[Output PII<br/>redaction] --> U

    CACHE[(Valkey cache<br/>embeddings · intent · SQL · answers)] -.-> RAG
    CACHE -.-> R
    CACHE -.-> SQL
