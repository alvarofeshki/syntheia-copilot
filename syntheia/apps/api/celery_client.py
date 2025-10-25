from __future__ import annotations

from celery.result import AsyncResult

from apps.worker.celery_app import celery_app


def dispatch_action(action: str, payload: dict) -> AsyncResult:
    task_name = f"apps.worker.tasks.{action}"
    return celery_app.send_task(task_name, args=[payload], queue="default")
