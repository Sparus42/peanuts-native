#!/bin/bash
# Builds a Linux release archive (linux/release/README.md) inside the build image (linux/launcher/Containerfile), as .github/workflows/linux-release.yml does:
#   build.sh <checkout> <out folder> <version>   ->  <out>/peanuts-linux-<version>-aarch64.tar.gz and <out>/SHA256SUMS
# The archive holds what the manager would otherwise build on the device: the generic nxhost, every game's runtime profile (made from the same commit, as
# `peanuts host build` makes them), nximport_cli (Setup's firmware fonts), the commit, the version, and the licences of what is compiled into them.
# unoodle (dm/third_party/ooz, GPL-3.0) is not in it: it stays built from source on the device when a game needs it (dm/third_party/ooz/README.md).
set -euo pipefail
src=$(cd "$1" && pwd) out=$2 ver=$3
[ "$(uname -m)" = aarch64 ] || { echo "build.sh: run it on aarch64 (the release is for ARM Linux)" >&2; exit 1; }
git config --global --add safe.directory "$src"
work=$(mktemp -d)
name=peanuts-linux-$ver-aarch64
dest=$work/$name
mkdir -p "$dest/licenses" "$out"

cmake -S "$src/linux/host" -B "$work/host" -G Ninja -DNX_GENERIC_HOST=ON -DCMAKE_BUILD_TYPE=Release
cmake --build "$work/host" --target nxhost
cmake -S "$src/dm/peanuts/import" -B "$work/import" -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build "$work/import" --target nximport_cli
cp "$work/host/nxhost" "$work/import/nximport_cli" "$dest/"
PYTHONPATH="$src/linux/launcher" python3 -c 'import sys; from peanuts_linux import host; print(len(host.make_profiles(sys.argv[1])), "profiles")' "$dest/profiles"

commit=$(git -C "$src" rev-parse --short=12 HEAD)
echo "$commit" > "$dest/commit"
echo "$ver" > "$dest/version"
# the repository's licence, and those of the third-party code compiled into nxhost (dm/third_party/README.md)
cp "$src/LICENSE" "$dest/licenses/LICENSE"
tp=$src/dm/third_party
for f in dav1d/COPYING libvpx/LICENSE libvpx/PATENTS zstd/LICENSE stb_vorbis/LICENSE fidelityfx-fsr1/LICENSE.txt fidelityfx-fsr3/LICENSE.txt vulkan-headers/LICENSE.md; do
    cp "$tp/$f" "$dest/licenses/${f%%/*}-${f##*/}"
done
cp "$tp/README.md" "$dest/licenses/third_party.md"

tar -C "$work" --owner=0 --group=0 -czf "$out/$name.tar.gz" "$name"
(cd "$out" && sha256sum "$name.tar.gz" > SHA256SUMS)
rm -rf "$work"
echo "made $out/$name.tar.gz (commit $commit)"
