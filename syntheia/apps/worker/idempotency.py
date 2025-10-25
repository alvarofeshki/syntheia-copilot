from __future__ import annotations

from typing import Any

from apps.api.redis_client import get_redis

IDEMP_PREFIX = "syntheia:idemp"


def _key(key: str) -> str:
    return f"{IDEMP_PREFIX}:{key}"


def claim_idempotency(key: str, ttl_seconds: int = 3600) -> bool:
    if not key:
        return False
    redis = get_redis()
    return bool(redis.set(_key(key), "1", nx=True, ex=ttl_seconds))


def release_idempotency(key: str) -> None:
    if not key:
        return
    redis = get_redis()
    redis.delete(_key(key))
