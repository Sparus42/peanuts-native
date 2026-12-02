#!/bin/bash
# Peanuts Native for Linux (aarch64): downloads the newest release package, checks it, and installs it for this user (linux/release/README.md).
#   curl -fsSL https://github.com/Sparus42/peanuts-native/releases/latest/download/install-peanuts.sh | bash
# Each release carries this script beside its package, so it installs the package of the release it came from. PEANUTS_RELEASE_URL=<a release's
# download folder> picks another (https://github.com/<owner>/<repo>/releases/download/<tag>).
# A manual install is the same without this script: download peanuts-linux-aarch64.tar.gz, `tar xzf` it, run peanuts-linux/install.sh.
set -euo pipefail
url=${PEANUTS_RELEASE_URL:-https://github.com/Sparus42/peanuts-native/releases/latest/download}
[ "$(uname -m)" = aarch64 ] || { echo "Peanuts Native for Linux runs on aarch64 (ARM) only" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is needed" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
echo "downloading Peanuts Native from $url"
curl -fL --progress-bar -o "$tmp/peanuts-linux-aarch64.tar.gz" "$url/peanuts-linux-aarch64.tar.gz"
curl -fsSL -o "$tmp/SHA256SUMS" "$url/SHA256SUMS"
(cd "$tmp" && grep ' peanuts-linux-aarch64.tar.gz$' SHA256SUMS | sha256sum -c --quiet -) || { echo "checksum mismatch: not installed" >&2; exit 1; }
tar -C "$tmp" -xzf "$tmp/peanuts-linux-aarch64.tar.gz"
"$tmp/peanuts-linux/install.sh"
