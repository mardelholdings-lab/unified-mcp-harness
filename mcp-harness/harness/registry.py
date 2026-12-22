"""Server registry — the harness's phone book and risk book in one file.

The registry (registry.json) names every MCP server the harness may
connect to and, for every tool, the risk profile the policy gate will
judge it by: cost, public, credentials, destructive, category.

That profile lives HERE, in a file a human wrote — never in the planner's
proposal and never in the server's self-description. This is the same rule
the Agent OS kernel enforces in-process ("risk metadata comes from the
tool registry, never from the model"), carried across the MCP boundary.

Fail closed: a tool a server advertises that has NO profile in the
registry is visible in the catalog but locked — the harness will not
execute it until a human registers its risk profile.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ToolProfile:
    name: str
    server: str
    cost_usd: float = 0.0
    public: bool = False
    uses_credentials: bool = False
    destructive: bool = False
    category: str = ""
    description: str = ""
    gate_tool: bool = False  # the gate's own tool (policy_check) — the referee, not a player

    @classmethod
    def from_dict(cls, server: str, name: str, data: dict) -> "ToolProfile":
        return cls(
            name=name, server=server,
            cost_usd=float(data.get("cost_usd", 0.0)),
            public=bool(data.get("public", False)),
            uses_credentials=bool(data.get("uses_credentials", False)),
            destructive=bool(data.get("destructive", False)),
            category=str(data.get("category", "")),
            description=str(data.get("description", "")),
            gate_tool=bool(data.get("gate_tool", False)),
        )


@dataclass
class ServerSpec:
    name: str
    transport: str = "stdio"
    command: list[str] = field(default_factory=list)
    role: str = "tools"  # "gate" for the policy-gate server, "tools" for the rest
    env: dict = field(default_factory=dict)
    tools: dict[str, ToolProfile] = field(default_factory=dict)


class Registry:
    def __init__(self, servers: list[ServerSpec], base_dir: Path):
        self.servers = servers
        self.base_dir = base_dir
        self._by_name = {s.name: s for s in servers}
        gates = [s for s in servers if s.role == "gate"]
        if len(gates) != 1:
            raise ValueError(
                f"registry must name exactly one gate server, found {len(gates)}")
        self.gate_server = gates[0]
        # Tool names must be unique across servers in this version — a bare
        # tool name in a proposal can only ever mean one thing.
        seen: dict[str, str] = {}
        for spec in servers:
            for tool_name in spec.tools:
                if tool_name in seen:
                    raise ValueError(
                        f"tool '{tool_name}' registered on both "
                        f"'{seen[tool_name]}' and '{spec.name}' — names must be unique")
                seen[tool_name] = spec.name

    # -- loading -----------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> "Registry":
        path = Path(path).resolve()
        data = json.loads(path.read_text())
        return cls.from_dict(data, base_dir=path.parent)

    @classmethod
    def from_dict(cls, data: dict, base_dir: str | Path) -> "Registry":
        base = Path(base_dir).resolve()
        servers = []
        for raw in data.get("servers", []):
            name = str(raw["name"])
            command = [str(part) for part in raw.get("command", [])]
            if command and command[0] in ("python", "python3"):
                command[0] = sys.executable
            # Relative path arguments resolve against the registry's folder,
            # so the config works from any cwd.
            command = [part if not _looks_like_relative_path(part)
                       else str((base / part).resolve()) for part in command]
            tools = {tool_name: ToolProfile.from_dict(name, tool_name, tool_data or {})
                     for tool_name, tool_data in (raw.get("tools") or {}).items()}
            servers.append(ServerSpec(
                name=name,
                transport=str(raw.get("transport", "stdio")),
                command=command,
                role=str(raw.get("role", "tools")),
                env={str(k): str(v) for k, v in (raw.get("env") or {}).items()},
                tools=tools))
        return cls(servers, base_dir=base)

    # -- lookups -------------------------------------------------------------
    def server(self, name: str) -> ServerSpec:
        return self._by_name[name]

    def profile(self, tool_name: str) -> ToolProfile | None:
        for spec in self.servers:
            if tool_name in spec.tools:
                return spec.tools[tool_name]
        return None

    def profiles(self) -> dict[str, ToolProfile]:
        out: dict[str, ToolProfile] = {}
        for spec in self.servers:
            out.update(spec.tools)
        return out


def _looks_like_relative_path(part: str) -> bool:
    return "/" in part and not part.startswith(("/", "-")) and "://" not in part
