from __future__ import annotations

import subprocess
from pathlib import Path
import yaml

from server.config import Settings
from server.db import Store
from server.openshell import (
    OpenShellController,
    build_policy_set_cmd,
    build_sandbox_exec_cmd,
    generate_scoped_approved_policy,
    parse_openshell_line,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openshell_logs" / "sample_logs.txt"
ROOT_DIR = Path(__file__).resolve().parent.parent


def test_parse_all_documented_openshell_log_formats() -> None:
    lines = [l for l in FIXTURE.read_text(encoding="utf-8").splitlines() if l.strip()]
    parsed = [parse_openshell_line(l, sandbox="tkc-reader") for l in lines]
    assert all(p is not None for p in parsed)

    assert parsed[0]["verdict"] == "ALLOWED"
    assert parsed[0]["error_code"] is None

    assert parsed[1]["verdict"] == "ALLOWED"
    assert parsed[1]["details"]["event"] == "HTTP:POST"

    assert parsed[2]["verdict"] == "DENIED"
    assert parsed[2]["error_code"] == "policy_denied"
    assert parsed[2]["details"]["reason"] == "no matching policy"

    assert parsed[3]["verdict"] == "DENIED"
    assert parsed[3]["error_code"] == "policy_denied"

    assert parsed[4]["source"] == "landlock"
    assert parsed[4]["verdict"] == "LANDLOCK"


def test_scoped_approved_policy_narrows_to_single_endpoint(tmp_path: Path) -> None:
    out = generate_scoped_approved_policy(
        ROOT_DIR / "policies" / "executor.approved.yaml",
        "/api/dispute",
        tmp_path / "executor.active.yaml",
    )
    doc = yaml.safe_load(out.read_text(encoding="utf-8"))
    rules = doc["network_policies"]["mock_backoffice_approved"]["endpoints"][0]["rules"]
    assert rules == [{"allow": {"method": "POST", "path": "/api/dispute"}}]


def test_live_hot_reload_and_rollback_command_construction(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake_runner(cmd: list[str], **_kwargs) -> subprocess.CompletedProcess:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    cfg = Settings(
        mode="live",
        host="127.0.0.1",
        port=8787,
        data_dir=ROOT_DIR / "data" / "north_star_roast",
        policies_dir=ROOT_DIR / "policies",
        ui_dir=ROOT_DIR / "ui",
        var_dir=tmp_path,
        db_path=tmp_path / "tkc.db",
        audit_jsonl_path=tmp_path / "audit.jsonl",
        ttl_seconds=60,
        sandbox_host_url="http://host.openshell.internal:8787",
    )
    store = Store(cfg.db_path, cfg.audit_jsonl_path)
    ctrl = OpenShellController(settings=cfg, store=store, runner=fake_runner)

    ctrl.hot_reload_executor("/api/dispute", "tkc_deadbeef", expires_at=9_999_999_999.0)
    assert ctrl.sandboxes["tkc-executor"]["egress_state"] == "WINDOW_OPEN"
    assert calls[0][:4] == ["openshell", "policy", "set", "tkc-executor"]
    assert "--wait" in calls[0]

    ctrl.rollback_executor(reason="single_use_consumed")
    assert ctrl.sandboxes["tkc-executor"]["egress_state"] == "DENY"
    assert calls[1] == build_policy_set_cmd("tkc-executor", ROOT_DIR / "policies" / "executor.yaml")

    exec_cmd = build_sandbox_exec_cmd("tkc-reader", ["/bin/ls", "/sandbox/inbox"])
    assert exec_cmd == ["openshell", "sandbox", "exec", "-n", "tkc-reader", "--no-login-shell", "--", "/bin/ls", "/sandbox/inbox"]
