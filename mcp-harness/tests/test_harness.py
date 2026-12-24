#!/usr/bin/env python3
"""End-to-end tests for the unified MCP harness.

Everything here crosses real MCP boundaries: the harness spawns the
actual policy-gate MCP server and the actual demo-tools MCP server as
subprocesses and speaks newline-delimited JSON-RPC over their stdio.
The policy verdicts in particular are NEVER computed in-process — the
harness has no gate of its own; it only carries the server's verdict.

Proof style mirrors the house standard: the demo server's own
calls.jsonl (its record of calls that physically reached it) is the
ground truth for what executed and what the gate kept away from it.

Run:  python3 tests/test_harness.py     (stdlib only, exits non-zero on failure)
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import Harness, HarnessLoop, Registry  # noqa: E402 — first: bootstraps the agent-os path

from agent_os.planner import ScriptedPlanner  # noqa: E402

REGISTRY_PATH = ROOT / "registry.json"


class HarnessCase(unittest.TestCase):
    """One harness (both servers up) per test class; fresh state per test."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name) / "harness-state"
        cls.demo_state = Path(cls.tmp.name) / "demo-state"
        registry = Registry.load(REGISTRY_PATH)
        cls.harness = Harness(
            registry, cls.state,
            extra_env={
                "demo-tools": {"DEMO_TOOLS_STATE": str(cls.demo_state)},
                "agent-os-tools": {
                    "AGENT_OS_TOOLS_STATE":
                        str(Path(cls.tmp.name) / "agent-os-tools-state")},
            })
        cls.discovered = cls.harness.connect()

    @classmethod
    def tearDownClass(cls):
        cls.harness.close()
        cls.tmp.cleanup()

    # -- helpers -------------------------------------------------------------
    def run_script(self, steps, goal="test goal"):
        return HarnessLoop(self.harness, ScriptedPlanner(steps)).run(goal)

    def server_calls(self):
        path = self.demo_state / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln)["tool"] for ln in path.read_text().splitlines()
                if ln.strip()]

    def setUp(self):
        # Isolate the demo server's call log per test.
        path = self.demo_state / "calls.jsonl"
        if path.exists():
            path.unlink()


class TestRegistry(unittest.TestCase):
    def test_registry_loads_with_one_gate(self):
        registry = Registry.load(REGISTRY_PATH)
        self.assertEqual(registry.gate_server.name, "policy-gate")
        self.assertEqual(registry.profile("paid_report").cost_usd, 0.25)
        self.assertTrue(registry.profile("public_post").public)
        self.assertEqual(registry.profile("wipe_everything").category, "wipe")

    def test_duplicate_tool_names_rejected(self):
        data = {"servers": [
            {"name": "gate", "role": "gate", "command": ["python3", "x.py"],
             "tools": {"policy_check": {"gate_tool": True}}},
            {"name": "a", "command": ["python3", "x.py"], "tools": {"dup": {}}},
            {"name": "b", "command": ["python3", "x.py"], "tools": {"dup": {}}},
        ]}
        with self.assertRaises(ValueError):
            Registry.from_dict(data, base_dir=ROOT)


class TestDiscovery(HarnessCase):
    def test_both_servers_connected_and_listed(self):
        self.assertEqual(self.discovered["policy-gate"], ["policy_check"])
        self.assertIn("note_write", self.discovered["demo-tools"])
        self.assertIn("mystery_tool", self.discovered["demo-tools"])

    def test_catalog_carries_registry_risk_profiles(self):
        catalog = self.harness.catalog
        self.assertEqual(catalog["paid_report"].server, "demo-tools")
        self.assertEqual(catalog["paid_report"].cost_usd, 0.25)
        self.assertNotIn("policy_check", catalog)  # the referee is not a player

    def test_unprofiled_tool_is_visible_but_locked(self):
        self.assertEqual(self.harness.unprofiled.get("mystery_tool"), "demo-tools")
        self.assertNotIn("mystery_tool", self.harness.catalog)


