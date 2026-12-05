#!/bin/bash
# Installs the Peanuts manager for this user from this checkout (linux/launcher/README.md): the `peanuts` command in ~/.local/bin and a desktop entry.
# Then the Steam entries (the manager's own, "Peanuts Native", and one per ready game) are synced, so the manager is in Steam after Steam restarts;
# PEANUTS_NO_STEAM=1 leaves Steam as it is. Later syncs: the manager does them (Setup's Done, Prepare, Update), or `peanuts steam sync`.
# Before that, `peanuts update --no-build` runs: a git clone follows main (its channel unless the settings name another) and leaves the host to
# Setup's build; on the release channel it moves to the newest release and downloads its prebuilt host (linux/release/README.md). The whole script is read before it runs (main below), as that moves the checkout this file is in.
set -euo pipefail
main() {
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
if [ "${PEANUTS_CHANNEL:-}" = main ]; then
    "$HOME/.local/bin/peanuts" update --channel main --no-steam --no-host || echo "staying on main failed: see the lines above"
elif ! "$HOME/.local/bin/peanuts" update --no-steam --no-build; then
    echo "the prebuilt Peanuts could not be installed (see the lines above): Setup's Get Peanuts tries again"
fi
if [ -z "${PEANUTS_NO_STEAM:-}" ]; then
    if "$HOME/.local/bin/peanuts" steam sync; then
        :   # it says when Steam needs a restart (peanuts steam restart) to show the entries
    else
        echo "Steam entries not added (is Steam installed and signed in?): run peanuts steam sync later"
    fi
fi
echo "next: open Peanuts Native (Setup opens on its first start: game folders, prod.keys, firmware), or see linux/launcher/README.md for the commands"
}
main "$@"
exit
