"""The run loop. State lives in files; every decision is derived from them.

Resume is not a special path: execute() always scans runs/<id>/ and continues from what it finds.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import files, pins, validate
from .providers import EchoProvider, Provider
from .pyload import load_module
from .skills import Context, load_skill

STEP_FILE = re.compile(r"^(?P<step>[a-z][a-z0-9-]*)\.(?P<n>\d+)\.json$")
TERMINAL = {"done", "failed", "denied"}


class RunError(Exception):
    pass


class ResumeRefused(RunError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dumps(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


@dataclass
class Item:
    name: str
    sha256: str
    env: dict


@dataclass
class Scan:
    items: list[Item] = field(default_factory=list)  # valid envelopes, ordered by seq
    files_per_step: dict[str, int] = field(default_factory=dict)  # valid and corrupt
    max_attempt: dict[str, int] = field(default_factory=dict)
    corrupt: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)  # leftover .tmp files from a killed write
    approvals: dict[tuple[str, int], dict] = field(default_factory=dict)

    @property
    def total_files(self) -> int:
        return sum(self.files_per_step.values())

    @property
    def next_seq(self) -> int:
        return (self.items[-1].env["seq"] + 1) if self.items else 1


@dataclass
class State:
    status: str  # running | waiting_approval | done | failed | denied | refuse
    next_step: str | None = None
    reason: str | None = None
    step: str | None = None


class Runner:
    def __init__(self, root, provider: Provider | None = None):
        self.root = Path(root).resolve()
        self.provider = provider or EchoProvider()
        self.reg: validate.Registry | None = None

    # ---------- public API ----------

    def start(self, playbook_id: str, inputs: dict | None = None, run_id: str | None = None, wait: float = 0) -> dict:
        validate.require_valid(self.root)
        self.reg = validate.Registry(self.root)
        playbook_path = self.root / "playbooks" / f"{playbook_id}.yaml"
        if not playbook_path.is_file():
            raise RunError(f"no such playbook: {playbook_id}")
        playbook = validate.load_document(playbook_path)
        ceiling = validate.load_document(self.root / "guardrails" / "limits.yaml")
        limits = self._enforce().resolve_limits(ceiling, playbook.get("limits", {}))
        run_id = run_id or f"run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        run_dir = self.root / "runs" / run_id
        if run_dir.exists():
            raise RunError(f"run already exists: {run_id}")
        data = {
            "run_id": run_id,
            "playbook": playbook_id,
            "playbook_sha256": files.sha256_file(playbook_path),
            "schema_set_sha256": self.reg.schema_set_sha256(),
            "pins": pins.compute(self.root),
            "limits": limits,
            "created_at": now(),
            "inputs": inputs or {},
        }
        errors = self.reg.validate_data("run-inputs", data)
        if errors:
            raise RunError("bad run inputs: " + "; ".join(errors))
        files.atomic_write(self.root, run_dir / "inputs.json", dumps(data), overwrite=False)
        return self.execute(run_id, wait=wait)

    def resume(self, run_id: str, wait: float = 0) -> dict:
        return self.execute(run_id, wait=wait)

    def status(self, run_id: str) -> dict:
        run_dir, inputs, playbook, approvers = self._load(run_id)
        scan = self._scan(run_dir)
        return self._manifest(inputs, scan, self._derive(scan, playbook, approvers, inputs["run_id"]))

    def approve(self, run_id: str, step: str, decision: str, reviewer: str, redirect_to: str | None = None) -> Path:
        """Write an approval file for the latest valid attempt of a step. The UI does the same thing.

        Every rule that can be checked now is checked now, so a forged approval is never written.
        """
        run_dir, inputs, playbook, approvers = self._load(run_id)
        step_def = next((s for s in playbook["steps"] if s["id"] == step), None)
        if step_def is None:
            raise RunError(f"no such step: {step!r}")
        gate = step_def.get("approval") or {}
        if not gate.get("required"):
            raise RunError(f"step {step!r} does not need approval")
        if not self._enforce().approver_allowed(approvers, gate.get("approvers"), reviewer):
            raise RunError(f"reviewer {reviewer!r} is not allowed to approve step {step!r}")
        if decision == "approved" and redirect_to:
            raise RunError("an approval cannot carry redirect_to; only a rejection can")
        if redirect_to and redirect_to not in step_def.get("may_redirect_to", []):
            raise RunError(f"step {step!r} may not redirect to {redirect_to!r}")
        scan = self._scan(run_dir)
        candidates = [i for i in scan.items if i.env["step"] == step and i.env["status"] == "done"]
        if not candidates:
            raise RunError(f"no finished attempt of step {step!r} to approve")
        target = candidates[-1]
        data = {
            "run_id": run_id,
            "step": step,
            "attempt": target.env["attempt"],
            "decision": decision,
            "reviewer": reviewer,
            "decided_at": now(),
            "output_sha256": target.sha256,
        }
        if redirect_to:
            data["redirect_to"] = redirect_to
        errors = self.reg.validate_data("approval", data)
        if errors:
            raise RunError("bad approval: " + "; ".join(errors))
        path = run_dir / "approvals" / f"{step}.{data['attempt']}.json"
        try:
            files.atomic_write(self.root, path, dumps(data), overwrite=False)
        except FileExistsError:
            raise RunError(f"step {step!r} attempt {data['attempt']} already has an approval") from None
        return path

    def execute(self, run_id: str, wait: float = 0, poll: float = 1.0) -> dict:
        run_dir, inputs, playbook, approvers = self._load(run_id)
        try:
            files.acquire_lock(run_dir)
        except FileExistsError as exc:
            raise RunError(str(exc)) from None
        try:
            deadline = time.monotonic() + wait
            for _ in range(inputs["limits"]["max_steps"] + 10):  # belt and braces; the real caps are in run_step
                scan = self._scan(run_dir)
                state = self._derive(scan, playbook, approvers, inputs["run_id"])
                if state.status == "refuse":
                    self._write_failed(run_dir, scan, state.step, state.reason, f"approval refused: {state.reason}")
                    continue
                self._write_manifest(run_dir, inputs, scan, state)
                if state.status == "waiting_approval":
                    if time.monotonic() < deadline:
                        time.sleep(poll)
                        continue
                    return self._summary(run_id, state)
                if state.status in TERMINAL:
                    self._log_once(inputs, scan, state)
                    return self._summary(run_id, state)
                self._run_step(run_dir, inputs, playbook, scan, state.next_step)
            raise RunError("run did not settle; this is a bug")
        finally:
            files.release_lock(run_dir)

    # ---------- loading and pins ----------

    def _enforce(self):
        return load_module(self.root / "guardrails" / "enforce.py", "agentkit_enforce")

    def _load(self, run_id: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", run_id):
            raise RunError(f"bad run id: {run_id!r}")
        run_dir = self.root / "runs" / run_id
        inputs_path = run_dir / "inputs.json"
        if not inputs_path.is_file():
            raise RunError(f"no such run: {run_id}")
        self.reg = validate.Registry(self.root)
        inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
        errors = self.reg.validate_data("run-inputs", inputs)
        if errors:
            raise RunError("inputs.json is invalid: " + "; ".join(errors))
        playbook_path = self.root / "playbooks" / f"{inputs['playbook']}.yaml"
        if not playbook_path.is_file() or files.sha256_file(playbook_path) != inputs["playbook_sha256"]:
            raise ResumeRefused("the playbook changed since this run started. Start a new run.")
        if self.reg.schema_set_sha256() != inputs["schema_set_sha256"]:
            raise ResumeRefused("the schemas changed since this run started. Start a new run.")
        drifted = pins.drift(inputs["pins"], pins.compute(self.root))
        if drifted:
            raise ResumeRefused(f"{', '.join(drifted)} changed since this run started. Start a new run.")
        validate.require_valid(self.root)
        playbook = validate.load_document(playbook_path)
        approvers = validate.load_document(self.root / "guardrails" / "approvers.yaml")["approvers"]
        return run_dir, inputs, playbook, approvers

    # ---------- scanning and deriving: pure functions of the files ----------

    def _scan(self, run_dir: Path) -> Scan:
        scan = Scan()
        # Orphan temp files: a write killed between temp creation and
        # rename leaves one behind. They are debris, not envelopes:
        # listed in the manifest so they are visible, never loaded.
        scan.orphans = sorted(p.name for p in run_dir.glob(".*.tmp") if p.is_file())
        for path in sorted(run_dir.glob("*.json")):
            match = STEP_FILE.match(path.name)
            if not match:
                continue  # inputs.json, manifest.json
            step, n = match["step"], int(match["n"])
            scan.files_per_step[step] = scan.files_per_step.get(step, 0) + 1
            scan.max_attempt[step] = max(scan.max_attempt.get(step, 0), n)
            try:
                raw = path.read_bytes()
                env = json.loads(raw)
                if self.reg.validate_data("envelope", env) or env["step"] != step or env["attempt"] != n:
                    raise ValueError("invalid envelope")
            except Exception:  # noqa: BLE001
                scan.corrupt.append(path.name)
                continue
            scan.items.append(Item(path.name, files.sha256_bytes(raw), env))
        scan.items.sort(key=lambda item: item.env["seq"])

        approvals_dir = run_dir / "approvals"
        if approvals_dir.is_dir():
            for path in sorted(approvals_dir.glob("*.json")):
                match = STEP_FILE.match(path.name)
                if path.name.startswith(".") or not match:
                    continue  # temp files and strangers are ignored
                key = (match["step"], int(match["n"]))
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if self.reg.validate_data("approval", data) or (data["step"], data["attempt"]) != key:
                        raise ValueError("invalid approval")
                    scan.approvals[key] = data
                except Exception:  # noqa: BLE001
                    scan.approvals[key] = {"_invalid": True}
        return scan

    def _derive(self, scan: Scan, playbook: dict, approvers: list, run_id: str) -> State:
        steps = {s["id"]: s for s in playbook["steps"]}
        order = list(steps)
        if not scan.items:
            return State("running", order[0])
        last = scan.items[-1]
        env = last.env
        if env["status"] == "failed":
            return State("failed", reason=env["error"]["code"])
        if env.get("next_step"):
            return State("running", env["next_step"])
        step = steps[env["step"]]
        gate = step.get("approval") or {}
        if gate.get("required"):
            approval = scan.approvals.get((env["step"], env["attempt"]))
            if approval is None:
                return State("waiting_approval", step=env["step"])

            def refuse(code):
                return State("refuse", reason=code, step=env["step"])

            enforce = self._enforce()
            if "_invalid" in approval:
                return refuse("approval_invalid")
            if approval["run_id"] != run_id:
                return refuse("approval_wrong_run")
            if approval["output_sha256"] != last.sha256:
                return refuse("approval_stale")
            try:
                fresh = enforce.approval_fresh(approval["decided_at"], now())
            except ValueError:
                return refuse("approval_invalid")
            if not fresh:
                return refuse("approval_expired")
            if not enforce.approver_allowed(approvers, gate.get("approvers"), approval["reviewer"]):
                return refuse("approver_not_allowed")
            if approval["decision"] == "approved" and approval.get("redirect_to"):
                return refuse("approval_invalid")
            if approval["decision"] == "rejected":
                target = approval.get("redirect_to")
                if not target:
                    return State("denied", reason="rejected")
                if target not in step.get("may_redirect_to", []):
                    return refuse("redirect_not_allowed")
                return State("running", target)
        position = order.index(env["step"])
        if position + 1 < len(order):
            return State("running", order[position + 1])
        return State("done")

    # ---------- running a step ----------

    def _run_step(self, run_dir: Path, inputs: dict, playbook: dict, scan: Scan, step_id: str) -> None:
        limits = inputs["limits"]
        step = next(s for s in playbook["steps"] if s["id"] == step_id)
        attempt = scan.max_attempt.get(step_id, 0) + 1
        visits = scan.files_per_step.get(step_id, 0) + 1
        cap = min(step.get("max_visits", limits["max_visits_per_step"]), limits["max_visits_per_step"])
        if visits > cap:
            return self._write_failed(run_dir, scan, step_id, "max_visits_exceeded", f"{step_id!r} would run {visits} times, cap is {cap}")
        if scan.total_files + 1 > limits["max_steps"]:
            return self._write_failed(run_dir, scan, step_id, "max_steps_exceeded", f"run would exceed {limits['max_steps']} attempts")

        latest_done: dict[str, Item] = {}
        for item in scan.items:
            if item.env["status"] == "done":
                latest_done[item.env["step"]] = item
        refs = [{"path": "inputs.json", "sha256": files.sha256_file(run_dir / "inputs.json")}]
        step_inputs = {}
        for ref in step.get("input", []):
            item = latest_done.get(ref)
            if item is None:
                return self._write_failed(run_dir, scan, step_id, "input_missing", f"no finished attempt of {ref!r}")
            # H1.6: re-validate the consumed output against the schema of
            # the step that produced it. An envelope on disk is not
            # trusted just because it was valid when written: tampering
            # surfaces here as output_invalid, not as a confusing
            # skill_error downstream.
            producer = next(s for s in playbook["steps"] if s["id"] == ref)
            problems = self.reg.validate_data(producer["output_schema"], item.env["output"])
            if problems:
                return self._write_failed(
                    run_dir, scan, step_id, "output_invalid",
                    f"consumed output of {ref!r} is invalid: " + "; ".join(problems),
                )
            refs.append({"path": item.name, "sha256": item.sha256})
            step_inputs[ref] = item.env["output"]

        # Retry feedback (H1.3, corrected 2026-12-11): if this step is
        # being retried after a failed review, the review's issues are
        # passed to the skill in Context.feedback -- and the review file
        # is recorded in this envelope's inputs, so the retry depends on
        # no file its record does not mention. The playbook input list
        # is unchanged; feedback is runner-carried context.
        feedback = None
        feedback_source = None
        # Only the draft step consumes feedback: it is the only redirect
        # target in this playbook. A review retry depends on the new
        # draft, not on the previous review, so it gets no feedback ref.
        if step_id == "draft":
            for item in reversed(scan.items):
                if item.env["step"] == "review" and item.env["status"] == "done":
                    issues = item.env["output"].get("issues") or []
                    if item.env["output"].get("passed") is False and issues:
                        feedback_source = item
                        feedback = {"issues": list(issues), "source": item.name}
                    break
        if feedback_source is not None:
            refs.append({"path": feedback_source.name, "sha256": feedback_source.sha256})

        started = now()
        output: dict = {}
        next_step = None
        error = None
        try:
            ctx = Context(self.root, step_id, attempt, inputs["inputs"], step_inputs, self.provider, feedback=feedback)
            result = load_skill(self.root, step["skill"]).run(ctx)
            if not isinstance(result, dict) or not isinstance(result.get("output"), dict):
                raise TypeError('a skill must return {"output": {...}}')
            output, next_step = result["output"], result.get("next_step")
            json.dumps(output)
        except Exception as exc:  # noqa: BLE001
            output = {}
            error = ("skill_error", f"{type(exc).__name__}: {exc}")
        if error is None:
            problems = self.reg.validate_data(step["output_schema"], output)
            if problems:
                error = ("output_invalid", "; ".join(problems))
        if error is None and next_step is not None and next_step not in step.get("may_redirect_to", []):
            error = ("redirect_not_allowed", f"{step_id!r} may not redirect to {next_step!r}")

        env = {
            "step": step_id,
            "attempt": attempt,
            "seq": scan.next_seq,
            "inputs": refs,
            "output": output,
            "started_at": started,
            "ended_at": now(),
            "status": "failed" if error else "done",
        }
        if error:
            env["error"] = {"code": error[0], "message": error[1]}
        elif next_step:
            env["next_step"] = next_step
        self._write_envelope(run_dir, env)

    def _write_failed(self, run_dir: Path, scan: Scan, step_id: str, code: str, message: str) -> None:
        """A refusal is a fact. It gets its own envelope so the run's history explains why it stopped."""
        stamp = now()
        self._write_envelope(
            run_dir,
            {
                "step": step_id,
                "attempt": scan.max_attempt.get(step_id, 0) + 1,
                "seq": scan.next_seq,
                "inputs": [],
                "output": {},
                "started_at": stamp,
                "ended_at": stamp,
                "status": "failed",
                "error": {"code": code, "message": message},
            },
        )

    def _write_envelope(self, run_dir: Path, env: dict) -> None:
        problems = self.reg.validate_data("envelope", env)
        if problems:
            raise RunError("orchestrator built an invalid envelope: " + "; ".join(problems))
        files.atomic_write(self.root, run_dir / f"{env['step']}.{env['attempt']}.json", dumps(env), overwrite=False)

    # ---------- manifest (derived) and logs ----------

    def _manifest(self, inputs: dict, scan: Scan, state: State) -> dict:
        latest = {}
        for item in scan.items:
            latest[item.env["step"]] = item.name
        return {
            "derived": True,
            "generated_at": now(),
            "run_id": inputs["run_id"],
            "playbook": inputs["playbook"],
            "playbook_sha256": inputs["playbook_sha256"],
            "pins": inputs["pins"],
            # A refused approval is terminal: the next execute() records it and the run fails.
            "status": "failed" if state.status == "refuse" else state.status,
            "next_step": state.next_step,
            "waiting_on": state.step if state.status == "waiting_approval" else None,
            "reason": state.reason,
            "visits": dict(sorted(scan.files_per_step.items())),
            "total_attempts": scan.total_files,
            "latest": latest,
            "history": [
                {
                    "file": i.name,
                    "step": i.env["step"],
                    "attempt": i.env["attempt"],
                    "seq": i.env["seq"],
                    "status": i.env["status"],
                    "sha256": i.sha256,
                }
                for i in scan.items
            ],
            "approvals": [
                {
                    "file": f"{step}.{n}.json",
                    "decision": a.get("decision"),
                    "redirect_to": a.get("redirect_to"),
                    "valid": "_invalid" not in a,
                }
                for (step, n), a in sorted(scan.approvals.items())
            ],
            "corrupt": list(scan.corrupt),
            "orphans": list(scan.orphans),
        }

    def _write_manifest(self, run_dir: Path, inputs: dict, scan: Scan, state: State) -> None:
        manifest = self._manifest(inputs, scan, state)
        problems = self.reg.validate_data("manifest", manifest)
        if problems:
            raise RunError("orchestrator built an invalid manifest: " + "; ".join(problems))
        files.atomic_write(self.root, run_dir / "manifest.json", dumps(manifest))

    def _log_once(self, inputs: dict, scan: Scan, state: State) -> None:
        path = self.root / "logs" / "runs.jsonl"
        if path.is_file():
            lines = path.read_text(encoding="utf-8").splitlines()
            # Partial-line repair (H1.4): a kill mid-append leaves a
            # trailing line that is not valid JSON. Only the last line
            # may be removed -- never rewrite history -- and the repair
            # is logged to stderr so it is visible.
            if lines:
                try:
                    json.loads(lines[-1])
                except ValueError:
                    lines = lines[:-1]
                    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
                    import sys

                    print(json.dumps({"repaired_log": "runs.jsonl", "removed_partial_line": True}), file=sys.stderr)
            for line in lines:
                try:
                    if json.loads(line).get("run_id") == inputs["run_id"]:
                        return
                except ValueError:
                    continue
        files.append_jsonl(
            self.root,
            path,
            {
                "run_id": inputs["run_id"],
                "playbook": inputs["playbook"],
                "playbook_sha256": inputs["playbook_sha256"],
                "status": state.status,
                "reason": state.reason,
                "started_at": inputs["created_at"],
                "ended_at": scan.items[-1].env["ended_at"] if scan.items else inputs["created_at"],
                "steps": [
                    {
                        "step": i.env["step"],
                        "attempt": i.env["attempt"],
                        "seq": i.env["seq"],
                        "status": i.env["status"],
                        "started_at": i.env["started_at"],
                        "ended_at": i.env["ended_at"],
                        "sha256": i.sha256,
                    }
                    for i in scan.items
                ],
                "scores": {},
            },
        )

    @staticmethod
    def _summary(run_id: str, state: State) -> dict:
        return {
            "run_id": run_id,
            "status": state.status,
            "waiting_on": state.step if state.status == "waiting_approval" else None,
            "reason": state.reason,
        }
