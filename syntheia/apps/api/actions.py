from __future__ import annotations

from datetime import datetime
from typing import Any, List

from packages.shared.schemas import ProposedAction

from .celery_client import dispatch_action
from .config import get_settings
from .models import Action as ActionModel
from .observability import TASK_COUNTER

settings = get_settings()


def infer_actions(question: str) -> List[ProposedAction]:
    proposals: List[ProposedAction] = []
    text = question.lower()
    if "refund" in text and "refund_preview" in settings.action_whitelist:
        proposals.append(
            ProposedAction(
                name="refund_preview",
                payload={
                    "reason": "customer_refund_inquiry",
                    "amount": 100,
                    "currency": "USD",
                },
            )
        )
    if (
        any(keyword in text for keyword in ["ticket", "bug", "incident"])
        and "create_ticket" in settings.action_whitelist
    ):
        proposals.append(
            ProposedAction(
                name="create_ticket",
                payload={"summary": question[:200], "severity": "medium"},
            )
        )
    return proposals


def trigger_action(action: ActionModel) -> dict[str, Any]:
    result = dispatch_action(action.name, action.payload)
    action.status = "queued"
    action.created_at = datetime.utcnow()
    TASK_COUNTER.labels(task=action.name, state="queued").inc()
    return {"task_id": result.id, "status": "queued"}
