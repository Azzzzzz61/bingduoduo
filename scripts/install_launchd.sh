#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
label=com.bingduoduo.sync
plist="$HOME/Library/LaunchAgents/$label.plist"
mkdir -p "$(dirname "$plist")" data/cache
command -v pnpm >/dev/null
command -v node >/dev/null
python3 scripts/schedule.py "$plist"
plutil -lint "$plist"
domain="gui/$(id -u)"
if launchctl print "$domain/$label" >/dev/null 2>&1; then
    launchctl bootout "$domain/$label"
fi
launchctl bootstrap "$domain" "$plist"
echo "已启用每周日 09:00 同步，日志在 data/cache/sync.log"
