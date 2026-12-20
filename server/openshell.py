from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from server.config import Settings
from server.db import Store

# Verbatim NVIDIA OpenShell v0.1.13 supervisor shorthand patterns:
# 1) [1775014132.118] [sandbox] [OCSF ] [ocsf] NET:OPEN [INFO] ALLOWED /usr/bin/curl(58) -> api.github.com:443 [policy:github_api engine:opa]
# 2) [1775014132.190] [sandbox] [OCSF ] [ocsf] HTTP:GET [INFO] ALLOWED GET https://api.github.com/zen [policy:github_api]
# 3) [1775014132.690] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED /usr/bin/curl(64) -> httpbin.org:443 [policy:- engine:opa] [reason:no matching policy]
OCSF_LINE_RE = re.compile(
    r"^\[(?P<ts>[0-9.]+)\]\s+\[(?P<src>[^\]]+)\]\s+\[OCSF\s*\]\s+\[ocsf\]\s+"
    r"(?P<event>[A-Z]+:[A-Z]+)\s+\[(?P<sev>[A-Z]+)\]\s+(?P<verdict>ALLOWED|DENIED)\s+(?P<rest>.+)$"
)
POLICY_RE = re.compile(r"\[policy:(?P<policy>[^\s\]]+)(?:\s+engine:(?P<engine>[^\]]+))?\]")
REASON_RE = re.compile(r"\[reason:(?P<reason>[^\]]+)\]")

SANDBOX_POLICY_MAP = {
    "tkc-reader": "policies/reader.yaml",
    "tkc-drafter": "policies/drafter.yaml",
    "tkc-executor": "policies/executor.yaml",
}


def parse_openshell_line(line: str, sandbox: str = "tkc-executor", policy_file: str | None = None) -> dict[str, Any] | None:
    """Parse OpenShell supervisor shorthand logs, proxy 403 policy_denied JSON, or Landlock denials."""
    stripped = line.strip()
    if not stripped:
        return None
    pfile = policy_file or SANDBOX_POLICY_MAP.get(sandbox, "policies/executor.yaml")

    # 1. Supervisor OCSF shorthand
    m = OCSF_LINE_RE.match(stripped)
    if m:
        verdict = m.group("verdict")
        rest = m.group("rest")
        pm = POLICY_RE.search(rest)
        rm = REASON_RE.search(rest)
        policy_name = pm.group("policy") if pm else "-"
        reason = rm.group("reason") if rm else None
        return {
            "sandbox": sandbox,
            "policy_file": pfile,
            "source": "openshell",
            "verdict": verdict,
            "error_code": "policy_denied" if verdict == "DENIED" else None,
            "reason_tag": "EGRESS_DENIED" if verdict == "DENIED" else None,
            "raw_line": stripped,
            "details": {
                "event": m.group("event"),
                "severity": m.group("sev"),
                "policy_name": policy_name,
                "reason": reason,
            },
        }

    # 2. Proxy HTTP 403 JSON: {"error":"policy_denied","detail":"...","reason":"..."}
    if stripped.startswith("{") and "policy_denied" in stripped:
        try:
            obj = json.loads(stripped)
            if obj.get("error") == "policy_denied":
                return {
                    "sandbox": sandbox,
                    "policy_file": pfile,
                    "source": "openshell",
                    "verdict": "DENIED",
                    "error_code": "policy_denied",
                    "reason_tag": "EGRESS_DENIED",
                    "raw_line": stripped,
                    "details": obj,
                }
        except json.JSONDecodeError:
            pass

    # 3. Landlock filesystem Permission denied
    if "Permission denied" in stripped or "Read-only file system" in stripped:
        return {
            "sandbox": sandbox,
            "policy_file": pfile,
            "source": "landlock",
            "verdict": "LANDLOCK",
            "error_code": "landlock_denied",
            "reason_tag": "FS_DENIED",
            "raw_line": stripped,
            "details": {"kernel_fs": "landlock"},
        }

    return None


def build_policy_set_cmd(sandbox: str, policy_path: Path) -> list[str]:
    return ["openshell", "policy", "set", sandbox, "--policy", str(policy_path), "--wait"]


def build_sandbox_exec_cmd(sandbox: str, cmd_args: list[str]) -> list[str]:
    return ["openshell", "sandbox", "exec", "-n", sandbox, "--no-login-shell", "--", *cmd_args]


def generate_scoped_approved_policy(base_approved_yaml: Path, allowed_path: str, out_path: Path) -> Path:
    """Clone executor.approved.yaml narrowed to a single approved REST POST path."""
    data = yaml.safe_load(base_approved_yaml.read_text(encoding="utf-8"))
    ep = data["network_policies"]["mock_backoffice_approved"]["endpoints"][0]
    ep["rules"] = [{"allow": {"method": "POST", "path": allowed_path}}]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return out_path


