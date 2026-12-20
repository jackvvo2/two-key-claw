# Two-Key Claw Broker Skill

Use the host-side broker CLI `openclaw/tools/tkc` to run each agent's commands inside its dedicated NVIDIA OpenShell sandbox:

- Reader:
  - `tkc reader list`
  - `tkc reader read <relative_path>`
  - `tkc reader probe-exfil` (security verification: attempts blocked exfiltration inside `tkc-reader`)
- Drafter:
  - `tkc drafter write <draft_id> --type <dispute|reply|order> --endpoint </api/dispute|/api/reply|/api/order> --recipient <to> --subject <subj> --summary <sum> --body <body>`
- Executor:
  - `tkc executor send <draft_id>` (requires an active 60-second owner approval token)
