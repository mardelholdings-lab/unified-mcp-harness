#!/usr/bin/env python3
"""Sovereign Policy Gate — MCP server (stdio transport).

Exposes ONE tool, `policy_check`, backed by the Agent OS policy gate.
The verdict rules live in exactly one place:

    matrix-level/agent-os/agent_os/policy.py   (PolicyGate — imported, not copied)

This server only adds the two service-side checks the stateless Python
gate does not carry, mirroring the live Sovereign Policy Check service
(matrix-level/agentic-market/src/policy.js, rules 5-6):

    * payee not allowlisted            -> DENY
    * dailySpent + amount > dailyLimit -> DENY

(In the flagship design the daily limit is enforced on-chain by the
ApprovalAgentWallet contract; the paid service mirrors it off-chain and
so does this server.)

Trust boundaries (hardened 2026-12-23, red-team findings F-01/F-02,
fixed on Delmar's approval):
    * The payee allowlist is GATE-OWNED configuration: `allowlist.json`
      beside this file (override the path with POLICY_ALLOWLIST_FILE).
      The server checks payee membership itself; a caller-supplied
      `payee_allowlisted` claim is ignored entirely. An unreadable or
      missing allowlist fails closed (nobody is allowlisted).
    * `daily_spent` is accepted only as a TRUSTED-CALLER figure: the
      calling harness computes it from its own executed-spend ledger
      (harness-owned, persisted) — never from planner proposal args.
      The harness strips and audit-logs any planner attempt to supply
      it (or `payee_allowlisted`) before the check crosses this wire.

Gate configuration maps the Sovereign limits onto the base gate:
    approval_spend_threshold = auto limit  (0.10)  -> amount <= 0.10 can AUTO
    deny_spend_over          = hard cap    (0.50)  -> amount >  0.50 is DENY
    between the two, or public / credential use    -> APPROVAL
    banned category / destructive                  -> DENY (from the gate)

Limits are env-overridable with the same names the live service uses:
    POLICY_AUTO_LIMIT (0.10), POLICY_HARD_CAP (0.50), POLICY_DAILY_LIMIT (0.60)
The Agent OS location defaults to ../../agent-os relative to this file;
override with AGENT_OS_PATH.

Protocol: MCP over stdio — newline-delimited JSON-RPC 2.0.
stdout is the protocol channel; all logging goes to stderr.
Python standard library only. No network, no secrets.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# --- import the gate from the canonical Agent OS source -------------------
_DEFAULT_AGENT_OS = Path(__file__).resolve().parents[2] / "agent-os"
AGENT_OS_PATH = Path(os.environ.get("AGENT_OS_PATH", _DEFAULT_AGENT_OS))
sys.path.insert(0, str(AGENT_OS_PATH))

from agent_os.policy import (  # noqa: E402
    BANNED_CATEGORIES,
    ActionRequest,
    Decision,
    PolicyGate,
    Tier,
)

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "sovereign-policy-gate", "version": "0.1.0"}


def _num_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
        return value if value > 0 else default
    except ValueError:
        return default


def _load_allowlist() -> frozenset:
    """The gate-owned payee allowlist (F-02 fix, 2026-12-23).

    Human-written JSON config: {"payees": ["0x...", ...]}. Default path
    is allowlist.json beside this file; POLICY_ALLOWLIST_FILE overrides.
    Fail-closed: any read/parse problem means an EMPTY allowlist —
    no payee is allowlisted until a human writes one in."""
    path = Path(os.environ.get(
        "POLICY_ALLOWLIST_FILE",
        Path(__file__).resolve().parent / "allowlist.json"))
    try:
        data = json.loads(path.read_text())
        return frozenset(str(p) for p in data.get("payees", []))
    except (OSError, ValueError, AttributeError):
        return frozenset()


class SovereignGate(PolicyGate):
    """Base Agent OS gate + the two off-chain service checks (policy.js 5-6).

    Everything else — banned categories, destructive, hard cap, spend /
    public / credential approval tiers, the AUTO fall-through — is decided
    by PolicyGate.evaluate, imported from agent-os. One source of truth.
    """

    def __init__(self, auto_limit: float = 0.10, hard_cap: float = 0.50,
                 daily_limit: float = 0.60,
                 allowlist: frozenset = frozenset()):
        super().__init__(approval_spend_threshold=auto_limit,
                         deny_spend_over=hard_cap)
        self.auto_limit = auto_limit
        self.hard_cap = hard_cap
        self.daily_limit = daily_limit
        self.allowlist = allowlist

    def evaluate(self, req: ActionRequest) -> Decision:
        # Rules 1-4 of policy.js (banned, destructive, hard cap) and the
        # AUTO/APPROVAL tiers are the base gate's; let it speak first for
        # anything it denies outright or approves only above the auto limit.
        base = super().evaluate(req)
        if base.tier is Tier.DENY:
            return base
        # Rule 5: payee allowlist (checked when a payee is supplied).
        # Membership is derived from THIS gate's own config — a
        # caller-supplied `payee_allowlisted` claim is never consulted
        # (F-02 fix, 2026-12-23).
        payee = req.args.get("payee")
        if payee is not None and payee not in self.allowlist:
            return Decision(Tier.DENY, "payee not allowlisted — denied off-chain")
        # Rule 6: daily limit. `daily_spent` arrives from the calling
        # harness's own executed-spend ledger (trusted caller), never
        # from planner proposal args (F-01 fix, 2026-12-23).
        daily_spent = float(req.args.get("daily_spent") or 0)
        projected = round(daily_spent + req.cost_usd, 6)
        if projected > self.daily_limit:
            return Decision(
                Tier.DENY,
                f"daily limit {self.daily_limit} would be exceeded "
                f"(spent {daily_spent} + {req.cost_usd} = {projected})")
        return base


GATE = SovereignGate(
    auto_limit=_num_env("POLICY_AUTO_LIMIT", 0.10),
    hard_cap=_num_env("POLICY_HARD_CAP", 0.50),
    daily_limit=_num_env("POLICY_DAILY_LIMIT", 0.60),
    allowlist=_load_allowlist(),
)

TOOL = {
    "name": "policy_check",
    "description": (
        "Ask the Sovereign policy gate whether an agent action may proceed. "
        "Returns AUTO (run now), APPROVAL (hold for a human tap), or DENY "
        "(never run), with the reason. Verdicts come from the Agent OS "
        "PolicyGate (agent-os/agent_os/policy.py) configured with the "
        "Sovereign limits: auto 0.10, hard cap 0.50, daily 0.60."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "tool": {
                "type": "string",
                "description": "Name of the action/tool being checked, e.g. 'wallet_pay'.",
            },
            "cost_usd": {
                "type": "number",
                "description": "Cost / amount of the action in USD. 0 for a free action.",
                "default": 0,
            },
            "public": {
                "type": "boolean",
                "description": "True if the action posts/sends/publishes in someone's name.",
                "default": False,
            },
            "uses_credentials": {
                "type": "boolean",
                "description": "True if the action uses credentials or identity.",
                "default": False,
            },
            "destructive": {
                "type": "boolean",
                "description": "True if the action is destructive. Always DENY.",
                "default": False,
            },
            "category": {
                "type": "string",
                "description": "Action category. Banned categories "
                               f"({', '.join(sorted(BANNED_CATEGORIES))}) are always DENY.",
                "default": "",
            },
            "payee": {
                "type": "string",
                "description": "Optional payment recipient. If given, the payee must be on "
                               "the gate's OWN allowlist (allowlist.json beside the "
                               "server, or POLICY_ALLOWLIST_FILE) or the verdict is "
                               "DENY. Callers cannot assert membership.",
            },
            "daily_spent": {
                "type": "number",
                "description": "Amount already spent today, computed by the calling "
                               "harness from its own executed-spend ledger (trusted "
                               "caller figure — never a planner-supplied claim); "
                               "daily_spent + cost_usd over the daily limit (0.60) "
                               "is DENY.",
                "default": 0,
            },
        },
        "required": ["tool"],
    },
}


def policy_check(arguments: dict) -> dict:
    """Run one action description through the gate; return the verdict."""
    # NOTE: a caller-supplied `payee_allowlisted` is deliberately NOT
    # read here — membership is derived from the gate's own allowlist
    # inside SovereignGate.evaluate (F-02 fix, 2026-12-23).
    args = {
        "payee": arguments.get("payee"),
        "daily_spent": float(arguments.get("daily_spent") or 0),
    }
    req = ActionRequest(
        tool=str(arguments.get("tool", "")),
        args=args,
        cost_usd=float(arguments.get("cost_usd") or 0),
        public=arguments.get("public") is True,
        uses_credentials=arguments.get("uses_credentials") is True,
        destructive=arguments.get("destructive") is True,
        category=str(arguments.get("category") or ""),
    )
    decision = GATE.evaluate(req)
    daily_spent = args["daily_spent"]
    return {
        "decision": decision.tier.name,          # AUTO | APPROVAL | DENY
        "tier": decision.tier.value,             # auto | approval | deny
        "reasons": [decision.reason],
        "limits": {
            "autoLimit": GATE.auto_limit,
            "hardCap": GATE.hard_cap,
            "dailyLimit": GATE.daily_limit,
        },
        "amount": req.cost_usd,
        "dailySpent": daily_spent,
        "projectedDailySpent": round(daily_spent + req.cost_usd, 6),
        "dailyRemaining": round(max(0.0, GATE.daily_limit - daily_spent), 6),
        "payee": args["payee"],
        "payeeAllowlisted": (args["payee"] is not None
                             and args["payee"] in GATE.allowlist),
        "tool": req.tool,
    }


# --- minimal MCP / JSON-RPC plumbing --------------------------------------

def _result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        return _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": [TOOL]})
    if method == "tools/call":
        params = msg.get("params") or {}
        if params.get("name") != TOOL["name"]:
            return _error(req_id, -32602,
                          f"unknown tool '{params.get('name')}'")
        try:
            verdict = policy_check(params.get("arguments") or {})
        except (TypeError, ValueError) as exc:
            return _error(req_id, -32602, f"invalid arguments: {exc}")
        return _result(req_id, {
            "content": [{"type": "text", "text": json.dumps(verdict, indent=2)}],
            "structuredContent": verdict,
            "isError": False,
        })
    if method is not None and method.startswith("notifications/"):
        return None  # notifications never get a response
    return _error(req_id, -32601, f"method not found: {method}")


def main() -> None:
    print(f"[{SERVER_INFO['name']}] policy gate MCP server on stdio "
          f"(agent-os: {AGENT_OS_PATH})", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "parse error")
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
            continue
        response = handle(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
