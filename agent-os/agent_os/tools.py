"""Tool registry. Each tool declares the risk metadata the policy gate
needs (cost, public, credentials) so the gate never has to guess."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class Tool:
    name: str
    fn: Callable[..., object]
    description: str = ""
    cost_usd: float = 0.0
    public: bool = False
    uses_credentials: bool = False
    category: str = ""

    def run(self, args: dict):
        return self.fn(**args)


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"tool '{tool.name}' already registered")
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise KeyError(f"unknown tool '{name}'; known: {sorted(self._tools)}")
        return self._tools[name]

    def names(self) -> list[str]:
        return sorted(self._tools)
