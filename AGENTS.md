# AGENTS.md

Read this first. It is the map. Do not invent structure that is not here.

## Principle

Files are truth. Code only runs files. Caches are disposable.

## Languages and boundaries

| Language   | Owns                                              | Never owns                |
|------------|---------------------------------------------------|---------------------------|
| Python     | orchestrator: agent loop, providers, adapters     | UI                        |
| TypeScript | UI and console (`console/`)                       | prompts, business logic   |
| Rust       | hot path: parsing, validation, fast search        | the agent loop            |
| SQLite/DuckDB | index and query, cache only (`.cache/`)        | truth                     |

No component calls another language directly. They talk through files or JSON.
Exception: Python may spawn the Rust CLI with JSON on stdin and JSON on stdout.

## Folder contract

| Path                          | Holds                                          | Rules                                  |
|-------------------------------|------------------------------------------------|----------------------------------------|
| `prompts/*.md`                | prompts with frontmatter                       | text only, no logic                    |
| `skills/<name>/skill.md`      | skill description with frontmatter             |                                        |
| `skills/<name>/skill.py`      | skill logic: `run(ctx) -> {"output": {...}}`   | logic lives here, not in prompts       |
| `guardrails/*.yaml`, `*.py`   | limits, approvers, enforcement                 | enforced in code, not only in prompts  |
| `playbooks/*.yaml`            | linear list of steps                           | no if, no loops, no expressions        |
| `triggers/*.yaml`             | cron, file_change, manual, webhook             | names a playbook, never logic          |
| `schemas/*.json`              | the law                                        | `index.json` maps globs to schemas     |
| `kb/*.md`                     | facts the agent may cite                       | read only, never overwritten from chat |
| `memory/*.md`                 | curated lessons and preferences                | dated, with a source                   |
| `evals/*.yaml`                | test cases                                     |                                        |
| `logs/*.jsonl`                | episodic memory                                | append only, gitignored                |
| `runs/<id>/`                  | one folder per run                             | gitignored                             |
| `.cache/`                     | sqlite/duckdb                                  | delete anytime, rebuilds from files    |

## Validation

Every YAML file and every Markdown frontmatter in a governed folder must validate
against a schema in `schemas/`. `schemas/index.json` maps path globs to schemas.
A file with no matching schema is an error. If validation fails, nothing loads.

## Playbooks

- A playbook is a linear list of steps. Unknown keys fail validation.
- Approval is data on a step (`approval: {required: true}`). The orchestrator implements the pause.
- A step may redirect only to names listed in its `may_redirect_to`. The decision lives in `skill.py`, which returns `next_step`.
- If a skill redirects, its output is rejected by the skill itself, so no approval is needed for that attempt.
- Limits: `guardrails/limits.yaml` is the ceiling. A playbook may lower a limit, never raise or remove it.

## Runs

```
runs/<id>/
  inputs.json         source, written once: run id, playbook sha256, schema-set sha256, resolved limits, inputs
  manifest.json       DERIVED, rebuildable, atomic, single writer (orchestrator)
  <step>.<n>.json     source: envelope, one file per attempt, never overwritten
  approvals/<step>.<n>.json   source: written by a human or the UI
```

- Every attempt gets a new file. Refusals (caps, bad redirect, bad approval) are written as failed envelopes.
- Every envelope has `seq`, `inputs` (paths and sha256), `output`, `started_at`, `ended_at`, `status`.
- An approval carries `output_sha256` and approves exactly that output. The reviewer must be in `guardrails/approvers.yaml`.
- Resume = run again with the same run id. If the playbook or schema set changed, resume is refused.
- A corrupt step file is ignored and the step reruns as the next attempt. Nothing is overwritten.
- The final line in `logs/runs.jsonl` is built from the envelopes.

## Writes

- `logs/` and `kb/` are never written by `atomic_write`. Logs go through `append_jsonl` only.
- UI writes approval files only, atomically (temp file, then rename). Dotfiles and `.tmp` in `approvals/` are ignored.

## Commands

```
python -m orchestrator validate
python -m orchestrator run <playbook> --input '{"topic": "..."}'
python -m orchestrator approve <run_id> <step> --decision approved --reviewer <name>
python -m orchestrator resume <run_id>
python -m orchestrator status <run_id>
python -m orchestrator fire <trigger_id>
pytest
```
