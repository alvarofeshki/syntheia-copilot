from __future__ import annotations

import copy
from typing import Any

import pytest

from apps.api import redis_client
from apps.worker import dlq as dlq_module
from apps.worker import idempotency as idemp_module


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.sets: dict[str, set[str]] = {}
        self.sorted: dict[str, list[tuple[float, str]]] = {}

    def set(
        self, key: str, value: Any, nx: bool = False, ex: int | None = None
    ):  # noqa: ARG002
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def get(self, key: str):
        return self.store.get(key)

    def delete(self, key: str):
        self.store.pop(key, None)

    def sadd(self, key: str, value: str):
        self.sets.setdefault(key, set()).add(value)

    def srem(self, key: str, value: str):
        if key in self.sets:
            self.sets[key].discard(value)

    def scard(self, key: str) -> int:
        return len(self.sets.get(key, set()))

    def setnx(self, key: str, value: str):
        return self.set(key, value, nx=True)

    def expire(self, key: str, ex: int):  # noqa: ARG002
        return True

    def zadd(self, key: str, mapping: dict[str, float]):
        lst = self.sorted.setdefault(key, [])
        for member, score in mapping.items():
            lst = [item for item in lst if item[1] != member]
            lst.append((score, member))
        lst.sort(key=lambda item: item[0])
        self.sorted[key] = lst

    def zrange(self, key: str, start: int, end: int):
        lst = self.sorted.get(key, [])
        if end == -1:
            end = len(lst) - 1
        slice_ = lst[start : end + 1]
        return [member for _, member in slice_]

    def zrem(self, key: str, member: str):
        lst = self.sorted.get(key, [])
        self.sorted[key] = [item for item in lst if item[1] != member]


@pytest.fixture
def fake_redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(redis_client, "get_redis", lambda: fake)
    monkeypatch.setattr(idemp_module, "get_redis", lambda: fake)
    monkeypatch.setattr(dlq_module, "get_redis", lambda: fake)
    return fake
