from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from packages.shared.schemas import (
    Action as ActionSchema,
    AskRequest,
    AskResponse,
    Citation as CitationSchema,
    ProposedAction,
    Run as RunSchema,
    RunStep as RunStepSchema,
    RunWithRelations,
)

from apps.worker import dlq as dlq_module

from . import actions as action_logic
from .celery_client import dispatch_action
from .config import get_settings
from .db import get_session
from .models import Action, AuditLog, Citation, Run, RunStep
from .rag import LLMService, RAGPipeline
from .security import hash_payload, mask_pii

settings = get_settings()


class CopilotService:
    def __init__(self) -> None:
        self._rag = RAGPipeline()
        self._llm = LLMService()

    def ask(self, payload: AskRequest) -> AskResponse:
        with get_session() as session:
            run = Run(
                flow="default",
                status="running",
                started_at=datetime.utcnow(),
                user_id=payload.user_id,
                channel=payload.channel,
                question=payload.question,
                env=settings.environment,
            )
            session.add(run)
            session.flush()

            contexts = self._rag.retrieve(
                session, payload.question, min(payload.k, settings.rag_top_k)
            )
            self._record_step(
                session,
                run,
                name="retrieve",
                status="completed",
                log={"hits": [ctx.__dict__ for ctx in contexts]},
            )

            confidence = contexts[0].score if contexts else 0.0
            answer = self._llm.chat(payload.question, contexts)
            if confidence < settings.conf_threshold:
                answer = (
                    "No tengo contexto suficiente para responder con certeza. " + answer
                )

            citations = []
            for ctx in contexts:
                citation = Citation(
                    run_id=run.id,
                    source=ctx.source,
                    chunk_id=ctx.chunk_id,
                    score=ctx.score,
                )
                session.add(citation)
                citations.append(citation)

            proposed = action_logic.infer_actions(payload.question)
            for idx, prop in enumerate(proposed):
                payload_data = dict(prop.payload)
                payload_data.setdefault("event_id", run.id)
                payload_data.setdefault("idemp_key", f"{run.id}:{prop.name}:{idx}")
                prop.payload = payload_data
                action = Action(
                    run_id=run.id,
                    name=prop.name,
                    payload=payload_data,
                    status="proposed",
                    idempotency_key=payload_data["idemp_key"],
                )
                session.add(action)

            run.status = "completed"
            run.confidence = confidence
            run.ended_at = datetime.utcnow()

            self._record_step(
                session,
                run,
                name="answer",
                status="completed",
                log={"answer": answer, "confidence": confidence},
            )

            session.commit()

            citation_models = [
                CitationSchema(source=c.source, chunk_id=c.chunk_id, score=c.score)
                for c in citations
            ]
            return AskResponse(
                run_id=UUID(run.id),
                draft=confidence < settings.conf_threshold,
                answer=answer,
                confidence=confidence,
                citations=citation_models,
                proposed_actions=[
                    ProposedAction(name=a.name, payload=a.payload) for a in proposed
                ],
            )

    def get_run(self, run_id: str) -> RunWithRelations:
        with get_session() as session:
            run = session.get(Run, run_id)
            if not run:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="run not found"
                )
            steps = session.query(RunStep).filter(RunStep.run_id == run_id).all()
            citations = session.query(Citation).filter(Citation.run_id == run_id).all()
            actions = session.query(Action).filter(Action.run_id == run_id).all()
            run_schema = RunSchema(
                id=UUID(run.id),
                flow=run.flow,
                status=run.status,
                started_at=run.started_at,
                ended_at=run.ended_at,
                confidence=run.confidence,
                env=run.env,
                user_id=run.user_id,
                channel=run.channel,
                question=run.question,
                cost_tokens=run.cost_tokens,
            )
            step_schema = [
                RunStepSchema(
                    id=UUID(step.id),
                    run_id=UUID(step.run_id),
                    name=step.name,
                    status=step.status,
                    started_at=step.started_at,
                    ended_at=step.ended_at,
                    log=step.log,
                )
                for step in steps
            ]
            citation_schema = [
                CitationSchema(source=c.source, chunk_id=c.chunk_id, score=c.score)
                for c in citations
            ]
            action_schema = [
                ActionSchema(
                    id=UUID(action.id),
                    run_id=UUID(action.run_id),
                    name=action.name,
                    payload=action.payload,
                    status=action.status,
                    created_at=action.created_at,
                )
                for action in actions
            ]
            return RunWithRelations(
                run=run_schema,
                steps=step_schema,
                citations=citation_schema,
                actions=action_schema,
            )

    def invoke_action(self, action_id: str, name: str, payload: dict) -> dict:
        with get_session() as session:
            action = session.get(Action, action_id)
            if not action:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="action not found"
                )
            if action.name != name or name not in settings.action_whitelist:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="action not allowed"
                )
            incoming_payload = payload or {}
            action.payload = action.payload or {}
            action.payload.update(incoming_payload)
            event_id = (
                action.payload.get("event_id")
                or incoming_payload.get("event_id")
                or action.run_id
            )
            idemp_key = (
                action.payload.get("idemp_key")
                or incoming_payload.get("idemp_key")
                or action.idempotency_key
            )
            if not event_id or not idemp_key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="event_id and idemp_key required",
                )
            action.payload["event_id"] = event_id
            action.payload["idemp_key"] = idemp_key
            action.idempotency_key = idemp_key
            masked_payload = mask_pii(action.payload)
            payload_signature = hash_payload(masked_payload)
            duplicate = (
                session.query(AuditLog)
                .filter(
                    AuditLog.action == name, AuditLog.payload_hash == payload_signature
                )
                .one_or_none()
            )
            if duplicate:
                return {
                    "ok": True,
                    "result": {"status": "duplicate", "audit_id": duplicate.id},
                }
            result = action_logic.trigger_action(action)
            session.add(
                AuditLog(
                    actor="copilot",
                    action=name,
                    payload_hash=payload_signature,
                    result="queued",
                )
            )
            session.commit()
            return {"ok": True, "result": result}

    def list_dlq(self, status: str | None, limit: int, cursor: int) -> dict:
        cursor_int = max(0, int(cursor or 0))
        limit = max(1, min(int(limit or 50), 100))
        return dlq_module.list_messages(status, limit, cursor_int)

    def get_dlq_entry(self, message_id: str) -> dict:
        entry = dlq_module.get_message(message_id)
        if not entry:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="message not found"
            )
        return entry

    def replay_dead_letter(self, message_id: str) -> dict:
        entry = dlq_module.get_message(message_id)
        if not entry:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="message not found"
            )
        action_name = entry.get("action")
        if action_name not in settings.action_whitelist:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="action not allowed"
            )
        payload = entry.get("payload", {})
        result = dispatch_action(action_name, payload)
        dlq_module.set_status(message_id, "replaying")
        dlq_module.delete_message(message_id)
        return {"ok": True, "result": {"task_id": result.id, "status": "replayed"}}

    @staticmethod
    def _record_step(session, run: Run, name: str, status: str, log: dict) -> None:
        masked_log = mask_pii(log)
        now = datetime.utcnow()
        step = RunStep(
            run_id=run.id,
            name=name,
            status=status,
            log=masked_log,
            started_at=now,
            ended_at=now,
        )
        session.add(step)
