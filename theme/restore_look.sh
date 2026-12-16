#!/usr/bin/env bash
# Put back every setting apply_mac_look.sh changed.
#   ./restore_look.sh                        -> the state before the first run (backups/original.gsettings)
#   ./restore_look.sh backups/<stamp>.gsettings -> any specific snapshot
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FILE="${1:-$HERE/backups/original.gsettings}"
[ -r "$FILE" ] || { echo "No backup found at $FILE" >&2; exit 1; }

while IFS=$'\t' read -r key value; do
  [ -n "$key" ] || continue
  # shellcheck disable=SC2086  # "$key" is "schema key" and must split into two args
  gsettings set $key "$value"
done < "$FILE"

echo "Restored settings from $FILE"
echo "The generated wallpapers stay in ~/.local/share/backgrounds (macwidgets-dunes-*.jpg)."
echo "The top-bar extension is now disabled; its files stay in"
echo "~/.local/share/gnome-shell/extensions/macwidgets-topbar@local (safe to delete)."
