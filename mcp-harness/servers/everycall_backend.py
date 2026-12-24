"""everycall_backend — the LOCAL MOCK backend behind the EveryCall shim.

This is layer (a) of the shim's backend, and it is the only layer that
runs today. It simulates EveryCall's action surfaces against local
state — no network, no Vapi, no credentials, no real customers:

  * a fake availability calendar: a fixed set of daily slots; a slot
    booked through the mock disappears from that date's availability;
  * an intents log (intents.jsonl): every booking and follow-up the
    mock "performs" is appended here, with the state dir's bookings
    kept in bookings.json. Nothing leaves this machine.

State dir: env EVERY_CALL_STATE (the shim sets it), default
./everycall-state next to the shim. Tests point it at a temp dir.

The live layer is a separate module — see everycall_live.py. Nothing in
this file knows it exists.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

# The fake shop's daily book. Deterministic on purpose: the tests (and
# anyone reading the demo) can reason about exactly what "open" means.
DAILY_SLOTS = ["09:00", "10:30", "13:00", "14:30", "16:00"]


class MockEveryCallBackend:
    """EveryCall's surfaces, faked locally and honestly."""

    name = "mock"

    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.bookings_file = self.state_dir / "bookings.json"
        self.intents_log = self.state_dir / "intents.jsonl"

    # -- state helpers ---------------------------------------------------
    def _bookings(self) -> list[dict]:
        if not self.bookings_file.exists():
            return []
        return json.loads(self.bookings_file.read_text())

    def _save_bookings(self, bookings: list[dict]) -> None:
        self.bookings_file.write_text(json.dumps(bookings, indent=2))

    def _log_intent(self, kind: str, payload: dict) -> None:
        with self.intents_log.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "kind": kind,
                                "backend": self.name, **payload}) + "\n")

    # -- the surfaces ------------------------------------------------------
    def availability(self, date: str) -> dict:
        booked = {b["time"] for b in self._bookings() if b["date"] == date}
        open_slots = [s for s in DAILY_SLOTS if s not in booked]
        return {"date": date, "backend": self.name,
                "open_slots": open_slots,
                "booked_slots": sorted(booked)}

    def book(self, customer: str, date: str, time_slot: str,
             service: str) -> dict:
        current = self.availability(date)
        if time_slot not in current["open_slots"]:
            return {"booked": False, "backend": self.name,
                    "reason": f"{time_slot} on {date} is not open",
                    "open_slots": current["open_slots"]}
        record = {"customer": customer, "date": date, "time": time_slot,
                  "service": service}
        bookings = self._bookings()
        bookings.append(record)
        self._save_bookings(bookings)
        self._log_intent("booking", record)
        return {"booked": True, "backend": self.name, **record,
                "note": "recorded in the LOCAL MOCK calendar only — "
                        "no real appointment exists"}

    def followup(self, customer: str, channel: str, message: str) -> dict:
        record = {"customer": customer, "channel": channel,
                  "message": message}
        self._log_intent("followup", record)
        return {"sent": False, "recorded": True, "backend": self.name,
                **record,
                "note": "follow-up intent recorded in the LOCAL MOCK log "
                        "only — nothing was sent to anyone"}


def default_state_dir() -> Path:
    return Path(os.environ.get(
        "EVERY_CALL_STATE",
        Path(__file__).resolve().parent / "everycall-state"))
