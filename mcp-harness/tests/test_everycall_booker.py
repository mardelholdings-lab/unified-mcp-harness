#!/usr/bin/env python3
"""Tests for the two stones set 2026-12-23 (Delmar's tap: "set the
EveryCall stone via the stdio shim, and Booker in the same pass"):

  servers/everycall_shim.py — EveryCall's action surfaces (availability
  / book / followup) in front of a LOCAL MOCK backend (fake calendar +
  intents log). The live adapter (servers/everycall_live.py) is a stub
  that raises NotImplementedError — no network, no credentials, no
  real customers anywhere in these tests.

  servers/booker_tools.py — the Booker desk's tool surfaces: read-only
  lookups over the job lane's REAL local records (sweep criteria,
  application tracker, résumé files — copied to a temp sandbox for the
  run) plus an application-submit INTENT stub that submits nothing.

  Per server, the proofs:
    * discovery shows the server and its tools, with the registry's
      human-written risk profiles attached;
    * one AUTO tool executes end-to-end through the real gate-over-MCP
      path;
    * one APPROVAL tool pauses with NOTHING reaching the server, then
      fires only after approve() (and, for one tool per server where
      cheap, a rejected call never fires at all).

Ground truth for execution is each server's own calls.jsonl / intents
log — the record of what physically reached it.

Run:  python3 tests/test_everycall_booker.py   (non-zero on failure)
Needs: the fastmcp venv (~/workspace/.venvs/fastmcp-env) and npx —
see README.md.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import Harness, HarnessLoop, Registry  # noqa: E402

from agent_os.planner import ScriptedPlanner  # noqa: E402

REGISTRY_PATH = ROOT / "registry.json"
HOME = Path.home()
REAL_SWEEP = HOME / "workspace/ai-portfolio/ROLE-SWEEP-AI.md"
REAL_TRACKER = (HOME / "workspace/high-end-contract-stack"
                / "application-tracker.md")
REAL_RESUME = HOME / "workspace/ai-portfolio/AI-RESUME.md"


class TwoStonesCase(unittest.TestCase):
    """One harness (all eight servers up) per class; sandboxes in temp."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.state = base / "harness-state"
        cls.everycall_state = base / "everycall-state"
        cls.booker_state = base / "booker-state"

        # Booker's sandbox: temp copies of the desk's real surfaces.
        booker_files = base / "booker-files"
        booker_files.mkdir()
        sweep_copy = booker_files / "ROLE-SWEEP-AI.md"
        tracker_copy = booker_files / "application-tracker.md"
        shutil.copy(REAL_SWEEP, sweep_copy)
        shutil.copy(REAL_TRACKER, tracker_copy)
        resume_dir = base / "booker-resumes"
        resume_dir.mkdir()
        shutil.copy(REAL_RESUME, resume_dir / "AI-RESUME.md")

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
                    "AGENT_OS_TOOLS_STATE": str(base / "agentos-state")},
                "everycall": {
                    "EVERY_CALL_STATE": str(cls.everycall_state)},
                "booker": {
                    "BOOKER_STATE": str(cls.booker_state),
                    "BOOKER_SWEEP_FILE": str(sweep_copy),
                    "BOOKER_TRACKER_FILE": str(tracker_copy),
                    "BOOKER_RESUME_DIRS": str(resume_dir)},
            })
        cls.discovered = cls.harness.connect()

    @classmethod
    def tearDownClass(cls):
        cls.harness.close()
        cls.tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def run_script(self, steps, goal="two stones test"):
        return HarnessLoop(self.harness, ScriptedPlanner(steps)).run(goal)

    @staticmethod
    def _calls(state: Path):
        path = state / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln)["tool"] for ln in path.read_text().splitlines()
                if ln.strip()]

    def everycall_calls(self):
        return self._calls(self.everycall_state)

    def booker_calls(self):
        return self._calls(self.booker_state)

    def setUp(self):
        for state in (self.everycall_state, self.booker_state):
            for name in ("calls.jsonl", "intents.jsonl"):
                path = state / name
                if path.exists():
                    path.unlink()


class TestEveryCallDiscovery(TwoStonesCase):
    def test_server_and_tools_discovered(self):
        self.assertIn("everycall", self.discovered)
        for tool in ("everycall_availability", "everycall_book",
                     "everycall_followup"):
            self.assertIn(tool, self.discovered["everycall"], tool)

    def test_profiles_come_from_the_registry(self):
        catalog = self.harness.catalog
        avail = catalog["everycall_availability"]
        self.assertEqual(avail.server, "everycall")
        self.assertEqual(avail.cost_usd, 0.0)
        self.assertFalse(avail.public)
        self.assertFalse(avail.uses_credentials)
        self.assertTrue(catalog["everycall_book"].uses_credentials)
        self.assertTrue(catalog["everycall_followup"].public)


