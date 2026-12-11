import json
import shutil
from datetime import datetime, timedelta, timezone

import pytest
from conftest import GOOD, read

from orchestrator import files
from orchestrator.providers import EchoProvider, ScriptedProvider
from orchestrator.runner import ResumeRefused, RunError, Runner, now


def start(project, provider=None, run_id="r1", topic="atomic writes"):
    runner = Runner(project, provider or EchoProvider())
    return runner, runner.start("research-report", {"topic": topic}, run_id=run_id)


def test_happy_path_pauses_for_approval_then_finishes(project):
    runner, out = start(project)
    assert out["status"] == "waiting_approval" and out["waiting_on"] == "review"
    runner.approve("r1", "review", "approved", "reviewer")
    assert runner.resume("r1")["status"] == "done"

    run = project / "runs" / "r1"
    for name in ("research.1.json", "draft.1.json", "review.1.json", "manifest.json", "inputs.json"):
        assert (run / name).is_file()
    envelope = read(run / "draft.1.json")
    assert envelope["seq"] == 2 and envelope["status"] == "done"
    assert {i["path"] for i in envelope["inputs"]} == {"inputs.json", "research.1.json"}
    assert all(len(i["sha256"]) == 64 for i in envelope["inputs"])


def test_log_line_is_appended_once(project):
    runner, _ = start(project)
    runner.approve("r1", "review", "approved", "reviewer")
    runner.resume("r1")
    runner.resume("r1")
    lines = (project / "logs" / "runs.jsonl").read_text().splitlines()
    assert len(lines) == 1
    line = json.loads(lines[0])
    assert line["status"] == "done" and [s["step"] for s in line["steps"]] == ["research", "draft", "review"]
    assert len(line["playbook_sha256"]) == 64


def test_redirect_reruns_draft_and_keeps_the_old_file(project):
    runner, out = start(project, ScriptedProvider(["too short", GOOD]))
    assert out["status"] == "waiting_approval"
    run = project / "runs" / "r1"
    first = (run / "draft.1.json").read_bytes()
    assert (run / "draft.2.json").is_file() and (run / "review.2.json").is_file()
    assert (run / "draft.1.json").read_bytes() == first  # never overwritten
    assert read(run / "review.1.json")["next_step"] == "draft"
    assert read(run / "manifest.json")["latest"]["draft"] == "draft.2.json"


def test_visit_cap_fails_closed_and_records_why(project):
    runner, out = start(project, ScriptedProvider(["too short"]))
    assert out["status"] == "failed" and out["reason"] == "max_visits_exceeded"
    failed = read(project / "runs" / "r1" / "draft.3.json")
    assert failed["status"] == "failed" and failed["error"]["code"] == "max_visits_exceeded"
    assert runner.resume("r1")["status"] == "failed"  # terminal, does not run again
    assert not (project / "runs" / "r1" / "draft.4.json").exists()


def _add_rogue_skill(project, body):
    skill = project / "skills" / "rogue"
    skill.mkdir()
    (skill / "skill.md").write_text("---\nid: rogue\nversion: 1.0.0\ndescription: test skill\n---\nx\n")
    (skill / "skill.py").write_text(body)
    (project / "playbooks" / "rogue.yaml").write_text(
        "id: rogue\nversion: 1.0.0\nsteps:\n"
        "  - id: first\n    skill: rogue\n    output_schema: review\n    may_redirect_to: [second]\n"
        "  - id: second\n    skill: rogue\n    output_schema: review\n"
    )


def test_redirect_outside_the_allowlist_fails_the_run(project):
    _add_rogue_skill(
        project,
        'def run(ctx):\n    return {"output": {"score": 1, "passed": True, "issues": []}, "next_step": "nowhere"}\n',
    )
    out = Runner(project).start("rogue", {}, run_id="r1")
    assert out["status"] == "failed" and out["reason"] == "redirect_not_allowed"


def test_skill_that_raises_fails_the_run(project):
    _add_rogue_skill(project, 'def run(ctx):\n    raise RuntimeError("boom")\n')
    out = Runner(project).start("rogue", {}, run_id="r1")
    assert out["status"] == "failed" and out["reason"] == "skill_error"
    assert "boom" in read(project / "runs" / "r1" / "first.1.json")["error"]["message"]


def test_output_that_breaks_its_schema_fails_the_run(project):
    _add_rogue_skill(project, 'def run(ctx):\n    return {"output": {"score": 5}}\n')
    out = Runner(project).start("rogue", {}, run_id="r1")
    assert out["status"] == "failed" and out["reason"] == "output_invalid"


