"""Minimal MCP client over stdio — newline-delimited JSON-RPC 2.0.

This is transport plumbing only: spawn a server subprocess, do the
initialize handshake, list its tools, call its tools. It contains no
policy and no planning — verdicts belong to the policy gate, proposals
to the planner, execution to the servers. Python stdlib only.
"""
from __future__ import annotations

import json
import subprocess
import sys

PROTOCOL_VERSION = "2024-11-05"


class McpError(RuntimeError):
    pass


class McpClient:
    def __init__(self, name: str, command: list[str], env: dict | None = None):
        self.name = name
        self.command = command
        self._env = env
        self.proc: subprocess.Popen | None = None
        self._id = 0
        self.server_info: dict = {}

    # -- lifecycle ---------------------------------------------------------
    def connect(self) -> dict:
        import os
        env = None
        if self._env:
            env = dict(os.environ)
            env.update(self._env)
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env)
        resp = self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mcp-harness", "version": "0.1.0"},
        })
        if "result" not in resp:
            raise McpError(f"{self.name}: initialize failed: {resp}")
        self.server_info = resp["result"].get("serverInfo", {})
        self.notify("notifications/initialized")
        return resp["result"]

    def close(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        finally:
            if self.proc.stdout:
                self.proc.stdout.close()
            self.proc = None

    # -- protocol ----------------------------------------------------------
    def request(self, method: str, params: dict | None = None) -> dict:
        if self.proc is None or self.proc.stdin is None or self.proc.stdout is None:
            raise McpError(f"{self.name}: not connected")
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id,
                    "method": method, "params": params or {}})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise McpError(f"{self.name}: server closed stdout")
            msg = json.loads(line)
            if msg.get("id") == self._id:
                return msg
            # Anything else (a notification) is not our response; keep reading.

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def _send(self, msg: dict) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    # -- tools ---------------------------------------------------------------
    def list_tools(self) -> list[dict]:
        resp = self.request("tools/list")
        if "result" not in resp:
            raise McpError(f"{self.name}: tools/list failed: {resp}")
        return resp["result"].get("tools", [])

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        """Call a tool; return its structuredContent when present, else the
        parsed text content, else the raw content list."""
        resp = self.request("tools/call",
                            {"name": name, "arguments": arguments or {}})
        if "error" in resp:
            raise McpError(f"{self.name}: tools/call '{name}' error: {resp['error']}")
        result = resp.get("result", {})
        if result.get("isError"):
            raise McpError(f"{self.name}: tool '{name}' returned an error: {result}")
        if "structuredContent" in result:
            return result["structuredContent"]
        for item in result.get("content", []):
            if item.get("type") == "text":
                try:
                    return json.loads(item["text"])
                except json.JSONDecodeError:
                    return {"text": item["text"]}
        return {"content": result.get("content", [])}
