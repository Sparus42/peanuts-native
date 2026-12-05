"""A game's Eden Duo companion for the Linux host: the newest package from the companions' releases (the catalog the Android app uses), with its native
module built for linux-aarch64 in the build container (linux/companions/build_modules.sh) and added to the package (linux/companions/repack.py), installed
into the data folder's companions/, where the host looks first. A declarative package (no module) is installed as it is."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from .paths import REPO

RELEASES = 'https://api.github.com/repos/igawa6/eden-duo-companions/releases?per_page=100'
SOURCE = 'https://github.com/igawa6/eden-duo-companions'
ASSET = re.compile(r'^([0-9A-Fa-f]{16})(?:-([A-Za-z0-9_]{1,64})-(\d+\.\d+\.\d+[^/]*))?\.dsmod\.zip$')
MODULE = re.compile(r'dsmod_add_module\(\s*([A-Za-z0-9_.-]+)\b[^)]*?\bTITLE\s+([0-9A-Fa-f]{16})', re.S)


class CompanionError(Exception):
    pass


PANEL = re.compile(r'^card\d+-(DSI|eDP)-\d+$')   # a built-in panel's DRM connector (an external display is DP or HDMI)


def second_screen(drm=Path('/sys/class/drm'), run_dir=None):
    """Whether this handheld has a second built-in screen for a companion: ArmadaOS's bottom screen is up ($XDG_RUNTIME_DIR/armada-bottom-env, as the
    host finds it), or two built-in panels are connected (Desktop Mode, or before Game Mode brought the bottom screen up)"""
    run_dir = run_dir if run_dir is not None else os.environ.get('XDG_RUNTIME_DIR', '')
    if run_dir and os.access(Path(run_dir) / 'armada-bottom-env', os.R_OK):
        return True
    panels = 0
    try:
        for c in drm.iterdir():
            if PANEL.match(c.name):
                try:
                    panels += (c / 'status').read_text().strip() == 'connected'
                except OSError:
                    pass
    except OSError:
        return False
    return panels >= 2


def _get(url):
    req = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'peanuts-linux'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(), r.headers.get('Link', '')


def _version_key(v):
    return [int(x) if x.isdigit() else x for x in re.split(r'[.\-]', v)]


def newest(tid):
    """(asset name, url, version, sha256 or None) of the newest released package of tid, or None when there is none"""
    url, best = RELEASES, None
    for _ in range(20):
        body, link = _get(url)
        for r in json.loads(body):
            if r.get('draft') or r.get('prerelease'):
                continue
            for a in r.get('assets', []):
                m = ASSET.match(a.get('name', ''))
                if not m or m.group(1).upper() != tid.upper():
                    continue
                ver = m.group(3) or re.sub(r'.*-(\d[\d.]*)$', r'\1', r.get('tag_name', ''))
                dig = a.get('digest') or ''
                sha = dig[7:] if dig.startswith('sha256:') else None
                if best is None or _version_key(ver) > _version_key(best[2]):
                    best = (a['name'], a['browser_download_url'], ver, sha)
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        if not m:
            break
        url = m.group(1)
    return best


def module_target(checkout, tid):
    """The CMake target of tid's module in an eden-duo-companions checkout (native/modules/CMakeLists.txt), or None"""
    text = (Path(checkout) / 'native/modules/CMakeLists.txt').read_text(encoding='utf-8')
    for target, title in MODULE.findall(text):
        if title.upper() == tid.upper():
            return target
    return None


def needs_module(package_zip):
    with zipfile.ZipFile(package_zip) as z:
        for n in z.namelist():
            if n.endswith('dualscreen/manifest.json'):
                return bool(json.loads(z.read(n)).get('module'))
    raise CompanionError(f'{package_zip.name} has no dualscreen/manifest.json')


def update_checkout(dirs, log=print):
    src = dirs.root / 'companions-src'
    if (src / '.git').is_dir():
        subprocess.run(['git', '-C', str(src), 'pull', '-q', '--ff-only'], check=False)
    else:
        subprocess.run(['git', 'clone', '-q', '--depth', '1', SOURCE, str(src)], check=True)
    return src


def install(tid, dirs, log=print):
    """Downloads, builds and installs tid's companion; returns the installed folder, or None when the game has none"""
    from . import host as hostmod
    rel = newest(tid)
    if rel is None:
        log(f'no companion released for {tid}')
        return None
    name, url, ver, sha = rel
    dl = dirs.root / 'companions-dl'
    dl.mkdir(parents=True, exist_ok=True)
    zpath = dl / name
    if not zpath.is_file():
        log(f'downloading {name}')
        data, _ = _get(url)
        if sha and hashlib.sha256(data).hexdigest() != sha.lower():
            raise CompanionError(f'{name}: sha256 does not match the release')
        tmp = zpath.with_suffix('.part')
        tmp.write_bytes(data)
        os.replace(tmp, zpath)
    m = ASSET.match(name)
    pkg_name = m.group(2) or f'DualScreen-{tid.upper()}'
    dirs.companions.mkdir(parents=True, exist_ok=True)
    if not needs_module(zpath):
        dest = dirs.companions / pkg_name
        tmp = dirs.companions / (pkg_name + '.new')
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(zpath) as z:
            z.extractall(tmp)
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
        log(f'companion {pkg_name} {ver} installed (no native module)')
        return dest
    src = update_checkout(dirs, log)
    target = module_target(src, tid)
    if target is None:
        raise CompanionError(f'{pkg_name} has a native module, but eden-duo-companions has no CMake target for {tid}')
    podman, img = hostmod.ensure_image(log)
    work = dirs.root / 'companions-build'
    work.mkdir(parents=True, exist_ok=True)
    out = work / 'out'
    before = {p.name: p.stat().st_mtime for p in out.glob('*.so')} if out.is_dir() else {}
    log(f'building {target} for linux-aarch64')
    hostmod._run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-v', f'{REPO}:/src:ro', '-v', f'{src}:/edc:ro', '-v', f'{work}:/work', img,
                  'bash', '/src/linux/companions/build_modules.sh', '/edc', '/work', target], log)
    so = out / f'{tid.upper()}.so'
    if not so.is_file():
        new = [p for p in out.glob('*.so') if before.get(p.name) != p.stat().st_mtime]
        if len(new) != 1:
            raise CompanionError(f'the build of {target} left no single new module in {out}')
        so = new[0]
    r = subprocess.run([sys.executable, str(REPO / 'linux/companions/repack.py'), str(zpath), '--module', f'linux-aarch64={so}', '--root', str(dirs.companions),
                        '--name', pkg_name], capture_output=True, text=True)
    for line in (r.stdout + r.stderr).splitlines():
        log(line)
    if r.returncode:
        raise CompanionError(f'repack.py failed for {pkg_name}')
    log(f'companion {pkg_name} {ver} installed with its linux-aarch64 module')
    return dirs.companions / pkg_name
