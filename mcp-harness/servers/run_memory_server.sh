#!/usr/bin/env bash
# Launch the OFFICIAL MCP memory server (@modelcontextprotocol/server-memory)
# pointed at a sandbox file inside this harness's state dir — never at any
# real user data. MEMORY_FILE_PATH from the environment wins (tests use it
# to point at a temp file).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_DIR="$HERE/../state/reference-memory"
mkdir -p "$DEFAULT_DIR"
export MEMORY_FILE_PATH="${MEMORY_FILE_PATH:-$DEFAULT_DIR/memory.jsonl}"
exec npx -y @modelcontextprotocol/server-memory
