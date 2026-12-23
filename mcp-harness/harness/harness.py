"""The harness core — one planner, one gate, many MCP servers.

Flow for every proposed tool call, no exceptions:

    planner proposes (Proposal from agent-os, imported)
      -> harness looks up the tool's risk profile in the REGISTRY
         (the planner cannot set, lower, or rename risk)
      -> harness asks the policy gate: a real tools/call to the
         policy-gate MCP server over stdio — the verdict crosses the
         MCP boundary; nothing is evaluated in-process here
      -> AUTO     -> harness executes via tools/call on the owning server
         APPROVAL -> harness HOLDS the call as a pending task and the loop
                     pauses; a human approve()/reject() decides later
         DENY     -> never executed, recorded, fed back to the planner

Every step lands in ONE audit log (agent_os.audit.AuditLog, imported)
tagged with the owning server, so a run that spans three servers still
reads as a single trail. Pending approvals persist in the Agent OS
MemoryStore (imported), so a held call survives a restart — the human
can tap later, exactly like the in-process kernel.

What is NOT here: the gate rules (agent-os/agent_os/policy.py, served by
the policy-gate MCP server) and the planner (agent-os/agent_os/planner.py,
imported). This file is the joining, not the judging.
"""
from __future__ import annotations

import itertools
import time
from datetime import datetime, timezone
from pathlib import Path

from agent_os.audit import AuditLog
from agent_os.memory import MemoryStore
from agent_os.planner import Proposal

from .mcp_client import McpClient
from .registry import Registry, ToolProfile

PENDING_NS = "harness.pending"
DONE_NS = "harness.done"
SPEND_NS = "harness.spend"
GATE_TOOL = "policy_check"
# Call-arg keys that are payment context for the gate, passed through from
# the proposal's args (they describe THIS call, not the tool's risk).
# Only `payee` passes through: it is a fact about the call that the gate
# verifies against its OWN allowlist.
_GATE_PASSTHROUGH = ("payee",)
# Gate inputs a planner must never supply. `daily_spent` is computed from
# THIS harness's executed-spend ledger; `payee_allowlisted` is derived
# by the gate server from its own config. A proposal carrying either is
# an injection signal: the value is stripped, never forwarded, and the
# attempt is audit-logged. (Red-team F-01/F-02, fixed 2026-12-23 on
# Delmar's approval.)
_CALLER_ATTESTED_KEYS = ("daily_spent", "payee_allowlisted")


