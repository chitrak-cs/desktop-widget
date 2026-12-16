#!/usr/bin/env bash
# Start the widgets now and on every login. Undo with ./uninstall.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/macwidgets.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Desktop Widgets
Comment=macOS-style desktop widgets
Exec=/usr/bin/python3 "$HERE/macwidgets.py"
Icon=preferences-desktop-wallpaper
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=3
NoDisplay=true
DESKTOP
pkill -f "^/usr/bin/python3 $HERE/macwidgets.py" 2>/dev/null && sleep 0.5 || true
# Start through the systemd user manager, so the widgets run as a normal desktop app
# whatever launched this script. From a sandboxed terminal (a snap, an AppArmor-confined
# tool) they would inherit its confinement, and snapped players such as Spotify refuse
# MPRIS calls from confined programs, so Now Playing couldn't see them.
if ! systemd-run --user --collect --quiet /usr/bin/python3 "$HERE/macwidgets.py" 2>/dev/null; then
  setsid nohup /usr/bin/python3 "$HERE/macwidgets.py" >/dev/null 2>&1 &
fi
echo "Widgets running, and set to start at login."