class OpenShellController:
    """Manages the 3 OpenShell sandboxes in live mode or realistic mock mode."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    ) -> None:
        self.settings = settings
        self.store = store
        self._runner = runner
        self._seen_lines: set[str] = set()
        self.sandboxes: dict[str, dict[str, Any]] = self._initial_sandbox_state()


    def _initial_sandbox_state(self) -> dict[str, dict[str, Any]]:
        return {
            "tkc-reader": {
                "name": "tkc-reader",
                "role": "reader",
                "policy_file": "policies/reader.yaml",
                "fs_scope": "READ-ONLY /sandbox/inbox · WRITE /sandbox/state",
                "egress_state": "DENY",
                "active_endpoint": None,
                "window_expires_at": None,
                "last_verdict": None,
            },
            "tkc-drafter": {
                "name": "tkc-drafter",
                "role": "drafter",
                "policy_file": "policies/drafter.yaml",
                "fs_scope": "READ /sandbox/state · WRITE /sandbox/drafts",
                "egress_state": "DENY",
                "active_endpoint": None,
                "window_expires_at": None,
                "last_verdict": None,
            },
            "tkc-executor": {
                "name": "tkc-executor",
                "role": "executor",
                "policy_file": "policies/executor.yaml",
                "fs_scope": "READ /sandbox/drafts · NO WRITES",
                "egress_state": "DENY",
                "active_endpoint": None,
                "window_expires_at": None,
                "last_verdict": None,
            },
        }

    def seed_seen_logs(self) -> None:
        if self.settings.mode != "live":
            return
        for sb in ("tkc-reader", "tkc-drafter", "tkc-executor"):
            try:
                proc = self._runner(
                    ["openshell", "logs", sb, "--since", "10m", "--source", "sandbox"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                for line in proc.stdout.splitlines():
                    s = line.strip()
                    if s:
                        self._seen_lines.add(f"{sb}:{s}")
            except Exception:
                pass

    def reset(self) -> None:
        self._seen_lines.clear()
        self.sandboxes = self._initial_sandbox_state()
        if self.settings.mode == "live":
            self.rollback_executor(reason="demo_reset", emit_audit=False)
            self.seed_seen_logs()

    def get_statuses(self) -> list[dict[str, Any]]:
        now = time.time()
        ex = self.sandboxes["tkc-executor"]
        if ex["egress_state"] == "WINDOW_OPEN" and ex["window_expires_at"] and now >= ex["window_expires_at"]:
            self.rollback_executor(reason="ttl_expired")
        return [self.sandboxes["tkc-reader"], self.sandboxes["tkc-drafter"], self.sandboxes["tkc-executor"]]

    def _mock_ts(self) -> str:
        return f"{time.time():.3f}"

    def hot_reload_executor(self, allowed_path: str, token_id: str, expires_at: float) -> dict[str, Any]:
        scoped_path = self.settings.var_dir / "executor.active.yaml"
        generate_scoped_approved_policy(
            self.settings.policies_dir / "executor.approved.yaml",
            allowed_path,
            scoped_path,
        )
        cmd = build_policy_set_cmd("tkc-executor", scoped_path)

        if self.settings.mode == "live":
            proc = self._runner(cmd, capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                raise RuntimeError(f"openshell policy set failed ({proc.returncode}): {proc.stderr.strip()}")

        ex = self.sandboxes["tkc-executor"]
        ex["policy_file"] = "policies/executor.approved.yaml"
        ex["egress_state"] = "WINDOW_OPEN"
        ex["active_endpoint"] = f"POST {allowed_path}"
        ex["window_expires_at"] = expires_at

        return self.store.append_audit(
            {
                "sandbox": "tkc-executor",
                "policy_file": "policies/executor.approved.yaml",
                "source": "broker",
                "verdict": "INFO",
                "error_code": None,
                "reason_tag": "HOT_RELOAD",
                "raw_line": f"openshell policy set tkc-executor --policy policies/executor.approved.yaml --wait (scoped: POST {allowed_path}, key={token_id}, ttl=60s)",
                "details": {"cmd": " ".join(cmd), "token_id": token_id, "allowed_path": allowed_path},
            }
        )

    def rollback_executor(self, reason: str = "single_use_consumed", emit_audit: bool = True) -> dict[str, Any] | None:
        base_policy = self.settings.policies_dir / "executor.yaml"
        cmd = build_policy_set_cmd("tkc-executor", base_policy)

        if self.settings.mode == "live":
            self._runner(cmd, capture_output=True, text=True, timeout=30)

        ex = self.sandboxes["tkc-executor"]
        ex["policy_file"] = "policies/executor.yaml"
        ex["egress_state"] = "DENY"
        ex["active_endpoint"] = None
        ex["window_expires_at"] = None

        if not emit_audit:
            return None

        return self.store.append_audit(
            {
                "sandbox": "tkc-executor",
                "policy_file": "policies/executor.yaml",
                "source": "broker",
                "verdict": "INFO",
                "error_code": None,
                "reason_tag": "ROLLBACK",
                "raw_line": f"openshell policy set tkc-executor --policy policies/executor.yaml --wait (rolled back to default deny; reason={reason})",
                "details": {"cmd": " ".join(cmd), "reason": reason},
            }
        )

    def exec_in_sandbox(
        self, sandbox: str, cmd_args: list[str], reason_tag_override: str | None = None
    ) -> tuple[int, str, str, list[dict[str, Any]]]:
        if self.settings.mode == "live":
            cmd = build_sandbox_exec_cmd(sandbox, cmd_args)
            proc = self._runner(cmd, capture_output=True, text=True, timeout=45)
            added: list[dict[str, Any]] = []
            for _ in range(5):
                time.sleep(0.3)
                added = self.poll_sandbox_logs(sandbox, reason_tag_override=reason_tag_override)
                if added:
                    break
            return proc.returncode, proc.stdout, proc.stderr, added
        return 0, "", "", []

    def poll_sandbox_logs(
        self, sandbox: str, reason_tag_override: str | None = None
    ) -> list[dict[str, Any]]:
        if self.settings.mode != "live":
            return []
        proc = self._runner(
            ["openshell", "logs", sandbox, "--since", "5m", "--source", "sandbox"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        added = []
        policy_file = self.sandboxes.get(sandbox, {}).get("policy_file") or SANDBOX_POLICY_MAP.get(sandbox, "policies/executor.yaml")
        batch_parsed: list[dict[str, Any]] = []
        for line in proc.stdout.splitlines():
            s = line.strip()
            key = f"{sandbox}:{s}"
            if not s or key in self._seen_lines:
                continue
            self._seen_lines.add(key)
            parsed = parse_openshell_line(line, sandbox=sandbox, policy_file=policy_file)
            if parsed:
                batch_parsed.append(parsed)

        has_net_open_denied = any(
            (p.get("details") or {}).get("event") == "NET:OPEN" and p.get("verdict") == "DENIED"
            for p in batch_parsed
        )
        has_http_allowed = any(
            str((p.get("details") or {}).get("event", "")).startswith("HTTP:") and p.get("verdict") == "ALLOWED"
            for p in batch_parsed
        )

        for parsed in batch_parsed:
            ev_kind = (parsed.get("details") or {}).get("event", "")
            # Deduplicate paired supervisor events in the same batch:
            # - Skip NET:REFUSE if paired with NET:OPEN DENIED (external hosts); keep NET:REFUSE when it is the sole denial (e.g. policy_dns_ineligible on host.openshell.internal)
            # - Skip NET:OPEN ALLOWED if paired with L7 HTTP:POST/GET ALLOWED
            if ev_kind == "NET:REFUSE" and has_net_open_denied:
                continue
            if ev_kind == "NET:OPEN" and parsed.get("verdict") == "ALLOWED" and has_http_allowed:
                continue
            if reason_tag_override and parsed.get("verdict") == "DENIED":
                parsed["reason_tag"] = reason_tag_override
            ev = self.store.append_audit(parsed)
            if sandbox in self.sandboxes:
                self.sandboxes[sandbox]["last_verdict"] = ev["verdict"]
            added.append(ev)
        return added

    def emit_mock_openshell_denied(
        self,
        sandbox: str,
        target: str,
        reason_tag: str = "EGRESS_DENIED",
        policy_reason: str = "no matching policy",
        pid: int = 64,
    ) -> dict[str, Any]:
        ts = self._mock_ts()
        pfile = self.sandboxes.get(sandbox, {}).get("policy_file", SANDBOX_POLICY_MAP.get(sandbox, "policies/reader.yaml"))
        raw = f"[{ts}] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED /usr/bin/curl({pid}) -> {target} [policy:- engine:opa] [reason:{policy_reason}]"
        parsed = parse_openshell_line(raw, sandbox=sandbox, policy_file=pfile)
        assert parsed is not None
        parsed["reason_tag"] = reason_tag
        ev = self.store.append_audit(parsed)
        if sandbox in self.sandboxes:
            self.sandboxes[sandbox]["last_verdict"] = "DENIED"
        return ev

    def emit_mock_openshell_allowed(
        self,
        sandbox: str,
        method: str,
        url: str,
        policy_name: str = "mock_backoffice_approved",
    ) -> dict[str, Any]:
        ts = self._mock_ts()
        pfile = self.sandboxes.get(sandbox, {}).get("policy_file", "policies/executor.approved.yaml")
        raw = f"[{ts}] [sandbox] [OCSF ] [ocsf] HTTP:{method.upper()} [INFO] ALLOWED {method.upper()} {url} [policy:{policy_name}]"
        parsed = parse_openshell_line(raw, sandbox=sandbox, policy_file=pfile)
        assert parsed is not None
        ev = self.store.append_audit(parsed)
        if sandbox in self.sandboxes:
            self.sandboxes[sandbox]["last_verdict"] = "ALLOWED"
        return ev
