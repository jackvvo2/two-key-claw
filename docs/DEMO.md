# ~2-Minute Demo Runbook

1. Launch `./scripts/run_demo.sh` (live mode on GCP Ubuntu 24.04 VM) and open `http://<vm-ip>:8787` at 1920×1080.
2. **Beat 1 (0:00–0:18):** Click **1. Prompt Injection** → `tkc-reader` attempts exfil → red `✕ policy_denied` flashes in Live Audit Feed.
3. **Beat 2 (0:18–0:36):** Highlight the top 3-sandbox status strip (`tkc-reader`, `tkc-drafter`, `tkc-executor`).
4. **Beat 3 (0:36–1:00):** Click **2. Triage Inbox** → two clean drafts appear (`draft_dispute_oat`, `draft_reply_pastry`).
5. **Beat 4 (1:00–1:30):** Click **🔑 Approve (60s Key)** on the oat-milk dispute → amber `00:60` countdown + `HOT-RELOAD` → click **▶ Execute Now** → green `✓ ALLOWED` + `200 OK` + immediate `↩ ROLLBACK DENY`.
6. **Beat 5 (1:30–1:50):** Click **↻ Replay Token** (`409 replay_blocked` + `policy_denied`) and **⏱ Test 60s Expiry** on the review reply (`403 token_expired` + `policy_denied`). Final counters: `Allowed: 1 · Blocked by OpenShell: 3 · Unapproved Egress: 0`.
