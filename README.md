# TESSERA

An open-source, file-first system for engineering AI agents you can inspect, swap, version, test, and trust.

**Files are the source of truth. Code is the runner.** Prompts, skills, guardrails, memory, evals,
playbooks, schemas, triggers, and the knowledge base are inspectable files—not hidden framework
state. They can be swapped, versioned, validated, and tested independently. Every run leaves a
folder of immutable artifacts that explains exactly what happened.

Python leads orchestration. TypeScript powers the console. Rust is reserved for performance-critical
hot paths. The runtime executes the files; it does not own their truth.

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
pytest                                  # 32 tests
```

The example uses an offline `EchoProvider`, so it runs anywhere, including Termux. Plug in a real model
by implementing one method: `complete(system, prompt) -> str` (see `orchestrator/providers.py`).

## What is implemented in v0.1

| Component | Status |
|-----------|--------|
| System prompt, anti-slop list | working (`prompts/`) |
| Skills (md + py) | working: `research`, `writer`, `critic` |
| Guardrails in code | working: limits ceiling, approver allowlist, protected paths |
| Schemas as law, tree validation | working (Python reference implementation) |
| Playbooks: linear, redirects, approval gates | working |
| Run folders, envelopes, derived manifest, resume | working |
| Knowledge base with citable facts | working (`kb/`, keyword match) |
| Triggers | validated; only `manual` can be fired (`fire`) |
| Critique loop | working as the `critic` skill + `may_redirect_to` |
| Logs (append only) | working |

## Roadmap (v0.2 and later)

- Evals runner (the eval file format and schema exist; the scorer does not)
- Real provider adapters (Anthropic, OpenAI, local)
- `core-rs/`: Rust validator and search with the same contract as `orchestrator/validate.py`
- `console/`: TypeScript UI that reads run folders and writes approval files
- Cron, file-change, and webhook trigger listeners
- Memory pruning, code sandbox, swarm, model router
- Skill code is not pinned per run (playbook and schemas are)

## License

MIT
