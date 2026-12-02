#!/bin/bash
# Builds a Linux release archive (linux/release/README.md) inside the build image (linux/launcher/Containerfile), as .github/workflows/linux-release.yml does:
#   build.sh <checkout> <out folder> <version> [<owner/repo> <tag>]   ->  <out>/peanuts-linux-aarch64.tar.gz, <out>/install-peanuts.sh and <out>/SHA256SUMS
# The archive is the whole Linux install, one folder peanuts-linux/:
#   install.sh                  installs it for this user (linux/release/install.sh)
#   commit, version, release    the commit it was built from, the version, and '<owner/repo> <tag>'
#   host/                       what the manager would otherwise build on the device: the generic nxhost, every game's runtime profile (made from the
#                               same commit, as `peanuts host build` makes them), nximport_cli (Setup's firmware fonts), and the licences of what is
#                               compiled into them
#   src/                        the source tree without what Linux never uses (the Android app, docs, wiki, CI): the manager, the
#                               pack builder Prepare runs in its container, and the game profiles
# unoodle (dm/third_party/ooz, GPL-3.0) is not in it: it stays built from source on the device when a game needs it (dm/third_party/ooz/README.md).
set -euo pipefail
src=$(cd "$1" && pwd) out=$2 ver=$3 repo=${4:-} tag=${5:-}
[ "$(uname -m)" = aarch64 ] || { echo "build.sh: run it on aarch64 (the release is for ARM Linux)" >&2; exit 1; }
git config --global --add safe.directory "$src"
work=$(mktemp -d)
name=peanuts-linux
top=$work/$name
dest=$top/host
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

# the source tree, as git has it at this commit, without what Linux never uses
mkdir "$top/src"
# (dm/ios and dm/mac stay: the shader chain's version covers dm/ios/tools/ios_metal.py, and the builder imports it)
git -C "$src" archive --format=tar HEAD -- . ':!android' ':!docs' ':!wiki' ':!.github' | tar -C "$top/src" -x
# the package's pack builder must see the same shader chain versions as the checkout (a file of the chain left out stops every Prepare)
for v in "dm/gfx/tools/dmsh_chain.py" "dm/gfx/tools/vk_android_build.py --version"; do
    a=$(cd "$src" && python3 $v) b=$(cd "$top/src" && python3 $v) || { echo "build.sh: the package's $v fails" >&2; exit 1; }
    [ "$a" = "$b" ] || { echo "build.sh: $v is $b in the package, $a in the checkout" >&2; exit 1; }
    echo "package: $v = $b"
done
echo "$commit" > "$top/src/commit"
echo "$commit" > "$top/commit"
echo "$ver" > "$top/version"
if [ -n "$repo" ]; then echo "$repo $tag" > "$top/release"; fi
cp "$src/linux/release/install.sh" "$top/install.sh"
chmod +x "$top/install.sh"

tar -C "$work" --owner=0 --group=0 -czf "$out/$name-aarch64.tar.gz" "$name"
cp "$src/linux/release/install-peanuts.sh" "$out/install-peanuts.sh"
(cd "$out" && sha256sum "$name-aarch64.tar.gz" install-peanuts.sh > SHA256SUMS)
rm -rf "$work"
echo "made $out/$name-aarch64.tar.gz (commit $commit, $(du -sh "$top/src" | cut -f1) of source)"
