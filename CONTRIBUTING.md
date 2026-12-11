# Contributing

1. Read [AGENTS.md](AGENTS.md). Stay inside its boundaries.
2. Run `python -m orchestrator validate` and `pytest` before opening a PR.
3. A new kind of file needs three things: a schema in `schemas/`, a rule in `schemas/index.json`, and a test.
4. Logic goes in `skill.py` or a guardrail `.py`, never in prompts, playbooks, or triggers.
5. Do not commit `logs/`, `runs/`, or `.cache/`.
6. New behavior needs a test that fails without it.
