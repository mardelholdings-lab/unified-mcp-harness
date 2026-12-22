"""Unified MCP harness — Agent OS planner + policy gate over MCP servers.

Importing this package makes the canonical Agent OS importable
(matrix-level/agent-os), the same convention the policy-gate MCP server
uses: AGENT_OS_PATH env override, default ../../agent-os from here.
The gate, the planner, the audit log and the memory store are IMPORTED
from agent-os — never copied. This package adds only the MCP client,
the server registry, and the orchestration loop that joins them.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_DEFAULT_AGENT_OS = Path(__file__).resolve().parents[2] / "agent-os"
_AGENT_OS_PATH = Path(os.environ.get("AGENT_OS_PATH", _DEFAULT_AGENT_OS))
if str(_AGENT_OS_PATH) not in sys.path:
    sys.path.insert(0, str(_AGENT_OS_PATH))

from .registry import Registry, ServerSpec, ToolProfile  # noqa: E402
from .harness import Harness, HarnessLoop  # noqa: E402

__all__ = ["Registry", "ServerSpec", "ToolProfile", "Harness", "HarnessLoop"]
