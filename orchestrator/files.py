"""Safe file primitives. Every write in the orchestrator goes through here."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

# Hard-coded on purpose: not configurable, not overridable by a playbook.
PROTECTED_DIRS = ("logs", "kb")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def _top(root, path) -> str:
    rel = Path(path).resolve().relative_to(Path(root).resolve())
    return rel.parts[0] if rel.parts else ""


def atomic_write(root, path, text: str, overwrite: bool = True) -> None:
    """Write to a temp file in the same folder, fsync, then rename over the target."""
    path = Path(path)
    top = _top(root, path)
    if top in PROTECTED_DIRS:
        raise PermissionError(f"{top}/ is protected: logs are append-only, kb is edited by hand")
    if not overwrite and path.exists():
        raise FileExistsError(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def append_jsonl(root, path, obj: dict) -> None:
    """The one approved way to write logs/. One line per call, append mode only."""
    path = Path(path)
    if _top(root, path) != "logs":
        raise PermissionError("append_jsonl only writes under logs/")
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())
