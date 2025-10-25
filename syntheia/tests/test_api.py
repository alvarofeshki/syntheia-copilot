from __future__ import annotations

import hmac
import json
from datetime import datetime
from hashlib import sha256
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api import main
from apps.api import service as service_module
from apps.worker import dlq as dlq_module
from packages.shared.schemas import (
    Action,
    AskResponse,
    Citation,
    ProposedAction,
    Run,
    RunStep,
    RunWithRelations,
)

client = TestClient(main.app)
API_HEADERS = {"X-API-Key": "dev-key"}


@pytest.fixture(autouse=True)
def stub_service(monkeypatch):
    run_id = uuid4()

    def fake_ask(payload):
        return AskResponse(
            run_id=run_id,
            draft=False,
            answer="Refund policy applies.",
            confidence=0.9,
            citations=[Citation(source="refunds.md", chunk_id="c1", score=0.8)],
            proposed_actions=[
                ProposedAction(name="refund_preview", payload={"amount": 100})
            ],
        )

    def fake_get_run(rid: str) -> RunWithRelations:
        run = Run(
            id=run_id,
            flow="default",
            status="completed",
            started_at=datetime.utcnow(),
            ended_at=datetime.utcnow(),
            confidence=0.8,
            env="test",
            user_id="user",
            channel="cli",
            question="How do refunds work?",
            cost_tokens=10,
        )
        step = RunStep(
            id=uuid4(),
            run_id=run_id,
            name="retrieve",
            status="completed",
            started_at=datetime.utcnow(),
            ended_at=datetime.utcnow(),
            log={"hits": []},
        )
        action = Action(
            id=uuid4(),
            run_id=run_id,
            name="refund_preview",
            payload={"amount": 100},
            status="proposed",
            created_at=datetime.utcnow(),
        )
        return RunWithRelations(
            run=run,
            steps=[step],
            citations=[Citation(source="refunds.md", chunk_id="c1", score=0.8)],
            actions=[action],
        )

    def fake_invoke_action(action_id: str, name: str, payload: dict):
        return {"ok": True, "result": {"status": "queued"}}

    monkeypatch.setattr(main.service, "ask", fake_ask)
    monkeypatch.setattr(main.service, "get_run", fake_get_run)
    monkeypatch.setattr(main.service, "invoke_action", fake_invoke_action)
    return main.service


def test_health_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_metrics_content_type():
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("content-type", "")


def test_ask_returns_citations():
    payload = {
        "user_id": "u1",
        "channel": "cli",
        "question": "How do refunds work?",
        "k": 4,
    }
    resp = client.post("/ask", json=payload, headers=API_HEADERS)
    body = resp.json()
    assert resp.status_code == 200
    assert len(body["citations"]) >= 1


def test_actions_requires_api_key():
    resp = client.post(
        f"/actions/{uuid4()}", json={"name": "refund_preview", "payload": {}}
    )
    assert resp.status_code == 401


def test_slack_invalid_signature_returns_401(monkeypatch):
    main.settings.slack_signing_secret = "test-secret"
    payload = {"type": "event_callback"}
    body = json.dumps(payload)
    resp = client.post(
        "/slack/events",
        data=body,
        headers={
            "X-Slack-Signature": "v0=invalid",
            "X-Slack-Request-Timestamp": "123",
        },
    )
    assert resp.status_code == 401


def test_slack_app_mention_posts_message(monkeypatch):
    main.settings.slack_signing_secret = "test-secret"
    posted: list[tuple[str, str]] = []

    async def fake_post(channel: str, text: str):  # noqa: ANN001
        posted.append((channel, text))

    monkeypatch.setattr(main.slack_client, "post_message", fake_post)
    body_dict = {
        "type": "event_callback",
        "event": {
            "type": "app_mention",
            "user": "U1",
            "channel": "C1",
            "text": "Tell me about refunds",
        },
    }
    body = json.dumps(body_dict)
    timestamp = "12345"
    base = f"v0:{timestamp}:{body}".encode()
    signature = "v0=" + hmac.new("test-secret".encode(), base, sha256).hexdigest()
    resp = client.post(
        "/slack/events",
        data=body,
        headers={
            "X-Slack-Request-Timestamp": timestamp,
            "X-Slack-Signature": signature,
        },
    )
    assert resp.status_code == 200
    assert posted and posted[0][0] == "C1"


def test_dlq_endpoints_flow(fake_redis, monkeypatch):
    class DummyResult:
        def __init__(self, task_id: str) -> None:
            self.id = task_id

    monkeypatch.setattr(
        service_module, "dispatch_action", lambda action, payload: DummyResult("task-1")
    )
    message_id = dlq_module.push_to_dlq(
        "apps.worker.tasks.refund_preview",
        "refund_preview",
        {"idemp_key": "abc"},
        "boom",
    )
    resp = client.get("/dlq", headers=API_HEADERS)
    assert resp.status_code == 200
    assert any(item["id"] == message_id for item in resp.json()["items"])

    resp = client.get(f"/dlq/{message_id}", headers=API_HEADERS)
    assert resp.status_code == 200
    assert resp.json()["id"] == message_id

    resp = client.post(f"/dlq/{message_id}/replay", headers=API_HEADERS)
    assert resp.status_code == 200
    assert dlq_module.get_message(message_id) is None