def test_empty_research_fails_closed(project):
    out = Runner(project).start("research-report", {"topic": "no such topic anywhere"}, run_id="r1")
    assert out["status"] == "failed" and out["reason"] == "output_invalid"


def test_resume_refused_when_the_playbook_changed(project):
    runner, _ = start(project)
    path = project / "playbooks" / "research-report.yaml"
    path.write_text(path.read_text() + "\n# edited\n")
    with pytest.raises(ResumeRefused):
        runner.resume("r1")


def test_resume_refused_when_a_schema_changed(project):
    runner, _ = start(project)
    path = project / "schemas" / "draft.json"
    path.write_text(path.read_text().replace('"minLength": 1', '"minLength": 2'))
    with pytest.raises(ResumeRefused):
        runner.resume("r1")


def test_manifest_is_derived_and_rebuildable(project):
    runner, _ = start(project)
    manifest = project / "runs" / "r1" / "manifest.json"
    before = read(manifest)
    assert before["derived"] is True

    manifest.unlink()
    rebuilt = runner.status("r1")
    assert {k: v for k, v in rebuilt.items() if k != "generated_at"} == {
        k: v for k, v in before.items() if k != "generated_at"
    }

    manifest.write_text("{ garbage")
    assert runner.resume("r1")["status"] == "waiting_approval"  # corrupt manifest is simply replaced
    assert read(manifest)["derived"] is True


def test_corrupt_step_file_is_ignored_and_the_step_reruns(project):
    runner, _ = start(project)
    run = project / "runs" / "r1"
    (run / "review.1.json").write_text("not json")
    runner.resume("r1")
    assert (run / "review.1.json").read_text() == "not json"  # kept, not overwritten
    assert (run / "review.2.json").is_file()
    assert read(run / "manifest.json")["corrupt"] == ["review.1.json"]


def test_approval_for_a_different_output_is_refused(project):
    runner, _ = start(project)
    path = runner.approve("r1", "review", "approved", "reviewer")
    data = read(path)
    data["output_sha256"] = "0" * 64
    path.write_text(json.dumps(data))
    out = runner.resume("r1")
    assert out["status"] == "failed" and out["reason"] == "approval_stale"


def test_invalid_approval_file_fails_the_run(project):
    runner, _ = start(project)
    approvals = project / "runs" / "r1" / "approvals"
    approvals.mkdir(exist_ok=True)
    (approvals / "review.1.json").write_text('{"decision": "yes"}')
    assert runner.resume("r1")["reason"] == "approval_invalid"


def test_half_written_approval_temp_file_is_ignored(project):
    runner, _ = start(project)
    approvals = project / "runs" / "r1" / "approvals"
    approvals.mkdir(exist_ok=True)
    (approvals / ".review.1.json.tmp").write_text('{"half": ')
    assert runner.resume("r1")["status"] == "waiting_approval"


def test_rejection_without_redirect_is_denied(project):
    runner, _ = start(project)
    runner.approve("r1", "review", "rejected", "reviewer")
    out = runner.resume("r1")
    assert out["status"] == "denied"
    assert json.loads((project / "logs" / "runs.jsonl").read_text().splitlines()[0])["status"] == "denied"


def test_rejection_can_redirect_to_an_allowed_step(project):
    runner, _ = start(project)
    runner.approve("r1", "review", "rejected", "reviewer", redirect_to="draft")
    out = runner.resume("r1")
    run = project / "runs" / "r1"
    assert out["status"] == "waiting_approval"
    assert (run / "draft.2.json").is_file() and (run / "review.2.json").is_file()


def test_logs_and_kb_cannot_be_written_by_atomic_write(project):
    with pytest.raises(PermissionError):
        files.atomic_write(project, project / "logs" / "x.jsonl", "x")
    with pytest.raises(PermissionError):
        files.atomic_write(project, project / "kb" / "x.md", "x")
    with pytest.raises(PermissionError):
        files.append_jsonl(project, project / "runs" / "x.jsonl", {})


def test_step_files_are_never_overwritten(project):
    runner, _ = start(project)
    with pytest.raises(FileExistsError):
        files.atomic_write(project, project / "runs" / "r1" / "draft.1.json", "x", overwrite=False)


def test_invalid_tree_refuses_to_start(project):
    (project / "kb" / "stray.yaml").write_text("id: stray\n")
    from orchestrator.validate import ValidationFailure

    with pytest.raises(ValidationFailure):
        Runner(project).start("research-report", {"topic": "atomic writes"}, run_id="r1")
    assert not (project / "runs").exists()


