from __future__ import annotations

import json
import time
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from packages.shared.schemas import ActionInvokeRequest, AskRequest, AskResponse

from .config import get_settings
from .logging_utils import setup_logging_filters
from .observability import REQUEST_COUNTER, REQUEST_LATENCY, setup_tracing
from .security import api_key_guard, mask_pii, verify_hmac, verify_slack_signature
from .service import CopilotService
from .slack import slack_client

settings = get_settings()
service = CopilotService()
app = FastAPI(title="Syntheia Copilot API", version="0.1.0")
setup_tracing(app)
setup_logging_filters()


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start
    route_obj = request.scope.get("route")
    route = route_obj.path if route_obj else request.url.path
    REQUEST_COUNTER.labels(
        route=route, method=request.method, status=response.status_code
    ).inc()
    REQUEST_LATENCY.labels(route=route, method=request.method).observe(duration)
    return response


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/metrics")
def metrics() -> Response:
    data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(api_key_guard)])
def ask(payload: AskRequest) -> AskResponse:
    return service.ask(payload)


@app.get("/runs/{run_id}", dependencies=[Depends(api_key_guard)])
def get_run(run_id: UUID):
    record = service.get_run(str(run_id))
    return record.model_dump(mode="json")


@app.post("/actions/{action_id}", dependencies=[Depends(api_key_guard)])
def actions(action_id: UUID, payload: ActionInvokeRequest):
    return service.invoke_action(str(action_id), payload.name, payload.payload)


@app.get("/dlq", dependencies=[Depends(api_key_guard)])
def list_dlq(status: str | None = None, limit: int = 50, cursor: int = 0):
    return service.list_dlq(status=status, limit=limit, cursor=cursor)


@app.get("/dlq/{message_id}", dependencies=[Depends(api_key_guard)])
def get_dlq_entry(message_id: str):
    return service.get_dlq_entry(message_id)


@app.post("/dlq/{message_id}/replay", dependencies=[Depends(api_key_guard)])
def replay_dlq(message_id: str):
    return service.replay_dead_letter(message_id)


@app.post("/webhooks/copilot", dependencies=[Depends(api_key_guard)])
async def copilot_webhook(
    request: Request, x_signature: str | None = Header(None, alias="X-Signature")
):
    body = await request.body()
    verify_hmac(x_signature, body)
    event = json.loads(body or b"{}")
    masked = mask_pii(event if isinstance(event, dict) else {"raw": event})
    return {"ok": True, "received": masked}


@app.post("/slack/events")
async def slack_events(
    request: Request,
    x_slack_signature: str = Header("", alias="X-Slack-Signature"),
    x_slack_request_timestamp: str = Header("", alias="X-Slack-Request-Timestamp"),
):
    body = await request.body()
    verify_slack_signature(x_slack_request_timestamp, x_slack_signature, body)
    payload = json.loads(body or b"{}")
    if payload.get("type") == "url_verification":
        return JSONResponse(content={"challenge": payload.get("challenge")})
    event = payload.get("event", {})
    if event.get("type") != "app_mention":
        return {"ok": True}
    user_id = event.get("user", "slack-user")
    text = event.get("text", "")
    channel = event.get("channel")
    if not channel:
        return JSONResponse(status_code=400, content={"detail": "Missing channel"})
    ask_payload = AskRequest(
        user_id=user_id, channel="slack", question=text, k=settings.rag_top_k
    )
    response = service.ask(ask_payload)
    citation_snippets = ", ".join(
        f"[#{idx+1} -> {c.source}::{c.chunk_id}]"
        for idx, c in enumerate(response.citations[:2])
    )
    summary = (
        f"{response.answer}\nCitas: {citation_snippets}"
        if citation_snippets
        else response.answer
    )
    await slack_client.post_message(channel, summary)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("apps.api.main:app", host="0.0.0.0", port=8000, reload=True)
