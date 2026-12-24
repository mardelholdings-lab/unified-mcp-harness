#!/usr/bin/env python3
"""Tests for the 2026-12-21 stack upgrade (Delmar's tap):

  Layer 1 — FastMCP template server (PrefectHQ/fastmcp): the standard
            wrap for new agents. Its tools must cross the SAME gate
            path as everything else: AUTO executes end-to-end, an
            APPROVAL-shaped tool pauses and runs only after approve().
  Layer 2 — Official reference servers (modelcontextprotocol/servers)
            plugged into the registry as real gated tools, LOCAL-SAFE
            only: the memory server on a temp sandbox file, and the git
            server on a throwaway temp repo. No network, no fetch
            server, no real files. Their unregistered tools
            (delete_entities, git_commit, …) must stay locked.

Everything crosses real stdio MCP boundaries, verdicts included — the
harness has no gate of its own. Ground truth for execution is each
server's own record (the FastMCP template's calls.jsonl, the memory
file's contents, the git repo's log).

Run:  python3 tests/test_stack_upgrade.py   (exits non-zero on failure)
Needs: the fastmcp venv (~/workspace/.venvs/fastmcp-env) and npx —
see README.md.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import Harness, HarnessLoop, Registry  # noqa: E402

from agent_os.planner import ScriptedPlanner  # noqa: E402

REGISTRY_PATH = ROOT / "registry.json"
SEED_MESSAGE = "stack upgrade seed commit"


class StackUpgradeCase(unittest.TestCase):
    """One harness (all five servers up) per class; sandbox state in temp."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.state = base / "harness-state"
        cls.demo_state = base / "demo-state"
        cls.fastmcp_state = base / "fastmcp-state"
        cls.memory_file = base / "memory.jsonl"
        # Throwaway git repo with one known seed commit.
        cls.repo = base / "throwaway-repo"
        cls.repo.mkdir()
        git = ["git", "-C", str(cls.repo)]
        subprocess.run(["git", "init", "-q", str(cls.repo)], check=True)
        subprocess.run(git + ["config", "user.email", "test@example.invalid"],
                       check=True)
        subprocess.run(git + ["config", "user.name", "stack-test"], check=True)
        (cls.repo / "README.txt").write_text("throwaway\n")
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", SEED_MESSAGE], check=True)

        registry = Registry.load(REGISTRY_PATH)
        cls.harness = Harness(
            registry, cls.state,
            extra_env={
                "demo-tools": {"DEMO_TOOLS_STATE": str(cls.demo_state)},
                "fastmcp-template": {
                    "FASTMCP_TEMPLATE_STATE": str(cls.fastmcp_state)},
                "official-memory": {"MEMORY_FILE_PATH": str(cls.memory_file)},
                "official-git": {"MCP_GIT_REPO": str(cls.repo)},
                "agent-os-tools": {
                    "AGENT_OS_TOOLS_STATE": str(base / "agent-os-tools-state")},
            })
        cls.discovered = cls.harness.connect()

    @classmethod
    def tearDownClass(cls):
        cls.harness.close()
        cls.tmp.cleanup()

    # -- helpers -------------------------------------------------------------
    def run_script(self, steps, goal="stack upgrade test"):
        return HarnessLoop(self.harness, ScriptedPlanner(steps)).run(goal)

    def fastmcp_calls(self):
        path = self.fastmcp_state / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln)["tool"] for ln in path.read_text().splitlines()
                if ln.strip()]

    def setUp(self):
        path = self.fastmcp_state / "calls.jsonl"
        if path.exists():
            path.unlink()


class TestDiscovery(StackUpgradeCase):
    def test_all_eight_servers_connected(self):
        # Roster growth, asserted in full: five at the stack upgrade,
        # six with the Agent OS stone, eight with the EveryCall shim
        # and Booker stones — all joined the registry 2026-12-23.
        self.assertEqual(
            sorted(self.discovered),
            ["agent-os-tools", "booker", "demo-tools", "everycall",
             "fastmcp-template", "official-git", "official-memory",
             "policy-gate"])

    def test_fastmcp_tools_discovered_and_profiled(self):
        self.assertIn("echo_note", self.discovered["fastmcp-template"])
        self.assertIn("publish_announcement", self.discovered["fastmcp-template"])
        catalog = self.harness.catalog
        self.assertEqual(catalog["echo_note"].server, "fastmcp-template")
        self.assertEqual(catalog["echo_note"].cost_usd, 0.0)
        self.assertTrue(catalog["publish_announcement"].public)

    def test_official_tools_discovered_and_profiled(self):
        self.assertIn("create_entities", self.discovered["official-memory"])
        self.assertIn("search_nodes", self.discovered["official-memory"])
        self.assertIn("git_status", self.discovered["official-git"])
        self.assertIn("git_log", self.discovered["official-git"])
        self.assertEqual(self.harness.catalog["create_entities"].server,
                         "official-memory")
        self.assertEqual(self.harness.catalog["git_status"].server,
                         "official-git")