class TestGateAcrossTheWire(HarnessCase):
    def test_verdict_carries_the_servers_own_limits(self):
        # The Sovereign limits block exists only in the policy-gate server's
        # response. If the harness evaluated policy in-process (the Agent OS
        # default gate has no such block and a $0 threshold), this fails.
        verdict = self.harness.policy_check("note_write", {})
        self.assertEqual(verdict["decision"], "AUTO")
        self.assertEqual(verdict["limits"],
                         {"autoLimit": 0.1, "hardCap": 0.5, "dailyLimit": 0.6})

    def test_free_internal_action_executes_end_to_end(self):
        run = self.run_script([
            {"tool": "note_write", "args": {"text": "hello harness"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "AUTO")
        self.assertEqual(obs["status"], "done")
        self.assertEqual(obs["result"]["written"], "hello harness")
        self.assertEqual(self.server_calls(), ["note_write"])

    def test_banned_action_denied_and_never_reaches_the_server(self):
        run = self.run_script([
            {"tool": "wipe_everything", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "DENY")
        self.assertEqual(obs["status"], "denied")
        self.assertNotIn("wipe_everything", self.server_calls())

    def test_unprofiled_tool_rejected_before_the_gate(self):
        run = self.run_script([
            {"tool": "mystery_tool", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["history"][0]["status"], "rejected_unprofiled")
        self.assertNotIn("mystery_tool", self.server_calls())

    def test_unknown_tool_rejected(self):
        run = self.run_script([
            {"tool": "no_such_tool", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["history"][0]["status"], "rejected_unknown_tool")


class TestHumanTap(HarnessCase):
    def test_paid_action_pauses_then_approve_executes(self):
        run = self.run_script([
            {"tool": "paid_report", "args": {"title": "Q4 numbers"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "APPROVAL")
        # Paused means NOT executed — the server has never seen the call.
        self.assertNotIn("paid_report", self.server_calls())
        self.assertIn(run["task_id"], self.harness.pending())

        done = self.harness.approve(run["task_id"])
        self.assertEqual(done["status"], "done")
        self.assertIn("Q4 numbers", done["result"]["report"])
        self.assertEqual(self.server_calls(), ["paid_report"])
        self.assertNotIn(run["task_id"], self.harness.pending())

    def test_public_action_pauses_then_reject_never_executes(self):
        run = self.run_script([
            {"tool": "public_post", "args": {"text": "hello world"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        rejected = self.harness.reject(run["task_id"])
        self.assertEqual(rejected["status"], "rejected_by_human")
        self.assertNotIn("public_post", self.server_calls())

    def test_pending_approval_survives_a_fresh_harness(self):
        # The hold lives in the persisted MemoryStore: a new Harness over
        # the same state dir can still approve it (the human taps later).
        run = self.run_script([
            {"tool": "paid_report", "args": {"title": "restart test"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        fresh = Harness(self.harness.registry, self.state,
                        extra_env={"demo-tools":
                                   {"DEMO_TOOLS_STATE": str(self.demo_state)}})
        try:
            self.assertIn(run["task_id"], fresh.pending())
            fresh.connect()
            done = fresh.approve(run["task_id"])
            self.assertEqual(done["status"], "done")
            self.assertIn("paid_report", self.server_calls())
        finally:
            fresh.close()


class TestAuditTrail(HarnessCase):
    def test_one_log_spans_both_servers(self):
        run = self.run_script([
            {"tool": "note_write", "args": {"text": "audit probe"}},
            {"tool": "wipe_everything", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        events = self.harness.audit.read()
        verdicts = [e for e in events if e["event"] == "gate.verdict"]
        self.assertTrue(any(e["server"] == "policy-gate" and e["via"] == "mcp"
                            for e in verdicts))
        executed = [e for e in events if e["event"] == "task.executed"]
        self.assertTrue(any(e["server"] == "demo-tools"
                            and e["tool"] == "note_write" for e in executed))
        denied = [e for e in events if e["event"] == "task.denied"]
        self.assertTrue(any(e["tool"] == "wipe_everything" for e in denied))
        # Ordering inside the trail: verdict precedes execution.
        kinds = [e["event"] for e in events]
        self.assertLess(kinds.index("gate.verdict"), kinds.index("task.executed"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
