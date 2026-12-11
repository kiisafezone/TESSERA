# console (planned)

TypeScript owns the UI. It never owns prompts or business logic.

## Contract

- Reads `runs/<id>/` files and `logs/runs.jsonl`.
- Writes only `runs/<id>/approvals/<step>.<n>.json`, atomically: write `.<name>.tmp`, then rename.
- An approval must include `run_id`, `decided_at` (UTC, `YYYY-MM-DDTHH:MM:SSZ`), and `output_sha256`: the sha256 of the step file it approves.
- Approvals older than 24 hours are refused. The reviewer must be listed in `guardrails/approvers.yaml`.
- Never imports Python. Never edits step files, manifests, logs, or kb.
