from __future__ import annotations

import random
import time
from typing import Any

from celery.utils.log import get_task_logger

from apps.api.config import get_settings
from apps.api.observability import TASK_COUNTER
from apps.worker.dlq import push_to_dlq
from apps.worker.idempotency import claim_idempotency, release_idempotency

from .celery_app import celery_app

logger = get_task_logger(__name__)
settings = get_settings()
REFUND_LIMIT = settings.refund_limit


def _should_process(task, payload: dict[str, Any]) -> bool:
    key = payload.get("idemp_key")
    if not key:
        return True
    if task.request.retries > 0:
        return True
    claimed = claim_idempotency(key)
    if not claimed:
        logger.info(
            "Duplicate action suppressed", extra={"idemp_key": key, "task": task.name}
        )
        return False
    return True


def _retry_or_dlq(task, payload: dict[str, Any], exc: Exception, action_name: str):
    if task.request.retries >= task.max_retries:
        release_idempotency(payload.get("idemp_key"))
        dlq_id = push_to_dlq(task.name, action_name, payload, str(exc))
        _mark(action_name, "failed")
        logger.error(
            "Task moved to DLQ",
            extra={"task": task.name, "dlq_id": dlq_id, "error": str(exc)},
        )
        raise exc
    delay = min(60, 2 ** (task.request.retries + 1))
    _mark(action_name, "retry")
    logger.warning(
        "Retrying task",
        extra={"task": task.name, "retries": task.request.retries + 1, "delay": delay},
    )
    raise task.retry(exc=exc, countdown=delay)


@celery_app.task(bind=True, max_retries=5, name="apps.worker.tasks.create_ticket")
def create_ticket(self, payload: dict[str, Any]) -> dict[str, Any]:
    logger.info("Creating ticket", extra={"payload": payload})
    if not _should_process(self, payload):
        _mark("create_ticket", "duplicate")
        return {"status": "duplicate", "payload": payload}
    try:
        if random.random() < 0.05:
            raise RuntimeError("Transient ticket service error")
        ticket_id = f"TCK-{int(time.time())}"
        _mark("create_ticket", "succeeded")
        return {"ticket_id": ticket_id, "status": "created", "payload": payload}
    except Exception as exc:  # pragma: no cover - network randomness
        _retry_or_dlq(self, payload, exc, "create_ticket")
        return {"status": "error", "message": str(exc)}


@celery_app.task(bind=True, max_retries=5, name="apps.worker.tasks.refund_preview")
def refund_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
    logger.info("Calculating refund preview", extra={"payload": payload})
    if not _should_process(self, payload):
        _mark("refund_preview", "duplicate")
        return {"status": "duplicate", "payload": payload}
    try:
        amount = float(payload.get("amount", 0))
        if amount <= 0:
            raise ValueError("amount required")
        if amount > REFUND_LIMIT:
            raise ValueError(f"amount exceeds limit {REFUND_LIMIT}")
        preview = amount * 0.9
        _mark("refund_preview", "succeeded")
        return {
            "eligible": True,
            "preview_amount": preview,
            "currency": payload.get("currency", "USD"),
        }
    except Exception as exc:
        _retry_or_dlq(self, payload, exc, "refund_preview")
        return {"status": "error", "message": str(exc)}


def _mark(task_name: str, state: str) -> None:
    TASK_COUNTER.labels(task=task_name, state=state).inc()
