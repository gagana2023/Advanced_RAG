from __future__ import annotations

from loguru import logger

from app.config import settings
from app.models import (
    ChatResponse,
    ResponseMetadata,
    RetrievedChunk,
    RetrievedChunkPreview,
)
from app.security.spotlighting import build_spotlighted_context
from app.security.system_prompt import build_system_prompt
from app.services.embedding_service import embed_texts
from app.services.llm_service import generate
from app.services.vector_store import search

def _retrieve(question: str, top_k: int=5) -> list[RetrievedChunk]:
    embedding = embed_texts([question])
    return search(embedding[0], top_k=top_k)

def _generate(
    question: str,
    chunks: list[RetrievedChunk]
) -> ChatResponse:
    spotlighted = build_spotlighted_context(chunks)
    system = build_system_prompt()
    user_msg=f"{spotlighted}\n\nQuestion: {question}"
    raw=generate(system, user_msg)["text"]
    chunks_previews = [RetrievedChunkPreview(text=c.text, source=c.source, score=c.score) for c in chunks]

    return ChatResponse(
        answer=raw, 
        sources=[c.source for c in chunks],
        confidence=0.7,
        metadata=ResponseMetadata(     
        route="rag",
        retrieved_chunks=chunks_previews,
        ),
        )

def _top_k_from_flags(flags: dict|int|int|None) -> int:
    if flags is None:
        return 5
    if isinstance(flags, int):
        return flags
    return int(flags.get("top_k", 5) )

def run_rag(question: str, flags: dict|int|None = None) -> ChatResponse:
    top_k = _top_k_from_flags(flags)
    logger.info("naive RAG | TOPK={}", top_k)
    chunks = _retrieve(question, top_k=top_k)
    return _generate(question, chunks)

def run_rag_with_trace(
    question: str, flags: dict|int|None = None
) -> tuple[ChatResponse, list[RetrievedChunk]]:
    top_k = _top_k_from_flags(flags)
    chunks = _retrieve(question, top_k=top_k)
    response = _generate(question, chunks)
    return response, chunks

run_rag_with_trace_no_cache = run_rag_with_trace