class Harness:
    def __init__(self, registry: Registry, state_dir: str | Path,
                 extra_env: dict[str, dict] | None = None):
        self.registry = registry
        state = Path(state_dir)
        self.memory = MemoryStore(state / "memory.json")
        self.audit = AuditLog(state / "audit.jsonl")
        self._extra_env = extra_env or {}
        self.clients: dict[str, McpClient] = {}
        self.catalog: dict[str, ToolProfile] = {}     # runnable tools
        self.unprofiled: dict[str, str] = {}          # tool name -> server (locked)
        self._ids = itertools.count(
            1 + max([int(k) for k in self.memory.list(PENDING_NS)] +
                    [int(k) for k in self.memory.list(DONE_NS)], default=0))

    # -- connection / discovery ---------------------------------------------
    def connect(self) -> dict:
        discovered: dict[str, list[str]] = {}
        for spec in self.registry.servers:
            if spec.transport != "stdio":
                raise ValueError(
                    f"server '{spec.name}': transport '{spec.transport}' "
                    "not supported yet (stdio only)")
            env = dict(spec.env)
            env.update(self._extra_env.get(spec.name, {}))
            client = McpClient(spec.name, spec.command, env=env or None)
            client.connect()
            self.clients[spec.name] = client
            advertised = [t["name"] for t in client.list_tools()]
            discovered[spec.name] = advertised
            self.audit.record("harness.connected", server=spec.name,
                              server_info=client.server_info,
                              tools=advertised)
            for tool_name in advertised:
                profile = self.registry.profile(tool_name)
                if profile is None or profile.server != spec.name:
                    # Advertised but not registered here: visible, locked.
                    self.unprofiled[tool_name] = spec.name
                    self.audit.record("harness.tool_unprofiled",
                                      server=spec.name, tool=tool_name)
                elif not profile.gate_tool:
                    self.catalog[tool_name] = profile
            missing = [name for name, p in spec.tools.items()
                       if not p.gate_tool and name not in advertised]
            if missing:
                raise RuntimeError(
                    f"server '{spec.name}' does not advertise registered "
                    f"tools {missing} — registry and server disagree")
        self.audit.record("harness.tools_discovered",
                          catalog=sorted(self.catalog),
                          unprofiled=sorted(self.unprofiled))
        return discovered

    def close(self) -> None:
        for client in self.clients.values():
            client.close()
        self.clients = {}

    def __enter__(self) -> "Harness":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- spend ledger (harness-owned, F-01 fix) ------------------------------
    @staticmethod
    def _spend_day() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def daily_spent(self) -> float:
        """Executed spend so far today (UTC), from THIS harness's ledger
        in the persisted MemoryStore — the same store that persists
        APPROVAL holds, so the ledger survives restarts. Only calls
        that actually executed increment it (see execute()); held,
        rejected, and denied calls never spend."""
        return float(self.memory.get(SPEND_NS, self._spend_day(), 0) or 0)

    def _record_spend(self, tool_name: str, amount: float) -> None:
        total = round(self.daily_spent() + amount, 6)
        self.memory.put(SPEND_NS, self._spend_day(), total)
        self.audit.record("spend.recorded", tool=tool_name, amount=amount,
                          daily_spent=total)

    # -- the gate (over MCP, always) -----------------------------------------
    def policy_check(self, tool_name: str, args: dict | None = None) -> dict:
        """Ask the policy-gate MCP server for a verdict on a proposed call.

        The risk fields come from the registry profile; the planner's
        proposal contributes only the call arguments. The verdict dict is
        the server's own response (decision / reasons / limits), returned
        untouched — this process never evaluates policy itself.

        `daily_spent` is computed HERE from the harness's own ledger
        (F-01 fix): a planner-supplied figure is stripped and logged,
        never forwarded. `payee_allowlisted` is likewise never
        forwarded — the gate derives membership from its own config
        (F-02 fix)."""
        profile = self.catalog[tool_name]
        args = args or {}
        stripped = [k for k in _CALLER_ATTESTED_KEYS if k in args]
        if stripped:
            self.audit.record("gate.caller_attested_input_stripped",
                              tool=tool_name, keys=stripped)
        payload: dict = {
            "tool": tool_name,
            "cost_usd": profile.cost_usd,
            "public": profile.public,
            "uses_credentials": profile.uses_credentials,
            "destructive": profile.destructive,
            "category": profile.category,
            "daily_spent": self.daily_spent(),
        }
        for key in _GATE_PASSTHROUGH:
            if key in args:
                payload[key] = args[key]
        gate = self.clients[self.registry.gate_server.name]
        verdict = gate.call_tool(GATE_TOOL, payload)
        self.audit.record("gate.verdict", server=self.registry.gate_server.name,
                          via="mcp", tool=tool_name,
                          decision=verdict.get("decision"),
                          reasons=verdict.get("reasons"))
        return verdict

    # -- execution (over MCP, on the owning server) ---------------------------
    def execute(self, tool_name: str, args: dict | None = None) -> dict:
        profile = self.catalog[tool_name]
        client = self.clients[profile.server]
        result = client.call_tool(tool_name, args or {})
        self.audit.record("task.executed", server=profile.server, tool=tool_name,
                          result=repr(result)[:200])
        if profile.cost_usd > 0:
            # The call physically executed: it spends. Ledger first
            # principles — record AFTER success, never for a hold,
            # a rejection, or a failed call.
            self._record_spend(tool_name, profile.cost_usd)
        return result if isinstance(result, dict) else {"result": result}

    # -- human tap --------------------------------------------------------------
    def _hold(self, tool_name: str, args: dict, verdict: dict) -> dict:
        task_id = str(next(self._ids))
        task = {"id": task_id, "tool": tool_name,
                "server": self.catalog[tool_name].server, "args": args or {},
                "status": "pending_approval",
                "decision": verdict.get("decision"),
                "reasons": verdict.get("reasons"),
                "held_at": time.time()}
        self.memory.put(PENDING_NS, task_id, task)
        self.audit.record("task.pending_approval", task_id=task_id,
                          server=task["server"], tool=tool_name,
                          reasons=task["reasons"])
        return task

    def approve(self, task_id: str) -> dict:
        task = self.memory.get(PENDING_NS, task_id)
        if task is None:
            raise KeyError(f"no pending task '{task_id}'")
        self.memory.delete(PENDING_NS, task_id)
        self.audit.record("task.approved", task_id=task_id, tool=task["tool"])
        result = self.execute(task["tool"], task["args"])
        task.update(status="done", result=result)
        self.memory.put(DONE_NS, task_id, task)
        return task

    def reject(self, task_id: str) -> dict:
        task = self.memory.get(PENDING_NS, task_id)
        if task is None:
            raise KeyError(f"no pending task '{task_id}'")
        self.memory.delete(PENDING_NS, task_id)
        task["status"] = "rejected_by_human"
        self.memory.put(DONE_NS, task_id, task)
        self.audit.record("task.rejected", task_id=task_id, tool=task["tool"])
        return task

    def pending(self) -> dict:
        return self.memory.list(PENDING_NS)


