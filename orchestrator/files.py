"""Safe file primitives. Every write in the orchestrator goes through here."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Hard-coded on purpose: not configurable, not overridable by a playbook.
PROTECTED_DIRS = ("logs", "kb")

# A lock older than this is assumed to belong to a dead process.
LOCK_STALE_SECONDS = 3600


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def _top(root, path) -> str:
    rel = Path(path).resolve().relative_to(Path(root).resolve())
    return rel.parts[0] if rel.parts else ""


def _fsync_dir(path) -> None:
    """Fsync a directory so a rename inside it survives power loss.

    Some filesystems do not support directory fsync; on those, warn and
    continue. File fsync + rename still gives the kill -9 guarantee.
    """
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError as exc:
        print(json.dumps({"warning": "directory fsync unavailable", "dir": str(path), "error": str(exc)}), file=sys.stderr)
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        print(json.dumps({"warning": "directory fsync failed", "dir": str(path), "error": str(exc)}), file=sys.stderr)
    finally:
        os.close(fd)


def atomic_write(root, path, text: str, overwrite: bool = True) -> None:
    """Write to a unique temp file in the same folder, fsync file, rename, fsync dir.

    The temp name is unique per process and per call, so two concurrent
    writers can never share (and clobber) one temp file. The old
    deterministic `.{name}.tmp` name is gone for that reason.
    """
    path = Path(path)
    top = _top(root, path)
    if top in PROTECTED_DIRS:
        raise PermissionError(f"{top}/ is protected: logs are append-only, kb is edited by hand")
    if not overwrite and path.exists():
        raise FileExistsError(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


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
    _fsync_dir(path.parent)


def acquire_lock(run_dir) -> None:
    """Create a per-run lock file. One writer per run.

    Raises FileExistsError("run is locked: <path>") if a fresh lock is
    held. A lock older than LOCK_STALE_SECONDS is treated as belonging
    to a dead process: it is replaced, and the replacement is logged
    to stderr as JSON. Callers translate FileExistsError to RunError;
    files.py must not import runner (circular).
    """
    run_dir = Path(run_dir)
    lock_path = run_dir / ".lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            data = json.loads(lock_path.read_text(encoding="utf-8"))
            age = time.time() - float(data.get("started_epoch", 0))
            old_pid = data.get("pid")
        except Exception:  # noqa: BLE001 - unreadable lock: treat as fresh, do not delete blindly
            raise FileExistsError(f"run is locked: {lock_path}") from None
        if age > LOCK_STALE_SECONDS:
            print(json.dumps({"stale_lock_replaced": str(lock_path), "old_pid": old_pid, "age_seconds": round(age)}), file=sys.stderr)
            lock_path.unlink()
            return acquire_lock(run_dir)
        raise FileExistsError(f"run is locked: {lock_path}") from None
    try:
        payload = {
            "pid": os.getpid(),
            "started_epoch": time.time(),
            "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        os.write(fd, (json.dumps(payload) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def release_lock(run_dir) -> None:
    """Remove the per-run lock file, if present."""
    try:
        Path(run_dir).joinpath(".lock").unlink()
    except FileNotFoundError:
        pass
