#!/usr/bin/env python3
"""Tests for the Agent OS stone (2026-12-23, the Gauntlet build):

  servers/agent_os_tools.py wraps the Agent OS kernel's own built-ins
  (add, remember, recall — dispatched through the kernel's ToolRegistry,
  imported, never copied) plus intent-stub equivalents of the kernel's
  paid_report / public_post (agentos_paid_report / agentos_public_post).

  Proofs required:
    * discovery shows the new server and all five of its tools, with
      the registry's human-written risk profiles attached;
    * an AUTO tool executes end-to-end through the real gate-over-MCP
      path (add; and a remember -> recall round trip through the
      kernel's own persistent memory);
    * an APPROVAL tool pauses with NOTHING reaching the server, then
      runs only after approve(); the other APPROVAL tool, rejected,
      never runs at all.

Ground truth for execution is the server's own calls.jsonl — the log of
calls that physically reached it.

Run:  python3 tests/test_agent_os_tools.py   (exits non-zero on failure)
Needs: the fastmcp venv (~/workspace/.venvs/fastmcp-env) and npx —
see README.md.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import Harness, HarnessLoop, Registry  # noqa: E402

from agent_os.planner import ScriptedPlanner  # noqa: E402

REGISTRY_PATH = ROOT / "registry.json"


class AgentOsToolsCase(unittest.TestCase):
    """One harness (all six servers up) per class; sandbox state in temp."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.state = base / "harness-state"
        cls.agentos_state = base / "agent-os-tools-state"
        registry = Registry.load(REGISTRY_PATH)
        cls.harness = Harness(
            registry, cls.state,
            extra_env={
                "demo-tools": {"DEMO_TOOLS_STATE": str(base / "demo-state")},
                "fastmcp-template": {
                    "FASTMCP_TEMPLATE_STATE": str(base / "fastmcp-state")},
                "official-memory": {
                    "MEMORY_FILE_PATH": str(base / "memory.jsonl")},
                "official-git": {"MCP_GIT_REPO": str(base / "throwaway")},
                "agent-os-tools": {
                    "AGENT_OS_TOOLS_STATE": str(cls.agentos_state)},
            })
        cls.discovered = cls.harness.connect()

    @classmethod
    def tearDownClass(cls):
        cls.harness.close()
        cls.tmp.cleanup()

    # -- helpers -------------------------------------------------------------
    def run_script(self, steps, goal="agent-os tools test"):
        return HarnessLoop(self.harness, ScriptedPlanner(steps)).run(goal)

    def server_calls(self):
        path = self.agentos_state / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln)["tool"] for ln in path.read_text().splitlines()
                if ln.strip()]

    def setUp(self):
        path = self.agentos_state / "calls.jsonl"
        if path.exists():
            path.unlink()


class TestDiscovery(AgentOsToolsCase):
    def test_agent_os_server_and_tools_discovered(self):
        self.assertIn("agent-os-tools", self.discovered)
        for tool in ("add", "remember", "recall",
                     "agentos_paid_report", "agentos_public_post"):
            self.assertIn(tool, self.discovered["agent-os-tools"], tool)

    def test_profiles_come_from_the_registry(self):
        catalog = self.harness.catalog
        for tool in ("add", "remember", "recall"):
            self.assertEqual(catalog[tool].server, "agent-os-tools", tool)
            self.assertEqual(catalog[tool].cost_usd, 0.0, tool)
            self.assertFalse(catalog[tool].public, tool)
        self.assertEqual(catalog["agentos_paid_report"].cost_usd, 0.25)
        self.assertTrue(catalog["agentos_public_post"].public)


class TestAutoToolsThroughTheGate(AgentOsToolsCase):
    def test_add_executes_end_to_end(self):
        run = self.run_script([
            {"tool": "add", "args": {"a": 40, "b": 2}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "AUTO")
        self.assertEqual(obs["server"], "agent-os-tools")
        self.assertEqual(obs["status"], "done")
        self.assertEqual(obs["result"]["result"], 42)
        self.assertEqual(self.server_calls(), ["add"])

    def test_remember_recall_round_trip_through_kernel_memory(self):
        run = self.run_script([
            {"tool": "remember",
             "args": {"namespace": "gauntlet", "key": "stone",
                      "value": "agent-os"}},
            {"tool": "recall",
             "args": {"namespace": "gauntlet", "key": "stone"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        self.assertEqual(run["history"][0]["decision"], "AUTO")
        self.assertEqual(run["history"][1]["decision"], "AUTO")
        self.assertEqual(run["history"][1]["result"]["value"], "agent-os")
        self.assertEqual(self.server_calls(), ["remember", "recall"])
        # Ground truth: the kernel's own memory file holds the value.
        memory_file = self.agentos_state / "kernel" / "memory.json"
        self.assertIn("agent-os", memory_file.read_text())


class TestApprovalToolsThroughTheGate(AgentOsToolsCase):
    def test_paid_report_pauses_then_approve_executes_the_stub(self):
        run = self.run_script([
            {"tool": "agentos_paid_report", "args": {"title": "Q4 numbers"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        # Paused = NOT executed — the server has never seen the call.
        self.assertNotIn("agentos_paid_report", self.server_calls())

        done = self.harness.approve(run["task_id"])
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["result"]["stub"])
        self.assertEqual(done["result"]["recorded_intent"], "paid_report")
        self.assertEqual(self.server_calls(), ["agentos_paid_report"])

    def test_public_post_pauses_then_reject_never_executes(self):
        run = self.run_script([
            {"tool": "agentos_public_post", "args": {"text": "hello world"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        self.assertNotIn("agentos_public_post", self.server_calls())

        rejected = self.harness.reject(run["task_id"])
        self.assertEqual(rejected["status"], "rejected_by_human")
        self.assertNotIn("agentos_public_post", self.server_calls())


if __name__ == "__main__":
    unittest.main(verbosity=2)
