# Agent OS — a minimal Agent Operating System core

**What this is, in one line:** the eval harness proved an agent can *act*.
This prototype is the layer above it — an operating system an agent can
*live inside*: it remembers, it asks permission before it spends or speaks
publicly, it keeps a receipt of everything it did, and new skills can be
dropped in as folders.

Built for Delmar / Mardel Holdings as Portfolio Lane #1 (Agent
Infrastructure). Original code, Python 3.12 standard library only — no
frameworks, no paid APIs, no keys, runs fully offline.

## Why this is the next level over `ai-agent-eval-harness`

| Capability | Eval harness | Agent OS (this repo) |
|---|---|---|
| Single agent loop, tools, tracing | ✅ | ✅ (via registry + audit) |
| Persistent memory across restarts | ❌ | ✅ JSON-backed, namespaced, searchable |
| Permission / policy gate | ❌ | ✅ AUTO / APPROVAL / DENY tiers |
| Human-approval queue that survives restart | ❌ | ✅ |
| Append-only audit log | trace only | ✅ every decision + execution |
| Pluggable skills (drop-in folders) | ❌ | ✅ manifest + `run()` loader |
| Scoring / evals | ✅ | — (stays in the harness; the OS would *host* it) |

## The policy gate is Delmar's autopilot law, encoded

- **AUTO** — $0/free, internal, reversible → run immediately, report after.
- **APPROVAL** — spend > $0, public-facing, credential/identity use, or
  legally binding → the task is queued and *does not run* until a human
  approves it (`kernel.approve(task_id)` / `kernel.reject(task_id)`).
- **DENY** — banned categories (`wipe`, `secret_export`,
  `credential_disclosure`), destructive actions, or spend over a hard cap →
  never runs.

Tools declare their own risk metadata (cost, public, credentials), so the
gate never has to guess what a tool is about to do.

## Architecture

```
  submit(tool, args)
        |
        v
  +-------------+     AUTO     +------------+
  | Policy gate | -----------> |  Execute   | --+
  | (tiers)     |  APPROVAL    +------------+   |
  |             | ----------->  queue in memory |  (survives restart,
  |             |  DENY        human taps       |   human approves later)
  |             | ----------->  blocked         |
  +-------------+                               |
        ^                                       v
  Tool registry (risk metadata)          Audit log (JSONL, append-only)
        ^
  Skill loader — skills/<name>/manifest.json + skill.py with run(kernel, ...)
        ^
  Memory store — persistent, namespaced, searchable (memory.json)
```

| Path | What it is |
|---|---|
| `agent_os/kernel.py` | Task loop: submit → gate → execute / queue / deny; approve & reject |
| `agent_os/policy.py` | The three-tier policy gate (pure, deterministic, fully tested) |
| `agent_os/memory.py` | Persistent namespaced key/value store + token search |
| `agent_os/tools.py` | Tool registry with per-tool risk metadata |
| `agent_os/audit.py` | Append-only JSONL audit log |
| `agent_os/skills.py` | Drop-in skill discovery and loading |
| `agent_os/builtins.py` | Demo tools: `add`, `remember`, `recall`, `paid_report` ($12), `public_post` |
| `skills/echo_skill/`, `skills/word_count/` | Two example drop-in skills |
| `agent_os/planner.py` | Agent loop: planner proposes, gate disposes (Week 1 harness build, 2026-12-20) |
| `demo.py` | End-to-end walkthrough (see below) |
| `planner_demo.py` | Planner loop walkthrough: AUTO → DENY → pause-for-approval |
| `tests/` | 32 stdlib-unittest tests (20 kernel + 12 planner) |

## Run it

```bash
python3 demo.py                      # full story in ~1 second, offline
python3 planner_demo.py              # planner loop, offline, $0
python3 -m unittest discover -s tests -v   # 32 tests, all passing
```

## The planner loop (built 2026-12-20)

`AgentLoop` runs propose → validate → kernel gate → observe, with a hard
step limit. The planner — scripted in tests/demo, or a real model via
`OpenRouterPlanner` (key from `OPENROUTER_API_KEY` env, never a repo file) —
can only *propose* `{"tool": ..., "args": {...}}` or `{"finish": ...}`.
Proposals go through `Kernel.submit()` with **no overrides**, so registry
risk metadata governs: a planner cannot relabel a $12 tool as free, an
APPROVAL proposal pauses the loop until a human taps, a banned category is
denied outright, and unknown/malformed proposals are rejected before the
gate. All of that is pinned by `tests/test_planner.py`.

Demo output (abridged, verified 2026-12-19):

```
1. AUTO      add(40, 2)            -> done, result=42
2. APPROVAL  paid_report ($12)     -> pending_approval ... after human tap -> done
3. APPROVAL  public_post           -> pending_approval ... after human rejection -> rejected_by_human
4. DENY      category='wipe'       -> denied (category 'wipe' is banned)
5. SKILLS    echo_skill            -> 'echo: follow the white rabbit'
6. MEMORY    after kernel restart  -> recall(facts/operator) = 'Mardel Holdings'
Audit log: 17 events written
```

## Honest scope

This is a **prototype, not production software**. In scope: the kernel and
planner-loop mechanics above, proven by tests. The planner loop was also run
against a live free model via OpenRouter on 2026-12-20 (`planner_live.py`,
$0 cost): a free internal tool AUTO-ran, a banned wipe was DENIED, and a
$12 paid tool paused for human approval before executing.
Out of scope (deliberately): multi-agent scheduling, network tools, real
payment/public tools (the demo's are local stand-ins with real risk
metadata), encryption of the memory file, and a UI for the approval queue.
No GitHub push yet — local only, pending review.

## Next build step

Build an approval-queue view (CLI or web) so the human tap is
one click, and a first real skill (e.g. a ServiceNow or inbox-triage skill)
running under the gate.
