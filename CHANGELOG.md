# Changelog

All notable changes to TESSERA. Dates are UTC.

## [Unreleased]

Batch 2 of the audit fixes (in progress; H1.3–H1.6 done, H1.7 open).

### Changed
- Branding: the project is TESSERA, not agentkit. Renamed everywhere the zip had introduced `agentkit`: README title, CHANGELOG header, LICENSE copyright (back to kiisafezone), package and CLI command `agentkit` → `tessera` (`pyproject.toml`, `orchestrator/cli.py`), module names (`tessera_enforce`, `tessera_skill_*`), and `tessera-core` in `core-rs/README.md`. No behaviour change.

### Added
- H1.6: re-validate output on consumption. Before a step uses another step's output, the runner validates that output against the producing step's `output_schema`; tampering on disk now fails the consuming step with `output_invalid` instead of a confusing `skill_error` downstream.
- H1.6: 2 new tests (68 total): consumed output re-validated (tampered research fails the draft with `output_invalid`), refused run's `status` validates against the manifest schema.
- H1.3: critic feedback reaches the writer. The runner passes the latest failed review's issues in `Context.feedback`; the writer's system message lists `banned_phrases` and, on retry, the exact rejection reasons. (System message, not user prompt: the EchoProvider returns the prompt verbatim, so listing a banned phrase there would put it in the draft.) A retry draft envelope's `inputs` also list the review file that caused the retry.
- H1.3: critic lists each banned phrase as its own issue; score is clamped at 0.
- H1.3: 4 new tests (52 total): writer retry uses critic feedback, retry envelope lists review as input, writer prompt lists banned phrases, critic lists each banned phrase separately.
- H1.4: durable writes. `atomic_write` uses a unique temp name (pid + random hex), fsyncs the file, renames, then fsyncs the directory; `append_jsonl` also fsyncs the `logs/` directory. One writer per run via `runs/<id>/.lock` (stale after 1 hour, replaced with a stderr note). `status` lists orphan `.tmp` files under `orphans` (optional in `schemas/manifest.json`). A trailing partial line in `logs/runs.jsonl` is repaired on the next terminal run.
- H1.4: 6 new tests (58 total): lock released after run, second resume while locked refused with no envelope written, stale lock replaced, status lists orphan temps, atomic write leaves no temp files, partial log line repaired.
- H1.5: eval runner. `orchestrator/evals.py:run_eval()` runs each case, compares `status` to `expect.status` and the review `score` to `expect.min_score`, returns `{"eval": id, "passed": bool, "cases": [...]}`. CLI: `tessera eval <eval_id>`, exit 0 on pass, 1 on fail. Eval runs get a unique run id per invocation so the eval is repeatable. CI: `.github/workflows/ci.yml` runs validate, pytest, eval, and the README Quickstart verbatim.
- H1.5: 8 new tests (66 total): 3 missing validation tests (playbook input must be an earlier step, skill missing skill.py, schema-set hash changes) and 5 eval tests (pass, wrong expectation fails, min_score, unknown eval, CLI exit codes). README test count and status table updated to match `pytest --collect-only -q`.

## [0.1.1] - 2026-12-11

Batch 1 of the audit fixes: trust.

### Added
- Run pinning. `inputs.json` now stores `pins`: hashes of all skills, prompts, kb files, and `guardrails/enforce.py` + `approvers.yaml`. Resume is refused, naming the group, if any of them changed.
- Approvals carry `run_id` and a strictly formatted `decided_at`. An approval from another run is refused (`approval_wrong_run`). Approvals expire after 24 hours (`approval_expired`).
- `pins` in the manifest and in `status` output.
- 16 new tests (48 total).

### Changed
- `approve` checks the reviewer, the step gate, and the redirect target before writing. A forged approval is no longer written.
- `approve` reports a duplicate approval as a clean error, not a traceback. The CLI now turns any `OSError` or `KeyError` into a JSON error and exit code 1.
- `status` reports a refused run as `failed` with the refusal reason. It no longer returns the internal `refuse` state, which the manifest schema did not allow.

### Breaking
- Runs started on 0.1.0 have no `pins` and an approval format without `run_id`. They are rejected on resume. Start new runs.

## [0.1.0] - 2026-12-11

### Added
- Schemas as law: every governed YAML and Markdown frontmatter validated against `schemas/`, mapped by `schemas/index.json`.
- Linear playbooks with approval gates and `may_redirect_to`. Limits ceiling in `guardrails/limits.yaml`.
- Run folders: one immutable envelope per attempt, derived manifest, resume from files, append-only `logs/runs.jsonl`.
- Skills `research`, `writer`, `critic`; offline `EchoProvider` and `ScriptedProvider`.
- CLI: `validate`, `run`, `resume`, `approve`, `status`, `fire`.
- 32 tests.
