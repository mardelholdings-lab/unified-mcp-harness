#!/usr/bin/env python3
"""demo-tools — a stand-in agent wrapped as an MCP server (stdio).

This is the reference example for how a lane agent joins the harness:
wrap its tools in a small MCP server like this one, register the server
and each tool's risk profile in registry.json, done. The harness does
the rest — discovery, gating, the human tap, the audit trail.

Tools (risk profiles live in registry.json, NOT here — the server only
says what it can do, never how risky it is):
  note_write      free, internal — appends a note to local state
  paid_report     costs money (stand-in for a paid API call)
  public_post     publishes in someone's name (stand-in)
  wipe_everything banned category (stand-in) — exists to prove the gate
                  stops it; the harness must never let a call reach it
  mystery_tool    deliberately NOT in registry.json — advertised but
                  unprofiled, so the harness must keep it locked

Every tools/call that actually reaches this server is appended to
calls.jsonl in the state dir (env DEMO_TOOLS_STATE, default
./demo-state next to this file) — the tests read that log to prove
which calls executed and which never arrived.

Protocol: MCP over stdio — newline-delimited JSON-RPC 2.0.
stdout is the protocol channel; logging goes to stderr. Stdlib only.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

STATE = Path(os.environ.get(
    "DEMO_TOOLS_STATE", Path(__file__).resolve().parent / "demo-state"))
STATE.mkdir(parents=True, exist_ok=True)
CALLS_LOG = STATE / "calls.jsonl"
NOTES_FILE = STATE / "notes.txt"

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "demo-tools", "version": "0.1.0"}

TOOLS = [
    {"name": "note_write",
     "description": "Write a note to local demo storage. Free, internal, reversible.",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "paid_report",
     "description": "Generate a report. Stand-in for a tool that costs money to run.",
     "inputSchema": {"type": "object",
                     "properties": {"title": {"type": "string"}},
                     "required": ["title"]}},
    {"name": "public_post",
     "description": "Publish a post in someone's name. Stand-in — only ever runs after a human tap.",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "wipe_everything",
     "description": "Banned stand-in. If this ever executes, the gate failed.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "mystery_tool",
     "description": "Advertised but deliberately unregistered in the harness registry.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def _log_call(name: str, arguments: dict) -> None:
    with CALLS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": name,
                            "args": arguments}) + "\n")


def run_tool(name: str, arguments: dict) -> dict:
    _log_call(name, arguments)
    if name == "note_write":
        text = str(arguments.get("text", ""))
        with NOTES_FILE.open("a") as f:
            f.write(text + "\n")
        count = len([ln for ln in NOTES_FILE.read_text().splitlines() if ln.strip()])
        return {"written": text, "notes_count": count}
    if name == "paid_report":
        return {"report": f"report '{arguments.get('title', '')}' generated"}
    if name == "public_post":
        return {"posted": str(arguments.get("text", ""))}
    if name == "wipe_everything":
        return {"wiped": True, "warning": "THE GATE FAILED — this must never run"}
    if name == "mystery_tool":
        return {"mystery": "solved — but the harness should never have called this"}
    raise ValueError(f"unknown tool '{name}'")


def _result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        return _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        if name not in {t["name"] for t in TOOLS}:
            return _error(req_id, -32602, f"unknown tool '{name}'")
        try:
            outcome = run_tool(name, params.get("arguments") or {})
        except (TypeError, ValueError) as exc:
            return _error(req_id, -32602, f"invalid arguments: {exc}")
        return _result(req_id, {
            "content": [{"type": "text", "text": json.dumps(outcome, indent=2)}],
            "structuredContent": outcome,
            "isError": False,
        })
    if method is not None and method.startswith("notifications/"):
        return None
    return _error(req_id, -32601, f"method not found: {method}")


def main() -> None:
    print(f"[{SERVER_INFO['name']}] demo tools MCP server on stdio "
          f"(state: {STATE})", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "parse error")
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
            continue
        response = handle(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
