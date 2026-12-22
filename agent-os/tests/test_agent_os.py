"""Tests for agent_os. Stdlib unittest — runs with `python -m unittest`
or pytest, no dependencies."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent_os import Kernel, MemoryStore, PolicyGate, ActionRequest, Tier
from agent_os.builtins import register_builtins

SKILLS = Path(__file__).resolve().parent.parent / "skills"


def make_kernel(tmp):
    k = Kernel(state_dir=Path(tmp) / "state", skills_root=SKILLS)
    register_builtins(k)
    return k


class TestPolicy(unittest.TestCase):
    def setUp(self):
        self.gate = PolicyGate()

    def test_free_internal_is_auto(self):
        d = self.gate.evaluate(ActionRequest(tool="add"))
        self.assertIs(d.tier, Tier.AUTO)

    def test_spend_needs_approval(self):
        d = self.gate.evaluate(ActionRequest(tool="x", cost_usd=5))
        self.assertIs(d.tier, Tier.APPROVAL)

    def test_public_needs_approval(self):
        d = self.gate.evaluate(ActionRequest(tool="x", public=True))
        self.assertIs(d.tier, Tier.APPROVAL)

    def test_credentials_need_approval(self):
        d = self.gate.evaluate(ActionRequest(tool="x", uses_credentials=True))
        self.assertIs(d.tier, Tier.APPROVAL)

    def test_banned_category_denied(self):
        d = self.gate.evaluate(ActionRequest(tool="x", category="secret_export"))
        self.assertIs(d.tier, Tier.DENY)

    def test_destructive_denied(self):
        d = self.gate.evaluate(ActionRequest(tool="x", destructive=True))
        self.assertIs(d.tier, Tier.DENY)

    def test_hard_cap_denies_big_spend(self):
        gate = PolicyGate(deny_spend_over=100)
        d = gate.evaluate(ActionRequest(tool="x", cost_usd=500))
        self.assertIs(d.tier, Tier.DENY)


class TestMemory(unittest.TestCase):
    def test_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "m.json"
            MemoryStore(p).put("facts", "city", "Las Vegas")
            self.assertEqual(MemoryStore(p).get("facts", "city"), "Las Vegas")

    def test_search_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = MemoryStore(Path(tmp) / "m.json")
            m.put("facts", "goal", "build the agent operating system")
            self.assertTrue(m.search("agent operating"))
            self.assertTrue(m.delete("facts", "goal"))
            self.assertIsNone(m.get("facts", "goal"))


class TestKernel(unittest.TestCase):
    def test_auto_task_executes(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("add", {"a": 2, "b": 3})
            self.assertEqual(t["status"], "done")
            self.assertEqual(t["result"], 5)

    def test_spend_task_waits_for_approval_then_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("paid_report", {"title": "Q4"})
            self.assertEqual(t["status"], "pending_approval")
            done = k.approve(t["id"])
            self.assertEqual(done["status"], "done")
            self.assertIn("Q4", done["result"])

    def test_public_task_can_be_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("public_post", {"text": "hi"})
            self.assertEqual(k.reject(t["id"])["status"], "rejected_by_human")
            self.assertEqual(k.pending(), {})

    def test_pending_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("paid_report", {"title": "Later"})
            k2 = make_kernel(tmp)  # new kernel, same state dir
            self.assertIn(t["id"], k2.pending())
            self.assertEqual(k2.approve(t["id"])["status"], "done")

    def test_banned_task_denied_and_never_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("add", {"a": 1, "b": 1}, category="wipe")
            self.assertEqual(t["status"], "denied")
            self.assertEqual(k.pending(), {})

    def test_tool_error_is_captured_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            t = k.submit("add", {"a": 1})  # missing b
            self.assertEqual(t["status"], "error")

    def test_audit_log_records_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            k.submit("add", {"a": 1, "b": 2})
            events = [e["event"] for e in k.audit.read()]
            self.assertIn("task.submitted", events)
            self.assertIn("task.executed", events)

    def test_memory_tools_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            k.submit("remember", {"namespace": "facts", "key": "mode", "value": "autopilot"})
            t = k.submit("recall", {"namespace": "facts", "key": "mode"})
            self.assertEqual(t["result"], "autopilot")


class TestSkills(unittest.TestCase):
    def test_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            names = [s.name for s in k.skills.discover()]
            self.assertEqual(names, ["echo_skill", "word_count"])

    def test_echo_skill_uses_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            out = k.run_skill("echo_skill", message="wake up, Neo")
            self.assertEqual(out, "echo: wake up, Neo")
            self.assertEqual(k.memory.get("skills", "echo_skill.last_message"),
                             "wake up, Neo")

    def test_word_count_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = make_kernel(tmp)
            self.assertEqual(k.run_skill("word_count", text="one two three")["words"], 3)


if __name__ == "__main__":
    unittest.main()
