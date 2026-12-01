#!/bin/bash
# Installs the Peanuts manager for this user from this checkout (linux/launcher/README.md): the `peanuts` command in ~/.local/bin and a desktop entry.
# The Steam entries (the manager's own and one per ready game) are added by `peanuts steam sync`, or by the manager's Sync Steam.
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
echo "next: peanuts ui (Setup opens on its first start: game folders, prod.keys, firmware, build), or see linux/launcher/README.md for the commands"
