"""Minimal eval runner. Runs each case, compares status and min_score.

An eval is a report, not run state: it is returned (and printed by the
CLI) but not written into any run folder. The manifest stays derived
from envelopes only; writing eval results into it would break that.
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from . import validate
from .runner import Runner


def _review_score(run_dir: Path) -> float | None:
    """Score of the latest finished review envelope, if any."""
    best = None
    for path in sorted(run_dir.glob("review.*.json")):
        try:
            env = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if env.get("status") == "done" and isinstance(env.get("output"), dict):
            score = env["output"].get("score")
            if isinstance(score, (int, float)):
                best = float(score)
    return best


def run_eval(root, eval_id: str, provider=None) -> dict:
    eval_path = Path(root) / "evals" / f"{eval_id}.yaml"
    if not eval_path.is_file():
        from .runner import RunError

        raise RunError(f"no such eval: {eval_id}")
    data = validate.load_document(eval_path)
    errors = validate.Registry(root).validate_data("eval", data)
    if errors:
        from .runner import RunError

        raise RunError("bad eval: " + "; ".join(errors))
    runner = Runner(root, provider=provider)
    cases = []
    for case in data["cases"]:
        # Unique per invocation: a deterministic run id would make the
        # second eval run fail with "run already exists".
        run_id = f"eval-{eval_id}-{case['id']}-{secrets.token_hex(3)}"
        result = runner.start(data["playbook"], case["inputs"], run_id=run_id)
        expect = case["expect"]
        passed = result["status"] == expect["status"]
        score = None
        if "min_score" in expect:
            score = _review_score(Path(root) / "runs" / run_id)
            if score is None or score < expect["min_score"]:
                passed = False
        cases.append(
            {
                "id": case["id"],
                "status": result["status"],
                "expected": expect["status"],
                "score": score,
                "passed": passed,
            }
        )
    return {"eval": eval_id, "passed": all(c["passed"] for c in cases), "cases": cases}
