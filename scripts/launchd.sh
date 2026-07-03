#!/usr/bin/env bash
# Manage the bot as a macOS launchd background service (operations.md §2).
#
#   scripts/launchd.sh install     generate plists, start bot, enable start-at-login
#   scripts/launchd.sh stop        clean stop (stays stopped until start/reboot)
#   scripts/launchd.sh start       start a stopped bot
#   scripts/launchd.sh restart     stop + start (e.g. to pick up settings.yaml edits)
#   scripts/launchd.sh status      running? pid? last exit code? + last log lines
#   scripts/launchd.sh logs        tail -f the bot log
#   scripts/launchd.sh uninstall   stop everything and remove the services
#
# Two services are installed:
#   com.arb.bot        — the bot itself; auto-restarts on crash, auto-starts at login
#   com.arb.caffeinate — keeps the Mac awake (D7: machine must not sleep mid-study);
#                        separate job so bot restarts never race the sleep guard
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$REPO/.venv/bin/python"
LOG="$REPO/logs/bot.log"
AGENTS="$HOME/Library/LaunchAgents"
DOMAIN="gui/$(id -u)"
BOT_LABEL="com.arb.bot"
CAF_LABEL="com.arb.caffeinate"

write_plists() {
  mkdir -p "$REPO/logs" "$AGENTS"
  cat > "$AGENTS/$BOT_LABEL.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$BOT_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PYTHON</string>
    <string>-m</string>
    <string>arb.main</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
  <key>RunAtLoad</key><true/>
  <!-- restart on crash (exit != 0); a clean stop (exit 0) stays stopped -->
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>10</integer>
</dict>
</plist>
EOF
  cat > "$AGENTS/$CAF_LABEL.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$CAF_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-i</string>
    <string>-s</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
EOF
}

case "${1:-}" in
  install)
    [ -x "$PYTHON" ] || { echo "no venv at $PYTHON — see README quick start first" >&2; exit 1; }
    write_plists
    launchctl bootout "$DOMAIN/$BOT_LABEL" 2>/dev/null || true
    launchctl bootout "$DOMAIN/$CAF_LABEL" 2>/dev/null || true
    launchctl bootstrap "$DOMAIN" "$AGENTS/$BOT_LABEL.plist"
    launchctl bootstrap "$DOMAIN" "$AGENTS/$CAF_LABEL.plist"
    echo "installed and started. Watch it:  scripts/launchd.sh logs"
    ;;
  stop)
    launchctl kill SIGTERM "$DOMAIN/$BOT_LABEL"
    echo "stopped (clean exit — stays stopped until 'start' or next login)"
    ;;
  start)
    launchctl kickstart "$DOMAIN/$BOT_LABEL"
    echo "started"
    ;;
  restart)
    launchctl kickstart -k "$DOMAIN/$BOT_LABEL"
    echo "restarted (fresh read of config/settings.yaml + .env)"
    ;;
  status)
    launchctl print "$DOMAIN/$BOT_LABEL" 2>/dev/null \
      | grep -E "state =|pid =|last exit code" || echo "not installed"
    echo "--- last log lines ---"
    tail -n 5 "$LOG" 2>/dev/null || echo "(no log yet)"
    ;;
  logs)
    tail -f "$LOG"
    ;;
  uninstall)
    launchctl bootout "$DOMAIN/$BOT_LABEL" 2>/dev/null || true
    launchctl bootout "$DOMAIN/$CAF_LABEL" 2>/dev/null || true
    rm -f "$AGENTS/$BOT_LABEL.plist" "$AGENTS/$CAF_LABEL.plist"
    echo "uninstalled — bot fully off, Mac may sleep again"
    ;;
  *)
    grep '^#   scripts' "$0" | sed 's/^#  //'
    exit 1
    ;;
esac
