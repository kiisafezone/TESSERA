import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DIRS = ["prompts", "skills", "guardrails", "schemas", "playbooks", "triggers", "kb", "memory", "evals"]

GOOD = (
    "Atomic writes work by writing a temp file in the same folder and renaming it over the target "
    "[atomic-writes]. A crash leaves the old file or the new file, never half of one."
)


@pytest.fixture
def project(tmp_path):
    """A fresh copy of the example project. Tests may edit it freely."""
    for name in DIRS:
        shutil.copytree(REPO / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
