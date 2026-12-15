#!/bin/bash
# Installs Luka's Assistant as a launchd user agent: starts at login, restarts on exit.
set -euo pipefail
LABEL=ge.azry.lukas-assistant
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"
dirs=()
for tool in claude acli git security; do
  p="$(command -v "$tool")" || { echo "missing: $tool" >&2; exit 1; }
  dirs+=("$(dirname "$p")")
done
TOOL_PATH="$(printf '%s\n' "${dirs[@]}" /usr/bin /bin /usr/sbin /sbin | awk '!seen[$0]++' | paste -sd: -)"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
sed -e "s|__PROJECT__|$PROJECT|g" -e "s|__HOME__|$HOME|g" -e "s|__PATH__|$TOOL_PATH|g" \
  "$PROJECT/deploy/$LABEL.plist" > "$TARGET"
plutil -lint "$TARGET" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$TARGET"
echo "installed $TARGET"
