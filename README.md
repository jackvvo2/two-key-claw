# Two-Key Claw

**3 OpenClaw Agents · 3 Isolated NVIDIA OpenShell Sandboxes · 60-Second Single-Use Approval Keys**

Built for the **OpenClaw Challenge: Round 2 ("Clawmas")** — *Workshop Wonders* & *North Pole Security Award*.

## Why Two-Key Claw?

Prompt-level guardrails fail the moment untrusted text hits an agent with outbound network access. A single approval gate still puts untrusted input and outbound permissions too close together.

**Two-Key Claw** runs a fictional cafe back office (**North Star Roast** — 100% fictional data) across **three separate OpenClaw agents in three kernel-isolated NVIDIA OpenShell sandboxes**:

| Sandbox | Policy File | Filesystem (Landlock `hard_requirement`) | Default Network Egress |
|---|---|---|---|
| `tkc-reader` | `policies/reader.yaml` | Read-only `/sandbox/inbox`, write `/sandbox/state` | **DENY ALL** (`network_policies: {}`) |
| `tkc-drafter` | `policies/drafter.yaml` | Read `/sandbox/state`, write `/sandbox/drafts` | **DENY ALL** (`network_policies: {}`) |
| `tkc-executor` | `policies/executor.yaml` → `executor.approved.yaml` | Read-only `/sandbox/drafts`, no writes | **DENY ALL** → hot-reloaded to 1 REST endpoint for **60s** on owner approval → immediate rollback |

## Architecture & Honest OpenShell Integration Note

- **OpenClaw + `@openclaw/openshell-sandbox`:** Configured in `openclaw/openclaw.json5` with `autoProviders: false` (so host credentials never widen sandbox egress; the Gemini API key stays on the host Gateway, never inside a sandbox).
- **Host-side broker routing (`openclaw/tools/tkc`):** Because `@openclaw/openshell-sandbox` currently accepts a single plugin-level policy path (and OpenClaw's SQLite FTS5 initialization can fail inside a restricted sandbox), OpenClaw runs host-side while **every tool command** executes inside its role's dedicated OpenShell sandbox via `openshell sandbox exec -n tkc-<role> --no-login-shell -- ...`.
- **Two-Key Approval Broker:** Clicking **Approve (60s Key)** mints a single-use HMAC-SHA256 token + UUID4 `Idempotency-Key` (60s TTL), hot-reloads `tkc-executor` with `openshell policy set --wait` scoped to that exact REST path (`/api/dispute`, `/api/reply`, or `/api/order`), and immediately rolls back to `policies/executor.yaml` on consumption or expiry.
- **Verbatim Audit Persistence:** Captures real OpenShell OCSF supervisor lines (`ALLOWED` / `DENIED` + proxy `policy_denied`) and persists them to `var/audit.jsonl` so nothing is lost from OpenShell's 2,000-line in-memory gateway buffer.

## Quickstart (Offline / Local Preview)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
TKC_MODE=mock .venv/bin/pytest -q
TKC_MODE=mock .venv/bin/uvicorn server.app:app --host 127.0.0.1 --port 8787
```

Open `http://127.0.0.1:8787` to view the 1080p Audit Trail Dashboard.

## Deploy & Run Live on Ubuntu 24.04 VM (Real NVIDIA OpenShell)

```bash
git clone https://github.com/jackvvo2/two-key-claw.git && cd two-key-claw
./scripts/setup_vm.sh
./scripts/smoke_vm.sh
./scripts/run_demo.sh
```

## License

Apache-2.0
