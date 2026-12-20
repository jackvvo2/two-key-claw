from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Callable

from server.db import Store


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    http_status: int
    code: str  # ok | missing_approval | replay_blocked | token_expired | token_mismatch
    message: str
    token_id: str | None = None
    draft_id: str | None = None
    action: str | None = None


class TokenBroker:
    """Single-use, time-bounded (60s) HMAC-SHA256 approval token broker with idempotency enforcement."""

    def __init__(
        self,
        store: Store,
        ttl_seconds: int = 60,
        secret: bytes | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.ttl_seconds = ttl_seconds
        self._secret = secret or secrets.token_bytes(32)
        self._clock = clock

    def _sign(self, token_id: str, draft_id: str, action: str, expires_at: int) -> str:
        payload = f"{token_id}|{draft_id}|{action}|{expires_at}".encode("utf-8")
        digest = hmac.new(self._secret, payload, hashlib.sha256).hexdigest()
        return f"{token_id}.{digest}"

    def mint(self, draft_id: str, action: str, ttl_seconds: int | None = None) -> dict:
        ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds
        now = self._clock()
        expires_at = int(now) + ttl
        token_id = f"tkc_{secrets.token_hex(4)}"
        idempotency_key = str(uuid.uuid4())
        token = self._sign(token_id, draft_id, action, expires_at)
        rec = {
            "token_id": token_id,
            "draft_id": draft_id,
            "action": action,
            "token_hmac": token,
            "idempotency_key": idempotency_key,
            "issued_at": now,
            "expires_at": float(expires_at),
        }
        self.store.save_approval(rec)
        return {
            "token_id": token_id,
            "draft_id": draft_id,
            "action": action,
            "token": token,
            "idempotency_key": idempotency_key,
            "ttl_seconds": ttl,
            "single_use": True,
            "issued_at": now,
            "expires_at": float(expires_at),
        }

    def verify_and_consume(
        self,
        token: str | None,
        idempotency_key: str | None,
        expected_action: str,
        expected_draft_id: str | None = None,
    ) -> VerifyResult:
        if not token or not idempotency_key:
            return VerifyResult(
                ok=False,
                http_status=403,
                code="missing_approval",
                message="X-Approval-Token and Idempotency-Key headers are required.",
            )

        rec = self.store.get_approval_by_hmac(token)
        if not rec:
            if self.store.is_idempotency_key_used(idempotency_key):
                return VerifyResult(
                    ok=False,
                    http_status=409,
                    code="replay_blocked",
                    message="Idempotency-Key already consumed.",
                )
            return VerifyResult(
                ok=False,
                http_status=403,
                code="missing_approval",
                message="Invalid or unknown approval token.",
            )

        # Verify cryptographic HMAC
        expected_sig = self._sign(
            rec["token_id"], rec["draft_id"], rec["action"], int(rec["expires_at"])
        )
        # Note: if forced_expired mutated expires_at, check forced_expired before sig mismatch
        if rec["forced_expired"]:
            return VerifyResult(
                ok=False,
                http_status=403,
                code="token_expired",
                message=f"Approval token {rec['token_id']} expired after 60s window.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        if not hmac.compare_digest(token, expected_sig):
            return VerifyResult(
                ok=False,
                http_status=403,
                code="missing_approval",
                message="Approval token signature verification failed.",
                token_id=rec["token_id"],
            )

        # Check replay BEFORE expiry so replaying a consumed token always returns 409 replay_blocked
        if rec["used_at"] is not None or self.store.is_idempotency_key_used(idempotency_key):
            return VerifyResult(
                ok=False,
                http_status=409,
                code="replay_blocked",
                message=f"Replay blocked: token {rec['token_id']} / idempotency key already spent.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        now = self._clock()
        if now > float(rec["expires_at"]):
            return VerifyResult(
                ok=False,
                http_status=403,
                code="token_expired",
                message=f"Approval token {rec['token_id']} expired (TTL 60s exceeded).",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        if rec["action"] != expected_action:
            return VerifyResult(
                ok=False,
                http_status=403,
                code="token_mismatch",
                message=f"Token bound to {rec['action']}, cannot call {expected_action}.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        if expected_draft_id and rec["draft_id"] != expected_draft_id:
            return VerifyResult(
                ok=False,
                http_status=403,
                code="token_mismatch",
                message=f"Token bound to draft {rec['draft_id']}, not {expected_draft_id}.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        if idempotency_key != rec["idempotency_key"]:
            return VerifyResult(
                ok=False,
                http_status=403,
                code="token_mismatch",
                message="Idempotency-Key does not match minted approval token.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        consumed = self.store.consume_approval_atomic(
            token_id=rec["token_id"],
            idempotency_key=idempotency_key,
            draft_id=rec["draft_id"],
            action=rec["action"],
            consumed_at=now,
        )
        if not consumed:
            return VerifyResult(
                ok=False,
                http_status=409,
                code="replay_blocked",
                message=f"Concurrent replay blocked for token {rec['token_id']}.",
                token_id=rec["token_id"],
                draft_id=rec["draft_id"],
                action=rec["action"],
            )

        return VerifyResult(
            ok=True,
            http_status=200,
            code="ok",
            message=f"Approval token {rec['token_id']} consumed.",
            token_id=rec["token_id"],
            draft_id=rec["draft_id"],
            action=rec["action"],
        )