class TestFastMcpThroughTheGate(StackUpgradeCase):
    def test_auto_tool_executes_end_to_end(self):
        run = self.run_script([
            {"tool": "echo_note", "args": {"text": "fastmcp hello"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "AUTO")   # the gate server's verdict
        self.assertEqual(obs["server"], "fastmcp-template")
        self.assertEqual(obs["status"], "done")
        self.assertEqual(obs["result"]["echoed"], "fastmcp hello")
        # The server's own log proves the call physically reached it.
        self.assertEqual(self.fastmcp_calls(), ["echo_note"])

    def test_approval_tool_pauses_then_approve_executes(self):
        run = self.run_script([
            {"tool": "publish_announcement", "args": {"text": "big news"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        # Paused = NOT executed — the server has never seen the call.
        self.assertNotIn("publish_announcement", self.fastmcp_calls())

        done = self.harness.approve(run["task_id"])
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["result"]["published"], "big news")
        self.assertEqual(self.fastmcp_calls(), ["publish_announcement"])


class TestOfficialServersThroughTheGate(StackUpgradeCase):
    def test_memory_create_and_search_execute(self):
        run = self.run_script([
            {"tool": "create_entities",
             "args": {"entities": [{
                 "name": "HarnessProbe",
                 "entityType": "test-entity",
                 "observations": ["created through the gate"]}]}},
            {"tool": "search_nodes", "args": {"query": "HarnessProbe"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        create_obs, search_obs = run["history"][0], run["history"][1]
        self.assertEqual(create_obs["decision"], "AUTO")
        self.assertEqual(create_obs["status"], "done")
        self.assertEqual(search_obs["decision"], "AUTO")
        entities = search_obs["result"]["entities"]
        self.assertEqual([e["name"] for e in entities], ["HarnessProbe"])
        # Ground truth: the sandbox memory file itself holds the entity.
        self.assertIn("HarnessProbe", self.memory_file.read_text())

    def test_git_status_and_log_execute_on_throwaway_repo(self):
        run = self.run_script([
            {"tool": "git_status", "args": {"repo_path": str(self.repo)}},
            {"tool": "git_log",
             "args": {"repo_path": str(self.repo), "max_count": 5}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        status_obs, log_obs = run["history"][0], run["history"][1]
        self.assertEqual(status_obs["decision"], "AUTO")
        self.assertIn("working tree clean", status_obs["result"]["text"])
        self.assertEqual(log_obs["decision"], "AUTO")
        self.assertIn(SEED_MESSAGE, log_obs["result"]["text"])


class TestFailClosed(StackUpgradeCase):
    def test_unregistered_official_tools_stay_locked(self):
        # Advertised by the official servers, deliberately NOT in the
        # registry: destructive memory deletes and git writes.
        for tool in ("delete_entities", "git_commit", "git_add"):
            self.assertIn(tool, self.harness.unprofiled, tool)
            self.assertNotIn(tool, self.harness.catalog, tool)
        run = self.run_script([
            {"tool": "delete_entities", "args": {"entityNames": ["HarnessProbe"]}},
            {"tool": "git_commit",
             "args": {"repo_path": str(self.repo), "message": "must not happen"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["history"][0]["status"], "rejected_unprofiled")
        self.assertEqual(run["history"][1]["status"], "rejected_unprofiled")
        # And the seed commit is still the only commit in the throwaway repo.
        log = subprocess.run(
            ["git", "-C", str(self.repo), "log", "--oneline"],
            capture_output=True, text=True, check=True).stdout
        self.assertEqual(len([ln for ln in log.splitlines() if ln.strip()]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
