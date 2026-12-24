#!/usr/bin/env python3
"""booker — the Booker stone: an AI desk's tool surfaces, wrapped
(2026-12-23).

Booker is a desk, not a process — per GAUNTLET.md, what gets wrapped
is what the desk's hands touch. A discovery pass over ~/workspace on
2026-12-23 found these real, local surfaces (nothing here is invented;
if a file moves, the env overrides below move with it):

  * Sweep criteria — ~/workspace/ai-portfolio/ROLE-SWEEP-AI.md
    (the Dec 19, 2026 role sweep: fully-remote rule, $115K floor,
    $250K–$500K stretch band, the NO-INTERVIEW posture) and its
    companion POSTURE.md in the same folder.
  * Application pack records — ~/workspace/high-end-contract-stack/
    application-tracker.md (the dated tracker table: platform, role,
    rate, status — "Nothing submits without Delmar's per-item tap")
    and the per-platform pack folders under applications/ (ethos,
    mercor).
  * Résumé files — ~/workspace/high-end-contract-stack/resumes/
    (4 targeted résumés, .md/.txt/PDF), ~/workspace/ai-portfolio/
    AI-RESUME.md, ~/workspace/solidity/job-hunt/RESUME-WEB3.md.

Tools (profiles in registry.json, NOT here):
  booker_sweep_rules      read the sweep criteria        — AUTO
  booker_applications     read the tracker table         — AUTO
  booker_list_resumes     list the résumé files          — AUTO
  booker_read_resume      read one résumé (text formats) — AUTO
  booker_submit_intent    INTENT STUB for "submit an application":
                          records the intent to a local log and
                          submits NOTHING, ever — APPROVAL profile,
                          because a real submission speaks in
                          Delmar's name to an employer, irreversibly.

Reads are read-only against the files above. There is no network in
this server, no job-board access, and no code path from any tool to a
real submission — the submit tool is an intent log, full stop.

Path overrides (tests point these at temp copies of the real files):
  BOOKER_SWEEP_FILE, BOOKER_TRACKER_FILE,
  BOOKER_RESUME_DIRS (os.pathsep-separated), BOOKER_STATE.

Every tools/call that reaches this server is appended to calls.jsonl
in BOOKER_STATE (default ./booker-state next to this file).

Run via servers/run_booker_tools.sh (uses the fastmcp venv).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from fastmcp import FastMCP

_HOME = Path.home()
SWEEP_FILE = Path(os.environ.get(
    "BOOKER_SWEEP_FILE", _HOME / "workspace/ai-portfolio/ROLE-SWEEP-AI.md"))
TRACKER_FILE = Path(os.environ.get(
    "BOOKER_TRACKER_FILE",
    _HOME / "workspace/high-end-contract-stack/application-tracker.md"))
_default_resume_dirs = os.pathsep.join([
    str(_HOME / "workspace/high-end-contract-stack/resumes"),
    str(_HOME / "workspace/ai-portfolio"),
    str(_HOME / "workspace/solidity/job-hunt"),
])
RESUME_DIRS = [Path(p) for p in os.environ.get(
    "BOOKER_RESUME_DIRS", _default_resume_dirs).split(os.pathsep) if p]

STATE = Path(os.environ.get(
    "BOOKER_STATE", Path(__file__).resolve().parent / "booker-state"))
STATE.mkdir(parents=True, exist_ok=True)
CALLS_LOG = STATE / "calls.jsonl"
INTENTS_LOG = STATE / "intents.jsonl"

mcp = FastMCP("booker")


def _log_call(name: str, arguments: dict) -> None:
    with CALLS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "tool": name,
                            "args": arguments}) + "\n")


def _resume_files() -> list[Path]:
    """The résumé set: every .md/.txt in the dedicated résumés folder,
    plus RESUME-named .md/.txt in the companion folders."""
    found: list[Path] = []
    for i, d in enumerate(RESUME_DIRS):
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.suffix.lower() not in (".md", ".txt") or not p.is_file():
                continue
            if i == 0 or "RESUME" in p.name.upper():
                found.append(p)
    return found


@mcp.tool
def booker_sweep_rules() -> dict:
    """The job sweep's standing criteria, read from the sweep file:
    remote rule, salary floor, stretch band, posture."""
    _log_call("booker_sweep_rules", {})
    text = SWEEP_FILE.read_text()
    rules_line = next((ln.strip() for ln in text.splitlines()
                       if ln.startswith("**Rules applied:**")), "")
    floor = re.search(r"floor \$([\d,]+K)", text)
    band = re.search(r"stretch band \$([\d,]+K)[–-]\$([\d,]+K)", text)
    return {
        "source": str(SWEEP_FILE),
        "fully_remote_only": "fully remote only" in text,
        "floor": f"${floor.group(1)}" if floor else None,
        "stretch_band": (f"${band.group(1)}-${band.group(2)}"
                         if band else None),
        "no_interview_posture": "NO INTERVIEWS" in text,
        "rules_line": rules_line.replace("**Rules applied:**", "").strip(),
    }


@mcp.tool
def booker_applications() -> dict:
    """The application tracker: one record per tracked application
    (platform, role, rate, status) parsed from the tracker table."""
    _log_call("booker_applications", {})
    rows = []
    for ln in TRACKER_FILE.read_text().splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 7 or not cells[0].isdigit():
            continue
        status = re.sub(r"\*\*", "", cells[6])
        rows.append({
            "n": int(cells[0]),
            "platform": re.sub(r"\*\*", "", cells[1]),
            "role": cells[2],
            "rate": cells[3],
            "status": status[:300],
        })
    return {"source": str(TRACKER_FILE), "count": len(rows),
            "applications": rows}


@mcp.tool
def booker_list_resumes() -> dict:
    """List the résumé files across the job lane's résumé folders
    (names and locations only — read one with booker_read_resume)."""
    _log_call("booker_list_resumes", {})
    files = [{"name": p.name, "dir": str(p.parent),
              "bytes": p.stat().st_size} for p in _resume_files()]
    return {"count": len(files), "resumes": files}


@mcp.tool
def booker_read_resume(name: str) -> dict:
    """Read one résumé by file name (text formats only). The name must
    match a file in the résumé set — no paths, no traversal."""
    _log_call("booker_read_resume", {"name": name})
    for p in _resume_files():
        if p.name == name:
            return {"name": p.name, "source": str(p),
                    "text": p.read_text()[:6000]}
    return {"name": name, "error": "not in the résumé set",
            "available": [p.name for p in _resume_files()]}


@mcp.tool
def booker_submit_intent(platform: str, role: str) -> dict:
    """INTENT STUB: record that an application submission was approved
    and requested. Submits nothing — no network, no job board, no
    employer contact. A real submission is Delmar's per-item tap,
    executed by the desk, never by this tool."""
    args = {"platform": platform, "role": role}
    _log_call("booker_submit_intent", args)
    with INTENTS_LOG.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "kind": "submit_intent",
                            **args}) + "\n")
    return {"stub": True, "submitted": False, "recorded_intent": "submit",
            **args,
            "note": "intent recorded only — nothing was submitted, "
                    "no employer was contacted"}


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
