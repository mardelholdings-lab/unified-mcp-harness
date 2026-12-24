"""everycall_live — the LIVE adapter for the EveryCall shim. A STUB.

Layer (b) of the shim's backend, kept in its own module on purpose:
the day this stone goes live, this is the only file that changes. The
mock backend (everycall_backend.py) and the MCP surface
(everycall_shim.py) stay exactly as they are — same tools, same
registry profiles, same gate. That separation is the whole point of
the shim pattern: the glove is proven against the mock, and going live
is an adapter swap behind an unchanged, already-gated surface.

TODAY: every method raises NotImplementedError. There are no API
calls in this file, no credential reads, no network imports — by
design, not by omission.

WHAT WIRING IT LIVE REQUIRES DELMAR'S TAP (his credentials, his call):
  1. Delmar's explicit go — the credential tap. Nothing below happens
     on a planner's, a desk's, or this file's own initiative.
  2. EveryCall/Vapi credentials supplied by Delmar and placed in the
     environment the launcher reads (e.g. EVERYCALL_API_KEY /
     VAPI_API_KEY via the Secure Vault flow) — never in this repo,
     never in registry.json, never in a test fixture.
  3. A decision on the real surfaces: which client business's calendar
     the booking tool writes to, which number/channel follow-ups send
     from, and the per-client availability source of truth.
  4. Only then: implement the three methods below against the real
     API, keeping the return shapes identical to the mock's, and
     re-run the harness test suite unchanged — the gate proofs must
     pass against the live adapter exactly as they pass against the
     mock (APPROVAL tools still pause; the tap is still the only path).

Until all four are true, selecting backend=live fails loudly at the
first call instead of silently doing anything.
"""
from __future__ import annotations

from pathlib import Path

_NOT_LIVE = (
    "EveryCall live adapter is not wired. The shim runs on the local "
    "mock backend only; going live needs Delmar's credential tap "
    "(see everycall_live.py docstring)."
)


class LiveEveryCallAdapter:
    """Same surface as MockEveryCallBackend. Nothing here runs today."""

    name = "live"

    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)

    def availability(self, date: str) -> dict:
        raise NotImplementedError(_NOT_LIVE)

    def book(self, customer: str, date: str, time_slot: str,
             service: str) -> dict:
        raise NotImplementedError(_NOT_LIVE)

    def followup(self, customer: str, channel: str, message: str) -> dict:
        raise NotImplementedError(_NOT_LIVE)
