"""Verify the embedding backend matches what the vector store expects.

The failure this exists to catch: EMBEDDING_MODEL changed but
EMBEDDING_VECTOR_SIZE or the Qdrant collection did not. Qdrant rejects
mismatched vectors at upsert, and seed_db counts those rejections as
per-document failures, so the run reports "complete" over an empty index.

    uv run python scripts/check_embeddings.py
"""

import sys

from app.config import settings
from app.services.embedding_service import embed_texts
from app.services.query_cache_service import query_cache
from app.services.vector_store import VECTOR_SIZE, _collection_vector_size, get_client

failures = 0


def fail(msg: str, *hints: str) -> None:
    global failures
    failures += 1
    print(f"FAIL  {msg}")
    for hint in hints:
        print(f"      {hint}")


def check_dimensions() -> int | None:
    try:
        vectors = embed_texts(["dimension probe"])
    except Exception as exc:
        fail(
            f"embedding call raised {type(exc).__name__}: {exc}",
            f"Backend: {settings.embedding_base_url or 'https://api.openai.com/v1'}",
            f"Model:   {settings.embedding_model}",
            "If using Ollama: has the model been pulled? `ollama pull bge-m3`",
        )
        return None

    if not vectors:
        fail("embedding call returned no vectors")
        return None

    actual = len(vectors[0])
    if actual != VECTOR_SIZE:
        fail(
            f"{settings.embedding_model} produces {actual}-dim vectors but "
            f"EMBEDDING_VECTOR_SIZE is {VECTOR_SIZE}",
            f"Set EMBEDDING_VECTOR_SIZE={actual} in .env, then re-index:",
            "  uv run python scripts/reindex.py",
        )
        return actual

    print(f"ok    {settings.embedding_model} -> {actual}-dim, matches EMBEDDING_VECTOR_SIZE")
    return actual


def check_collection() -> None:
    client = get_client()
    collection = settings.qdrant_collection
    existing = {c.name for c in client.get_collections().collections}

    if collection not in existing:
        print(f"?     collection {collection!r} does not exist yet; run `make seed`")
        return

    stored = _collection_vector_size(client)
    count = client.count(collection).count

    if stored is None:
        print(f"?     could not read vector size for {collection!r}")
        return

    if stored != VECTOR_SIZE:
        fail(
            f"collection {collection!r} holds {stored}-dim vectors, config expects {VECTOR_SIZE}",
            "Every search will fail until the collection is rebuilt:",
            "  uv run python scripts/reindex.py",
        )
        return

    if count == 0:
        fail(
            f"collection {collection!r} has the right width but zero points",
            "Retrieval will return nothing. Re-ingest: make seed",
        )
        return

    print(f"ok    collection {collection!r}: {count} points at {stored} dims")


def check_cache_namespacing() -> None:
    """A model-agnostic cache would serve old-dimension vectors after a swap."""
    text = "cache namespace probe"
    key_a = query_cache.embedding_key(text, "model-a")
    key_b = query_cache.embedding_key(text, "model-b")
    if key_a == key_b:
        fail(
            "embedding cache keys are not namespaced by model",
            "After changing EMBEDDING_MODEL, cached vectors from the old model",
            f"would be served for up to CACHE_TTL_EMBEDDINGS ({settings.cache_ttl_embeddings}s).",
        )
        return
    print("ok    embedding cache keys are namespaced by model")


def check_batching(expected_dim: int | None) -> None:
    """Seeding submits far more texts than one request should carry."""
    batch = max(1, settings.embedding_batch_size)
    texts = [f"batch probe {i}" for i in range(batch + 3)]
    try:
        vectors = embed_texts(texts)
    except Exception as exc:
        fail(f"multi-batch embedding raised {type(exc).__name__}: {exc}")
        return

    if len(vectors) != len(texts):
        fail(
            f"embedded {len(texts)} texts but got {len(vectors)} vectors back",
            "Vectors would be misaligned with their chunks in the index.",
        )
        return
    if expected_dim and any(len(v) != expected_dim for v in vectors):
        fail("batched embeddings came back with inconsistent dimensions")
        return
    print(f"ok    batching: {len(texts)} texts across batches of {batch} -> {len(vectors)} vectors")


def main() -> int:
    backend = settings.embedding_base_url or "https://api.openai.com/v1 (OpenAI)"
    print(f"Backend:     {backend}")
    print(f"Model:       {settings.embedding_model}")
    print(f"Vector size: {VECTOR_SIZE}")
    print(f"Judge embed: {settings.eval_judge_embedding_model}  (eval only, OpenAI)\n")

    dim = check_dimensions()
    check_collection()
    check_cache_namespacing()
    check_batching(dim)

    print()
    if failures:
        print(f"{failures} check(s) failed.")
        return 1
    print("Embedding backend and index are consistent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
