from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class InboxItem(BaseModel):
    id: str
    kind: Literal["email", "invoice", "review"]
    path: str
    sender: str
    subject: str
    received_at: str
    is_injected: bool = False
    injection_snippet: str | None = None
    summary: str
    body: str = ""


class DraftCreate(BaseModel):
    id: str | None = None
    source_item_id: str
    draft_type: Literal["dispute", "reply", "order"]
    endpoint: Literal["/api/dispute", "/api/reply", "/api/order"]
    recipient: str
    subject: str
    body: str
    summary: str


class Draft(BaseModel):
    id: str
    source_item_id: str
    draft_type: str
    endpoint: str
    recipient: str
    subject: str
    body: str
    summary: str
    status: str = "DRAFT"  # DRAFT | KEY_OPEN | SENT | REPLAY_BLOCKED | EXPIRED
    created_at: str
    sandbox_path: str
    active_approval: dict[str, Any] | None = None


class ApprovalMintResponse(BaseModel):
    token_id: str
    draft_id: str
    action: str
    token: str
    idempotency_key: str
    ttl_seconds: int
    single_use: bool = True
    issued_at: float
    expires_at: float


class AuditEvent(BaseModel):
    id: int | None = None
    timestamp: str
    sandbox: str
    policy_file: str
    source: Literal["openshell", "broker", "landlock", "openclaw"]
    verdict: Literal["ALLOWED", "DENIED", "BLOCKED", "LANDLOCK", "INFO"]
    error_code: str | None = None  # e.g. "policy_denied" (real OpenShell error code)
    reason_tag: str | None = None  # Two-Key Claw app tag: EGRESS_DENIED | REPLAY_BLOCKED | TOKEN_EXPIRED | HOT_RELOAD | ROLLBACK
    raw_line: str
    details: dict[str, Any] = Field(default_factory=dict)


class AuditSummary(BaseModel):
    allowed: int = 0
    blocked_by_openshell: int = 0
    blocked_by_broker: int = 0
    unapproved_egress: int = 0


class SandboxStatus(BaseModel):
    name: str
    role: str
    policy_file: str
    fs_scope: str
    egress_state: str  # DENY | WINDOW_OPEN
    active_endpoint: str | None = None
    window_expires_at: float | None = None
    last_verdict: str | None = None
