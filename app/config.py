from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that must never be accepted as a real signing key.
WEAK_JWT_SECRETS = {
    "",
    "change-me",
    "changeme",
    "change-me-to-a-long-random-string",
    "secret",
    "supersecret",
}
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    # extra="ignore" because .env is shared with docker-compose, which reads keys
    # this class does not declare (POSTGRES_PASSWORD). pydantic-settings defaults
    # to extra="forbid", so without this the documented `cp .env.example .env`
    # fails at import time with extra_forbidden rather than starting.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    openai_api_key: str = ""

    # Chat completions can point at any OpenAI-compatible endpoint — Ollama
    # (http://localhost:11434/v1), vLLM, llama.cpp. Blank means OpenAI proper.
    # Embeddings are deliberately NOT routed here; they have their own client so
    # the generation backend can be swapped without re-indexing Qdrant.
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 120.0

    llm_model_answer: str = "gpt-4o"
    llm_model_grader: str = "gpt-4o-mini"
    # Embeddings have their own client so generation can move to a local backend
    # without touching the index. Changing embedding_model changes vector
    # dimensions, which requires recreating the Qdrant collection and re-seeding
    # (scripts/reindex.py) — embedding_vector_size must be kept in step with it.
    embedding_model: str = "text-embedding-3-small"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_vector_size: int = 1536
    embedding_batch_size: int = 64

    # The Ragas judge is pinned separately from the app's models on purpose: a
    # judge that moves with the system under test makes eval runs incomparable.
    eval_judge_model: str = "gpt-4o-mini"
    eval_judge_embedding_model: str = "text-embedding-3-small"
    eval_judge_base_url: str = ""
    eval_judge_api_key: str = ""

    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "documents"

    database_url: str = "postgresql://postgres:postgres@localhost:5432/adv_rag"

    upstash_redis_url: str = ""
    upstash_redis_token: str = ""
    cache_ttl_embeddings: int = 604_800
    cache_ttl_rag: int = 3_600
    cache_ttl_sql_gen: int = 86_400
    cache_ttl_sql_result: int = 900
    cache_ttl_intent: int = 86_400

    storage_backend: str = "local"

    web_search_backend: str = "searxng"
    searxng_url: str = "http://localhost:8888"
    tavily_api_key: str = ""


    jwt_secret: str = ""
    jwt_expiration_minutes: int = 60

    rate_limit_requests: int = 20
    rate_limit_window_seconds: int = 60
    max_tokens_per_user_daily: int = 100_000
    auth_login_rate_limit_per_min: int = 5
    auth_register_rate_limit_per_hour: int = 3

    max_input_tokens: int = 3_000
    reserved_context_tokens: int = 1_000
    reserved_output_tokens: int = 1_000

    prompt_injection_threshold: float = 0.75
    toxicity_threshold: float = 0.75
    output_toxicity_threshold: float = 0.5
    max_validation_retries: int = 2

    hyde_num_hypotheses: int = 3
    hyde_enabled_by_default: bool = False
    hybrid_search_enabled: bool = True
    rrf_k: int = 60
    reranker_backend: str = "local"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    voyage_api_key: str = ""
    voyage_model: str = "rerank-2.5"
    reranker_initial_top_k: int = 20
    reranking_enabled_by_default: bool = True
    crag_relevance_threshold: float = 0.7
    crag_ambiguous_threshold: float = 0.5
    crag_enabled_by_default: bool = True
    reflection_min_score: float = 0.85
    max_reflection_retries: int = 2
    self_reflective_enabled_by_default: bool = False


    text2sql_model: str = "gpt-4o"
    text2sql_temperature: float = 0.0

    log_json: bool = False
    log_level: str = "INFO"

    @property
    def resolved_llm_api_key(self) -> str:
        """Key for the chat backend, falling back to the OpenAI key.

        Local servers ignore the value but the OpenAI SDK refuses to construct a
        client without one, so a placeholder is substituted when a custom
        base_url is set and no key is given.
        """
        key = self.llm_api_key or self.openai_api_key
        if not key and self.llm_base_url:
            return "not-needed"
        return key

    @property
    def resolved_embedding_api_key(self) -> str:
        """Key for the embedding backend, falling back to the OpenAI key."""
        key = self.embedding_api_key or self.openai_api_key
        if not key and self.embedding_base_url:
            return "not-needed"
        return key

    @property
    def resolved_eval_judge_api_key(self) -> str:
        """Key for the Ragas judge, falling back to the OpenAI key."""
        key = self.eval_judge_api_key or self.openai_api_key
        if not key and self.eval_judge_base_url:
            return "not-needed"
        return key

    def validate_secrets(self) -> None:
        """Refuse to run with a missing or guessable JWT signing key.

        PyJWT will happily sign HS256 with an empty string, which would let
        anyone mint a valid admin token, so this has to be a hard failure
        rather than a warning.
        """
        secret = self.jwt_secret.strip()
        if secret.lower() in WEAK_JWT_SECRETS or len(secret) < MIN_JWT_SECRET_LENGTH:
            raise RuntimeError(
                "JWT_SECRET is unset, a placeholder, or shorter than "
                f"{MIN_JWT_SECRET_LENGTH} characters. Generate one with: "
                "python -c 'import secrets; print(secrets.token_urlsafe(48))'"
            )


settings = Settings()
