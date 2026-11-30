#!/bin/bash
# Builds Eden Duo companion modules for linux-aarch64 (glibc), for the Linux host. See README.md beside this file.
#
#   build_modules.sh <eden-duo-companions checkout> <work dir> [cmake target...]      (default target: dsmod-fe3h)
#
# The modules build against Eden Duo's SDK headers and a few header-only or vendored dependencies of its CPM cache. Instead of configuring the whole emulator,
# this fetches only what the modules use: a sparse checkout of Eden Duo at the tag the Peanuts runtime was lifted from (dm/peanuts/rt/PORT.md) and the five
# dependency trees, laid out where native/modules/CMakeLists.txt looks for them. From an x86_64 machine it cross-compiles with gcc-aarch64-linux-gnu
# (linux/host/aarch64-linux-gnu.cmake); on an aarch64 machine it builds natively. libstdc++ and libgcc are linked in, so a module needs only glibc.
set -euo pipefail
EDEN_TAG=${EDEN_TAG:-v1.4.0}   # the lift in dm/peanuts/rt (DualScreenRuntimeVersion 25)

[[ $# -ge 2 ]] || { echo "usage: $0 <eden-duo-companions checkout> <work dir> [target...]" >&2; exit 2; }
companions=$(realpath "$1"); work=$(realpath -m "$2"); shift 2
targets=("${@:-dsmod-fe3h}")
here=$(dirname "$(realpath "$0")")
[[ -f "$companions/native/modules/CMakeLists.txt" ]] || { echo "$companions is not an eden-duo-companions checkout" >&2; exit 2; }
mkdir -p "$work"

eden="$work/eden-duo-$EDEN_TAG"
if [[ ! -d "$eden/src/core/mods" ]]; then
    git clone -q --depth 1 --branch "$EDEN_TAG" --filter=blob:none --sparse https://github.com/igawa6/eden-duo "$eden"
    git -C "$eden" sparse-checkout set src/core/mods externals/bc_decoder externals/stb src/video_core/textures
fi
cpm="$eden/.cache/cpm"
fetch() {   # <dir> <tag> <url>
    [[ -d "$cpm/$1/$2" ]] || git clone -q --depth 1 --branch "$2" "$3" "$cpm/$1/$2"
}
fetch fmt 12.1.0 https://github.com/fmtlib/fmt
fetch zstd v1.5.7 https://github.com/facebook/zstd
fetch lz4 v1.10.0 https://github.com/lz4/lz4
fetch nlohmann_json v3.12.0 https://github.com/nlohmann/json
mkdir -p "$cpm/boost"   # only the Luminescent Platinum tools want boost.container; the modules do not

args=(-G Ninja -DEDEN_SOURCE_ROOT="$eden" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
      "-DCMAKE_SHARED_LINKER_FLAGS=-static-libstdc++ -static-libgcc")
if [[ $(uname -m) != aarch64 ]]; then
    args+=(-DCMAKE_TOOLCHAIN_FILE="$here/../host/aarch64-linux-gnu.cmake")
    # FindZLIB in a cross build: Debian / Ubuntu's zlib1g-dev:arm64 lives outside the toolchain's sysroot
    [[ -f /usr/lib/aarch64-linux-gnu/libz.so ]] && args+=(-DZLIB_LIBRARY=/usr/lib/aarch64-linux-gnu/libz.so -DZLIB_INCLUDE_DIR=/usr/include)
fi
cmake -S "$companions/native/modules" -B "$work/build" "${args[@]}"
cmake --build "$work/build" --parallel "$(nproc)" --target "${targets[@]}"
strip=strip; [[ $(uname -m) == aarch64 ]] || strip=aarch64-linux-gnu-strip
mkdir -p "$work/out"
for so in "$work"/build/*.so; do
    "$strip" --strip-all -o "$work/out/$(basename "$so")" "$so"
    echo "built $work/out/$(basename "$so")"
done
