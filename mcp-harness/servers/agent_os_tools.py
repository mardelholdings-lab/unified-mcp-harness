#!/usr/bin/env python3
"""agent-os-tools — the Agent OS kernel's built-in tools, wrapped as an
MCP server (the Agent OS stone of the Gauntlet).

Until now the kernel's built-ins (add, remember, recall, paid_report,
public_post) only ran *inside* the Agent OS process, behind the kernel's
own in-process gate. This server exposes them across the MCP boundary so
the unified harness — not just the kernel — can drive them, with the
harness's policy gate (over MCP) as the only judge.

How the tools are sourced — import, never copy:
  * The server builds a real Agent OS `Kernel` (imported from
    agent-os/agent_os) and registers the kernel's own built-ins via
    `agent_os.builtins.register_builtins`. `add`, `remember`, and
    `recall` dispatch through that kernel ToolRegistry, so the code that
    runs is the kernel's code, memory included (the kernel's own
    MemoryStore, in the state dir below).
  * `paid_report` / `public_post` are exposed as APPROVAL-shaped
    EQUIVALENTS — `agentos_paid_report` / `agentos_public_post`. Two
    reasons for the new names: harness tool names must be unique across
    servers (demo-tools already carries the bare names), and these two
    are deliberately *stubs*: when the harness's gate has approved a
    call and it finally reaches this server, the stub only RECORDS THE
    INTENT to calls.jsonl and returns a stub receipt. No report is
    bought, nothing is posted, no money moves — the paid/public action
    itself stays a human-side act, exactly as in the kernel demo where
    both were stand-ins.

Like every server here, this one is POLICY-BLIND: it imports nothing
from the gate and knows nothing about verdicts or risk. Risk profiles
live in registry.json, written by a human.

Every tools/call that actually reaches this server is appended to
calls.jsonl in the state dir (env AGENT_OS_TOOLS_STATE, default
./agent-os-tools-state next to this file) — the tests read that log to
prove which calls executed and which the gate kept away.

Run via servers/run_agent_os_tools.sh (uses the fastmcp venv).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Make the canonical Agent OS importable — same convention as the
# harness package and the policy-gate server: AGENT_OS_PATH env
# override, default ../../agent-os from this file.
_DEFAULT_AGENT_OS = Path(__file__).resolve().parents[2] / "agent-os"
_AGENT_OS_PATH = Path(os.environ.get("AGENT_OS_PATH", _DEFAULT_AGENT_OS))
if str(_AGENT_OS_PATH) not in sys.path:
    sys.path.insert(0, str(_AGENT_OS_PATH))

from fastmcp import FastMCP  # noqa: E402

from agent_os.builtins import register_builtins  # noqa: E402
from agent_os.kernel import Kernel  # noqa: E402

STATE = Path(os.environ.get(
    "AGENT_OS_TOOLS_STATE", Path(__file__).resolve().parent / "agent-os-tools-state"))
STATE.mkdir(parents=True, exist_ok=True)
CALLS_LOG = STATE / "calls.jsonl"

# The real kernel, with its own built-ins registered. Its memory store
# (STATE/kernel/memory.json) is what remember/recall read and write.
KERNEL = Kernel(STATE / "kernel")
register_builtins(KERNEL)

mcp = FastMCP("agent-os-tools")


def _log_call(name: str, arguments: dict) -> None:
    with CALLS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": name,
                            "args": arguments}) + "\n")


def _run_builtin(name: str, arguments: dict):
    """Dispatch to the kernel's own registered built-in — the kernel's
    code runs, not a reimplementation in this file."""
    return KERNEL.tools.get(name).run(arguments)


@mcp.tool
def add(a: float, b: float) -> dict:
    """Add two numbers (the kernel's built-in). Free, internal."""
    _log_call("add", {"a": a, "b": b})
    return {"result": _run_builtin("add", {"a": a, "b": b})}


@mcp.tool
def remember(namespace: str, key: str, value: str) -> dict:
    """Write to the kernel's persistent memory (its built-in)."""
    args = {"namespace": namespace, "key": key, "value": value}
    _log_call("remember", args)
    return {"result": _run_builtin("remember", args)}


@mcp.tool
def recall(namespace: str, key: str) -> dict:
    """Read from the kernel's persistent memory (its built-in).
    Returns {"value": null} when the key was never remembered."""
    args = {"namespace": namespace, "key": key}
    _log_call("recall", args)
    return {"value": _run_builtin("recall", args)}


@mcp.tool
def agentos_paid_report(title: str) -> dict:
    """Equivalent of the kernel's paid_report, as an intent stub: records
    that a paid report was approved and requested — buys nothing,
    generates nothing, spends nothing."""
    _log_call("agentos_paid_report", {"title": title})
    return {"stub": True, "recorded_intent": "paid_report", "title": title,
            "note": "intent recorded only — no report bought or generated, "
                    "no spend occurred"}


@mcp.tool
def agentos_public_post(text: str) -> dict:
    """Equivalent of the kernel's public_post, as an intent stub: records
    that a public post was approved and requested — publishes nothing."""
    _log_call("agentos_public_post", {"text": text})
    return {"stub": True, "recorded_intent": "public_post", "text": text,
            "note": "intent recorded only — nothing was posted"}


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