def test_cache_dir_is_disposable(project):
    runner, _ = start(project)
    cache = project / ".cache"
    cache.mkdir()
    (cache / "index.sqlite").write_text("junk")
    shutil.rmtree(cache)
    runner.approve("r1", "review", "approved", "reviewer")
    assert runner.resume("r1")["status"] == "done"


# ---------- Batch 1: pins, approvals checked at write time, bound to the run ----------


def forge(project, run_id, step="review", attempt=1, **overrides):
    """Write an approval file by hand, the way a hostile or buggy UI could."""
    run = project / "runs" / run_id
    data = {
        "run_id": run_id,
        "step": step,
        "attempt": attempt,
        "decision": "approved",
        "reviewer": "reviewer",
        "decided_at": now(),
        "output_sha256": files.sha256_file(run / f"{step}.{attempt}.json"),
    }
    data.update(overrides)
    (run / "approvals").mkdir(exist_ok=True)
    path = run / "approvals" / f"{step}.{attempt}.json"
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize(
    "relpath, group",
    [
        ("skills/writer/skill.py", "skills_sha256"),
        ("skills/critic/skill.md", "skills_sha256"),
        ("prompts/anti-slop.md", "prompts_sha256"),
        ("kb/atomic-writes.md", "kb_sha256"),
        ("guardrails/enforce.py", "enforce_sha256"),
        ("guardrails/approvers.yaml", "enforce_sha256"),
    ],
)
def test_pin_rejects_a_changed_file_and_names_the_group(project, relpath, group):
    runner, _ = start(project)
    path = project / relpath
    path.write_text(path.read_text() + ("\n# edited\n" if relpath.endswith((".py", ".yaml")) else "\nedited\n"))
    with pytest.raises(ResumeRefused, match=group):
        runner.resume("r1")


def test_pins_are_stored_and_shown(project):
    runner, _ = start(project)
    inputs = read(project / "runs" / "r1" / "inputs.json")
    assert set(inputs["pins"]) == {"skills_sha256", "prompts_sha256", "kb_sha256", "enforce_sha256"}
    assert all(len(v) == 64 for v in inputs["pins"].values())
    assert runner.status("r1")["pins"] == inputs["pins"]
    assert read(project / "runs" / "r1" / "manifest.json")["pins"] == inputs["pins"]


def test_approve_refuses_an_unknown_reviewer_and_writes_nothing(project):
    runner, _ = start(project)
    with pytest.raises(RunError, match="not allowed"):
        runner.approve("r1", "review", "approved", "mallory")
    assert not (project / "runs" / "r1" / "approvals").exists()
    assert runner.resume("r1")["status"] == "waiting_approval"  # the run was not poisoned


def test_approve_refuses_bad_redirects_at_write_time(project):
    runner, _ = start(project)
    with pytest.raises(RunError, match="may not redirect"):
        runner.approve("r1", "review", "rejected", "reviewer", redirect_to="research")
    with pytest.raises(RunError, match="cannot carry redirect_to"):
        runner.approve("r1", "review", "approved", "reviewer", redirect_to="draft")
    assert not (project / "runs" / "r1" / "approvals").exists()


def test_approve_refuses_a_step_without_a_gate(project):
    runner, _ = start(project)
    with pytest.raises(RunError, match="does not need approval"):
        runner.approve("r1", "draft", "approved", "reviewer")
    with pytest.raises(RunError, match="no such step"):
        runner.approve("r1", "ghost", "approved", "reviewer")


def test_approval_records_the_run_id(project):
    runner, _ = start(project)
    path = runner.approve("r1", "review", "approved", "reviewer")
    assert read(path)["run_id"] == "r1"


def test_a_forged_approval_from_an_unknown_reviewer_is_refused_on_resume(project):
    runner, _ = start(project)
    forge(project, "r1", reviewer="mallory")
    status = runner.status("r1")  # must not leak the internal "refuse" state
    assert status["status"] == "failed" and status["reason"] == "approver_not_allowed"
    assert runner.reg.validate_data("manifest", status) == []
    out = runner.resume("r1")
    assert out["status"] == "failed" and out["reason"] == "approver_not_allowed"


def test_forged_rejection_cannot_redirect_outside_the_allowlist(project):
    runner, _ = start(project)
    forge(project, "r1", decision="rejected", redirect_to="research")
    assert runner.resume("r1")["reason"] == "redirect_not_allowed"


def test_an_approval_copied_from_another_run_is_refused(project):
    runner_a, _ = start(project, run_id="a")
    runner_b, _ = start(project, run_id="b")
    src = runner_a.approve("a", "review", "approved", "reviewer")
    (project / "runs" / "b" / "approvals").mkdir(exist_ok=True)
    shutil.copy(src, project / "runs" / "b" / "approvals" / "review.1.json")
    assert runner_b.resume("b")["reason"] == "approval_wrong_run"


