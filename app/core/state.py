from operator import add
from typing import Annotated, TypedDict

from app.models import CRAGEvaluation, ReflectionResult, RetrievedChunk


class GraphState(TypedDict):
    question: str
    user_id: str
    flags: dict

    intent: str | None

    generated_sql: str | None
    sql_explanation: str | None
    sql_approved: bool | None
    sql_rows: list[dict] | None
    sql_cache_hit: bool


    hypotheses: list[str]
    retrieved_chunks: Annotated[list[RetrievedChunk], add]
    reranked_chunks: list[RetrievedChunk] | None
    spotlighted_context: str | None
    crag_evaluation: CRAGEvaluation | None
    web_results: list[RetrievedChunk]
    rag_cache_hit: bool

    raw_answer: str | None
    reflection: ReflectionResult | None
    reflection_iterations: int
    refined_question: str | None

    final_answer: str | None
    sources: list[str]
    confidence: float | None
    chunk_previews: list[dict]

    # ResponseMetadata as a plain dict. LangGraph drops any key a node returns
    # that the state schema does not declare, so without this the metadata built
    # in generate_answer never reached the API: /query fell back to a default
    # ResponseMetadata, reporting route="rag" for every request regardless of how
    # the router actually routed, and an empty retrieved_chunks list.
    metadata: dict

    # Same undeclared-key problem: generate_answer returns "cache_hit", which is
    # distinct from the rag_cache_hit / sql_cache_hit / cache_hits fields above.
    # Without it every response reported cache_hit=false even on a served-from-
    # cache answer — the cache tier recorded the hit, the API just never said so.
    cache_hit: bool

    cache_hits: dict[str, bool]
    cost_saved_usd: float
