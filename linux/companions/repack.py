#!/usr/bin/env python3
"""Add a linux-aarch64 native module to an Eden Duo companion package, for the Linux host.

igawa6's releases carry modules for linux-x86_64 and android-arm64-v8a only. The Android library is linked against Bionic and
cannot be loaded by the glibc host, so a module built for linux-aarch64 (linux/companions/README.md) is added here: copied to
dualscreen/modules/linux-aarch64/<TITLE ID>.so, with its sha256 entered in manifest.json's module.libraries and the same module
block in package.json (the two must be deep-equal). The runtime checks that sha256 when it loads the module (mod_module.cpp).

    repack.py SOURCE --module linux-aarch64=PATH (--root DIR | --zip OUT.dsmod.zip) [--name NAME] [--version X.Y.Z]

SOURCE is a .dsmod.zip or a package folder (one holding dualscreen/manifest.json, as in the eden-duo-companions repository).
--root installs the result as <DIR>/<NAME>/ (the folder rt_find_package scans: PN_COMPANION_DIR, or
~/.local/share/peanuts/companions), written beside as <NAME>.new and renamed into place; --zip writes a package archive.
Nothing is changed in SOURCE.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import zipfile

PLATFORM = "linux-aarch64"
EM_AARCH64 = 183
ZIP_NAME = re.compile(r"^([0-9A-Fa-f]{16})(?:-([A-Za-z0-9_]{1,64})-(\d+\.\d+\.\d+[^/]*))?\.dsmod\.zip$")


class RepackError(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_elf(path):
    with open(path, "rb") as f:
        head = f.read(20)
    if len(head) < 20 or head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1:
        raise RepackError(f"{path}: not a 64-bit little-endian ELF file")
    (machine,) = struct.unpack_from("<H", head, 18)
    if machine != EM_AARCH64:
        raise RepackError(f"{path}: built for ELF machine {machine}, not aarch64 ({EM_AARCH64})")


def extract(zip_path, dest):
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename
            parts = name.replace("\\", "/").split("/")
            if name.startswith("/") or ".." in parts or ":" in parts[0]:
                raise RepackError(f"{zip_path}: unsafe entry {name!r}")
            if parts[0] not in ("package.json", "dualscreen"):
                raise RepackError(f"{zip_path}: unexpected top-level entry {name!r}")
        z.extractall(dest)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
        f.write("\n")


def repack(pkg, module_path, name, version):
    """Edits the package folder `pkg` in place. Returns (title id, package name, version)."""
    manifest_path = os.path.join(pkg, "dualscreen", "manifest.json")
    if not os.path.isfile(manifest_path):
        raise RepackError("no dualscreen/manifest.json in the package")
    manifest = load_json(manifest_path)
    module = manifest.get("module")
    title = str(manifest.get("title_id", "")).upper()
    if not isinstance(module, dict):
        raise RepackError("this package has no native module (a declarative package needs no repack: install it as it is)")
    if not re.fullmatch(r"[0-9A-F]{16}", title):
        raise RepackError("manifest.json has no 16-digit title_id")
    check_elf(module_path)
    if os.path.basename(module_path).upper() != f"{title}.SO":
        print(f"note: {os.path.basename(module_path)} is installed as {title}.so", file=sys.stderr)

    rel = f"modules/{PLATFORM}/{title}.so"
    dest = os.path.join(pkg, "dualscreen", rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(module_path, dest)
    os.chmod(dest, 0o644)
    libraries = module.setdefault("libraries", {})
    libraries[PLATFORM] = {"path": rel, "sha256": sha256(dest)}
    write_json(manifest_path, manifest)

    package_path = os.path.join(pkg, "package.json")
    package = load_json(package_path) if os.path.isfile(package_path) else {
        "format": 1, "type": "dual-screen-mod", "title_id": title,
        "name": manifest.get("name") or name or title,
    }
    if version:
        package["version"] = version
    package.setdefault("version", "0.0.0-local")
    package["requires_module"] = True
    package["module"] = module   # deep-equal to the manifest's, as the installer and the builder require
    if "min_runtime" in manifest and "min_runtime" not in package:
        package["min_runtime"] = manifest["min_runtime"]
    write_json(package_path, package)
    return title, name, package["version"]


def default_name(source, manifest_dir):
    m = ZIP_NAME.match(os.path.basename(source))
    if m and m.group(2):
        return m.group(2)
    base = os.path.basename(os.path.normpath(manifest_dir if os.path.isdir(source) else source))
    base = re.sub(r"\.dsmod\.zip$", "", base)
    return re.sub(r"[^A-Za-z0-9_]", "", base) or "Companion"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", help=".dsmod.zip or package folder")
    ap.add_argument("--module", required=True, metavar=f"{PLATFORM}=PATH")
    out = ap.add_mutually_exclusive_group(required=True)
    out.add_argument("--root", help="install into <root>/<name>/")
    out.add_argument("--zip", help="write a .dsmod.zip")
    ap.add_argument("--name", help="package folder name (default: from the zip's name or the source folder)")
    ap.add_argument("--version", help="package version when the source has no package.json (default 0.0.0-local)")
    a = ap.parse_args(argv)

    platform, sep, module_path = a.module.partition("=")
    if not sep or platform != PLATFORM:
        raise RepackError(f"--module must be {PLATFORM}=PATH")
    name = a.name or default_name(a.source, a.source)
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
        raise RepackError(f"package name {name!r} must be 1-64 of [A-Za-z0-9_]")

    with tempfile.TemporaryDirectory(prefix="repack-") as tmp:
        pkg = os.path.join(tmp, "pkg")
        if os.path.isdir(a.source):
            shutil.copytree(a.source, pkg, symlinks=False)
        elif zipfile.is_zipfile(a.source):
            os.makedirs(pkg)
            extract(a.source, pkg)
        else:
            raise RepackError(f"{a.source}: neither a folder nor a zip")
        title, name, version = repack(pkg, module_path, name, a.version)

        if a.root:
            os.makedirs(a.root, exist_ok=True)
            final = os.path.join(a.root, name)
            staging, old = final + ".new", final + ".old"
            shutil.rmtree(staging, ignore_errors=True)
            shutil.copytree(pkg, staging)
            if os.path.exists(final):
                shutil.rmtree(old, ignore_errors=True)
                os.rename(final, old)
            os.rename(staging, final)
            shutil.rmtree(old, ignore_errors=True)
            print(f"installed {name} {version} (title {title}) in {final}")
        else:
            with zipfile.ZipFile(a.zip, "w", zipfile.ZIP_DEFLATED) as z:
                for dirpath, dirs, files in os.walk(pkg):
                    dirs.sort()
                    for f in sorted(files):
                        full = os.path.join(dirpath, f)
                        z.write(full, os.path.relpath(full, pkg).replace(os.sep, "/"))
            print(f"wrote {a.zip} ({name} {version}, title {title})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RepackError as e:
        print(f"repack: {e}", file=sys.stderr)
        sys.exit(2)
