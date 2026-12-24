#!/usr/bin/env bash
# Launch the EveryCall shim server with the workspace fastmcp venv.
# Backend stays the LOCAL MOCK unless EVERY_CALL_BACKEND=live is set —
# and live raises NotImplementedError until Delmar's credential tap
# wires everycall_live.py. No credentials are read by this launcher.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HOME/workspace/.venvs/fastmcp-env/bin/python" "$HERE/everycall_shim.py"
