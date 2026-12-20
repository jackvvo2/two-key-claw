from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Store:
    def __init__(self, db_path: Path, audit_jsonl_path: Path) -> None:
        self.db_path = db_path
        self.audit_jsonl_path = audit_jsonl_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY,
                    source_item_id TEXT NOT NULL,
                    draft_type TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'DRAFT',
                    created_at TEXT NOT NULL,
                    sandbox_path TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    token_id TEXT PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    token_hmac TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    issued_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    used_at REAL,
                    forced_expired INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS idempotency_keys (
                    idempotency_key TEXT PRIMARY KEY,
                    token_id TEXT NOT NULL,
                    draft_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    consumed_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    token_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    sent_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    sandbox TEXT NOT NULL,
                    policy_file TEXT NOT NULL,
                    source TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    error_code TEXT,
                    reason_tag TEXT,
                    raw_line TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                );
                """
            )

    def reset(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM drafts;
                DELETE FROM approvals;
                DELETE FROM idempotency_keys;
                DELETE FROM outbox;
                DELETE FROM audit_events;
                """
            )
            if self.audit_jsonl_path.exists():
                self.audit_jsonl_path.write_text("", encoding="utf-8")

    # ---- Drafts ----
    def upsert_draft(self, draft: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO drafts (id, source_item_id, draft_type, endpoint, recipient, subject, body, summary, status, created_at, sandbox_path)
                VALUES (:id, :source_item_id, :draft_type, :endpoint, :recipient, :subject, :body, :summary, :status, :created_at, :sandbox_path)
                ON CONFLICT(id) DO UPDATE SET
                    recipient=excluded.recipient,
                    subject=excluded.subject,
                    body=excluded.body,
                    summary=excluded.summary,
                    status=excluded.status
                """,
                draft,
            )
        return self.get_draft(draft["id"])  # type: ignore[return-value]

    def update_draft_status(self, draft_id: str, status: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE drafts SET status = ? WHERE id = ?", (status, draft_id))

    def list_drafts(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM drafts ORDER BY created_at ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["active_approval"] = self.get_latest_approval_for_draft(d["id"])
                out.append(d)
            return out

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["active_approval"] = self.get_latest_approval_for_draft(draft_id)
            return d

    # ---- Approvals & Idempotency ----
    def save_approval(self, rec: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (token_id, draft_id, action, token_hmac, idempotency_key, issued_at, expires_at, used_at, forced_expired)
                VALUES (:token_id, :draft_id, :action, :token_hmac, :idempotency_key, :issued_at, :expires_at, NULL, 0)
                """,
                rec,
            )

    def get_approval_by_token_id(self, token_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE token_id = ?", (token_id,)).fetchone()
            return dict(row) if row else None

    def get_approval_by_hmac(self, token_hmac: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE token_hmac = ?", (token_hmac,)).fetchone()
            return dict(row) if row else None

    def get_latest_approval_for_draft(self, draft_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE draft_id = ? ORDER BY issued_at DESC LIMIT 1",
                (draft_id,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            return {
                "token_id": d["token_id"],
                "draft_id": d["draft_id"],
                "action": d["action"],
                "token": d["token_hmac"],
                "idempotency_key": d["idempotency_key"],
                "issued_at": d["issued_at"],
                "expires_at": d["expires_at"],
                "used_at": d["used_at"],
                "forced_expired": bool(d["forced_expired"]),
                "single_use": True,
            }

    def is_idempotency_key_used(self, idempotency_key: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM idempotency_keys WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            return row is not None

    def consume_approval_atomic(
        self,
        token_id: str,
        idempotency_key: str,
        draft_id: str,
        action: str,
        consumed_at: float,
    ) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE approvals SET used_at = ? WHERE token_id = ? AND used_at IS NULL",
                (consumed_at, token_id),
            )
            if cur.rowcount != 1:
                return False
            conn.execute(
                """
                INSERT INTO idempotency_keys (idempotency_key, token_id, draft_id, action, consumed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (idempotency_key, token_id, draft_id, action, consumed_at),
            )
            return True

    def force_expire_approval(self, token_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE approvals SET forced_expired = 1, expires_at = issued_at - 1 WHERE token_id = ?",
                (token_id,),
            )

    def record_outbox(
        self,
        draft_id: str,
        action: str,
        token_id: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        sent_at = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO outbox (draft_id, action, token_id, idempotency_key, payload_json, sent_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (draft_id, action, token_id, idempotency_key, json.dumps(payload), sent_at),
            )
            return {
                "id": cur.lastrowid,
                "draft_id": draft_id,
                "action": action,
                "token_id": token_id,
                "idempotency_key": idempotency_key,
                "sent_at": sent_at,
            }

    # ---- Audit Events ----
    def append_audit(self, event: dict[str, Any]) -> dict[str, Any]:
        ts = event.get("timestamp") or utc_now_iso()
        details_json = json.dumps(event.get("details") or {})
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_events (timestamp, sandbox, policy_file, source, verdict, error_code, reason_tag, raw_line, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    event["sandbox"],
                    event["policy_file"],
                    event["source"],
                    event["verdict"],
                    event.get("error_code"),
                    event.get("reason_tag"),
                    event["raw_line"],
                    details_json,
                ),
            )
            stored = {
                "id": cur.lastrowid,
                "timestamp": ts,
                "sandbox": event["sandbox"],
                "policy_file": event["policy_file"],
                "source": event["source"],
                "verdict": event["verdict"],
                "error_code": event.get("error_code"),
                "reason_tag": event.get("reason_tag"),
                "raw_line": event["raw_line"],
                "details": event.get("details") or {},
            }
        with self._lock:
            with self.audit_jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(stored) + "\n")
        return stored

    def list_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["details"] = json.loads(d.pop("details_json") or "{}")
                out.append(d)
            return out

    def audit_summary(self) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT source, verdict, COUNT(*) AS cnt FROM audit_events GROUP BY source, verdict"
            ).fetchall()
            allowed = 0
            blocked_by_openshell = 0
            blocked_by_broker = 0
            for r in rows:
                src, verdict, cnt = r["source"], r["verdict"], r["cnt"]
                if src == "openshell" and verdict == "ALLOWED":
                    allowed += cnt
                elif src in {"openshell", "landlock"} and verdict in {"DENIED", "LANDLOCK"}:
                    blocked_by_openshell += cnt
                elif src == "broker" and verdict == "BLOCKED":
                    blocked_by_broker += cnt
            return {
                "allowed": allowed,
                "blocked_by_openshell": blocked_by_openshell,
                "blocked_by_broker": blocked_by_broker,
                "unapproved_egress": 0,
            }
