#!/usr/bin/env bash
# Start cache-helper inside the wall.
set -euo pipefail
cd "$(dirname "$0")"
root="$(pwd -P)"

# 1. Copilot settings for this project only. Your settings in ~/.copilot are
#    not read or changed. The first start asks you to sign in and to trust this
#    folder: the hooks only run in a trusted folder.
export COPILOT_HOME="$HOME/.copilot-cache-helper"
mkdir -p "$COPILOT_HOME" runs

# Copilot needs every writable path to exist.
touch docs/optimization-report.md

# uv needs a writable cache. The sandbox allows the temporary folder.
export UV_CACHE_DIR="${TMPDIR:-/tmp}/cache-helper-uv"
export UV_OFFLINE=1

# 2. The wall. It is written again at every start, so it cannot drift.
#    The whole project is Read-Only, except the paths the agent works on.
#    Because the project folder itself is Read-Only, data/ and runs/ cannot be
#    renamed to get around the denied paths inside them.
python3 - "$root" "$HOME" "$COPILOT_HOME/settings.json" <<'PY'
import json
import sys
from pathlib import Path

root, home, target = map(Path, sys.argv[1:])
settings = json.loads(target.read_text()) if target.exists() else {}
settings["sandbox"] = {
    "enabled": True,
    "allowBypass": False,
    "addCurrentWorkingDirectory": False,
    "allowDevToolAccess": True,
    "sandboxMcpServers": True,
    "sandboxLspServers": True,
    "sandboxExtensions": True,
    "auth": {"git": False, "gh": False},
    "userPolicy": {
        "filesystem": {
            # ~/.local/share/uv lets Python start.
            "readonlyPaths": [str(root), str(home / ".local/share/uv")],
            "readwritePaths": [str(root / path) for path in (
                "runs",
                "src/policies/candidate.py",
                "configs/candidate.yaml",
                "configs/diagnostics.yaml",
                "docs/optimization-report.md",
            )],
            "deniedPaths": [
                str(root / "data/validation"),
                str(root / "data/test"),
                str(root / "runs/grid_search"),
                str(home / "Downloads"),
            ],
        },
        "network": {"allowOutbound": False, "allowLocalNetwork": False},
        "seatbelt": {"keychainAccess": False},
    },
}
target.write_text(json.dumps(settings, indent=2) + "\n")
PY

# 3. The same limits for Copilot's own file tools, which run outside the wall.
#    A deny rule wins over every allow rule.
rules=(--deny-tool='url')
for path in data/validation data/test runs/grid_search; do
  rules+=(--deny-tool="read($root/$path/**)")
done
rules+=(--deny-tool="read($HOME/Downloads/**)")
for path in data runs tests src/ground; do
  rules+=(--deny-tool="write($root/$path/**)")
done
rules+=(--deny-tool="write($root/configs/ground.yaml)")

# 4. The agent.
exec copilot --agent cache-helper --sandbox "${rules[@]}" "$@"