def test_an_old_approval_expires(project):
    runner, _ = start(project)
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    forge(project, "r1", decided_at=old)
    assert runner.resume("r1")["reason"] == "approval_expired"


def test_a_fresh_approval_just_inside_the_window_is_accepted(project):
    runner, _ = start(project)
    recent = (datetime.now(timezone.utc) - timedelta(hours=23)).strftime("%Y-%m-%dT%H:%M:%SZ")
    forge(project, "r1", decided_at=recent)
    assert runner.resume("r1")["status"] == "done"


def test_a_malformed_timestamp_is_an_invalid_approval(project):
    runner, _ = start(project)
    forge(project, "r1", decided_at="yesterday")
    assert runner.resume("r1")["reason"] == "approval_invalid"


def test_cli_prints_json_errors_instead_of_tracebacks(project, capsys):
    from orchestrator import cli

    runner, _ = start(project)
    base = ["--root", str(project), "approve", "r1", "review", "--decision", "approved"]
    assert cli.main(base + ["--reviewer", "reviewer"]) == 0
    capsys.readouterr()
    assert cli.main(base + ["--reviewer", "reviewer"]) == 1  # second approval for the same attempt
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False and "already has an approval" in err["error"]
    assert cli.main(base + ["--reviewer", "mallory"]) == 1
    assert "not allowed" in json.loads(capsys.readouterr().err)["error"]


# ---------- Batch 2, H1.3: critic feedback reaches the writer ----------


