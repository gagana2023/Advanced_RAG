"""Recreate the Qdrant collection and re-ingest the corpus.

Required whenever EMBEDDING_MODEL changes: vectors of a different width cannot
be added to an existing collection, and vectors from a different model are not
comparable even at the same width.

    uv run python scripts/reindex.py            # prompts before destroying
    uv run python scripts/reindex.py --yes      # no prompt
    uv run python scripts/reindex.py --noise-sample all
"""

import argparse
import sys

from loguru import logger

from app.config import settings
from app.services.vector_store import VECTOR_SIZE, _collection_vector_size, get_client


def main() -> int:
    parser = argparse.ArgumentParser(description="Recreate the vector collection and re-ingest")
    parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt")
    parser.add_argument(
        "--noise-sample", default="150",
        help="Number of noisy docs to sample (default 150). Use 0 or 'all'.",
    )
    parser.add_argument(
        "--no-ingest", action="store_true",
        help="Recreate the empty collection but skip ingestion",
    )
    args = parser.parse_args()

    client = get_client()
    collection = settings.qdrant_collection
    existing = {c.name for c in client.get_collections().collections}

    current_size = _collection_vector_size(client) if collection in existing else None
    point_count = client.count(collection).count if collection in existing else 0

    print(f"Collection:      {collection}")
    print(f"Embedding model: {settings.embedding_model}")
    backend = settings.embedding_base_url or "https://api.openai.com/v1 (OpenAI)"
    print(f"Backend:         {backend}")
    print(f"Current vectors: {current_size or 'n/a'}-dim, {point_count} points")
    print(f"New vectors:     {VECTOR_SIZE}-dim")
    print()

    if current_size == VECTOR_SIZE:
        print(
            "Note: dimensions are unchanged. Re-index anyway if the model itself "
            "changed — same width does not mean comparable vectors."
        )

    if not args.yes:
        answer = input(f"Delete {point_count} points from {collection!r} and re-ingest? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Aborted.")
            return 1

    if collection in existing:
        logger.info("Deleting collection {}", collection)
        client.delete_collection(collection)

    # Import after the delete so VECTOR_SIZE is applied to a fresh collection.
    from app.services.vector_store import ensure_collection

    ensure_collection()
    logger.info("Created {} with {}-dim vectors", collection, VECTOR_SIZE)

    if args.no_ingest:
        print("Collection recreated, ingestion skipped (--no-ingest).")
        return 0

    from scripts.seed_db import seed_docs

    counters = seed_docs(noise_sample_size=args.noise_sample)
    if counters["chunks"] == 0:
        print("\nFAIL  re-index produced zero chunks; the index is empty.")
        return 1

    print(f"\nRe-indexed {counters['chunks']} chunks at {VECTOR_SIZE} dimensions.")
    print("Retrieval scores are no longer comparable to previous runs.")
    print("Re-establish the floor before ablating: make eval-baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
