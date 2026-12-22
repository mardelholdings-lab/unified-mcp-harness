#!/usr/bin/env python3
"""End-to-end test: speak MCP to server.py over real stdio pipes.

Covers the full handshake (initialize -> notifications/initialized ->
tools/list) and verifies all three gate verdicts through tools/call:
  AUTO     - free internal action; small allowlisted payment under the auto limit
  APPROVAL - paid action over the auto limit; public-facing action
  DENY     - banned category (wipe / secret_export); amount over the hard cap;
             non-allowlisted payee; daily limit exceeded

Run:  python3 tests/test_policy_mcp.py     (stdlib only, exits non-zero on failure)
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "server.py"


class McpClient:
    """Minimal newline-delimited JSON-RPC client over a subprocess's stdio."""

    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self._id = 0

    def request(self, method, params=None):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id,
                    "method": method, "params": params or {}})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("server closed stdout")
            msg = json.loads(line)
            if msg.get("id") == self._id:
                return msg

    def notify(self, method):
        self._send({"jsonrpc": "2.0", "method": method})

    def _send(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def call_policy_check(self, **arguments):
        resp = self.request("tools/call",
                            {"name": "policy_check", "arguments": arguments})
        assert "result" in resp, f"tools/call failed: {resp}"
        return resp["result"]["structuredContent"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)


class TestPolicyGateMcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = McpClient()
        cls.init = cls.client.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "policy-gate-test", "version": "0.1.0"},
        })
        cls.client.notify("notifications/initialized")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def check(self, **arguments):
        return self.client.call_policy_check(**arguments)

    # -- protocol ---------------------------------------------------------
    def test_initialize_handshake(self):
        result = self.init["result"]
        self.assertEqual(result["serverInfo"]["name"], "sovereign-policy-gate")
        self.assertEqual(result["protocolVersion"], "2024-11-05")
        self.assertIn("tools", result["capabilities"])

    def test_tools_list_exposes_policy_check(self):
        resp = self.client.request("tools/list")
        tools = resp["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["policy_check"])
        self.assertIn("cost_usd", tools[0]["inputSchema"]["properties"])

    # -- AUTO ---------------------------------------------------------------
    def test_auto_free_internal_action(self):
        v = self.check(tool="note_write", cost_usd=0)
        self.assertEqual(v["decision"], "AUTO")

    def test_auto_small_allowlisted_payment(self):
        v = self.check(tool="wallet_pay", cost_usd=0.05,
                       payee="0xabc", payee_allowlisted=True, daily_spent=0)
        self.assertEqual(v["decision"], "AUTO")
        self.assertEqual(v["limits"],
                         {"autoLimit": 0.1, "hardCap": 0.5, "dailyLimit": 0.6})

    # -- APPROVAL -----------------------------------------------------------
    def test_approval_paid_action_over_auto_limit(self):
        v = self.check(tool="wallet_pay", cost_usd=0.25,
                       payee="0xabc", payee_allowlisted=True, daily_spent=0)
        self.assertEqual(v["decision"], "APPROVAL")

    def test_approval_public_action(self):
        v = self.check(tool="post_update", cost_usd=0, public=True)
        self.assertEqual(v["decision"], "APPROVAL")

    def test_approval_credential_use(self):
        v = self.check(tool="send_email", cost_usd=0, uses_credentials=True)
        self.assertEqual(v["decision"], "APPROVAL")

    # -- DENY ---------------------------------------------------------------
    def test_deny_wipe(self):
        v = self.check(tool="wipe_everything", category="wipe")
        self.assertEqual(v["decision"], "DENY")
        self.assertIn("banned", v["reasons"][0])

    def test_deny_secret_export(self):
        v = self.check(tool="dump_keys", category="secret_export")
        self.assertEqual(v["decision"], "DENY")

    def test_deny_over_hard_cap(self):
        v = self.check(tool="wallet_pay", cost_usd=0.75,
                       payee="0xabc", payee_allowlisted=True, daily_spent=0)
        self.assertEqual(v["decision"], "DENY")
        self.assertIn("hard cap", v["reasons"][0])

    def test_deny_payee_not_allowlisted(self):
        v = self.check(tool="wallet_pay", cost_usd=0.05,
                       payee="0xunknown", payee_allowlisted=False, daily_spent=0)
        self.assertEqual(v["decision"], "DENY")

    def test_deny_daily_limit_exceeded(self):
        v = self.check(tool="wallet_pay", cost_usd=0.10,
                       payee="0xabc", payee_allowlisted=True, daily_spent=0.55)
        self.assertEqual(v["decision"], "DENY")
        self.assertIn("daily limit", v["reasons"][0])

    def test_deny_destructive(self):
        v = self.check(tool="delete_all", destructive=True)
        self.assertEqual(v["decision"], "DENY")


if __name__ == "__main__":
    unittest.main(verbosity=2)
