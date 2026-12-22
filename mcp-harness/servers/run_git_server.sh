#!/usr/bin/env bash
# Launch the OFFICIAL MCP git server (mcp-server-git, in the fastmcp venv)
# against a THROWAWAY local repo created on first run under this harness's
# state dir — never against a real repository. MCP_GIT_REPO from the
# environment wins (tests use it to point at their own temp repo).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${MCP_GIT_REPO:-$HERE/../state/reference-git-repo}"
mkdir -p "$REPO"
if [ ! -d "$REPO/.git" ]; then
  git init -q "$REPO"
  git -C "$REPO" config user.email "harness@example.invalid"
  git -C "$REPO" config user.name "mcp-harness"
  echo "# throwaway repo for the official git MCP server" > "$REPO/README.txt"
  git -C "$REPO" add .
  git -C "$REPO" commit -qm "seed commit (throwaway)"
fi
exec "$HOME/workspace/.venvs/fastmcp-env/bin/python" -m mcp_server_git --repository "$REPO"
