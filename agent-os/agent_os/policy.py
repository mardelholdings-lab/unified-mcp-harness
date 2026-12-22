"""Policy gate — Delmar's autopilot law, encoded.

Tiers:
  AUTO     -> run immediately, report after. ($0 / free, internal, reversible)
  APPROVAL -> do NOT run. Queue for a human tap. (spend > $0, public-facing,
              uses credentials / identity, legally binding)
  DENY     -> never run, even on approval in this prototype. (banned actions:
              destructive wipe, exfiltrating secrets)
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field


class Tier(enum.Enum):
    AUTO = "auto"
    APPROVAL = "approval"
    DENY = "deny"


@dataclass
class Decision:
    tier: Tier
    reason: str


@dataclass
class ActionRequest:
    tool: str
    args: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    public: bool = False          # posts / sends / publishes in someone's name
    uses_credentials: bool = False
    destructive: bool = False
    category: str = ""            # e.g. "wipe", "secret_export"


BANNED_CATEGORIES = {"wipe", "secret_export", "credential_disclosure"}


class PolicyGate:
    """Pure, deterministic policy. No side effects — easy to test and audit."""

    def __init__(self, approval_spend_threshold: float = 0.0,
                 deny_spend_over: float | None = None):
        self.approval_spend_threshold = approval_spend_threshold
        self.deny_spend_over = deny_spend_over

    def evaluate(self, req: ActionRequest) -> Decision:
        if req.category in BANNED_CATEGORIES:
            return Decision(Tier.DENY, f"category '{req.category}' is banned")
        if req.destructive:
            return Decision(Tier.DENY, "destructive actions are denied in this prototype")
        if self.deny_spend_over is not None and req.cost_usd > self.deny_spend_over:
            return Decision(Tier.DENY, f"cost ${req.cost_usd:.2f} exceeds hard cap ${self.deny_spend_over:.2f}")
        if req.cost_usd > self.approval_spend_threshold:
            return Decision(Tier.APPROVAL, f"spend ${req.cost_usd:.2f} requires human approval")
        if req.public:
            return Decision(Tier.APPROVAL, "public-facing action requires human approval")
        if req.uses_credentials:
            return Decision(Tier.APPROVAL, "credential / identity use requires human approval")
        return Decision(Tier.AUTO, "$0, internal, reversible — autopilot")
