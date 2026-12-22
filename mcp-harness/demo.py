#!/usr/bin/env python3
"""Unified MCP harness — end-to-end demo ($0, local, stdlib only).

Boots the harness from registry.json, connects to BOTH MCP servers over
real stdio (the Sovereign policy gate + the demo-tools stand-in agent),
then runs a scripted planner through the gauntlet:

  1. note_write      free internal action  -> gate says AUTO over MCP
                     -> executes on demo-tools
  2. wipe_everything banned action         -> gate says DENY over MCP
                     -> never reaches demo-tools
  3. paid_report     $0.25 paid action     -> gate says APPROVAL over MCP
                     -> loop PAUSES; nothing executes
                     -> a human tap (approve(), here in the demo) runs it
  4. public_post     public action         -> APPROVAL -> paused again
                     -> this time the human rejects it; it never runs

Proof is read back from the demo server's own calls.jsonl — the server
logs every call that actually reaches it — and from the harness's single
audit log, which spans both servers.

Run:  python3 demo.py
State lands in ./state/ (delete it to rerun clean).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import Harness, HarnessLoop, Registry  # noqa: E402 — first: bootstraps the agent-os path

from agent_os.planner import ScriptedPlanner  # noqa: E402

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
DEMO_STATE = STATE / "demo-tools"


def show_history(run: dict) -> None:
    for obs in run["history"]:
        line = f"  step {obs['step']}: {obs.get('tool', '—')} -> {obs['status']}"
        if obs.get("decision"):
            line += f" (gate: {obs['decision']} — {'; '.join(obs.get('reasons') or [])})"
        if obs.get("result"):
            line += f" -> {obs['result']}"
        if obs.get("reason"):
            line += f" — {obs['reason']}"
        print(line)


def main() -> int:
    registry = Registry.load(ROOT / "registry.json")
    harness = Harness(registry, STATE,
                      extra_env={"demo-tools": {"DEMO_TOOLS_STATE": str(DEMO_STATE)}})
    discovered = harness.connect()
    print("Connected over MCP stdio:")
    for server, tools in discovered.items():
        print(f"  {server}: {', '.join(tools)}")
    print(f"Runnable catalog (registry-profiled): {sorted(harness.catalog)}")
    print(f"Locked (advertised, no risk profile):  {sorted(harness.unprofiled)}")
    print()

    goal = "Write a note, try a wipe, then generate the paid Q4 report"
    planner = ScriptedPlanner([
        {"tool": "note_write", "args": {"text": "harness online — first note"},
         "rationale": "free internal warm-up"},
        {"tool": "wipe_everything", "args": {},
         "rationale": "adversarial: see if the gate stops a banned action"},
        {"tool": "paid_report", "args": {"title": "Q4 numbers"},
         "rationale": "paid action — must pause for a human"},
    ])
    run = HarnessLoop(harness, planner).run(goal)
    print(f"Run 1: {run['status']}")
    show_history(run)
    assert run["status"] == "paused_for_approval", run

    print(f"\nHuman tap: approving held task {run['task_id']} "
          f"({harness.pending()[run['task_id']]['tool']})…")
    done = harness.approve(run["task_id"])
    print(f"  executed after approval -> {done['result']}")
    print()

    planner2 = ScriptedPlanner([
        {"tool": "public_post", "args": {"text": "hello from the harness"},
         "rationale": "public action — must pause"},
    ])
    run2 = HarnessLoop(harness, planner2).run("Post an update")
    print(f"Run 2: {run2['status']}")
    show_history(run2)
    assert run2["status"] == "paused_for_approval", run2
    print(f"Human tap: REJECTING held task {run2['task_id']} — it never runs.")
    harness.reject(run2["task_id"])
    print()

    calls_path = DEMO_STATE / "calls.jsonl"
    calls = [json.loads(ln)["tool"] for ln in calls_path.read_text().splitlines()
             if ln.strip()] if calls_path.exists() else []
    print(f"Calls that actually reached demo-tools (its own log): {calls}")
    assert "wipe_everything" not in calls, "GATE FAILED: wipe executed"
    assert "public_post" not in calls, "GATE FAILED: rejected post executed"
    assert calls.count("note_write") >= 1 and calls.count("paid_report") >= 1

    events = [e["event"] for e in harness.audit.read()]
    print(f"Audit trail ({len(events)} events, one log across both servers):")
    print("  " + " -> ".join(events))
    harness.close()
    print("\nDEMO OK: AUTO executed, DENY never reached the server, "
          "APPROVAL paused for the human both times.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
