"""H1.5: the eval runner. The eval file format existed; the scorer did not."""
import json

import pytest

from orchestrator.evals import run_eval
from orchestrator.runner import RunError


def test_eval_research_report_passes(project):
    result = run_eval(project, "research-report")
    assert result == {
        "eval": "research-report",
        "passed": True,
        "cases": [{"id": "atomic-writes", "status": "waiting_approval", "expected": "waiting_approval", "score": None, "passed": True}],
    }


def test_eval_fails_when_expectation_is_wrong(project):
    path = project / "evals" / "research-report.yaml"
    path.write_text(path.read_text().replace("status: waiting_approval", "status: done"))
    result = run_eval(project, "research-report")
    assert result["passed"] is False
    assert result["cases"][0]["status"] == "waiting_approval"
    assert result["cases"][0]["expected"] == "done"


def test_eval_checks_min_score(project):
    path = project / "evals" / "research-report.yaml"
    path.write_text(path.read_text().replace("status: waiting_approval", "status: waiting_approval\n      min_score: 1.0"))
    result = run_eval(project, "research-report")
    assert result["passed"] is True
    assert result["cases"][0]["score"] == 1.0


def test_eval_unknown_id_is_an_error(project):
    with pytest.raises(RunError, match="no such eval"):
        run_eval(project, "ghost")


def test_eval_cli_returns_1_when_a_case_fails(project, capsys):
    from orchestrator import cli

    assert cli.main(["--root", str(project), "eval", "research-report"]) == 0
    capsys.readouterr()  # clear the passing run's output before the failing one
    path = project / "evals" / "research-report.yaml"
    path.write_text(path.read_text().replace("status: waiting_approval", "status: done"))
    assert cli.main(["--root", str(project), "eval", "research-report"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is False
