"""Verify the configured web-search backend returns usable CRAG chunks.

Runs the same code path crag_pipeline uses, so a misconfigured SearxNG
(JSON output off, limiter on, wrong port) fails here rather than silently
degrading the CRAG fallback to zero results at query time.

    uv run python scripts/check_search.py [query]
"""

import sys

from app.config import settings
from app.services.web_search import search_web, web_search_configured

DEFAULT_QUERY = "Kubernetes 1.34 release notes"


def main() -> int:
    query = " ".join(sys.argv[1:]) or DEFAULT_QUERY
    backend = settings.web_search_backend

    target = settings.searxng_url if backend == "searxng" else "Tavily API"
    print(f"Backend: {backend}  ({target})")
    print(f"Query:   {query}\n")

    if not web_search_configured():
        print(f"FAIL  backend {backend!r} is not configured; CRAG web fallback is disabled.")
        return 1

    try:
        chunks = search_web(query)
    except ValueError as exc:
        print(f"FAIL  {exc}")
        return 1

    if not chunks:
        print("FAIL  backend returned zero usable results.")
        if backend == "searxng":
            print("      Most likely causes, in order:")
            print("      1. JSON output disabled — searxng/settings.yml needs 'json'")
            print("         under search.formats.")
            print("      2. Bot limiter on — set server.limiter: false.")
            print("      3. Container not up — docker compose up -d searxng")
            print(f"      Check by hand: curl '{settings.searxng_url}/search?q=test&format=json'")
        return 1

    print(f"ok    {len(chunks)} chunks returned\n")
    for i, chunk in enumerate(chunks, 1):
        snippet = chunk.text[:100].replace("\n", " ")
        print(f"  {i}. score={chunk.score:.3f}  {chunk.source}")
        print(f"     {snippet}...")

    scores = [c.score for c in chunks]
    if max(scores) > 1.0 or min(scores) < 0.0:
        print(f"\nFAIL  scores outside 0..1 (min={min(scores)}, max={max(scores)});")
        print("      response metadata will not be comparable across backends.")
        return 1

    print("\nWeb-search fallback is working.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
