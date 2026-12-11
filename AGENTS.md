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
- Retry feedback is carried by the runner in `Context.feedback`, not by playbook input, because input must be an earlier step. The writer receives the critic's issues verbatim on retry.
- Limits: `guardrails/limits.yaml` is the ceiling. A playbook may lower a limit, never raise or remove it.

## Runs

```
runs/<id>/
  inputs.json         source, written once: run id, playbook sha256, schema-set sha256, pins, resolved limits, inputs
  manifest.json       DERIVED, rebuildable, atomic, single writer (orchestrator)
  <step>.<n>.json     source: envelope, one file per attempt, never overwritten
  approvals/<step>.<n>.json   source: written by a human or the UI
```

- Every attempt gets a new file. Refusals (caps, bad redirect, bad approval) are written as failed envelopes.
- Every envelope has `seq`, `inputs` (paths and sha256), `output`, `started_at`, `ended_at`, `status`.
- A retry envelope's `inputs` also list the review file that caused the retry, so a draft depends on no file its record does not mention.
- An approval carries `run_id`, `decided_at` (UTC, `YYYY-MM-DDTHH:MM:SSZ`) and `output_sha256`, and approves exactly that output of exactly that run.
- Approvals are checked when written (`approve` refuses an unknown reviewer, a bad redirect, or a step with no gate) and again when read. They expire after 24 hours (`guardrails/enforce.py`).
- Refusal codes: `approval_invalid`, `approval_wrong_run`, `approval_stale`, `approval_expired`, `approver_not_allowed`, `redirect_not_allowed`. `status` reports a refused run as `failed` with that reason.
- Pins: `inputs.json` stores hashes of the playbook, the schema set, and four groups: `skills_sha256` (every skill.py and skill.md), `prompts_sha256`, `kb_sha256`, `enforce_sha256` (enforce.py and approvers.yaml).
- Resume = run again with the same run id. If any pin changed, resume is refused and the message names the group. A changed file means a new run id.
- A corrupt step file is ignored and the step reruns as the next attempt. Nothing is overwritten.
- A step's output is re-validated when the next step consumes it, against the producing step's `output_schema`. Tampering on disk fails the consuming step with `output_invalid`, not a downstream `skill_error`.
- Writes are atomic: unique temp name, file fsync, rename, directory fsync. A killed write may leave an orphan `.tmp` file; `status` lists it under `orphans`.
- One writer per run: `execute()` holds `runs/<id>/.lock` (pid + timestamp). A second process gets `run is locked`. A lock older than 1 hour is treated as stale and replaced.
- The final line in `logs/runs.jsonl` is built from the envelopes. A trailing partial log line is repaired on the next terminal run (only the last line is removed).

## Trust model

Skills (`skill.py`) and `guardrails/enforce.py` are fully trusted code. There is no sandbox. Pinning makes a changed skill visible; it does not contain a malicious one.

## Evals

An eval is a report, not run state. `orchestrator/evals.py:run_eval()` runs each case with a fresh run id (`eval-<eval>-<case>`), compares `status` to `expect.status` and, if present, the review `score` to `expect.min_score`, and returns `{"eval": id, "passed": bool, "cases": [...]}`. Nothing is written into a run folder; the manifest stays derived from envelopes only.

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
python -m orchestrator eval <eval_id>
pytest
```
