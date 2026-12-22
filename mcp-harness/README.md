# Unified MCP Harness

One planner, one policy gate, every agent on one plug. The Agent OS
planner proposes tool calls; each proposal is judged by the Sovereign
Policy Gate over a real MCP call; AUTO executes on the owning MCP
server, APPROVAL pauses for a human tap, DENY never runs. One audit
log spans all servers.

Design, roster, and honest limits: [ARCHITECTURE.md](ARCHITECTURE.md).

## Run it

```bash
python3 demo.py                       # end-to-end gauntlet (gate + demo-tools)
python3 tests/test_harness.py         # 14 tests — the original gate proofs
python3 tests/test_stack_upgrade.py   # 8 tests — FastMCP + official servers
```

State lands in `./state/` (audit log, pending approvals, demo notes,
the sandbox memory file, the throwaway git repo) — delete it to rerun
clean. $0, local only; the only network use is one-time package
installs (below).

Prerequisites for the full registry: the harness core, gate, and
demo-tools are stdlib only, but the stack-upgrade servers need
`~/workspace/.venvs/fastmcp-env` (FastMCP + mcp-server-git, via pip)
and `npx` (the official memory server, via npm). The wrapper scripts
in `servers/` carry those paths; the tests fail honestly at connect
time if the installs are missing.

## Layout

- `registry.json` — servers + human-written risk profiles (the risk book)
- `harness/` — `mcp_client.py` (stdio JSON-RPC plumbing), `registry.py`
  (config + fail-closed catalog), `harness.py` (`Harness` + `HarnessLoop`)
- `servers/demo_tools.py` — the original stdlib reference wrap
- `servers/fastmcp_template.py` — the FastMCP standard wrap for new
  agents (Layer 1), launched via `bash servers/run_fastmcp_template.sh`
- `servers/run_memory_server.sh` / `servers/run_git_server.sh` — the
  official reference servers (Layer 2), sandbox-scoped to `state/`.
  All wrapper scripts are invoked through `bash` (see `registry.json`),
  so a fresh clone runs without needing exec bits on the scripts.
- The gate and the planner are **imported** from `../agent-os` and
  `../mcp-servers/policy-gate` — never copied. One source of truth each.
