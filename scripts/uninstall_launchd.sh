#!/bin/bash
set -eu
label=com.bingduoduo.sync
service="gui/$(id -u)/$label"
if launchctl print "$service" >/dev/null 2>&1; then
    launchctl bootout "$service"
fi
rm -f "$HOME/Library/LaunchAgents/$label.plist"
echo "已关闭巡检，保留全部数据和日志。"
