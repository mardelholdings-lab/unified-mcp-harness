#!/usr/bin/env python3
"""fastmcp-template — the standard wrap for new lane agents (Layer 1).

From 2026-12-21, new MCP servers in this harness are built with FastMCP
(PrefectHQ/fastmcp) instead of hand-rolled stdlib plumbing like
servers/demo_tools.py. Same contract as every other server here:

  * The server says what it CAN do (tools/list) and does it (tools/call).
  * It is POLICY-BLIND: it imports nothing from the gate, knows nothing
    about planners, verdicts, or risk. Risk profiles live in
    registry.json, written by a human — never in this file.
  * stdout is the protocol channel; FastMCP handles the framing.

Tools (profiles in registry.json, NOT here):
  echo_note            free, internal, reversible — the AUTO case
  publish_announcement publishes in someone's name (stand-in) — the
                       APPROVAL case; only ever runs after a human tap

Every tools/call that actually reaches this server is appended to
calls.jsonl in the state dir (env FASTMCP_TEMPLATE_STATE, default
./fastmcp-state next to this file) — the tests read that log to prove
which calls executed and which the gate kept away.

Run via `bash servers/run_fastmcp_template.sh` (uses the fastmcp venv;
invoked through bash so no exec bit on the script is needed).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from fastmcp import FastMCP

STATE = Path(os.environ.get(
    "FASTMCP_TEMPLATE_STATE", Path(__file__).resolve().parent / "fastmcp-state"))
STATE.mkdir(parents=True, exist_ok=True)
CALLS_LOG = STATE / "calls.jsonl"

mcp = FastMCP("fastmcp-template")


def _log_call(name: str, arguments: dict) -> None:
    with CALLS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": name,
                            "args": arguments}) + "\n")


@mcp.tool
def echo_note(text: str) -> dict:
    """Echo a note back to the caller. Free, internal, reversible."""
    _log_call("echo_note", {"text": text})
    return {"echoed": text}


@mcp.tool
def publish_announcement(text: str) -> dict:
    """Publish an announcement in someone's name. Stand-in — in the real
    lanes this is the shape of any public-facing action."""
    _log_call("publish_announcement", {"text": text})
    return {"published": text}


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
