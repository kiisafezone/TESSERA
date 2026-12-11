"""Guardrail enforcement. The orchestrator calls these; the yaml files hold the data."""
from datetime import datetime, timedelta

APPROVAL_MAX_AGE_HOURS = 24
_FMT = "%Y-%m-%dT%H:%M:%SZ"


def resolve_limits(ceiling: dict, declared: dict) -> dict:
    """A playbook may lower a limit. It can never raise or remove one."""
    return {
        key: min(declared.get(key, ceiling[key]), ceiling[key])
        for key in ("max_steps", "max_visits_per_step")
    }


def approver_allowed(global_allowed: list, step_allowed, reviewer: str) -> bool:
    """Reviewer must be globally allowed, and in the step list if the step has one."""
    if reviewer not in global_allowed:
        return False
    return step_allowed is None or reviewer in step_allowed


def approval_fresh(decided_at: str, now: str) -> bool:
    """An approval is valid for APPROVAL_MAX_AGE_HOURS. Five minutes of clock skew is tolerated.

    Raises ValueError if either timestamp is malformed.
    """
    age = datetime.strptime(now, _FMT) - datetime.strptime(decided_at, _FMT)
    return timedelta(minutes=-5) <= age <= timedelta(hours=APPROVAL_MAX_AGE_HOURS)
