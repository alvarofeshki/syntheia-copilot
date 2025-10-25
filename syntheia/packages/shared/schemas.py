from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class Citation(BaseModel):
    source: str
    chunk_id: str
    score: float


class ProposedAction(BaseModel):
    name: str
    payload: dict[str, Any] = Field(default_factory=dict)


class AskRequest(BaseModel):
    user_id: str
    channel: str
    question: str
    k: int = 8


class AskResponse(BaseModel):
    run_id: UUID
    draft: bool = True
    answer: str
    confidence: float
    citations: List[Citation] = Field(default_factory=list)
    proposed_actions: List[ProposedAction] = Field(default_factory=list)


class RunStep(BaseModel):
    id: UUID
    run_id: UUID
    name: str
    status: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    log: dict[str, Any] = Field(default_factory=dict)


class Action(BaseModel):
    id: UUID
    run_id: UUID
    name: str
    payload: dict[str, Any]
    status: str
    created_at: datetime


class ActionInvokeRequest(BaseModel):
    name: str
    payload: dict[str, Any] = Field(default_factory=dict)


class Approval(BaseModel):
    id: UUID
    run_id: UUID
    action_id: UUID
    state: str
    user_id: str
    comment: Optional[str]
    created_at: datetime


class Run(BaseModel):
    id: UUID
    flow: Optional[str]
    status: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    confidence: Optional[float] = None
    env: Optional[str] = None
    user_id: Optional[str]
    channel: Optional[str]
    question: Optional[str]
    cost_tokens: Optional[int]


class RunWithRelations(BaseModel):
    run: Run
    steps: List[RunStep]
    citations: List[Citation]
    actions: List[Action]
