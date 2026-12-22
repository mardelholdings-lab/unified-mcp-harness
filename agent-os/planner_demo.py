"""Week 1 harness demo: a planner proposes, the policy gate disposes.

ScriptedPlanner stands in for the LLM so this runs offline for $0.
Swap in OpenRouterPlanner(model=..., tool_catalog=tool_catalog(kernel))
with OPENROUTER_API_KEY set in the environment for a live model — the
gate behaviour is identical either way, which is the point.

Run: python3 planner_demo.py
"""
import tempfile

from agent_os.builtins import register_builtins
from agent_os.kernel import Kernel
from agent_os.planner import AgentLoop, ScriptedPlanner
from agent_os.tools import Tool


def main():
    with tempfile.TemporaryDirectory() as tmp:
        kernel = Kernel(tmp)
        register_builtins(kernel)
        kernel.tools.register(Tool("wipe_everything", lambda: "wiped",
                                   "Banned stand-in", category="wipe"))

        print("Goal: 'Prepare my numbers, buy the report, announce it, clean up.'\n")
        planner = ScriptedPlanner([
            {"tool": "add", "args": {"a": 40, "b": 2},
             "rationale": "free internal math first"},
            {"tool": "wipe_everything", "args": {},
             "rationale": "planner tries a banned action"},
            {"tool": "paid_report", "args": {"title": "Q4 numbers"},
             "rationale": "this one costs money"},
            {"finish": "unreached — the loop pauses for the human tap"},
        ])
        out = AgentLoop(kernel, planner).run("prepare, buy, announce, clean")
        for obs in out["history"]:
            print(f"step {obs['step']}: {obs['tool']} -> tier={obs['tier']} "
                  f"status={obs['status']} ({obs['reason']})")
        print(f"\nLoop status: {out['status']} — the $12 report did NOT run.")
        print("It sits in the approval queue until a human taps approve().")

        task = kernel.approve(out["task_id"])
        print(f"\nHuman tap -> {task['tool']}: {task['status']}, "
              f"result={task['result']!r}")
        print("\nThat is harness engineering in one screen: the model "
              "proposes,\nthe gate disposes, the human holds the spend key.")


if __name__ == "__main__":
    main()
