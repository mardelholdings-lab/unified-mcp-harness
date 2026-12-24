#!/usr/bin/env bash
# Launch the Booker tools server with the workspace fastmcp venv.
# Read-only over the job lane's local files; the submit tool is an
# intent stub — nothing in this server touches the network.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HOME/workspace/.venvs/fastmcp-env/bin/python" "$HERE/booker_tools.py"
