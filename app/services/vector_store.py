from __future__ import annotations

import functools
import threading
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.config import settings
from app.models import RetrievedChunk
from app.services.telemetry import stage

# Qdrant caps scroll pages server-side; this is the per-request page size, not
# a corpus limit — _scroll_all_points pages until the cursor is exhausted.
_SCROLL_PAGE_SIZE = 10000

# (point_count, SparseVectorIndex) — see _build_sparse_index.
_SPARSE_INDEX_CACHE: tuple[int, object] | None = None
_SPARSE_INDEX_LOCK = threading.Lock()

# Derived from EMBEDDING_MODEL's output dimensionality. text-embedding-3-small
# is 1536; bge-m3 is 1024; nomic-embed-text is 768. Changing it without
# recreating the collection is a hard error, see ensure_collection below.
VECTOR_SIZE = settings.embedding_vector_size


@functools.cache
def get_client() -> QdrantClient:
    # One shared client. Building one costs 0.3-1 s (it sets up its HTTP
    # client and SSL context), and this used to happen on every search -- more
    # than the query itself, and paid twice per hybrid query and four times
    # per HyDE query, which would have skewed the latency comparison.
    return QdrantClient(url=settings.qdrant_url, timeout=30)

def ensure_collection() -> None:
    client = get_client()
    existing = {c.name for c in client.get_collections().collections}

    if settings.qdrant_collection not in existing:
        client.create_collection(
            collection_name=settings.qdrant_collection,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )
        return

    actual = _collection_vector_size(client)
    if actual is not None and actual != VECTOR_SIZE:
        # seed_docs() calls this once up front, outside its per-file try/except,
        # so a model swap fails loudly here instead of surfacing as every
        # document "FAILED" and an empty index reported as a successful run.
        raise RuntimeError(
            f"Qdrant collection {settings.qdrant_collection!r} stores "
            f"{actual}-dimension vectors but EMBEDDING_MODEL "
            f"({settings.embedding_model}) produces {VECTOR_SIZE}. "
            "Recreate the collection and re-ingest: uv run python scripts/reindex.py"
        )


def _collection_vector_size(client: QdrantClient) -> int | None:
    """Vector width of the existing collection, or None if it can't be read."""
    try:
        vectors = client.get_collection(settings.qdrant_collection).config.params.vectors
    except Exception:
        return None
    if isinstance(vectors, dict):
        # Named-vector collections; this project uses a single unnamed vector.
        sizes = {v.size for v in vectors.values()}
        return sizes.pop() if len(sizes) == 1 else None
    return getattr(vectors, "size", None)

def upsert_chunks(chunks: list[RetrievedChunk], embeddings: list[list[float]]) -> None:
    ensure_collection()
    client  = get_client()
    points = [
        PointStruct(
            id=str(uuid.uuid4()),
            vector=embedding,
            payload={"text": chunk.text, "source": chunk.source},
        )
        for chunk, embedding in zip(chunks, embeddings, strict=True)
    ]
    client.upsert(collection_name=settings.qdrant_collection, points=points)

def search(query_embedding: list[float], top_k: int = 5) -> list[RetrievedChunk]:
    client = get_client()
    with stage("dense_search"):
        results = client.query_points(
            collection_name=settings.qdrant_collection,
            query=query_embedding,
            limit=top_k,
            with_payload=True,
        ).points

    return [
        RetrievedChunk(
            text=p.payload.get("text", ""),
            source=p.payload.get("source", ""),
            score=float(p.score),
        )
        for p in results
    ]


def _scroll_all_points(client) -> list:
    """Every point in the collection, following Qdrant's pagination cursor.

    This previously read a single page of 10 000 and discarded the continuation
    token. On a corpus larger than that, sparse and hybrid retrieval silently
    searched only a prefix while dense search saw everything — which biases
    precisely the dense-vs-hybrid comparison an ablation run exists to measure.
    """
    points: list = []
    offset = None
    while True:
        page, offset = client.scroll(
            collection_name=settings.qdrant_collection,
            limit=_SCROLL_PAGE_SIZE,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        points.extend(page)
        if offset is None:
            return points


def _build_sparse_index():
    """TF-IDF index over the whole collection, cached until the corpus changes.

    Refitting is O(corpus) and previously ran on every sparse or hybrid query;
    at ~25k chunks that dominates request latency. Keyed on the point count so
    ingestion invalidates the cache without needing an explicit hook. That key
    cannot detect an equal number of additions and deletions, which this
    workload never does — the corpus is append-only between reindexes.
    """
    global _SPARSE_INDEX_CACHE
    from app.services.sparse_vector_service import SparseVectorIndex

    client = get_client()
    count = client.count(collection_name=settings.qdrant_collection, exact=True).count

    with _SPARSE_INDEX_LOCK:
        cached = _SPARSE_INDEX_CACHE
        if cached is not None and cached[0] == count:
            return cached[1]

    documents = [
        {
            "text": point.payload.get("text", "") if point.payload else "",
            "source": point.payload.get("source", "") if point.payload else "",
            "id": str(point.id),
        }
        for point in _scroll_all_points(client)
    ]
    sparse_index = SparseVectorIndex()
    sparse_index.fit(documents)

    with _SPARSE_INDEX_LOCK:
        _SPARSE_INDEX_CACHE = (count, sparse_index)
    return sparse_index

def sparse_search(query_text: str, top_k: int = 5) -> list[RetrievedChunk]:
    """Pure sparse search using TF-IDF (no dense embeddings, no fusion)."""
    with stage("sparse_search"):
        sparse_index = _build_sparse_index()
        return sparse_index.search(query_text, top_k=top_k)


def hybrid_search(
    query_embedding: list[float],
    query_text: str,
    top_k: int = 5,
    rrf_k: int = 60,
    sparse_top_k: int = 20,
) -> list[RetrievedChunk]:
    dense_results = search(query_embedding, top_k=sparse_top_k)
    return fuse_with_sparse(
        dense_results, query_text, top_k=top_k, rrf_k=rrf_k, sparse_top_k=sparse_top_k
    )


def fuse_with_sparse(
    dense_results: list[RetrievedChunk],
    query_text: str,
    top_k: int = 5,
    rrf_k: int = 60,
    sparse_top_k: int = 20,
) -> list[RetrievedChunk]:
    """RRF-fuse an already-retrieved dense list with a TF-IDF search.

    Split out of hybrid_search so HyDE can replace only the dense leg's query
    while the sparse leg still matches the user's literal wording.
    """
    from app.services.sparse_vector_service import fuse_rrf

    sparse_results = sparse_search(query_text, top_k=sparse_top_k)
    fused = fuse_rrf([dense_results[:sparse_top_k], sparse_results], rrf_k=rrf_k)
    return fused[:top_k]
