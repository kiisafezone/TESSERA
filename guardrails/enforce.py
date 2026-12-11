"""Guardrail enforcement. The orchestrator calls these; the yaml files hold the data."""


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
