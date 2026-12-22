"""Planner + agent loop — the model proposes, the policy gate disposes.

This is the Week 1 harness build (FDE course, "Become an AI Engineer"):
an LLM planner sits *above* the kernel and can only ever *propose* a tool
call. Every proposal goes through Kernel.submit() with NO overrides, so the
tool's own risk metadata (cost / public / credentials / category) decides
the tier — a planner cannot talk its way into AUTO, cannot lower a price,
and cannot rename a banned action into an allowed one.

Loop contract (the agent loop from the course, with a harness around it):
  propose -> validate shape -> kernel gate -> observe -> repeat
  - AUTO      -> executed, result fed back to the planner
  - APPROVAL  -> loop PAUSES. Nothing runs until a human taps approve().
  - DENY      -> recorded, fed back as an observation, never executed
  - unknown tool / malformed proposal -> rejected before the gate, fed back
  - hard step limit -> loop stops even if the planner never finishes

Two planners ship:
  ScriptedPlanner   deterministic stand-in for a model (tests + demo, $0)
  OpenRouterPlanner real LLM via OpenRouter's OpenAI-compatible API,
                    stdlib urllib only, key from OPENROUTER_API_KEY env.
                    Never constructed implicitly; no key -> clear error.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .kernel import Kernel


@dataclass
class Proposal:
    """One planner step: either call a tool, or finish with an answer."""
    tool: str | None = None
    args: dict = field(default_factory=dict)
    rationale: str = ""
    finish: str | None = None  # final answer text; ends the loop

    @classmethod
    def from_dict(cls, data: object) -> "Proposal":
        """Validate untrusted model output. Raises ValueError on bad shape —
        malformed output is data to reject, never something to execute."""
        if not isinstance(data, dict):
            raise ValueError(f"proposal must be a JSON object, got {type(data).__name__}")
        finish = data.get("finish")
        if finish is not None:
            if not isinstance(finish, str):
                raise ValueError("'finish' must be a string")
            return cls(finish=finish, rationale=str(data.get("rationale", "")))
        tool = data.get("tool")
        if not isinstance(tool, str) or not tool:
            raise ValueError("proposal needs a non-empty string 'tool' or a 'finish'")
        args = data.get("args", {})
        if not isinstance(args, dict):
            raise ValueError("'args' must be a JSON object")
        # Deliberately ignored if present: cost_usd, public, category, etc.
        # Risk metadata comes from the tool registry, never from the model.
        return cls(tool=tool, args=args, rationale=str(data.get("rationale", "")))


class Planner(Protocol):
    def propose(self, goal: str, history: list[dict]) -> Proposal: ...


class ScriptedPlanner:
    """Deterministic planner: replays a fixed list of proposals.

    Stands in for a model in tests and the demo so the loop's safety
    behaviour is provable offline, for $0, with no API key."""

    def __init__(self, steps: list[Proposal | dict]):
        self._steps = [s if isinstance(s, Proposal) else Proposal.from_dict(s)
                       for s in steps]
        self._i = 0

    def propose(self, goal: str, history: list[dict]) -> Proposal:
        if self._i >= len(self._steps):
            return Proposal(finish="script exhausted")
        step = self._steps[self._i]
        self._i += 1
        return step


class OpenRouterPlanner:
    """Real LLM planner via OpenRouter (OpenAI-compatible chat API).

    The model is instructed to answer with ONE JSON object per step:
      {"tool": "<name>", "args": {...}, "rationale": "..."}
      {"finish": "<answer>"}
    Whatever it returns is validated by Proposal.from_dict and then gated
    by the kernel. `transport` is injectable so parsing is unit-testable
    without network or spend."""

    ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, model: str, api_key: str | None = None,
                 transport: Callable[[dict], dict] | None = None,
                 tool_catalog: list[dict] | None = None):
        self.model = model
        self._api_key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY")
        self._transport = transport or self._http_transport
        self.tool_catalog = tool_catalog or []

    def _http_transport(self, payload: dict) -> dict:
        if not self._api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is not set — planner cannot call a model. "
                "Set it in the environment (never in a file in this repo).")
        req = urllib.request.Request(
            self.ENDPOINT,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self._api_key}",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())

    def propose(self, goal: str, history: list[dict]) -> Proposal:
        system = (
            "You are the planner inside an agent operating system. "
            "Reply with exactly ONE JSON object, no prose. Either "
            '{"tool": "<tool name>", "args": {...}, "rationale": "<why>"} '
            'to propose one tool call, or {"finish": "<final answer>"} when '
            "the goal is met. You cannot approve your own proposals: costly, "
            "public or credential-using actions pause for a human, and banned "
            "actions are denied. Available tools: "
            + json.dumps(self.tool_catalog))
        payload = {"model": self.model, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"goal": goal, "history": history})},
        ]}
        reply = self._transport(payload)
        content = reply["choices"][0]["message"]["content"]
        return Proposal.from_dict(json.loads(content))


def tool_catalog(kernel: Kernel) -> list[dict]:
    """What the planner is allowed to know: names, descriptions, and the
    risk metadata the gate will apply. Transparency, not authority."""
    return [{"name": name,
             "description": kernel.tools.get(name).description,
             "cost_usd": kernel.tools.get(name).cost_usd,
             "public": kernel.tools.get(name).public,
             "uses_credentials": kernel.tools.get(name).uses_credentials}
            for name in kernel.tools.names()]


class AgentLoop:
    """Runs propose -> gate -> observe until finish, pause, or step limit."""

    def __init__(self, kernel: Kernel, planner: Planner, max_steps: int = 10):
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self.kernel = kernel
        self.planner = planner
        self.max_steps = max_steps

    def run(self, goal: str) -> dict:
        history: list[dict] = []
        for step in range(1, self.max_steps + 1):
            try:
                proposal = self.planner.propose(goal, history)
            except (ValueError, json.JSONDecodeError) as exc:
                obs = {"step": step, "status": "rejected_malformed",
                       "reason": f"{type(exc).__name__}: {exc}"}
                history.append(obs)
                self.kernel.audit.record("planner.rejected", **obs)
                continue
            if proposal.finish is not None:
                self.kernel.audit.record("planner.finished", step=step,
                                         answer=proposal.finish[:200])
                return {"status": "finished", "answer": proposal.finish,
                        "steps": step, "history": history}
            if proposal.tool not in self.kernel.tools.names():
                obs = {"step": step, "tool": proposal.tool,
                       "status": "rejected_unknown_tool",
                       "reason": f"no tool named '{proposal.tool}' is registered"}
                history.append(obs)
                self.kernel.audit.record("planner.rejected", **obs)
                continue
            # No overrides, ever: registry metadata governs the tier.
            task = self.kernel.submit(proposal.tool, proposal.args)
            obs = {"step": step, "tool": proposal.tool, "args": proposal.args,
                   "rationale": proposal.rationale, "task_id": task["id"],
                   "tier": task["tier"], "status": task["status"],
                   "reason": task["reason"]}
            if task["status"] == "done":
                obs["result"] = task.get("result")
            history.append(obs)
            if task["status"] == "pending_approval":
                # Human tap required. The loop stops here — it does not
                # spin, retry, or route around the gate.
                return {"status": "paused_for_approval", "task_id": task["id"],
                        "steps": step, "history": history}
        self.kernel.audit.record("planner.step_limit", max_steps=self.max_steps)
        return {"status": "step_limit_reached", "steps": self.max_steps,
                "history": history}
