"""Run identity. Everything that decides what a run does is hashed at start and checked on resume.

schemas/ and the playbook are pinned separately (schema_set_sha256, playbook_sha256).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

GROUPS = ("skills_sha256", "prompts_sha256", "kb_sha256", "enforce_sha256")


def _group(root: Path, paths) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.relative_to(root).as_posix()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def compute(root) -> dict:
    root = Path(root)
    skills = [p for p in (root / "skills").rglob("*") if p.is_file() and p.name in ("skill.py", "skill.md")]
    prompts = list((root / "prompts").glob("*.md"))
    kb = list((root / "kb").glob("*.md"))
    enforce = [p for p in (root / "guardrails" / "enforce.py", root / "guardrails" / "approvers.yaml") if p.is_file()]
    return {
        "skills_sha256": _group(root, skills),
        "prompts_sha256": _group(root, prompts),
        "kb_sha256": _group(root, kb),
        "enforce_sha256": _group(root, enforce),
    }


def drift(pinned: dict, current: dict) -> list[str]:
    """Names of the groups whose hash no longer matches."""
    return [name for name in GROUPS if pinned.get(name) != current[name]]
