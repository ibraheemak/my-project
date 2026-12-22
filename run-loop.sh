#!/usr/bin/env bash
# Run the loop: start cache-helper inside the wall, on autopilot, and give it
# the task in question.md. Then watch. Press Esc twice to step in.
# Based on run-loop.sh and start-shop-helper.sh from Tutorial 6.
set -euo pipefail
cd "$(dirname "$0")"
root="$(pwd -P)"

if [ ! -s question.md ]; then
  echo "question.md is missing or empty." >&2
  exit 1
fi

# These would add warnings or approve every tool.
unset VIRTUAL_ENV COPILOT_ALLOW_ALL

# 1. Keep a copy of the harness this session starts with, so sessions can be
#    compared later. Each session gets its own folder. Nothing in runs/ is
#    deleted, so the evaluation count carries over.
snapshot="runs/harness/$(date +%Y%m%d-%H%M%S)"
mkdir -p runs/harness
mkdir "$snapshot"   # stops here if the folder already exists
cp -R .github/agents .github/skills .github/hooks \
  AGENTS.md GLOSSARY.md docs/spec.md question.md \
  run-loop.sh start-cache-helper.sh "$snapshot/"
echo "Harness saved in $snapshot"

# 2. Start the agent. start-cache-helper.sh adds the agent and the sandbox.
#    These flags last for this session only:
#   --max-autopilot-continues 8  It may carry on by itself at most 8 times.
#   --allow-tool='shell(uv)'     It may run uv commands: evaluate.py and the
#                                tests. Copilot cannot allow only some of them.
#   --allow-tool='write(...)'    It may edit only these files with its edit
#                                tools. Full paths, so no other file matches.
#   --deny-tool                  It may never commit or push.
# On autopilot, anything else that needs approval is refused.
exec ./start-cache-helper.sh \
  --autopilot --max-autopilot-continues 8 \
  --allow-tool='shell(uv)' \
  --allow-tool="write($root/src/policies/candidate.py)" \
  --allow-tool="write($root/configs/candidate.yaml)" \
  --allow-tool="write($root/configs/diagnostics.yaml)" \
  --allow-tool="write($root/docs/optimization-report.md)" \
  --deny-tool='shell(git commit)' \
  --deny-tool='shell(git push)' \
  -i "$(cat question.md)"
