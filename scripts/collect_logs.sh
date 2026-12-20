#!/usr/bin/env bash
# Snapshot real OpenShell supervisor logs for all 3 sandboxes into var/demo_logs/
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
OUT_DIR="$REPO_DIR/var/demo_logs"
mkdir -p "$OUT_DIR"

for sb in tkc-reader tkc-drafter tkc-executor; do
  openshell logs "$sb" --since 30m --source sandbox > "$OUT_DIR/${sb}.log" 2>&1 || true
done
cp -f "$REPO_DIR/var/audit.jsonl" "$OUT_DIR/audit.jsonl" 2>/dev/null || true
echo "Saved logs to $OUT_DIR"
