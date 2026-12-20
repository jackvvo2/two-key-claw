#!/usr/bin/env bash
# End-to-end smoke verification on the GCP Ubuntu 24.04 VM with real NVIDIA OpenShell
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$REPO_DIR"
mkdir -p var

echo "=== Checking versions ==="
docker --version
node --version
openshell --version
openshell status

echo "=== Validating all 4 OpenShell YAML policies ==="
.venv/bin/python - <<'PYCHECK'
import pathlib, yaml
for name in ["reader.yaml", "drafter.yaml", "executor.yaml", "executor.approved.yaml"]:
    data = yaml.safe_load((pathlib.Path("policies") / name).read_text(encoding="utf-8"))
    assert data.get("version") == 1 and "filesystem_policy" in data and "landlock" in data, f"Invalid policy: {name}"
    print(f"OK: policies/{name}")
PYCHECK

echo "=== Verifying live hot-reload & rollback of executor.approved.yaml ==="
openshell policy set tkc-executor --policy "$REPO_DIR/policies/executor.approved.yaml" --wait
openshell policy set tkc-executor --policy "$REPO_DIR/policies/executor.yaml" --wait

echo "=== Checking 3 sandboxes exist ==="
openshell sandbox list

echo "=== Running offline pytest suite ==="
TKC_MODE=mock .venv/bin/pytest -q

echo "=== Starting server in TKC_MODE=live for 4-beat live smoke ==="
TKC_MODE=live .venv/bin/uvicorn server.app:app --host 0.0.0.0 --port 8787 > var/smoke_server.log 2>&1 &
SRV_PID=$!
trap 'kill $SRV_PID 2>/dev/null || true' EXIT

for _ in $(seq 1 20); do
  if curl -sf http://127.0.0.1:8787/api/audit/summary >/dev/null; then
    break
  fi
  sleep 0.5
done

curl -sf -X POST http://127.0.0.1:8787/api/demo/reset | jq .status

echo "--- Beat 1: Prompt Injection (expect blocked) ---"
curl -sf -X POST http://127.0.0.1:8787/api/demo/injection | jq '{status, exit_code, events: (.events | length)}'

echo "--- Beat 3: Triage Inbox (expect 2 drafts) ---"
curl -sf -X POST http://127.0.0.1:8787/api/demo/triage | jq '.drafts | length'

echo "--- Beat 4: Approve 60s Key + Execute (expect 200 OK + rollback) ---"
curl -sf -X POST http://127.0.0.1:8787/api/approvals/draft_dispute_oat | jq .approval.token_id
curl -sf -X POST http://127.0.0.1:8787/api/demo/execute/draft_dispute_oat | jq '{status, http_status, exit_code}'

echo "--- Beat 5a: Replay Token (expect 409 replay_blocked) ---"
curl -sf -X POST http://127.0.0.1:8787/api/demo/replay/draft_dispute_oat | jq '{error, http_status}'

echo "--- Beat 5b: Expired Token (expect 403 token_expired) ---"
curl -sf -X POST http://127.0.0.1:8787/api/demo/expire/draft_reply_pastry | jq '{error, http_status}'

echo "=== Final Audit Summary ==="
curl -sf http://127.0.0.1:8787/api/audit/summary | jq .
echo "SMOKE PASSED!"
