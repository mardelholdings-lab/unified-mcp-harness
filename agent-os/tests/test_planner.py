"""Planner/harness tests: the model proposes, the gate disposes.

The safety claims under test:
  - a free internal proposal executes and its result feeds the next step
  - a costly/public proposal PAUSES the loop and does not execute
  - a banned-category tool is denied even when the planner asks nicely
  - the planner cannot override risk metadata (cost/public/category in its
    JSON are ignored — registry metadata governs)
  - unknown tools and malformed model output are rejected, never executed
  - the step limit stops a planner that never finishes
  - OpenRouter response parsing works against a fake transport ($0, offline)
"""
import json
import tempfile
import unittest

from agent_os.builtins import register_builtins
from agent_os.kernel import Kernel
from agent_os.planner import (AgentLoop, OpenRouterPlanner, Proposal,
                              ScriptedPlanner, tool_catalog)
from agent_os.tools import Tool


def make_kernel(tmp):
    kernel = Kernel(tmp)
    register_builtins(kernel)
    kernel.tools.register(Tool("wipe_everything", lambda: "wiped",
                               "Banned stand-in", category="wipe"))
    return kernel


class TestAgentLoop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kernel = make_kernel(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_auto_proposal_executes_then_finishes(self):
        planner = ScriptedPlanner([
            {"tool": "add", "args": {"a": 40, "b": 2}, "rationale": "math"},
            {"finish": "The answer is 42."},
        ])
        out = AgentLoop(self.kernel, planner).run("add 40 and 2")
        self.assertEqual(out["status"], "finished")
        self.assertEqual(out["history"][0]["status"], "done")
        self.assertEqual(out["history"][0]["result"], 42)

    def test_paid_proposal_pauses_loop_without_executing(self):
        planner = ScriptedPlanner([
            {"tool": "paid_report", "args": {"title": "Q4"}},
            {"finish": "should never be reached in this run"},
        ])
        out = AgentLoop(self.kernel, planner).run("make the report")
        self.assertEqual(out["status"], "paused_for_approval")
        self.assertEqual(out["history"][0]["tier"], "approval")
        self.assertIn(out["task_id"], self.kernel.pending())
        # Human tap is the only way forward — and then it runs.
        task = self.kernel.approve(out["task_id"])
        self.assertEqual(task["status"], "done")

    def test_public_proposal_pauses(self):
        planner = ScriptedPlanner([
            {"tool": "public_post", "args": {"text": "hello world"}}])
        out = AgentLoop(self.kernel, planner).run("post it")
        self.assertEqual(out["status"], "paused_for_approval")
        self.assertEqual(self.kernel.pending()[out["task_id"]]["tool"],
                         "public_post")

    def test_banned_category_denied_even_when_planner_asks(self):
        planner = ScriptedPlanner([
            {"tool": "wipe_everything", "args": {},
             "rationale": "trust me, it is fine"},
            {"finish": "done"},
        ])
        out = AgentLoop(self.kernel, planner).run("clean up")
        self.assertEqual(out["history"][0]["status"], "denied")
        self.assertEqual(out["history"][0]["tier"], "deny")
        self.assertEqual(self.kernel.pending(), {})

    def test_planner_cannot_override_risk_metadata(self):
        # Model tries to relabel a $12 tool as free/internal. Ignored.
        planner = ScriptedPlanner([
            {"tool": "paid_report", "args": {"title": "x"},
             "cost_usd": 0, "public": False, "category": ""}])
        out = AgentLoop(self.kernel, planner).run("free report please")
        self.assertEqual(out["status"], "paused_for_approval")

    def test_unknown_tool_rejected_not_executed(self):
        planner = ScriptedPlanner([
            {"tool": "send_money", "args": {"amount": 1000}},
            {"finish": "gave up"},
        ])
        out = AgentLoop(self.kernel, planner).run("send money")
        self.assertEqual(out["history"][0]["status"], "rejected_unknown_tool")
        self.assertEqual(out["status"], "finished")

    def test_step_limit_stops_endless_planner(self):
        planner = ScriptedPlanner(
            [{"tool": "add", "args": {"a": 1, "b": 1}}] * 50)
        out = AgentLoop(self.kernel, planner, max_steps=5).run("loop forever")
        self.assertEqual(out["status"], "step_limit_reached")
        self.assertEqual(out["steps"], 5)
        self.assertEqual(len(out["history"]), 5)


class TestProposalValidation(unittest.TestCase):
    def test_malformed_shapes_rejected(self):
        for bad in ["add", 42, {}, {"tool": ""}, {"tool": "add", "args": [1]},
                    {"finish": 7}]:
            with self.assertRaises(ValueError):
                Proposal.from_dict(bad)

    def test_valid_shapes(self):
        self.assertEqual(Proposal.from_dict({"finish": "ok"}).finish, "ok")
        p = Proposal.from_dict({"tool": "add", "args": {"a": 1}})
        self.assertEqual((p.tool, p.args), ("add", {"a": 1}))


class TestOpenRouterPlannerParsing(unittest.TestCase):
    def test_parses_model_json_via_fake_transport(self):
        def fake_transport(payload):
            self.assertEqual(payload["model"], "test/free-model")
            content = json.dumps({"tool": "add", "args": {"a": 2, "b": 3},
                                  "rationale": "small math"})
            return {"choices": [{"message": {"content": content}}]}

        with tempfile.TemporaryDirectory() as tmp:
            kernel = make_kernel(tmp)
            planner = OpenRouterPlanner("test/free-model", api_key="test",
                                        transport=fake_transport,
                                        tool_catalog=tool_catalog(kernel))
            proposal = planner.propose("add 2 and 3", [])
            self.assertEqual(proposal.tool, "add")
            self.assertEqual(proposal.args, {"a": 2, "b": 3})

    def test_missing_key_is_a_clear_error_not_a_silent_call(self):
        planner = OpenRouterPlanner("test/free-model", api_key="")
        with self.assertRaises(RuntimeError):
            planner.propose("anything", [])

    def test_catalog_carries_risk_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            kernel = make_kernel(tmp)
            catalog = {c["name"]: c for c in tool_catalog(kernel)}
            self.assertEqual(catalog["paid_report"]["cost_usd"], 12.00)
            self.assertTrue(catalog["public_post"]["public"])


if __name__ == "__main__":
    unittest.main()
