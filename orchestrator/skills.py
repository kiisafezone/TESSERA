"""Skill loading. A skill is skills/<name>/skill.py with run(ctx) -> {"output": {...}, "next_step"?: str}."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .providers import Provider
from .pyload import load_module
from .validate import read_markdown


@dataclass
class Context:
    root: Path
    step_id: str
    attempt: int
    run_inputs: dict
    inputs: dict
    provider: Provider
    # Retry feedback, carried by the runner, not by the playbook.
    # Set only when this step is being retried after a failed review:
    # {"issues": [...], "source": "<step>.<n>.json"}.
    # The playbook stays linear; feedback is context, not an input step.
    feedback: dict | None = None

    def prompt(self, name: str) -> str:
        return read_markdown(self.root / "prompts" / f"{name}.md")[1]

    def meta(self, name: str) -> dict:
        return read_markdown(self.root / "prompts" / f"{name}.md")[0]


def load_skill(root, name: str):
    module = load_module(Path(root) / "skills" / name / "skill.py", f"agentkit_skill_{name}")
    if not callable(getattr(module, "run", None)):
        raise ImportError(f"skill {name!r} has no run(ctx)")
    return module
