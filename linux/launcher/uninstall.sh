#!/bin/bash
# Uninstalls the Peanuts manager for this user (linux/launcher/README.md, Uninstall):
# - the Steam entries it made (each game's and "Peanuts Native"), with their artwork; shortcuts.vdf is backed up first, other shortcuts stay
# - ~/.local/bin/peanuts, the desktop entry, the settings (~/.config/peanuts)
# - the data folder (~/.local/share/peanuts: this checkout, built hosts, packs, imported games, fonts, the copied keys, companions, logs) EXCEPT saves/
# - the build container images (localhost/peanuts-build:*)
# Saves stay in <data folder>/saves, and what games wrote to their SD card in <data folder>/sdcard, unless --delete-saves is given. --keep-packs keeps the packs (packs/), the .nup files imported from NSP files
# (games/) and the games' mods (mods/), so a reinstall needs no Prepare for them (a host of another shader version asks for their shaders to be rebuilt). Game folders and Lepton are
# never touched.
# Usage: uninstall.sh [--delete-saves] [--keep-packs] [--keep-images] [--yes]
set -euo pipefail

delete_saves= keep_packs= keep_images= yes=
for a in "$@"; do
    case "$a" in
        --delete-saves) delete_saves=1 ;;
        --keep-packs) keep_packs=1 ;;
        --keep-images) keep_images=1 ;;
        --yes|-y) yes=1 ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "unknown option: $a (see --help)" >&2; exit 2 ;;
    esac
done

case "${XDG_DATA_HOME:-}" in /*) xdg_data=$XDG_DATA_HOME ;; *) xdg_data=$HOME/.local/share ;; esac
case "${XDG_CONFIG_HOME:-}" in /*) xdg_config=$XDG_CONFIG_HOME ;; *) xdg_config=$HOME/.config ;; esac
data=${PEANUTS_DATA:-$xdg_data/peanuts}
config=${PEANUTS_CONFIG:-$xdg_config/peanuts/settings.json}
here=$(cd "$(dirname "$0")" && pwd)

# this script may live in the data folder it removes (the default install's checkout): run from a copy
if [ -z "${PEANUTS_UNINSTALL_COPY:-}" ]; then
    tmp=$(mktemp -d)
    cp "$0" "$tmp/uninstall.sh"
    PEANUTS_UNINSTALL_COPY=$tmp PEANUTS_UNINSTALL_FROM=$here exec bash "$tmp/uninstall.sh" "$@"
fi
here=$PEANUTS_UNINSTALL_FROM
trap 'rm -rf "$PEANUTS_UNINSTALL_COPY"' EXIT

# without --yes, what the flags did not settle is asked
size() { du -sch "$@" 2>/dev/null | tail -1 | cut -f1; }
if [ -z "$yes" ]; then
    if [ -z "$delete_saves" ] && [ -d "$data/saves" ]; then
        read -r -p "Keep your saves ($(size "$data/saves"), in $data/saves)? [Y/n] " ans
        case "$ans" in n|N|no|NO) delete_saves=1 ;; esac
    fi
    if [ -z "$keep_packs" ] && [ -d "$data/packs" ]; then
        read -r -p "Keep your packs, mods and imported game files ($(size "$data/packs" "$data/games" "$data/mods")), so a reinstall needs no Prepare? [y/N] " ans
        case "$ans" in y|Y|yes|YES) keep_packs=1 ;; esac
    fi
fi

echo "This removes Peanuts Native for ${USER:-$(id -un)}:"
echo "  - its Steam entries (each game's and Peanuts Native's; other shortcuts stay, shortcuts.vdf is backed up)"
echo "  - $HOME/.local/bin/peanuts, its desktop entry, and $(dirname "$config")"
keep=()
[ -n "$delete_saves" ] || keep+=(saves sdcard)
[ -z "$keep_packs" ] || keep+=(packs games mods)
if [ ${#keep[@]} -eq 0 ]; then
    echo "  - $data, SAVES INCLUDED"
else
    echo "  - $data, except: ${keep[*]}" $([ -n "$delete_saves" ] && echo "(SAVES INCLUDED in what goes)")
fi
[ -n "$keep_images" ] || echo "  - the build container images (localhost/peanuts-build:*)"
echo "Your game folders and Lepton are not touched."
if [ -z "$yes" ]; then
    read -r -p "Continue? [y/N] " ans
    case "$ans" in y|Y|yes|YES) ;; *) echo "nothing removed"; exit 1 ;; esac
fi

# Steam first, while the manager's code is still there
PEANUTS_DATA=$data PEANUTS_CONFIG=$config python3 "$here/peanuts" steam remove || echo "Steam entries not changed (see above); remove them in Steam by hand"

rm -f "$HOME/.local/bin/peanuts" "$HOME/.local/share/applications/peanuts.desktop"
rm -rf "$(dirname "$config")"

# files the build container made can belong to sub-IDs of this user: podman unshare removes those
rmtree() { rm -rf "$1" 2>/dev/null || { command -v podman >/dev/null && podman unshare rm -rf "$1"; } || rm -rf "$1"; }
if [ -d "$data" ]; then
    for f in "$data"/* "$data"/.[!.]*; do
        [ -e "$f" ] || [ -L "$f" ] || continue
        b=$(basename "$f"); k=
        for n in "${keep[@]}"; do [ "$b" = "$n" ] && k=1; done
        [ -n "$k" ] || rmtree "$f"
    done
    for n in "${keep[@]}"; do [ -d "$data/$n" ] && echo "kept: $data/$n"; done
    rmdir "$data" 2>/dev/null || true
fi

if [ -z "$keep_images" ] && command -v podman >/dev/null; then
    imgs=$(podman images --format '{{.Repository}}:{{.Tag}}' | grep '^localhost/peanuts-build:' || true)
    if [ -n "$imgs" ]; then
        # shellcheck disable=SC2086
        podman rmi $imgs >/dev/null && echo "removed the build images" || echo "the build images could not all be removed (podman images shows them)"
    fi
fi

echo "Peanuts Native is uninstalled."   # steam remove said above whether Steam needs a restart to show its entries gone
