from __future__ import annotations

from pathlib import Path
import yaml

POLICIES_DIR = Path(__file__).resolve().parent.parent / "policies"
ALLOWED_TOP_KEYS = {
    "version",
    "filesystem_policy",
    "landlock",
    "process",
    "network_policies",
    "network_middlewares",
}


def _load(name: str) -> dict:
    return yaml.safe_load((POLICIES_DIR / name).read_text(encoding="utf-8"))


def test_all_four_policies_valid_schema() -> None:
    for name in ("reader.yaml", "drafter.yaml", "executor.yaml", "executor.approved.yaml"):
        doc = _load(name)
        assert doc["version"] == 1
        assert set(doc.keys()).issubset(ALLOWED_TOP_KEYS), f"Unknown keys in {name}"
        assert doc["filesystem_policy"]["include_workdir"] is False
        assert doc["landlock"]["compatibility"] == "hard_requirement"


def test_base_policies_deny_all_egress() -> None:
    for name in ("reader.yaml", "drafter.yaml", "executor.yaml"):
        doc = _load(name)
        assert doc["network_policies"] == {}, f"{name} must have empty network_policies"


def test_separation_of_filesystem_duties() -> None:
    reader = _load("reader.yaml")["filesystem_policy"]
    drafter = _load("drafter.yaml")["filesystem_policy"]
    executor = _load("executor.yaml")["filesystem_policy"]

    assert "/sandbox/inbox" in reader["read_only"]
    assert "/sandbox/drafts" not in reader["read_write"]

    assert "/sandbox/inbox" not in drafter["read_only"]
    assert "/sandbox/drafts" in drafter["read_write"]

    assert "/sandbox/drafts" in executor["read_only"]
    assert "/sandbox/drafts" not in executor["read_write"]


def test_executor_approved_policy_enforces_l7_and_no_loopback() -> None:
    doc = _load("executor.approved.yaml")
    net = doc["network_policies"]["mock_backoffice_approved"]
    assert len(net["binaries"]) >= 1
    assert all(b["path"].startswith("/") for b in net["binaries"])

    for ep in net["endpoints"]:
        assert ep["host"] == "host.openshell.internal"
        assert ep["host"] not in {"127.0.0.1", "localhost", "::1"}
        assert ep["protocol"] == "rest"
        assert ep["enforcement"] == "enforce"
        paths = {r["allow"]["path"] for r in ep["rules"]}
        assert paths == {"/api/reply", "/api/order", "/api/dispute"}
