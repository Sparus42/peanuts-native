#!/bin/bash
# Installs the Peanuts manager for this user from this checkout (linux/launcher/README.md): the `peanuts` command in ~/.local/bin and a desktop entry.
# Then the Steam entries (the manager's own, "Peanuts Native", and one per ready game) are synced, so the manager is in Steam after Steam restarts;
# PEANUTS_NO_STEAM=1 leaves Steam as it is. Later syncs: the manager's Sync Steam, or `peanuts steam sync`.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
cat > "$HOME/.local/bin/peanuts" <<EOS
#!/bin/sh
exec python3 "$here/peanuts" "\$@"
EOS
chmod +x "$HOME/.local/bin/peanuts"
cat > "$HOME/.local/share/applications/peanuts.desktop" <<EOS
[Desktop Entry]
Type=Application
Name=Peanuts Native
Comment=Prepare and manage Peanuts Native games
Exec=$HOME/.local/bin/peanuts ui
Terminal=false
Categories=Game;
EOS
echo "installed: $HOME/.local/bin/peanuts (runs $here/peanuts)"
if [ -z "${PEANUTS_NO_STEAM:-}" ]; then
    if "$HOME/.local/bin/peanuts" steam sync; then
        echo "Restart Steam (peanuts steam restart) to see Peanuts Native in your library"
    else
        echo "Steam entries not added (is Steam installed and signed in?): run peanuts steam sync later"
    fi
fi
echo "next: open Peanuts Native (Setup opens on its first start: game folders, prod.keys, firmware, build), or see linux/launcher/README.md for the commands"
