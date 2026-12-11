"""Command line. Prints JSON. Exit code 0 on success, 1 on any refusal."""
from __future__ import annotations

import argparse
import json
import sys

from . import validate
from .evals import run_eval
from .runner import RunError, Runner


def _print(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="agentkit", description="File-first agent orchestrator.")
    parser.add_argument("--root", default=".", help="project root (default: current folder)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate", help="validate every governed file against schemas/")

    run = sub.add_parser("run", help="start a run of a playbook")
    run.add_argument("playbook")
    run.add_argument("--input", default="{}", help="JSON object")
    run.add_argument("--run-id")
    run.add_argument("--wait", type=float, default=0, help="seconds to wait for approval")

    resume = sub.add_parser("resume", help="continue a run from its files")
    resume.add_argument("run_id")
    resume.add_argument("--wait", type=float, default=0)

    approve = sub.add_parser("approve", help="write an approval file")
    approve.add_argument("run_id")
    approve.add_argument("step")
    approve.add_argument("--decision", choices=["approved", "rejected"], required=True)
    approve.add_argument("--reviewer", required=True)
    approve.add_argument("--redirect-to")

    status = sub.add_parser("status", help="print the manifest rebuilt from the run's files")
    status.add_argument("run_id")

    fire = sub.add_parser("fire", help="fire a manual trigger")
    fire.add_argument("trigger_id")

    eval_cmd = sub.add_parser("eval", help="run an eval file and compare each case to its expectation")
    eval_cmd.add_argument("eval_id")

    args = parser.parse_args(argv)
    runner = Runner(args.root)
    try:
        if args.cmd == "validate":
            errors = validate.check_tree(args.root)
            _print({"ok": not errors, "errors": errors})
            return 1 if errors else 0
        if args.cmd == "run":
            _print(runner.start(args.playbook, json.loads(args.input), args.run_id, wait=args.wait))
        elif args.cmd == "resume":
            _print(runner.resume(args.run_id, wait=args.wait))
        elif args.cmd == "approve":
            path = runner.approve(args.run_id, args.step, args.decision, args.reviewer, args.redirect_to)
            _print({"written": str(path)})
        elif args.cmd == "status":
            _print(runner.status(args.run_id))
        elif args.cmd == "fire":
            trigger = validate.load_document(f"{args.root}/triggers/{args.trigger_id}.yaml")
            if trigger["type"] != "manual":
                raise RunError("v0.1 can only fire manual triggers from the CLI")
            _print(runner.start(trigger["playbook"], trigger.get("inputs", {})))
        elif args.cmd == "eval":
            result = run_eval(args.root, args.eval_id)
            _print(result)
            return 0 if result["passed"] else 1
        return 0
    except validate.ValidationFailure as exc:
        _print({"ok": False, "errors": exc.errors})
    except (RunError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
    return 1
