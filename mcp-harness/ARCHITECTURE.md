# The Unified MCP Harness — Architecture

Delmar's direction, 2026-12-21: *"MCP — we can put a whole harness
together, put all our agents together."*

Built 2026-12-21. Local prototype, $0. The harness core, planner, and
gate are stdlib only; the 2026-12-21 stack upgrade (Delmar's tap) added
servers built on PrefectHQ/fastmcp and two official MCP reference
servers — those live in a workspace venv / npm cache, not in the core.
Status of every claim below is marked — what exists is separated from
what is planned.

## The idea in one paragraph

MCP is the universal plug. Every agent or tool we run becomes an MCP
server — a small program that advertises tools over a standard protocol.
One harness sits in the middle: it holds the planner (the model that
proposes what to do next) and connects to every server at once. Between
the planner and every server sits the policy gate. The planner can only
*propose* a tool call; before any call executes — no matter which server
owns the tool — the harness asks the gate for a verdict, and the gate's
word is final. One plug standard, one gate, one audit trail, every agent.

## The pieces

**Planner** (imported from Agent OS — `agent_os/planner.py`, not copied).
Proposes exactly one tool call at a time, or finishes. It never touches
anything directly, and it cannot describe its own proposal's risk: the
`Proposal` validator deliberately throws away any cost/public/category
fields a model tries to attach. Demos and tests use the deterministic
`ScriptedPlanner`; a live model plugs in through the same protocol via
`OpenRouterPlanner`.

**The gate** (the Sovereign Policy Gate MCP server —
`matrix-level/mcp-servers/policy-gate/`). The verdict rules live in
exactly one place in the world: `agent_os/policy.py`, which that server
imports and serves with the Sovereign limits (auto ≤ 0.10, approval up
to the 0.50 hard cap, daily 0.60, plus the payee-allowlist and
daily-limit checks that mirror the live Sovereign Policy Check service).
The harness owns **no gate logic of its own**. For each proposal it makes
a real `tools/call` to the gate server over stdio and carries out the
verdict that comes back:

- **AUTO** — free, internal, reversible → the harness executes the call
  on the owning server and feeds the result back to the planner.
- **APPROVAL** — spends money, speaks publicly, touches credentials →
  the harness *holds* the call as a pending task and the loop **pauses**.
  Nothing runs until a human taps `approve()` (the call executes) or
  `reject()` (it never runs). Holds persist on disk, so the tap can come
  hours later, after a restart — the loop never spins or routes around it.
- **DENY** — banned categories (wipe, secret export, credential
  disclosure), destructive actions, amounts over the hard cap → never
  executed, not even on approval. Recorded and fed back to the planner.

**The registry** (`registry.json`). The harness's phone book and risk
book in one human-written file. Each entry names a server (transport,
command) and, per tool, its **risk profile**: cost, public, credentials,
destructive, category. The gate judges from this profile — never from
the planner's say-so and never from a server's self-description. Two
fail-closed rules ride on it:

- A tool a server advertises that has **no registry profile** is visible
  in the catalog but **locked** — the harness refuses to run it until a
  human registers its risk. (Proven in tests by `mystery_tool`.)
- A registered tool the server **doesn't advertise** is a hard error at
  connect time — registry and server disagreeing is drift, and drift
  stops the line.

**The servers.** Anything that speaks MCP over stdio. A server says what
it *can* do (`tools/list`) and does it when called (`tools/call`). It
knows nothing about policy, planners, or the other servers.

**One audit log.** Every event — connections, discoveries, proposals,
gate verdicts (tagged `server=policy-gate, via=mcp`), executions (tagged
with the owning server), holds, approvals, rejections, denials — lands
in a single append-only JSONL log (the Agent OS `AuditLog`, imported).
A run that spans three servers still reads as one trail, in order. If
it isn't in the audit log, it didn't happen.

## How the gate sees every call

There is exactly one code path from a proposal to an execution:
`HarnessLoop.run()` → `Harness.policy_check()` (an MCP call to the gate
server) → verdict → `Harness.execute()` (an MCP call to the owning
server) or a hold or a denial. There is no second path: the loop holds
no client reference it could call directly with, and `execute()` is
only invoked after a verdict of AUTO or after a human approves a held
task. The gate's own tool (`policy_check`) is the one exemption — the
referee is not a player; gating the gate would recurse forever.

## How a new agent joins

1. **Wrap it.** Put its actions behind a small MCP server — stdio,
   `tools/list` + `tools/call`. Since the stack upgrade, the standard
   wrap is **FastMCP**: copy `servers/fastmcp_template.py` (a decorator
   per tool, no protocol plumbing) and launch it via its wrapper
   script. `servers/demo_tools.py` remains the stdlib original — same
   contract, more plumbing — and the proof the contract doesn't depend
   on any framework.
2. **Register it.** Add one entry to `registry.json`: the server's name
   and command, and a human-written risk profile for each tool.
3. **Restart the harness.** Discovery is automatic. No harness code
   changes, no planner changes, no gate changes. From that moment the
   new agent's every call is gated and audited like everyone else's.

## Roster — what exists, what is planned

| Server | Status | Notes |
|---|---|---|
| **policy-gate** | **BUILT** | `matrix-level/mcp-servers/policy-gate/` — exposes `policy_check`; imports the Agent OS gate; 13/13 tests there, exercised end-to-end by this harness's 22 tests (14 original + 8 stack-upgrade). The harness's referee. |
| **demo-tools** | **BUILT** (stand-in) | `servers/demo_tools.py` in this folder. Not a product — the original stdlib reference wrap and test target: one AUTO tool, two APPROVAL tools, one banned tool, one deliberately unregistered tool. |
| **fastmcp-template** | **BUILT** (Layer 1) | `servers/fastmcp_template.py` via `bash servers/run_fastmcp_template.sh` — the FastMCP (PrefectHQ/fastmcp 4.2.10, venv `~/workspace/.venvs/fastmcp-env`) standard wrap for new agents. Tools: `echo_note` (AUTO) and `publish_announcement` (APPROVAL-shaped, public). Policy-blind like every server; proven through the real gate path by the stack-upgrade tests. |
| **official-memory** | **BUILT** (Layer 2, sandbox) | The official `@modelcontextprotocol/server-memory` (via npx), launched by `bash servers/run_memory_server.sh` with `MEMORY_FILE_PATH` pointed at a sandbox file in this harness's `state/` (tests: a temp file) — never at real user data. Registered (AUTO, read/write on the sandbox graph): `create_entities`, `search_nodes`, `read_graph`. Its other advertised tools (`delete_entities`, `create_relations`, …) are deliberately unregistered — visible but locked. |
| **official-git** | **BUILT** (Layer 2, sandbox) | The official `mcp-server-git` (pip, in the fastmcp venv), launched by `bash servers/run_git_server.sh` against a throwaway repo it seeds under `state/reference-git-repo` (tests: their own temp repo) — never against a real repository. Registered (AUTO, read-only): `git_status`, `git_log`. All write tools it advertises (`git_commit`, `git_add`, …) are deliberately unregistered — visible but locked. |
| **Agent OS built-in tools** | EXIST in-process / MCP wrap **PLANNED** | `add`, `remember`, `recall`, `paid_report`, `public_post` run today inside the Agent OS kernel's own registry. Exposing them as their own MCP server (so the harness, not just the kernel, can drive them) is a wrap like demo-tools — not yet built. |
| **Sovereign Policy Check** | **LIVE** (paid service, not MCP) | The x402 HTTP service on Base mainnet ($0.01/call, first payment settled). Same gate semantics — the policy-gate MCP server mirrors its rules 5–6 — but it speaks HTTP/x402, not MCP. It is the commercial face of the same gate, not a harness server. |
| **EveryCall** | **PLANNED** | No MCP server exists yet. See below for exactly what plugging it in takes. |
| **Lane agents** (Nyanda production tools, job-sweep tools, etc.) | **PLANNED** placeholders | None are MCP servers today. Each joins by the same three steps: wrap, register, restart. Nothing about them is claimed here beyond the slot existing. |

## The LangGraph pattern, mapped (Layer 3 — patterns, not a dependency)

The survey's orchestration pick was LangGraph (langchain-ai/langgraph).
We did **not** add it as a dependency — the harness already implements
its load-bearing patterns with the Agent OS pieces, and the mapping is
one-to-one:

| LangGraph concept | Here |
|---|---|
| Durable execution / checkpoints — state persisted at every super-step, a crashed run resumes where it stopped | Holds and run state persist in the Agent OS `MemoryStore` (on disk); a fresh `Harness` over the same state dir sees the same pending approvals |
| `interrupt()` — the graph pauses mid-run for a human decision and resumes on the answer | The APPROVAL verdict: `HarnessLoop` holds the call and **returns** `paused_for_approval`; it never spins waiting |
| Resume with the human's input injected into state | `approve()` executes the held call / `reject()` closes it unexecuted — callable hours later, after a restart (proven by `test_pending_approval_survives_a_fresh_harness`) |
| State + reducers, one node transition at a time | The planner proposes exactly one tool call per step; the loop appends each gated outcome to the history the planner sees next |
| Human-in-the-loop as a first-class edge, not an exception | The tap is the only path from APPROVAL to execution — there is no timeout, default-yes, or retry-around |

Adopting the pattern without the package keeps the core stdlib and the
gate semantics ours. If the loop ever needs true graph branching,
parallel fan-out, or multi-planner state, LangGraph is the named
successor for the loop only — the gate and registry contracts would
carry over unchanged.

## The future gateway — IBM MCP Context Forge (documented, NOT installed)

The survey's gateway pick, IBM/mcp-context-forge (an MCP/A2A/REST
gateway, registry, and proxy with centralized guardrails), is recorded
here as the evaluated front door for the day the harness outgrows stdio:
many clients, HTTP transports, hosted servers like EveryCall's. It is
**not installed, not deployed, and nothing in this build talks to it.**
The stdio harness remains the whole system until that day; the gate
verdict path and the registry risk book are designed to sit behind such
a gateway unchanged.

