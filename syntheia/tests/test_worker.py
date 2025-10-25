from __future__ import annotations

import copy

import pytest

from apps.worker import dlq as dlq_module
from apps.worker import tasks


def test_idempotency_prevents_duplicates(fake_redis, monkeypatch):  # noqa: ARG001
    monkeypatch.setattr(tasks.random, "random", lambda: 0.5)
    payload = {"idemp_key": "abc", "amount": 150}
    first = tasks.create_ticket.run(copy.deepcopy(payload))
    second = tasks.create_ticket.run(copy.deepcopy(payload))
    assert first["status"] == "created"
    assert second["status"] == "duplicate"


def test_dlq_roundtrip(fake_redis):  # noqa: ARG001
    message_id = dlq_module.push_to_dlq(
        "apps.worker.tasks.create_ticket", "create_ticket", {"idemp_key": "abc"}, "boom"
    )
    entry = dlq_module.get_message(message_id)
    assert entry is not None
    assert entry["payload"]["idemp_key"] == "abc"
    dlq_module.delete_message(message_id)
    assert dlq_module.get_message(message_id) is None
