#!/usr/bin/env bash
# Stop the widgets and remove them from login startup. (Look changes: theme/restore_look.sh)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rm -f "$HOME/.config/autostart/macwidgets.desktop"
pkill -f "^/usr/bin/python3 $HERE/macwidgets.py" 2>/dev/null || true
echo "Widgets stopped and removed from startup."