class RecordingProvider:
    """Scripted provider that records every system message and prompt it was given."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.prompts = []
        self.systems = []

    def complete(self, system, prompt):
        self.systems.append(system)
        self.prompts.append(prompt)
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index]


def test_writer_retry_uses_critic_feedback(project):
    provider = RecordingProvider(["too short", GOOD])
    runner, out = start(project, provider)
    assert out["status"] == "waiting_approval"
    # The first draft failed only for being short; the retry's system
    # message must contain that exact critic issue, not a generic retry.
    # (Feedback lives in the system message, not the user prompt: the
    # EchoProvider returns the prompt verbatim, so a banned phrase named
    # in the prompt would reappear in the draft.)
    assert len(provider.systems) == 2
    assert "shorter than 15 words" in provider.systems[1]
    # The first call must not contain feedback (there was none yet).
    assert "previous draft was rejected" not in provider.systems[0].lower()
    assert "previous draft was rejected" not in provider.prompts[0].lower()


def test_retry_envelope_lists_review_as_input(project):
    runner, out = start(project, ScriptedProvider(["too short", GOOD]))
    assert out["status"] == "waiting_approval"
    draft2 = read(project / "runs" / "r1" / "draft.2.json")
    paths = {i["path"] for i in draft2["inputs"]}
    assert paths == {"inputs.json", "research.1.json", "review.1.json"}
    review_ref = next(i for i in draft2["inputs"] if i["path"] == "review.1.json")
    assert review_ref["sha256"] == files.sha256_file(project / "runs" / "r1" / "review.1.json")
    # The first draft had no review to depend on.
    draft1 = read(project / "runs" / "r1" / "draft.1.json")
    assert {i["path"] for i in draft1["inputs"]} == {"inputs.json", "research.1.json"}


def test_writer_prompt_lists_banned_phrases(project):
    provider = RecordingProvider([GOOD])
    runner, out = start(project, provider)
    assert out["status"] == "waiting_approval"
    # Banned phrases are listed in the system message, not the user
    # prompt: the EchoProvider returns the prompt verbatim, so listing
    # them there would put them in the draft and fail the critic.
    assert "delve into" in provider.systems[0]
    assert "game-changer" in provider.systems[0]
    assert "delve into" not in provider.prompts[0]
    assert "game-changer" not in provider.prompts[0]


def test_critic_lists_each_banned_phrase_separately(project):
    provider = RecordingProvider(["In today's fast-paced world, atomic writes are a game-changer. "
                                  "Let's delve into how they work, it is seamless and important. "
                                  "Atomic writes work by writing a temp file [atomic-writes]. "
                                  "A crash leaves the old file or the new file [atomic-writes]."])
    # The draft above is long enough and cited, so the only issues are banned phrases.
    runner, out = start(project, provider)
    review1 = read(project / "runs" / "r1" / "review.1.json")
    issues = review1["output"]["issues"]
    assert any(i == "banned phrase: game-changer" for i in issues)
    assert any(i == "banned phrase: delve into" for i in issues)
    assert review1["output"]["score"] >= 0


# ---------- Batch 2, H1.4: durable and concurrent-safe writes ----------


def test_lock_released_after_run(project):
    runner, _ = start(project)
    assert not (project / "runs" / "r1" / ".lock").exists()


def test_second_resume_while_locked_is_refused(project):
    runner, _ = start(project)
    run_dir = project / "runs" / "r1"
    before = sorted(p.name for p in run_dir.glob("*.json"))
    files.acquire_lock(run_dir)
    try:
        with pytest.raises(RunError, match="run is locked"):
            runner.resume("r1")
    finally:
        files.release_lock(run_dir)
    # The refused resume wrote no envelope.
    assert sorted(p.name for p in run_dir.glob("*.json")) == before


def test_stale_lock_is_replaced(project):
    import time

    runner, _ = start(project)
    run_dir = project / "runs" / "r1"
    stale = {"pid": 999999, "started_epoch": time.time() - 7200, "started_at": "2026-01-01T00:00:00Z"}
    (run_dir / ".lock").write_text(json.dumps(stale), encoding="utf-8")
    out = runner.resume("r1")
    assert out["status"] == "waiting_approval"
    assert not (run_dir / ".lock").exists()


def test_status_lists_orphan_temps(project):
    runner, _ = start(project)
    run_dir = project / "runs" / "r1"
    (run_dir / ".draft.2.json.1234.abcd1234.tmp").write_text("partial", encoding="utf-8")
    status = runner.status("r1")
    assert status["orphans"] == [".draft.2.json.1234.abcd1234.tmp"]
    assert runner.reg.validate_data("manifest", status) == []


def test_atomic_write_leaves_no_temp_files(project):
    runner, _ = start(project)
    run_dir = project / "runs" / "r1"
    files.atomic_write(project, run_dir / "extra.json", '{"x": 1}\n')
    files.atomic_write(project, run_dir / "extra.json", '{"x": 2}\n')
    assert (run_dir / "extra.json").read_text(encoding="utf-8") == '{"x": 2}\n'
    assert list(run_dir.glob(".*.tmp")) == []


def test_partial_log_line_is_repaired(project):
    runner, _ = start(project)
    runner.approve("r1", "review", "approved", "reviewer")
    logs_dir = project / "logs"
    logs_dir.mkdir(exist_ok=True)
    (logs_dir / "runs.jsonl").write_text('{"run_id": "r1", "playb', encoding="utf-8")
    out = runner.resume("r1")
    assert out["status"] == "done"
    lines = (logs_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert all(json.loads(line) for line in lines)
    assert sum(1 for line in lines if json.loads(line)["run_id"] == "r1") == 1


# ---------- Batch 2, H1.6: re-validate output on consumption ----------


def test_consumed_output_revalidated(project):
    runner, out = start(project)
    assert out["status"] == "waiting_approval"
    # Tamper with the research output on disk: facts must be a list of
    # objects, so a string is invalid under the research-result schema.
    # The envelope itself is still schema-valid (output is an object),
    # so the scan keeps it -- the tampering must be caught when the
    # draft step consumes it, not at scan time.
    run = project / "runs" / "r1"
    research = read(run / "research.1.json")
    research["output"]["facts"] = "tampered, not a list"
    (run / "research.1.json").write_text(json.dumps(research, indent=2), encoding="utf-8")
    # Send the run back to draft: the retry must re-validate the
    # consumed research output and fail there, not inside the writer.
    runner.approve("r1", "review", "rejected", "reviewer", redirect_to="draft")
    out = runner.resume("r1")
    assert out["status"] == "failed" and out["reason"] == "output_invalid"
    failed = read(run / "draft.2.json")
    assert failed["status"] == "failed" and failed["error"]["code"] == "output_invalid"
    assert "research" in failed["error"]["message"]


def test_refuse_status_is_schema_valid(project):
    runner, _ = start(project)
    # A stale approval: the run is refused, and status must report it
    # as a schema-valid manifest ("failed" with the refusal reason),
    # never the internal "refuse" state the manifest schema forbids.
    # (v0.1.1 already maps refuse to failed in _manifest(); this test
    # pins that behaviour instead of adding "refuse" to the enum.)
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    forge(project, "r1", decided_at=old)
    status = runner.status("r1")
    assert status["status"] == "failed" and status["reason"] == "approval_expired"
    assert runner.reg.validate_data("manifest", status) == []
    assert runner.resume("r1")["status"] == "failed"
