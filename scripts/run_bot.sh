#!/bin/bash
# launchd launcher for the bot (operations.md §2).
#
# Why a shell wrapper instead of pointing launchd straight at
# .venv/bin/python: that path is a symlink chain into the Python framework,
# and launchd execing it directly proved fragile across reboots (worked, then
# after the machine was powered off returned EX_CONFIG / exit 78 with no
# output). /bin/bash always execs cleanly, then starts Python from a normal
# process context — the interpreter symlink is resolved by the shell, not by
# launchd. The wrapper also timestamps each launch so the log shows every
# (re)start explicitly.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"

echo "{\"event\": \"launcher\", \"msg\": \"starting bot\", \"ts\": \"$(date -u +%FT%TZ)\"}"

# exec: replace the shell with Python so launchd supervises the bot directly
# (signals reach the bot, not an intermediate shell).
exec "$REPO/.venv/bin/python" -m arb.main
