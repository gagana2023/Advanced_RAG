"""Embeddings against any OpenAI-compatible endpoint.

Kept on a separate client from llm_service on purpose: the generation backend
can be swapped freely, but changing the embedding model changes vector
dimensions and requires recreating the Qdrant collection (scripts/reindex.py).
"""

import time

from openai import OpenAI

from app.config import settings
from app.services.query_cache_service import query_cache
from app.services.telemetry import record_embedding, stage

openai_client = OpenAI(
    api_key=settings.resolved_embedding_api_key,
    base_url=settings.embedding_base_url.strip() or None,
    timeout=settings.llm_timeout_seconds,
)


def embed_texts(texts: list[str], model: str | None = None) -> list[list[float]]:
    if not texts:
        return []
    if model is None:
        model = settings.embedding_model
    with stage("embed"):
        return _embed_texts(texts, model)


def _embed_texts(texts: list[str], model: str) -> list[list[float]]:
    results: list[list[float] | None] = [None] * len(texts)
    miss_indices: list[int] = []
    miss_texts: list[str] = []

    for i, text in enumerate(texts):
        cached = query_cache.get_embedding(text, model)
        if cached is not None:
            results[i] = cached

        else:
            miss_indices.append(i)
            miss_texts.append(text)

    # Batched rather than one request for every miss: a seed run submits
    # thousands of chunks at once, which overruns OpenAI's per-request token
    # limit and is more than local servers will accept in a single call.
    batch_size = max(1, settings.embedding_batch_size)
    for start in range(0, len(miss_texts), batch_size):
        batch = miss_texts[start : start + batch_size]
        t0 = time.perf_counter()
        response = openai_client.embeddings.create(input=batch, model=model)
        record_embedding(
            texts=len(batch),
            tokens=response.usage.prompt_tokens if response.usage else 0,
            seconds=time.perf_counter() - t0,
            cache_hits=len(texts) - len(miss_texts) if start == 0 else 0,
        )
        if len(response.data) != len(batch):
            raise RuntimeError(
                f"Embedding backend returned {len(response.data)} vectors for "
                f"{len(batch)} inputs; results would be misaligned with their texts."
            )
        # The API may return items out of order; index is authoritative.
        for item in response.data:
            offset = start + item.index
            original_idx = miss_indices[offset]
            vector = item.embedding
            results[original_idx] = vector
            query_cache.set_embedding(miss_texts[offset], vector, model)

    return [r for r in results if r is not None]