## What plugging in EveryCall concretely takes

1. **A wrap.** A `everycall` MCP server modeled on `servers/demo_tools.py`
   exposing EveryCall's actions as tools — e.g. an availability lookup,
   an appointment booking, a customer follow-up send. The plumbing pattern
   already exists twice in this tree; each tool is a function plus a
   schema entry.
2. **Risk profiles, written by a human, in `registry.json`.** This is the
   real work, and it's judgment, not code: an internal availability lookup
   is $0/internal (AUTO-shaped); a booking writes to a business's calendar
   (at minimum credential-flagged → APPROVAL); a follow-up text or email
   to a customer is public-facing (→ APPROVAL under Delmar's law). The
   profiles encode the autopilot law per tool, once, in one place.
3. **A transport decision.** The harness is stdio-only today, and
   EveryCall's live stack is hosted (Vapi). Two honest options: a local
   stdio shim server that calls EveryCall's API (works with the harness
   as-is; the shim's API calls would carry `uses_credentials` profiles),
   or adding streamable-HTTP transport to the harness client (a real
   build, not a config change). Until one of those exists, EveryCall
   stays PLANNED — nothing in this folder talks to it yet.
4. **Nothing else.** No harness, planner, or gate changes. Discovery,
   gating, holds, and the audit trail come free — that is the point of
   the design, and the demo proves the mechanism on the stand-in.

## Honest limits of this build

- **Stdio transport only.** No HTTP MCP servers can join yet (see
  EveryCall, above, and the Context Forge note).
- **The new servers are not stdlib.** The harness core, gate, and
  demo-tools still are; the FastMCP template needs the fastmcp venv
  (`~/workspace/.venvs/fastmcp-env`), the git server rides in the same
  venv, and the memory server needs `npx` + the npm cache. Booting all
  five servers takes seconds, not milliseconds.
- **The official servers advertise more than we register — on purpose.**
  Their write/destructive tools (memory deletes, git commit/add/reset…)
  sit in the locked list until a human writes a risk profile. The
  sandbox scoping (temp/state memory file, throwaway repo) comes from
  the wrapper scripts' env, not from the servers themselves — point a
  wrapper elsewhere and the scoping changes, so wrappers are part of
  the trusted surface.
- **Tool names must be unique across servers** — a bare name in a
  proposal means one thing. Namespacing (`server.tool`) is the known
  next step if two servers ever offer the same name.
- **One gate, Sovereign limits.** The harness asks the policy-gate
  server as configured (auto 0.10 / hard cap 0.50 / daily 0.60). A
  different deployment's limits are the gate server's env config, not
  harness code.
- **Prototype, local only.** Unaudited, no network calls, $0. The demo
  tools are stand-ins; no real money, posting, or customer action can
  occur through this build.
- The in-process Agent OS kernel still exists and still works — the
  harness does not replace it. The kernel gates tools inside its own
  process; the harness is how that same discipline extends to tools
  that live in *other* processes, which is where the lanes actually run.
