# NVIDIA OpenShell Integration Notes

- `enforcement` defaults to `audit` in OpenShell L7 REST rules; every endpoint in `policies/executor.approved.yaml` explicitly sets `enforcement: enforce`.
- Loopback destinations (`127.0.0.1`) are not authorizable in OpenShell network policies; sandboxes reach the host mock back-office API via `host.openshell.internal:8787`.
- Filesystem rules are immutable after sandbox launch; only `network_policies` hot-reload via `openshell policy set --wait`.
- OpenShell supervisor logs emit `ALLOWED` / `DENIED` and proxy error code `policy_denied` (not `policy_allowed`).
- Gateway memory keeps the latest 2,000 log lines per sandbox; Two-Key Claw persists every captured line to `var/audit.jsonl`.