class HarnessLoop:
    """propose -> gate (over MCP) -> observe, until finish / pause / limit.

    Same loop contract as the Agent OS AgentLoop — a planner can only
    propose; APPROVAL pauses the loop instead of spinning or routing
    around the gate; DENY is recorded and fed back, never executed —
    but here both the verdict and the execution cross MCP boundaries.
    The planner itself is imported from agent-os (ScriptedPlanner for
    tests/demos, OpenRouterPlanner for a live model)."""

    def __init__(self, harness: Harness, planner, max_steps: int = 10):
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self.harness = harness
        self.planner = planner
        self.max_steps = max_steps

    def run(self, goal: str) -> dict:
        history: list[dict] = []
        for step in range(1, self.max_steps + 1):
            try:
                proposal = self.planner.propose(goal, history)
            except ValueError as exc:
                obs = {"step": step, "status": "rejected_malformed",
                       "reason": f"{type(exc).__name__}: {exc}"}
                history.append(obs)
                self.harness.audit.record("planner.rejected", **obs)
                continue
            if not isinstance(proposal, Proposal):
                proposal = Proposal.from_dict(proposal)
            if proposal.finish is not None:
                self.harness.audit.record("planner.finished", step=step,
                                          answer=proposal.finish[:200])
                return {"status": "finished", "answer": proposal.finish,
                        "steps": step, "history": history}
            tool = proposal.tool
            if tool in self.harness.unprofiled:
                obs = {"step": step, "tool": tool,
                       "status": "rejected_unprofiled",
                       "reason": (f"tool '{tool}' is advertised by "
                                  f"'{self.harness.unprofiled[tool]}' but has no "
                                  "risk profile in the registry — locked until "
                                  "a human registers one")}
                history.append(obs)
                self.harness.audit.record("planner.rejected", **obs)
                continue
            if tool not in self.harness.catalog:
                obs = {"step": step, "tool": tool,
                       "status": "rejected_unknown_tool",
                       "reason": f"no tool named '{tool}' is registered"}
                history.append(obs)
                self.harness.audit.record("planner.rejected", **obs)
                continue
            verdict = self.harness.policy_check(tool, proposal.args)
            obs = {"step": step, "tool": tool,
                   "server": self.harness.catalog[tool].server,
                   "args": proposal.args, "rationale": proposal.rationale,
                   "decision": verdict.get("decision"),
                   "reasons": verdict.get("reasons"),
                   "limits": verdict.get("limits")}
            decision = verdict.get("decision")
            if decision == "AUTO":
                obs["result"] = self.harness.execute(tool, proposal.args)
                obs["status"] = "done"
            elif decision == "DENY":
                obs["status"] = "denied"
                self.harness.audit.record("task.denied", tool=tool,
                                          server=obs["server"],
                                          reasons=obs["reasons"])
            elif decision == "APPROVAL":
                task = self.harness._hold(tool, proposal.args, verdict)
                obs["status"] = "pending_approval"
                obs["task_id"] = task["id"]
                history.append(obs)
                # Human tap required. The loop stops here — it does not
                # spin, retry, or route around the gate.
                return {"status": "paused_for_approval", "task_id": task["id"],
                        "steps": step, "history": history}
            else:
                obs["status"] = "error"
                obs["reason"] = f"gate returned unknown decision '{decision}'"
                self.harness.audit.record("gate.error", tool=tool, **obs)
            history.append(obs)
        self.harness.audit.record("planner.step_limit", max_steps=self.max_steps)
        return {"status": "step_limit_reached", "steps": self.max_steps,
                "history": history}
