"""Web-search fallback for CRAG, behind a pluggable backend.

Two backends, selected by WEB_SEARCH_BACKEND:

- ``searxng`` (default) — a self-hosted SearxNG metasearch instance. Free, no
  API key, brought up by docker compose.
- ``tavily`` — the hosted Tavily API. Credit-metered; needs TAVILY_API_KEY.

Both return ``list[RetrievedChunk]`` and both raise ``ValueError`` when the
backend is unconfigured, which is the signal crag_pipeline uses to fall back to
returning no web results rather than failing the request.
"""

import logging

import httpx

from app.config import settings
from app.models import RetrievedChunk

logger = logging.getLogger(__name__)

_SEARXNG_TIMEOUT_SECONDS = 10.0


def web_search_configured() -> bool:
    """Whether the selected backend has enough config to run.

    Used by the eval harness to decide whether web_fallback questions can be
    scored or must be skipped.
    """
    backend = settings.web_search_backend.strip().lower()
    if backend == "searxng":
        return bool(settings.searxng_url)
    if backend == "tavily":
        return bool(settings.tavily_api_key)
    return False


def search_web(query: str, max_results: int = 5) -> list[RetrievedChunk]:
    backend = settings.web_search_backend.strip().lower()

    if backend == "searxng":
        return _search_searxng(query, max_results)
    if backend == "tavily":
        return _search_tavily(query, max_results)

    raise ValueError(
        f"Unknown WEB_SEARCH_BACKEND {settings.web_search_backend!r}; "
        "expected 'searxng' or 'tavily'"
    )


def _search_searxng(query: str, max_results: int) -> list[RetrievedChunk]:
    if not settings.searxng_url:
        raise ValueError("SearxNG URL not configured")

    endpoint = f"{settings.searxng_url.rstrip('/')}/search"
    try:
        response = httpx.get(
            endpoint,
            params={"q": query, "format": "json", "language": "en"},
            headers={"Accept": "application/json"},
            timeout=_SEARXNG_TIMEOUT_SECONDS,
        )
    except httpx.RequestError:
        logger.exception("SearxNG unreachable at %s", endpoint)
        return []

    if response.status_code in (403, 429):
        # The single most common SearxNG misconfiguration: JSON output is off
        # by default, and the bot limiter blocks non-browser clients. Both come
        # back as an HTML error page, which is baffling unless called out.
        logger.error(
            "SearxNG rejected the JSON request (HTTP %s). Ensure searxng/settings.yml "
            "has 'json' under search.formats and server.limiter is false, then "
            "restart the container.",
            response.status_code,
        )
        return []

    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPStatusError, ValueError):
        # ValueError covers a non-JSON body; it must not escape, because
        # crag_pipeline reads ValueError as "backend not configured".
        logger.exception("SearxNG returned an unusable response from %s", endpoint)
        return []

    results = payload.get("results", [])[:max_results]

    # SearxNG scores are a sum of engine weights and are unbounded, while
    # Tavily returns 0..1. Normalise against the top hit so response metadata
    # reads the same whichever backend produced it. Rank order is preserved.
    top_score = max((_as_float(r.get("score")) for r in results), default=0.0)

    chunks: list[RetrievedChunk] = []
    for result in results:
        text = (result.get("content") or "").strip()
        if not text:
            # Some engines return a bare title with no snippet; nothing to ground on.
            continue
        raw_score = _as_float(result.get("score"))
        chunks.append(
            RetrievedChunk(
                text=text,
                source=result.get("url", ""),
                score=(raw_score / top_score) if top_score > 0 else 0.0,
            )
        )

    if not chunks:
        logger.warning("SearxNG returned no usable results for query=%r", query)
    return chunks


def _search_tavily(query: str, max_results: int) -> list[RetrievedChunk]:
    if not settings.tavily_api_key:
        raise ValueError("Tavily API key not configured")

    try:
        import tavily

        client = tavily.TavilyClient(api_key=settings.tavily_api_key)
        response = client.search(
            query=query,
            max_results=max_results,
            search_depth="basic",
        )
        results = response.get("results", [])
        return [
            RetrievedChunk(
                text=result["content"],
                source=result["url"],
                score=result.get("score", 0.0),
            )
            for result in results
        ]
    except Exception:
        logger.exception("Tavily web search failed")
        return []


def _as_float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
