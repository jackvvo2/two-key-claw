#!/usr/bin/env bash
# Ubuntu 24.04 GCP VM setup for Two-Key Claw (Docker 28+, Node 24+, OpenClaw, NVIDIA OpenShell, Python venv)
set -euo pipefail

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
echo "=== [1/6] Installing base packages & Docker Engine ==="
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl gnupg jq python3-venv python3-pip

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER" || true
fi

echo "=== [2/6] Installing Node 24.x (required by OpenClaw) ==="
if ! command -v node >/dev/null 2>&1 || [ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 24 ]; then
  curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi

echo "=== [3/6] Installing OpenClaw + @openclaw/openshell-sandbox ==="
if ! command -v openclaw >/dev/null 2>&1; then
  sudo npm install -g openclaw
fi
openclaw plugins install @openclaw/openshell-sandbox || true

echo "=== [4/6] Installing NVIDIA OpenShell (Ubuntu snap channel) ==="
if ! command -v openshell >/dev/null 2>&1; then
  curl -fsSL https://raw.githubusercontent.com/NVIDIA/OpenShell/main/install.sh | OPENSHELL_INSTALL_METHOD=snap sh
fi
sudo loginctl enable-linger "$USER" || true
systemctl --user start snap.openshell.user-gateway.service || true
openshell status
openshell settings set --global --key ocsf_json_enabled --value true --yes

echo "=== [5/6] Setting up Python venv & validating policies ==="
cd "$REPO_DIR"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

chmod 0644 policies/*.yaml
.venv/bin/python - <<'PYCHECK'
import pathlib, yaml
for name in ["reader.yaml", "drafter.yaml", "executor.yaml", "executor.approved.yaml"]:
    data = yaml.safe_load((pathlib.Path("policies") / name).read_text(encoding="utf-8"))
    assert data.get("version") == 1 and "filesystem_policy" in data and "landlock" in data, f"Invalid policy: {name}"
    print(f"Policy YAML validated: policies/{name}")
PYCHECK

echo "=== [6/6] Building sandbox image & creating 3 isolated OpenShell sandboxes ==="
docker build -t tkc-sandbox:latest -f sandbox/Dockerfile .

CURL_REAL="$(docker run --rm tkc-sandbox:latest readlink -f /usr/bin/curl)"
echo "Detected real curl path inside sandbox image: $CURL_REAL"
if [ "$CURL_REAL" != "/usr/bin/curl" ]; then
  sed -i "s|path: /usr/bin/curl|path: $CURL_REAL|g" policies/executor.approved.yaml
fi

for role in reader drafter executor; do
  sb="tkc-$role"
  pol="$REPO_DIR/policies/$role.yaml"
  openshell sandbox delete "$sb" >/dev/null 2>&1 || true
  openshell sandbox create --name "$sb" --from tkc-sandbox:latest --policy "$pol" --no-auto-providers --no-tty --detach -- sleep infinity
done

openshell sandbox upload --no-git-ignore tkc-reader "$REPO_DIR/data/north_star_roast/inbox" /sandbox/inbox
openshell sandbox upload --no-git-ignore tkc-reader "$REPO_DIR/data/north_star_roast/customers.csv" /sandbox/inbox/customers.csv

echo "Setup complete! Run: ./scripts/smoke_vm.sh"
