#!/bin/bash
# Installs Peanuts Native for Linux for this user from this unpacked release package (linux/release/README.md):
#   tar xzf peanuts-linux-aarch64.tar.gz && ./peanuts-linux/install.sh
# The package is copied into the data folder (~/.local/share/peanuts/app/<commit>, its host into host/<commit>), then the package's own
# linux/launcher/install.sh adds the `peanuts` command, the desktop entry and the Steam entries. This folder can be deleted afterwards.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
case "${XDG_DATA_HOME:-}" in /*) xdg_data=$XDG_DATA_HOME ;; *) xdg_data=$HOME/.local/share ;; esac
data=${PEANUTS_DATA:-$xdg_data/peanuts}
python3 "$here/src/linux/launcher/peanuts" update --install-from "$here" --no-steam
exec "$data/app/current/linux/launcher/install.sh"
