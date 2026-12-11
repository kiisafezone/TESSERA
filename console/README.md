# console (planned)

TypeScript owns the UI. It never owns prompts or business logic.

## Contract

- Reads `runs/<id>/` files and `logs/runs.jsonl`.
- Writes only `runs/<id>/approvals/<step>.<n>.json`, atomically: write `.<name>.tmp`, then rename.
- An approval must include `output_sha256`: the sha256 of the step file it approves.
- Never imports Python. Never edits step files, manifests, logs, or kb.
