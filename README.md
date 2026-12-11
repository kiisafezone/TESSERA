# agentkit

A file-first framework for building AI agents you can read, diff, test, and trust.

**Files are truth. Code only runs files.** Prompts, skills, guardrails, playbooks, triggers, memory, and
evals are plain files. Every one is validated against a schema before anything runs. Every run leaves a
folder of immutable files that explains exactly what happened.

Read [AGENTS.md](AGENTS.md) for the full map and rules.

## Quickstart (about 2 minutes, no API key)

```bash
pip install -e ".[dev]"
python -m orchestrator validate
python -m orchestrator run research-report --input '{"topic": "atomic writes"}' --run-id demo
# status: waiting_approval  (the review step needs a human)
python -m orchestrator approve demo review --decision approved --reviewer reviewer
python -m orchestrator resume demo      # status: done
ls runs/demo                            # every attempt is a file
cat logs/runs.jsonl                     # one line per finished run
python -m orchestrator eval research-report   # passed: true
pytest                                  # 68 tests
```

The example uses an offline `EchoProvider`, so it runs anywhere, including Termux. Plug in a real model
by implementing one method: `complete(system, prompt) -> str` (see `orchestrator/providers.py`).

## What is in v0.1

| Component | Status |
|-----------|--------|
| System prompt, anti-slop list | working (`prompts/`) |
| Skills (md + py) | working: `research`, `writer`, `critic` |
| Guardrails in code | working: limits ceiling, approver checked at write and read, protected paths |
| Run pinning | working: playbook, schemas, skills, prompts, kb, enforce are hashed per run |
| Schemas as law, tree validation | working (Python reference implementation) |
| Playbooks: linear, redirects, approval gates | working |
| Run folders, envelopes, derived manifest, resume | working |
| Knowledge base with citable facts | working (`kb/`, keyword match) |
| Triggers | validated; only `manual` can be fired (`fire`) |
| Critique loop | working as the `critic` skill + `may_redirect_to`; the writer gets the critic's issues on retry |
| Evals runner | working (`agentkit eval <id>`, compares status and min_score) |
| Durable writes + per-run lock | working: unique temp names, directory fsync, one writer per run, orphan `.tmp` reporting |
| Logs (append only) | working; a trailing partial line is repaired on the next terminal run |

## Not yet (v0.2 and later)

- Real provider adapters (Anthropic, OpenAI, local)
- `core-rs/`: Rust validator and search with the same contract as `orchestrator/validate.py`
- `console/`: TypeScript UI that reads run folders and writes approval files
- Cron, file-change, and webhook trigger listeners
- Memory pruning, code sandbox, swarm, model router
- Timeouts and output size limits (a hung skill call blocks its run)
- Hash chain between envelopes (verify/replay depend on it)

## License

MIT
