import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from loguru import logger

from app.config import settings
from app.middleware.auth import User, require_admin
from app.services.query_cache_service import query_cache

router = APIRouter(tags=["admin"])

async def _ping_postgres() -> bool:
    try:
        import psycopg2

        conn = psycopg2.connect(settings.database_url, connect_timeout=2)
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        conn.close()
        return True
    except Exception as exc:
        logger.debug("Postgres health check failed: {}", exc)
        return False

async def _ping_qdrant() -> bool:
    try:
        from qdrant_client import QdrantClient

        client = QdrantClient(url=settings.qdrant_url, timeout=2)
        client.get_collections()
        return True
    except Exception as exc:
        logger.debug("Qdrant health check failed: {}", exc)
        return False

async def _ping_redis() -> bool:
    try:
        from upstash_redis import Redis

        redis = Redis(url=settings.upstash_redis_url, token=settings.upstash_redis_token)
        redis.ping()
        return True
    except Exception as exc:
        logger.debug("Redis health check failed: {}", exc)
        return False

async def _ping_openai() -> bool:
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=settings.resolved_llm_api_key,
            base_url=settings.llm_base_url.strip() or None,
        )
        await client.models.list()
        return True
    except Exception as exc:
        logger.debug("OpenAI health check failed: {}", exc)
        return False

async def _ping_web_search() -> bool:
    try:
        from app.services.web_search import search_web

        search_web("health check")
        return True
    except ValueError:
        # Backend not configured — still "up" if the module loads
        return True
    except Exception as exc:
        logger.debug("Web search health check failed: {}", exc)
        return False





@router.get("/admin/health")
async def health_check() -> dict[str, Any]:
    """Liveness + self-hosted dependency check.

    Deliberately limited to infrastructure we run ourselves. Probing OpenAI or a
    hosted search API from an unauthenticated endpoint would let anyone burn
    third-party quota on our account, so those live in /admin/health/deep behind
    admin auth.
    """
    results = await asyncio.gather(
        _ping_postgres(),
        _ping_qdrant(),
        return_exceptions=True,
    )
    postgres_ok = bool(results[0]) if not isinstance(results[0], Exception) else False
    qdrant_ok = bool(results[1]) if not isinstance(results[1], Exception) else False

    return {
        "status": "ok" if (postgres_ok and qdrant_ok) else "degraded",
        "postgres": postgres_ok,
        "qdrant": qdrant_ok,
    }


@router.get("/admin/health/deep")
async def health_check_deep(user: User = Depends(require_admin)) -> dict[str, Any]:
    """Full dependency check, including billable third-party APIs."""
    results = await asyncio.gather(
        _ping_postgres(),
        _ping_qdrant(),
        _ping_redis(),
        _ping_openai(),
        _ping_web_search(),
        return_exceptions=True,
    )

    def _ok(idx: int) -> bool:
        return bool(results[idx]) if not isinstance(results[idx], Exception) else False

    checks = {
        "postgres": _ok(0),
        "qdrant": _ok(1),
        "redis": _ok(2),
        "llm": _ok(3),
        "web_search": _ok(4),
    }
    return {"status": "ok" if all(checks.values()) else "degraded", **checks}


@router.get("/admin/cache/stats")
async def cache_stats(user: User = Depends(require_admin)) -> dict:
    """Return per-cache hit/miss/set counts."""
    raw = query_cache.stats()

    def _tier(name: str) -> dict:
        return {
            "hits": int(raw.get(name, {}).get("hits", 0)),
            "misses": int(raw.get(name, {}).get("misses", 0)),
            "sets": int(raw.get(name, {}).get("sets", 0)),
            "hit_rate": float(raw.get(name, {}).get("hit_rate", 0.0)),
        }

    return {
        "embedding": _tier("embedding"),
        "rag": _tier("rag_answer"),
        "sql_gen": _tier("sql_gen"),
        "sql_result": _tier("sql_result"),
        "intent_router": _tier("intent"),
    }



@router.post("/admin/cache/clear")
async def cache_clear(user: User = Depends(require_admin)) -> dict:
    """Clear all caches (Redis + in-memory)."""
    cleared = query_cache.clear()
    return {"status": "ok", "cleared": cleared}
