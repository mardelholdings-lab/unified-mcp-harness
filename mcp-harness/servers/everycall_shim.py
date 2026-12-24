#!/usr/bin/env python3
"""everycall — the EveryCall stone, set via a stdio shim (2026-12-23).

EveryCall's live stack is hosted (Vapi); this harness speaks stdio.
The shim is the bridge the Gauntlet roster named: a local FastMCP
server exposing EveryCall's real action surfaces —

  everycall_availability   look up open slots          (AUTO profile)
  everycall_book           book an appointment         (APPROVAL profile:
                           writes a business calendar, credential-shaped)
  everycall_followup       send a customer follow-up   (APPROVAL profile:
                           public-facing)

— in front of a pluggable backend with two layers:

  (a) MOCK (default, the only one that runs): everycall_backend.py —
      a fake availability calendar + an intents log on local disk.
      Bookings and follow-ups are RECORDED, never real. No network,
      no credentials, no customers.
  (b) LIVE (stub): everycall_live.py — same surface, every method
      raises NotImplementedError. Wiring it needs Delmar's credential
      tap; its module docstring lists exactly what that takes.

Backend selection: env EVERY_CALL_BACKEND=mock|live. State (calendar,
intents, calls log): env EVERY_CALL_STATE, default ./everycall-state
next to this file.

Like every server here, this one is POLICY-BLIND: it imports nothing
from the gate. The risk profiles live in registry.json, written by a
human — availability reads free/internal, booking and follow-up hold
for the hand's tap under Delmar's law, whatever backend sits behind
the shim. Every tools/call that reaches this server is appended to
calls.jsonl in the state dir — the tests read it to prove which calls
the gate let through and which it kept away.

Run via servers/run_everycall_shim.sh (uses the fastmcp venv).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from fastmcp import FastMCP

from everycall_backend import MockEveryCallBackend, default_state_dir
from everycall_live import LiveEveryCallAdapter

STATE = default_state_dir()
STATE.mkdir(parents=True, exist_ok=True)
CALLS_LOG = STATE / "calls.jsonl"

_BACKEND_KIND = os.environ.get("EVERY_CALL_BACKEND", "mock").lower()
BACKEND = (LiveEveryCallAdapter(STATE) if _BACKEND_KIND == "live"
           else MockEveryCallBackend(STATE))

mcp = FastMCP("everycall")


def _log_call(name: str, arguments: dict) -> None:
    with CALLS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": name,
                            "args": arguments}) + "\n")


@mcp.tool
def everycall_availability(date: str) -> dict:
    """Open appointment slots for a date (YYYY-MM-DD). Read-only."""
    _log_call("everycall_availability", {"date": date})
    return BACKEND.availability(date)


@mcp.tool
def everycall_book(customer: str, date: str, time_slot: str,
                   service: str) -> dict:
    """Book an appointment. On the mock backend this records the
    booking in the local fake calendar only — no real appointment."""
    args = {"customer": customer, "date": date, "time": time_slot,
            "service": service}
    _log_call("everycall_book", args)
    return BACKEND.book(customer, date, time_slot, service)


@mcp.tool
def everycall_followup(customer: str, channel: str, message: str) -> dict:
    """Send a follow-up to a customer (channel: sms | email | call).
    On the mock backend this records the intent only — nothing is
    sent to anyone."""
    args = {"customer": customer, "channel": channel, "message": message}
    _log_call("everycall_followup", args)
    return BACKEND.followup(customer, channel, message)


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
