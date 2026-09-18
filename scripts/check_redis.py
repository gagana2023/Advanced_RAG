"""Verify the Redis backend supports every command shape the app uses.

Exercises the exact calls made by query_cache_service, token_budget,
rate_limiter and the admin health check, so a backend swap (Upstash ->
Valkey via serverless-redis-http, or back) fails here rather than at
request time.

    uv run python scripts/check_redis.py
"""

import sys
import time

from upstash_redis import Redis

from app.config import settings

PREFIX = "healthcheck:check_redis"


def main() -> int:
    if not settings.upstash_redis_url or not settings.upstash_redis_token:
        print("FAIL  UPSTASH_REDIS_URL / UPSTASH_REDIS_TOKEN are not set in .env")
        return 1

    print(f"Target: {settings.upstash_redis_url}")
    client = Redis(url=settings.upstash_redis_url, token=settings.upstash_redis_token)
    failures = 0

    def check(name, fn):
        nonlocal failures
        try:
            fn()
        except Exception as exc:
            failures += 1
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok    {name}")

    # admin._ping_redis
    check("ping", lambda: client.ping())

    # query_cache_service._get / _set
    def cache_roundtrip():
        key = f"{PREFIX}:cache"
        client.set(key, '{"a": 1}', ex=60)
        got = client.get(key)
        assert got is not None and "a" in str(got), f"expected payload back, got {got!r}"

    check("set(ex=) / get  [cache tiers]", cache_roundtrip)

    # query_cache_service.clear -- cursor loop + variadic delete
    def scan_and_delete():
        key = f"{PREFIX}:scan"
        client.set(key, "x", ex=60)
        cursor, found = 0, []
        for _ in range(100):
            cursor, keys = client.scan(cursor, match=f"{PREFIX}:*", count=200)
            found.extend(keys)
            if str(cursor) == "0":
                break
        assert key in found, f"scan did not return {key}; saw {found}"
        client.delete(*found)

    check("scan(cursor, match, count) / delete(*keys)  [cache clear]", scan_and_delete)

    # token_budget.consume
    def budget():
        key = f"{PREFIX}:budget"
        client.delete(key)
        used = client.incrby(key, 250)
        assert int(used) == 250, f"incrby returned {used!r}"
        assert int(client.ttl(key)) == -1, "expected no TTL on a fresh counter"
        client.expire(key, 60)
        assert 0 < int(client.ttl(key)) <= 60, "expire did not take"
        client.delete(key)

    check("incrby / ttl / expire  [token budget]", budget)

    # rate_limiter.is_allowed -- sorted-set sliding window in a pipeline
    def sliding_window():
        key = f"{PREFIX}:ratelimit"
        client.delete(key)
        now = time.time()
        pipe = client.pipeline()
        pipe.zremrangebyscore(key, 0, now - 60)
        pipe.zadd(key, {str(now): now})
        pipe.zcard(key)
        pipe.expire(key, 60)
        results = pipe.exec()
        assert len(results) == 4, f"pipeline returned {len(results)} results, expected 4"
        assert int(results[2]) == 1, f"zcard returned {results[2]!r}, expected 1"
        client.delete(key)

    check("pipeline: zremrangebyscore/zadd/zcard/expire  [rate limiter]", sliding_window)

    print()
    if failures:
        print(f"{failures} check(s) failed — the app will break on those paths.")
        return 1
    print("All Redis command shapes supported.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
