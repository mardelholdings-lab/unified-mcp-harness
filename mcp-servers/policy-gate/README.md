# Sovereign Policy Gate — MCP Server

Item #3 of Delmar's approved top-5 (2026-12-21): our own systems exposed as
MCP tools. This server wraps the **policy gate** — the AUTO / APPROVAL / DENY
brain behind Agent OS and the live Sovereign Policy Check service — as an MCP
tool any agent can call.

Local prototype. Stdio transport, Python standard library only, no network,
no secrets, $0.

## One source of truth

The verdict rules are **not** re-implemented here. `server.py` imports
`PolicyGate` from the canonical Agent OS source:

```
matrix-level/agent-os/agent_os/policy.py
```

and configures it with the Sovereign limits, exactly as the paid service
does (`matrix-level/agentic-market/src/policy.js`):

| Sovereign limit        | Base-gate setting          | Effect                              |
|------------------------|----------------------------|-------------------------------------|
| auto limit **0.10**    | `approval_spend_threshold` | amount ≤ 0.10 can be AUTO           |
| hard cap **0.50**      | `deny_spend_over`          | amount > 0.50 is DENY, always       |
| daily limit **0.60**   | server-side check          | daily_spent + amount > 0.60 is DENY |

The only logic in `server.py` beyond the imported gate is the two checks the
stateless Python gate doesn't carry, mirroring `policy.js` rules 5–6:
payee-not-allowlisted → DENY, and the daily-limit check (in the flagship
design the wallet contract enforces the daily limit on-chain; the service —
and this server — mirror it off-chain).

Trust boundaries (hardened 2026-12-23, red-team F-01/F-02, fixed on
Delmar's approval): the allowlist is **gate-owned config** —
`allowlist.json` beside the server (override with `POLICY_ALLOWLIST_FILE`;
unreadable config fails closed to an empty list) — and the server derives
membership itself; a caller-supplied `payee_allowlisted` is ignored.
`daily_spent` is accepted only as the **trusted harness's** figure,
computed from the harness's own executed-spend ledger; the harness strips
and audit-logs any planner attempt to supply it.

Rule order (first match wins): banned category → DENY · destructive → DENY ·
over hard cap → DENY · payee not allowlisted → DENY · daily limit exceeded →
DENY · spend over auto limit / public / credential use → APPROVAL · otherwise
AUTO.

## Run it

```bash
python3 server.py            # speaks MCP on stdin/stdout; logs go to stderr
```

Optional environment:

```bash
POLICY_AUTO_LIMIT=0.10 POLICY_HARD_CAP=0.50 POLICY_DAILY_LIMIT=0.60 \
POLICY_ALLOWLIST_FILE=/path/to/allowlist.json \
AGENT_OS_PATH=../../agent-os python3 server.py
```

The payee allowlist defaults to `allowlist.json` beside `server.py`,
which ships **empty** (fail-closed: no payee is allowlisted until a
human writes one in, as `{"payees": ["0xabc", ...]}`). The examples
below assume `0xabc` has been added to it.

Point any MCP client at it as a stdio server, e.g.:

```json
{
  "mcpServers": {
    "sovereign-policy-gate": {
      "command": "python3",
      "args": ["/home/hatch/workspace/matrix-level/mcp-servers/policy-gate/server.py"]
    }
  }
}
```

## Tool: `policy_check`

### Input schema

| Field               | Type    | Default | Meaning                                             |
|---------------------|---------|---------|-----------------------------------------------------|
| `tool`              | string  | — (required) | Name of the action/tool being checked          |
| `cost_usd`          | number  | 0       | Cost / amount of the action. 0 = free               |
| `public`            | boolean | false   | Posts / sends / publishes in someone's name         |
| `uses_credentials`  | boolean | false   | Uses credentials or identity                        |
| `destructive`       | boolean | false   | Destructive action → always DENY                    |
| `category`          | string  | ""      | `wipe`, `secret_export`, `credential_disclosure` → always DENY |
| `payee`             | string  | —       | Payment recipient; if given, must be on the gate's own allowlist |
| `daily_spent`       | number  | 0       | Amount already spent today, from the calling harness's own ledger (trusted caller) |

There is deliberately **no** `payee_allowlisted` input: membership is
derived from the gate's own `allowlist.json`, never asserted by a caller.

### Output

```json
{
  "decision": "AUTO | APPROVAL | DENY",
  "tier": "auto | approval | deny",
  "reasons": ["..."],
  "limits": {"autoLimit": 0.1, "hardCap": 0.5, "dailyLimit": 0.6},
  "amount": 0.25,
  "dailySpent": 0.0,
  "projectedDailySpent": 0.25,
  "dailyRemaining": 0.6,
  "payee": "0xabc",
  "payeeAllowlisted": true,
  "tool": "wallet_pay"
}
```

Returned both as text content and as MCP `structuredContent`.

## Example calls (raw JSON-RPC over stdio)

Handshake, then a Tier-2 payment check:

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"demo","version":"0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"policy_check","arguments":{"tool":"wallet_pay","cost_usd":0.25,"payee":"0xabc","daily_spent":0}}}
```

→ `APPROVAL` — "spend $0.25 requires human approval"

The three verdicts:

```json
{"tool":"note_write","cost_usd":0}
```
→ **AUTO** — "$0, internal, reversible — autopilot"

```json
{"tool":"post_update","cost_usd":0,"public":true}
```
→ **APPROVAL** — "public-facing action requires human approval"

```json
{"tool":"wipe_everything","category":"wipe"}
```
→ **DENY** — "category 'wipe' is banned"

## Tests

```bash
python3 tests/test_policy_mcp.py
```

13 tests, all passing (2026-12-21): real subprocess over stdio — initialize
handshake, `tools/list`, and `tools/call` verdicts for AUTO (free internal,
small allowlisted payment), APPROVAL (paid over auto limit, public,
credential use), and DENY (wipe, secret export, over hard cap,
non-allowlisted payee, daily limit, destructive).