class TestEveryCallThroughTheGate(TwoStonesCase):
    def test_availability_executes_end_to_end(self):
        run = self.run_script([
            {"tool": "everycall_availability", "args": {"date": "2027-01-05"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "AUTO")
        self.assertEqual(obs["server"], "everycall")
        self.assertEqual(obs["result"]["backend"], "mock")
        self.assertIn("09:00", obs["result"]["open_slots"])
        self.assertEqual(self.everycall_calls(), ["everycall_availability"])

    def test_book_pauses_then_approve_records_in_mock(self):
        run = self.run_script([
            {"tool": "everycall_book",
             "args": {"customer": "Test Customer", "date": "2027-01-05",
                      "time_slot": "09:00", "service": "Muse Setup intro"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        # Paused = NOT executed — the server has never seen the call,
        # and the mock's intents log does not exist yet.
        self.assertNotIn("everycall_book", self.everycall_calls())
        self.assertFalse((self.everycall_state / "intents.jsonl").exists())

        done = self.harness.approve(run["task_id"])
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["result"]["booked"])
        self.assertEqual(done["result"]["backend"], "mock")
        self.assertEqual(self.everycall_calls(), ["everycall_book"])
        intents = (self.everycall_state / "intents.jsonl").read_text()
        self.assertIn("Test Customer", intents)

        # The mock is a real fake: the booked slot is gone now.
        run2 = self.run_script([
            {"tool": "everycall_availability", "args": {"date": "2027-01-05"}},
            {"finish": "done"},
        ])
        self.assertNotIn("09:00", run2["history"][0]["result"]["open_slots"])
        self.assertIn("09:00", run2["history"][0]["result"]["booked_slots"])

    def test_followup_pauses_then_reject_never_executes(self):
        run = self.run_script([
            {"tool": "everycall_followup",
             "args": {"customer": "Test Customer", "channel": "sms",
                      "message": "See you Tuesday"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        self.assertNotIn("everycall_followup", self.everycall_calls())

        rejected = self.harness.reject(run["task_id"])
        self.assertEqual(rejected["status"], "rejected_by_human")
        self.assertNotIn("everycall_followup", self.everycall_calls())
        self.assertFalse((self.everycall_state / "intents.jsonl").exists())


class TestBookerDiscovery(TwoStonesCase):
    def test_server_and_tools_discovered(self):
        self.assertIn("booker", self.discovered)
        for tool in ("booker_sweep_rules", "booker_applications",
                     "booker_list_resumes", "booker_read_resume",
                     "booker_submit_intent"):
            self.assertIn(tool, self.discovered["booker"], tool)

    def test_profiles_come_from_the_registry(self):
        catalog = self.harness.catalog
        for tool in ("booker_sweep_rules", "booker_applications",
                     "booker_list_resumes", "booker_read_resume"):
            self.assertEqual(catalog[tool].server, "booker", tool)
            self.assertEqual(catalog[tool].cost_usd, 0.0, tool)
            self.assertFalse(catalog[tool].public, tool)
        self.assertTrue(catalog["booker_submit_intent"].public)


class TestBookerThroughTheGate(TwoStonesCase):
    def test_sweep_rules_execute_end_to_end(self):
        run = self.run_script([
            {"tool": "booker_sweep_rules", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        obs = run["history"][0]
        self.assertEqual(obs["decision"], "AUTO")
        self.assertEqual(obs["server"], "booker")
        # The real criteria, read off the desk's real sweep file.
        self.assertEqual(obs["result"]["floor"], "$115K")
        self.assertEqual(obs["result"]["stretch_band"], "$250K-$500K")
        self.assertTrue(obs["result"]["fully_remote_only"])
        self.assertTrue(obs["result"]["no_interview_posture"])
        self.assertEqual(self.booker_calls(), ["booker_sweep_rules"])

    def test_applications_read_the_real_tracker(self):
        run = self.run_script([
            {"tool": "booker_applications", "args": {}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        result = run["history"][0]["result"]
        self.assertGreaterEqual(result["count"], 7)
        platforms = [a["platform"] for a in result["applications"]]
        self.assertTrue(any("Ethos" in p for p in platforms), platforms)

    def test_resume_list_and_read(self):
        run = self.run_script([
            {"tool": "booker_list_resumes", "args": {}},
            {"tool": "booker_read_resume", "args": {"name": "AI-RESUME.md"}},
            {"finish": "done"},
        ])
        self.assertEqual(run["status"], "finished")
        listing = run["history"][0]["result"]
        self.assertIn("AI-RESUME.md",
                      [r["name"] for r in listing["resumes"]])
        read = run["history"][1]["result"]
        self.assertNotIn("error", read)
        self.assertGreater(len(read["text"]), 100)

    def test_submit_intent_pauses_then_approve_records_only(self):
        run = self.run_script([
            {"tool": "booker_submit_intent",
             "args": {"platform": "Ethos", "role": "Senior ID"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.assertEqual(run["history"][0]["decision"], "APPROVAL")
        self.assertNotIn("booker_submit_intent", self.booker_calls())
        self.assertFalse((self.booker_state / "intents.jsonl").exists())

        done = self.harness.approve(run["task_id"])
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["result"]["stub"])
        self.assertFalse(done["result"]["submitted"])
        self.assertEqual(self.booker_calls(), ["booker_submit_intent"])
        intents = (self.booker_state / "intents.jsonl").read_text()
        self.assertIn("Ethos", intents)


if __name__ == "__main__":
    unittest.main(verbosity=2)
