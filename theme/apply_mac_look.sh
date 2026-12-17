#!/usr/bin/env bash
# Give Ubuntu 24.04 (GNOME 46) a macOS-inspired look, using only what ships with Ubuntu:
#   - generated "Liquid Glass" wallpaper (or WALLPAPER=arcade for pixel art), at your screen size
#   - floating, centered dock over your windows at the bottom, with a frosted-glass finish
#   - blue accent (macOS default) on Yaru, weekday in the top-bar clock
#   - translucent top bar + glass dock (small bundled GNOME Shell extension)
#
# Every setting it touches is saved first. Undo everything with:  ./restore_look.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUPS="$HERE/backups"
WALL_DIR="$HOME/.local/share/backgrounds"
EXT_UUID="macwidgets-topbar@local"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
DOCK=org.gnome.shell.extensions.dash-to-dock
IFACE=org.gnome.desktop.interface
BG=org.gnome.desktop.background

KEYS=(
  "$IFACE gtk-theme" "$IFACE icon-theme" "$IFACE clock-show-weekday"
  "org.gnome.desktop.wm.preferences button-layout"
  "$BG picture-uri" "$BG picture-uri-dark" "$BG picture-options"
  "org.gnome.desktop.screensaver picture-uri"
  "org.gnome.shell enabled-extensions"
  "$DOCK dock-position" "$DOCK extend-height" "$DOCK dock-fixed" "$DOCK autohide"
  "$DOCK intellihide" "$DOCK intellihide-mode" "$DOCK manualhide" "$DOCK dash-max-icon-size" "$DOCK transparency-mode"
  "$DOCK background-opacity" "$DOCK custom-theme-shrink" "$DOCK show-apps-at-top"
  "$DOCK show-mounts" "$DOCK show-trash" "$DOCK click-action" "$DOCK running-indicator-style"
)

# 1. Back up --------------------------------------------------------------------------
mkdir -p "$BACKUPS"
snapshot="$BACKUPS/$(date +%Y%m%d-%H%M%S).gsettings"
for k in "${KEYS[@]}"; do
  # shellcheck disable=SC2086  # "$k" is "schema key" and must split into two args
  printf '%s\t%s\n' "$k" "$(gsettings get $k)"
done > "$snapshot"
if [ ! -e "$BACKUPS/original.gsettings" ]; then
  cp "$snapshot" "$BACKUPS/original.gsettings"
fi
echo "Backed up current settings -> $snapshot"

# 2. Wallpaper --------------------------------------------------------------------------
echo "Generating wallpaper..."
SIZE="$(xdpyinfo 2>/dev/null | awk '/dimensions/{print $2; exit}')"   # draw at native size: crisp pixels
# WALLPAPER=liquid (default: glossy ribbons, made for the glass widgets) or arcade (pixel art)
STYLE="${WALLPAPER:-liquid}"
WALL="$(python3 "$HERE/make_wallpaper_$STYLE.py" "$WALL_DIR/macwidgets-$STYLE.png" --size "${SIZE:-1920x1080}")"
gsettings set $BG picture-uri "file://$WALL"
gsettings set $BG picture-uri-dark "file://$WALL"
gsettings set $BG picture-options 'zoom'
gsettings set org.gnome.desktop.screensaver picture-uri "file://$WALL"

# 3. Accent, clock (window buttons stay on the right, as you prefer) --------------------------------------------------------
if [ "$(gsettings get $IFACE color-scheme)" = "'prefer-dark'" ]; then
  gsettings set $IFACE gtk-theme 'Yaru-blue-dark'
  gsettings set $IFACE icon-theme 'Yaru-blue-dark'
else
  gsettings set $IFACE gtk-theme 'Yaru-blue'
  gsettings set $IFACE icon-theme 'Yaru-blue'
fi
gsettings set $IFACE clock-show-weekday true

# 4. Dock ---------------------------------------------------------------------------------
gsettings set $DOCK dock-position 'BOTTOM'
gsettings set $DOCK extend-height false          # floating pill, not edge-to-edge
gsettings set $DOCK dock-fixed false             # never takes screen space from windows
gsettings set $DOCK autohide false
gsettings set $DOCK intellihide true             # with ALWAYS_ON_TOP: floats over windows, always
gsettings set $DOCK intellihide-mode ALWAYS_ON_TOP   # shown (hides for fullscreen). The Quick Settings
                                                 # "Dock" tile hides the dock or switches modes.
gsettings set $DOCK dash-max-icon-size 48
gsettings set $DOCK transparency-mode 'DEFAULT'   # the extension's mirror CSS draws the background
gsettings set $DOCK custom-theme-shrink true
gsettings set $DOCK show-apps-at-top true        # app grid button at the left end, like Launchpad
gsettings set $DOCK show-mounts false
gsettings set $DOCK show-trash true
gsettings set $DOCK click-action 'minimize-or-previews'
gsettings set $DOCK running-indicator-style 'DOTS'

# 5. Translucent top bar ------------------------------------------------------------------
mkdir -p "$EXT_DIR"
cp -r "$HERE/topbar-extension/"* "$EXT_DIR/"
enabled="$(gsettings get org.gnome.shell enabled-extensions)"
if [[ "$enabled" != *"$EXT_UUID"* ]]; then
  gsettings set org.gnome.shell enabled-extensions "$(python3 -c '
import ast, sys
current = ast.literal_eval(sys.argv[1].replace("@as ", ""))
print(repr(current + [sys.argv[2]]))' "$enabled" "$EXT_UUID")"
fi

echo
echo "Done. Everything except the top bar applies immediately."
echo "Translucent top bar: press Alt+F2, type r, press Enter (restarts GNOME Shell on X11,"
echo "your windows stay open). On Wayland, log out and back in instead."
echo "Undo all of it: $HERE/restore_look.sh"
