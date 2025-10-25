from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional
from uuid import uuid4

from apps.api.observability import DLQ_SIZE
from apps.api.redis_client import get_redis

DLQ_PREFIX = "syntheia:dlq"
ID_SET_KEY = f"{DLQ_PREFIX}:ids"
INDEX_KEY = f"{DLQ_PREFIX}:index"


def _key(message_id: str) -> str:
    return f"{DLQ_PREFIX}:{message_id}"


def _touch_size(redis) -> None:
    try:
        DLQ_SIZE.set(redis.scard(ID_SET_KEY))
    except Exception:  # pragma: no cover - metrics best effort
        pass


def push_to_dlq(task: str, action: str, payload: dict[str, Any], reason: str) -> str:
    redis = get_redis()
    message_id = str(uuid4())
    entry = {
        "id": message_id,
        "task": task,
        "action": action,
        "payload": payload,
        "reason": reason,
        "status": "pending",
        "created_at": time.time(),
    }
    redis.set(_key(message_id), json.dumps(entry))
    redis.sadd(ID_SET_KEY, message_id)
    redis.zadd(INDEX_KEY, {message_id: entry["created_at"]})
    _touch_size(redis)
    return message_id


def list_messages(status: str | None, limit: int, cursor: int) -> dict[str, Any]:
    redis = get_redis()
    limit = max(1, min(limit, 100))
    cursor = max(0, cursor)
    ids = redis.zrange(INDEX_KEY, cursor, cursor + limit - 1)
    items: list[dict[str, Any]] = []
    for message_id in ids:
        entry = get_message(message_id)
        if not entry:
            continue
        if status and entry.get("status") != status:
            continue
        items.append(entry)
    next_cursor = cursor + limit if len(ids) == limit else None
    return {"items": items, "next_cursor": next_cursor}


def get_message(message_id: str) -> Optional[Dict[str, Any]]:
    redis = get_redis()
    raw = redis.get(_key(message_id))
    if not raw:
        return None
    return json.loads(raw)


def set_status(message_id: str, status: str) -> None:
    redis = get_redis()
    entry = get_message(message_id)
    if not entry:
        return
    entry["status"] = status
    redis.set(_key(message_id), json.dumps(entry))


def delete_message(message_id: str) -> None:
    redis = get_redis()
    redis.delete(_key(message_id))
    redis.srem(ID_SET_KEY, message_id)
    redis.zrem(INDEX_KEY, message_id)
    _touch_size(redis)
