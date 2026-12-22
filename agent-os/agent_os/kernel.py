"""Kernel — the task loop that ties memory, policy, tools, skills and the
audit log together.

Flow for every submitted task:
  submit -> policy gate -> AUTO: run now | APPROVAL: queue, wait for a human
  tap (approve()/deny()) | DENY: blocked permanently.
Every step is written to the audit log, and task state persists in memory,
so pending approvals survive a restart — the human can tap later.
"""
from __future__ import annotations

import itertools
import time
from pathlib import Path

from .audit import AuditLog
from .memory import MemoryStore
from .policy import ActionRequest, PolicyGate, Tier
from .skills import SkillLoader
from .tools import ToolRegistry

PENDING_NS = "tasks.pending"
DONE_NS = "tasks.done"


class Kernel:
    def __init__(self, state_dir: str | Path, skills_root: str | Path | None = None,
                 gate: PolicyGate | None = None):
        state = Path(state_dir)
        self.memory = MemoryStore(state / "memory.json")
        self.audit = AuditLog(state / "audit.jsonl")
        self.gate = gate or PolicyGate()
        self.tools = ToolRegistry()
        self.skills = SkillLoader(skills_root) if skills_root else None
        self._ids = itertools.count(
            1 + max([int(k) for k in self.memory.list(PENDING_NS)] +
                    [int(k) for k in self.memory.list(DONE_NS)], default=0))

    # -- task submission -------------------------------------------------
    def submit(self, tool_name: str, args: dict | None = None, **overrides) -> dict:
        tool = self.tools.get(tool_name)
        args = args or {}
        req = ActionRequest(
            tool=tool_name, args=args,
            cost_usd=overrides.get("cost_usd", tool.cost_usd),
            public=overrides.get("public", tool.public),
            uses_credentials=overrides.get("uses_credentials", tool.uses_credentials),
            destructive=overrides.get("destructive", False),
            category=overrides.get("category", tool.category))
        decision = self.gate.evaluate(req)
        task_id = str(next(self._ids))
        task = {"id": task_id, "tool": tool_name, "args": args,
                "tier": decision.tier.value, "reason": decision.reason,
                "submitted_at": time.time()}
        self.audit.record("task.submitted", task_id=task_id, tool=tool_name,
                          tier=decision.tier.value, reason=decision.reason)
        if decision.tier is Tier.AUTO:
            return self._execute(task)
        if decision.tier is Tier.APPROVAL:
            task["status"] = "pending_approval"
            self.memory.put(PENDING_NS, task_id, task)
            self.audit.record("task.pending_approval", task_id=task_id)
            return task
        task["status"] = "denied"
        self.memory.put(DONE_NS, task_id, task)
        self.audit.record("task.denied", task_id=task_id, reason=decision.reason)
        return task

    # -- human tap --------------------------------------------------------
    def approve(self, task_id: str) -> dict:
        task = self.memory.get(PENDING_NS, task_id)
        if task is None:
            raise KeyError(f"no pending task '{task_id}'")
        self.memory.delete(PENDING_NS, task_id)
        self.audit.record("task.approved", task_id=task_id)
        return self._execute(task)

    def reject(self, task_id: str) -> dict:
        task = self.memory.get(PENDING_NS, task_id)
        if task is None:
            raise KeyError(f"no pending task '{task_id}'")
        self.memory.delete(PENDING_NS, task_id)
        task["status"] = "rejected_by_human"
        self.memory.put(DONE_NS, task_id, task)
        self.audit.record("task.rejected", task_id=task_id)
        return task

    def pending(self) -> dict:
        return self.memory.list(PENDING_NS)

    # -- execution ---------------------------------------------------------
    def _execute(self, task: dict) -> dict:
        tool = self.tools.get(task["tool"])
        try:
            result = tool.run(task["args"])
            task.update(status="done", result=result)
            self.audit.record("task.executed", task_id=task["id"],
                              tool=task["tool"], result=repr(result)[:200])
        except Exception as exc:  # tool errors are data, not kernel crashes
            task.update(status="error", result=f"{type(exc).__name__}: {exc}")
            self.audit.record("task.error", task_id=task["id"], error=task["result"])
        self.memory.put(DONE_NS, task["id"], task)
        return task

    # -- skills --------------------------------------------------------------
    def run_skill(self, name: str, **kwargs):
        if self.skills is None:
            raise RuntimeError("no skills root configured")
        self.audit.record("skill.run", skill=name, kwargs=kwargs)
        return self.skills.get(name).run(self, **kwargs)
