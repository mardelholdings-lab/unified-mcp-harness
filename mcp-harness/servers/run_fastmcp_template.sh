#!/usr/bin/env bash
# Launch the FastMCP template server with the workspace fastmcp venv.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HOME/workspace/.venvs/fastmcp-env/bin/python" "$HERE/fastmcp_template.py"
