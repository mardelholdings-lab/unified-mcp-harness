# Unified MCP Harness

**One planner, one policy gate, every agent on one plug.**

A working prototype of a policy-gated multi-agent harness built on the
Model Context Protocol (MCP). Every agent or tool is wrapped as an MCP
server; one harness connects to all of them at once; and between the
planner and every server sits a policy gate whose verdict is final.

- The **planner** (from Agent OS) proposes exactly one tool call at a time.
  It cannot execute anything itself, and it cannot describe its own
  proposal's risk.
- The **policy gate** (the Sovereign Policy Gate MCP server) judges every
  proposal from a human-written risk registry:
  - **AUTO** — free, internal, reversible → executes on the owning server.
  - **APPROVAL** — spends money, speaks publicly, touches credentials →
    the call is held and the loop pauses until a human approves or rejects
    it. Holds persist on disk, so the decision can come after a restart.
  - **DENY** — banned categories, destructive actions, amounts over the
    hard cap → never executed, not even on approval.
- **One append-only audit log** spans all servers, in order.

## Scope — read this first

**Local prototype. Unaudited. $0.** The demo tools are stand-ins; no real
money moves, nothing posts publicly, and no customer action can occur
through this build. The gate, planner, and harness core are Python
standard library only. This is a design-and-discipline proof, not a
production system, and it makes no security guarantees.

## What's in the bundle

| Folder | What it is |
|---|---|
| `mcp-harness/` | The harness: MCP client, server registry + risk book, orchestration loop, demo, tests. Design doc: `mcp-harness/ARCHITECTURE.md`. |
| `agent-os/` | Agent OS: the planner, the policy gate (`agent_os/policy.py` — the one place the verdict rules live), memory store, audit log, kernel. |
| `mcp-servers/policy-gate/` | The Sovereign Policy Gate as a standalone MCP server (stdio), importing the gate from Agent OS. |

The layout is deliberate: the harness and the gate server import Agent OS
by relative path, so the three pieces must stay siblings exactly as they
are here.

## Servers under the gate (45 harness tests cover all eight)

| Server | Kind |
|---|---|
| `policy-gate` | The referee — exposes `policy_check` (Sovereign limits: auto ≤ 0.10, hard cap 0.50, daily 0.60, plus payee-allowlist and daily-limit checks). |
| `demo-tools` | Stdlib reference wrap: one AUTO tool, two APPROVAL tools, one banned tool, one deliberately unregistered (locked) tool. |
| `fastmcp-template` | The FastMCP standard wrap for new agents. |
| `official-memory` | The official MCP memory server, sandbox-scoped to a local state file. Only its read/create/search tools are registered; destructive tools stay locked. |
| `official-git` | The official MCP git server, scoped to a throwaway repo it seeds locally. Read-only tools registered; all write tools stay locked. |
| `agent-os-tools` | The Agent OS kernel's own built-ins (`add`, `remember`, `recall`) wrapped as an MCP server, dispatching through the real kernel. Its paid/public equivalents are APPROVAL-shaped intent stubs that record intent only — no spend, no posting. |
| `everycall` | EveryCall's action surfaces (availability / book / followup) behind a stdio shim on a **local mock backend** — a fake calendar and an intents log. The live adapter (`servers/everycall_live.py`) is a stub that raises `NotImplementedError` until a human wires real credentials; **no live booking exists or is claimed**. Availability is AUTO (read-only); book is APPROVAL (credential-shaped); followup is APPROVAL (public-facing). On the mock, bookings and followups are recorded locally only. |
| `booker` | The job-hunt desk's surfaces: read-only lookups (sweep criteria, application tracker, résumé files) profiled AUTO, plus `booker_submit_intent` — an APPROVAL **intent stub that records the intent locally and submits nothing, ever**. **Host-file dependency, stated plainly:** Booker reads real local files from the operator's workspace (`~/workspace/ai-portfolio/` and `~/workspace/high-end-contract-stack/`, overridable via `BOOKER_*` env vars), and its tests copy those real files into a temp sandbox — so the Booker tests require those workspace files to exist on the host. The server code preserves that behavior exactly; nothing is bundled or faked. |

A tool a server advertises that has **no registry risk profile is visible
but locked** — the harness refuses to run it until a human registers its
risk. Fail closed, by design.

## Run it

```bash
cd mcp-harness
python3 demo.py                       # end-to-end gauntlet (gate + demo-tools)
python3 tests/test_harness.py         # 14 tests — the original gate proofs
python3 tests/test_stack_upgrade.py   # 8 tests — FastMCP + official servers
python3 tests/test_gate_fixes.py      # 6 tests — F-01/F-02 gate-fix regressions
python3 tests/test_agent_os_tools.py  # 6 tests — the Agent OS stone
python3 tests/test_everycall_booker.py # 11 tests — EveryCall shim + Booker stones

cd ../mcp-servers/policy-gate
python3 tests/test_policy_mcp.py      # 14 tests — the gate server itself

cd ../../agent-os
python3 -m unittest discover -s tests # Agent OS kernel + planner tests (32)
```

Total: 45 + 14 + 32 = **91 tests**, all passing from this bundle.

State lands in `mcp-harness/state/` (audit log, pending approvals, demo
notes, sandbox memory file, throwaway git repo) — delete it to rerun clean.

### Prerequisites

- The harness core, gate, and demo-tools need nothing beyond Python 3.
- The stack-upgrade servers (FastMCP template, official git server) need a
  virtualenv with `fastmcp` and `mcp-server-git` installed; the wrapper
  scripts in `mcp-harness/servers/` look for it at
  `~/workspace/.venvs/fastmcp-env` — adjust those two scripts if your
  venv lives elsewhere:

  ```bash
  python3 -m venv ~/workspace/.venvs/fastmcp-env
  ~/workspace/.venvs/fastmcp-env/bin/pip install fastmcp mcp-server-git
  ```

- The official memory server runs via `npx`
  (`@modelcontextprotocol/server-memory`), so Node.js must be on PATH.

Without those installs, the core suites (`test_harness.py`, the gate
tests, the Agent OS tests) still run; the stack-upgrade suite fails
honestly at connect time.

## How a new agent joins

1. **Wrap it** as an MCP server (FastMCP template is the standard).
2. **Register it** in `mcp-harness/registry.json` with a human-written
   risk profile for each tool.
3. **Restart the harness.** Discovery is automatic — no harness, planner,
   or gate code changes. From that moment the new agent's every call is
   gated and audited like everyone else's.

Full design, roster status, and honest limits: `mcp-harness/ARCHITECTURE.md`.
