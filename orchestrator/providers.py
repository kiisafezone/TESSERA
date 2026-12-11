"""Providers: a thin interface so any model can plug in."""
from __future__ import annotations

from typing import Protocol


class Provider(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


class EchoProvider:
    """Offline and deterministic. Returns the prompt. For demos and tests, not for real work."""

    def complete(self, system: str, prompt: str) -> str:
        return f"[echo] {prompt}"


class ScriptedProvider:
    """Returns the given responses in order, repeating the last one. For tests."""

    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, system: str, prompt: str) -> str:
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index]
