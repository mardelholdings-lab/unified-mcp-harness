"""End-to-end demo — no paid APIs, no keys. Run:  python3 demo.py

Walks the full OS story:
  1. a $0 internal task runs on autopilot
  2. a paid task is HELD for human approval, then approved and runs
  3. a public post is HELD, then rejected by the human
  4. a banned action is denied outright
  5. a dropped-in skill folder runs and writes to persistent memory
  6. a brand-new kernel on the same state dir still remembers everything
"""
import tempfile
from pathlib import Path

from agent_os import Kernel
from agent_os.builtins import register_builtins

ROOT = Path(__file__).resolve().parent


def boot(state_dir):
    k = Kernel(state_dir=state_dir, skills_root=ROOT / "skills")
    register_builtins(k)
    return k


def main():
    state = Path(tempfile.mkdtemp(prefix="agent-os-demo-"))
    k = boot(state)
    print(f"Agent OS demo — state dir: {state}\n")

    t = k.submit("add", {"a": 40, "b": 2})
    print(f"1. AUTO      add(40, 2)            -> {t['status']}, result={t['result']}")

    t = k.submit("paid_report", {"title": "Market Sweep"})
    print(f"2. APPROVAL  paid_report ($12)     -> {t['status']} ({t['reason']})")
    t = k.approve(t["id"])
    print(f"             after human tap       -> {t['status']}, result={t['result']!r}")

    t = k.submit("public_post", {"text": "We are live!"})
    print(f"3. APPROVAL  public_post           -> {t['status']} ({t['reason']})")
    t = k.reject(t["id"])
    print(f"             after human rejection -> {t['status']}")

    t = k.submit("add", {"a": 1, "b": 1}, category="wipe")
    print(f"4. DENY      category='wipe'       -> {t['status']} ({t['reason']})")

    out = k.run_skill("echo_skill", message="follow the white rabbit")
    counts = k.run_skill("word_count", text="the matrix has you")
    print(f"5. SKILLS    echo_skill            -> {out!r}")
    print(f"             word_count            -> {counts}")

    k.submit("remember", {"namespace": "facts", "key": "operator",
                          "value": "Mardel Holdings"})
    k2 = boot(state)  # restart: new kernel, same disk
    t = k2.submit("recall", {"namespace": "facts", "key": "operator"})
    print(f"6. MEMORY    after kernel restart  -> recall(facts/operator) = {t['result']!r}")

    print(f"\nAudit log: {len(k2.audit.read())} events written to {state}/audit.jsonl")
    for e in k2.audit.read():
        print(f"   - {e['event']:<24} {e.get('tool', e.get('skill', ''))}")


if __name__ == "__main__":
    main()
