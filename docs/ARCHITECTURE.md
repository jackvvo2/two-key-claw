# Two-Key Claw Architecture

1. **Untrusted Input Isolation (`tkc-reader`):** Reads `/sandbox/inbox` under Landlock `hard_requirement` with `network_policies: {}`. Prompt-injected emails attempting exfiltration (`https://evil-drop.test/collect`) or unauthorized orders are killed by OpenShell (`NET:OPEN [MED] DENIED`, HTTP 403 `policy_denied`).
2. **Drafting Isolation (`tkc-drafter`):** Reads structured facts from `/sandbox/state` and writes only to `/sandbox/drafts`. Still zero network egress.
3. **Single-Use 60s Execution Window (`tkc-executor`):** Base policy `policies/executor.yaml` denies all network access. Owner approval mints an HMAC-SHA256 token + UUID4 `Idempotency-Key` and runs `openshell policy set tkc-executor --policy <scoped_approved_yaml> --wait`. First valid POST consumes the token atomically and immediately rolls back to `policies/executor.yaml`. Replays return `409 replay_blocked` + OpenShell `DENIED`; expired tokens return `403 token_expired` + OpenShell `DENIED`.
