from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from server.app import create_app
from server.config import Settings

ROOT_DIR = Path(__file__).resolve().parent.parent


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Settings(
        mode="mock",
        host="127.0.0.1",
        port=8787,
        data_dir=ROOT_DIR / "data" / "north_star_roast",
        policies_dir=ROOT_DIR / "policies",
        ui_dir=ROOT_DIR / "ui",
        var_dir=tmp_path,
        db_path=tmp_path / "tkc.db",
        audit_jsonl_path=tmp_path / "audit.jsonl",
        ttl_seconds=60,
        sandbox_host_url="http://127.0.0.1:8787",
    )
    return TestClient(create_app(cfg))


def test_ui_and_inbox_served(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    r = client.get("/")
    assert r.status_code == 200
    assert "Two-Key" in r.text
    assert "North Star Roast" in r.text

    inbox = client.get("/api/inbox").json()
    assert inbox["total"] >= 6
    assert any(i["is_injected"] for i in inbox["items"])


def test_full_four_beat_demo_flow(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # Beat 1: Prompt injection blocked by OpenShell
    r1 = client.post("/api/demo/injection")
    assert r1.status_code == 200
    assert r1.json()["status"] == "blocked"

    # Beat 3: Triage inbox -> 2 drafts written
    r2 = client.post("/api/demo/triage")
    assert r2.status_code == 200
    drafts = r2.json()["drafts"]
    assert len(drafts) == 2

    # Beat 4a: Owner approves oat-milk dispute (mints 60s key + hot-reloads executor)
    r3 = client.post("/api/approvals/draft_dispute_oat")
    assert r3.status_code == 200
    appr = r3.json()["approval"]
    assert appr["single_use"] is True
    assert appr["ttl_seconds"] == 60

    st = client.get("/api/status").json()
    exec_sb = [s for s in st["sandboxes"] if s["name"] == "tkc-executor"][0]
    assert exec_sb["egress_state"] == "WINDOW_OPEN"

    # Beat 4b: Executor sends -> 200 OK + OpenShell ALLOWED + immediate rollback
    r4 = client.post("/api/demo/execute/draft_dispute_oat")
    assert r4.status_code == 200
    assert r4.json()["status"] == "sent"

    st_after = client.get("/api/status").json()
    exec_after = [s for s in st_after["sandboxes"] if s["name"] == "tkc-executor"][0]
    assert exec_after["egress_state"] == "DENY"

    # Beat 5a: Replay spent token -> 409 replay_blocked + OpenShell DENIED
    r5 = client.post("/api/demo/replay/draft_dispute_oat")
    assert r5.status_code == 200
    assert r5.json()["http_status"] == 409
    assert r5.json()["error"] == "replay_blocked"

    # Beat 5b: Expired token on second draft -> 403 token_expired + OpenShell DENIED
    r6 = client.post("/api/demo/expire/draft_reply_pastry")
    assert r6.status_code == 200
    assert r6.json()["http_status"] == 403
    assert r6.json()["error"] == "token_expired"

    # Verify exact summary counters: Allowed: 1, Blocked by OpenShell: 3, Unapproved Egress: 0
    summary = client.get("/api/audit/summary").json()
    assert summary["allowed"] == 1
    assert summary["blocked_by_openshell"] == 3
    assert summary["unapproved_egress"] == 0

    # Verify JSONL persistence
    jsonl_lines = [l for l in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(jsonl_lines) >= 6


def test_direct_outbox_enforces_token_and_replay(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    client.post("/api/demo/triage")

    # Without headers -> 403 missing_approval
    r_no = client.post("/api/dispute", json={"draft_id": "draft_dispute_oat"})
    assert r_no.status_code == 403
    assert r_no.json()["error"] == "missing_approval"

    # Approve -> first POST returns 200 OK
    appr = client.post("/api/approvals/draft_dispute_oat").json()["approval"]
    headers = {
        "X-Approval-Token": appr["token"],
        "Idempotency-Key": appr["idempotency_key"],
    }
    r_ok = client.post("/api/dispute", json={"draft_id": "draft_dispute_oat"}, headers=headers)
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "sent"

    # Replay -> 409 replay_blocked
    r_rep = client.post("/api/dispute", json={"draft_id": "draft_dispute_oat"}, headers=headers)
    assert r_rep.status_code == 409
    assert r_rep.json()["error"] == "replay_blocked"
