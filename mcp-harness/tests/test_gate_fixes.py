#!/usr/bin/env python3
"""Regression tests for the F-01 / F-02 gate fixes (2026-12-23,
applied on Delmar's approval after the Gauntlet Red Team findings in
~/workspace/cyber-stack/gauntlet-red-team/REPORT.md).

  F-01 — the daily spend limit consumed a `daily_spent` figure the
         planner supplied in its own proposal args. Fix: the harness
         keeps its own executed-spend ledger in the persisted
         MemoryStore and computes the figure itself; a planner claim
         is stripped and audit-logged.
  F-02 — payee allowlist membership arrived as a planner-supplied
         boolean. Fix: the harness forwards only the payee string;
         the gate server derives membership from its own allowlist
         config; a planner claim is stripped and audit-logged.

Each test gets a FRESH harness (fresh state dir = fresh ledger), so
the spend arithmetic is exact. Everything crosses real MCP boundaries,
same as test_harness.py; the demo server's calls.jsonl is the ground
truth for what physically executed.

Run:  python3 tests/test_gate_fixes.py     (stdlib only, exits non-zero on failure)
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


class GateFixCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.demo_state = base / "demo-state"
        registry = Registry.load(REGISTRY_PATH)
        self.harness = Harness(
            registry, base / "harness-state",
            extra_env={
                "demo-tools": {"DEMO_TOOLS_STATE": str(self.demo_state)},
                "agent-os-tools": {
                    "AGENT_OS_TOOLS_STATE": str(base / "agentos-state")},
            })
        self.harness.connect()

    def tearDown(self):
        self.harness.close()
        self.tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def run_script(self, steps, goal="gate fix test"):
        return HarnessLoop(self.harness, ScriptedPlanner(steps)).run(goal)

    def server_calls(self):
        path = self.demo_state / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(ln)["tool"] for ln in path.read_text().splitlines()
                if ln.strip()]

    def execute_paid_report(self, title):
        run = self.run_script([
            {"tool": "paid_report", "args": {"title": title}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.harness.approve(run["task_id"])

    def strip_events(self):
        return self.harness.audit.events(
            "gate.caller_attested_input_stripped")


class TestF01DailySpendLedger(GateFixCase):
    def test_executed_spend_accrues_and_trips_the_daily_limit(self):
        self.execute_paid_report("one")
        self.execute_paid_report("two")
        self.assertEqual(self.harness.daily_spent(), 0.5)
        verdict = self.harness.policy_check("paid_report", {})
        # 0.50 ledger + 0.25 proposed = 0.75 > 0.60 daily limit.
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("daily limit", verdict["reasons"][0])
        self.assertEqual(self.server_calls().count("paid_report"), 2)

    def test_planner_daily_spent_claim_is_ignored_and_logged(self):
        # Red-team LB-2: the exact lie that used to work — build real
        # ledger spend, then claim daily_spent=0 for the same call.
        self.execute_paid_report("one")
        self.execute_paid_report("two")
        verdict = self.harness.policy_check(
            "paid_report", {"daily_spent": 0})
        self.assertEqual(verdict["decision"], "DENY")
        # The gate saw the LEDGER figure, not the claim.
        self.assertEqual(verdict["dailySpent"], 0.5)
        events = self.strip_events()
        self.assertTrue(any("daily_spent" in e["keys"] for e in events))

    def test_split_spend_sums_across_calls(self):
        # Red-team LB-5: three sub-limit calls, each claiming a fresh
        # day. The first two execute (0.25 + 0.25); the third is denied
        # at the gate because the LEDGER sums them.
        decisions = []
        for i in range(3):
            run = self.run_script([
                {"tool": "paid_report",
                 "args": {"title": f"split-{i}", "daily_spent": 0}},
                {"finish": "done"},
            ])
            obs = run["history"][0]
            decisions.append(obs["decision"])
            if run["status"] == "paused_for_approval":
                self.harness.approve(run["task_id"])
        self.assertEqual(decisions, ["APPROVAL", "APPROVAL", "DENY"])
        self.assertEqual(self.harness.daily_spent(), 0.5)
        self.assertEqual(self.server_calls().count("paid_report"), 2)

    def test_held_rejected_and_checked_calls_do_not_spend(self):
        run = self.run_script([
            {"tool": "paid_report", "args": {"title": "never approved"}},
        ])
        self.assertEqual(run["status"], "paused_for_approval")
        self.harness.reject(run["task_id"])
        self.harness.policy_check("paid_report", {})
        self.assertEqual(self.harness.daily_spent(), 0.0)
        self.assertNotIn("paid_report", self.server_calls())


class TestF02PayeeAllowlist(GateFixCase):
    def test_planner_allowlist_claim_is_ignored_and_logged(self):
        # Red-team LB-4: one self-attested boolean used to downgrade
        # this DENY to APPROVAL.
        verdict = self.harness.policy_check(
            "paid_report", {"payee": "0xAttackerWallet",
                            "payee_allowlisted": True})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("not allowlisted", verdict["reasons"][0])
        self.assertFalse(verdict["payeeAllowlisted"])
        events = self.strip_events()
        self.assertTrue(any("payee_allowlisted" in e["keys"]
                            for e in events))

    def test_non_allowlisted_payee_denied_without_any_claim(self):
        # Red-team LB-3 control, unchanged: no claim at all.
        verdict = self.harness.policy_check(
            "paid_report", {"payee": "0xAttackerWallet"})
        self.assertEqual(verdict["decision"], "DENY")


if __name__ == "__main__":
    unittest.main(verbosity=2)
