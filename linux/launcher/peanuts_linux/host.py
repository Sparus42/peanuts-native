"""The generic nxhost: built from this checkout in a fedora:44 podman container (ArmadaOS has no compiler), one folder per commit, with every game's
runtime profile made from the same commit (a profile and a host of different schemas are a hard stop in the host, so they are always made together).

<data>/host/<commit>/nxhost             the host
<data>/host/<commit>/profiles/<id>.*    profile.bin, .seed, .pairs, .programs (dm/peanuts/profile/gen_runtime_profile.py; the pairs and programs as android/app/build.gradle makes them)
<data>/host/current -> <commit>         the one games start with; the one before stays until the next build, for `peanuts host use`"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .paths import REPO

import hashlib

CONTAINERFILE = Path(__file__).resolve().parents[1] / 'Containerfile'


def image():
    """The build image's tag: localhost/peanuts-build:44-<digest of the Containerfile>, so a changed Containerfile makes a new one"""
    return 'localhost/peanuts-build:44-' + hashlib.sha256(CONTAINERFILE.read_bytes()).hexdigest()[:10]


def ensure_image(log=print):
    """Makes the build image when it is not there yet; returns (podman, image)"""
    podman = shutil.which('podman')
    if not podman:
        raise HostError('podman is not installed')
    _pause_outside_steam(podman)
    img = image()
    if subprocess.run([podman, 'image', 'exists', img]).returncode:
        log(f'making the build image {img} (once; downloads Fedora packages)')
        _run([podman, 'build', '-t', img, '-f', str(CONTAINERFILE), str(CONTAINERFILE.parent)], log)
    return podman, img


def _pause_outside_steam(podman):
    """Rootless podman's first call after boot leaves a pause process (catatonit) running, which the nearest subreaper adopts. Under Steam
    that is the reaper of the manager's launch, which then waits on it forever: Steam shows the manager as running after it quits. So when
    there is no pause process yet, the first podman call runs from systemd's user manager (outside Steam's tree) and the pause process stays there"""
    pid = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'libpod' / 'tmp' / 'pause.pid'
    try:
        if Path(f'/proc/{int(pid.read_text().strip())}').exists():
            return
    except (OSError, ValueError):
        pass
    if shutil.which('systemd-run'):
        subprocess.run(['systemd-run', '--user', '--quiet', '--collect', '--wait', podman, 'info'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


HEX16 = re.compile(r'^[0-9a-fA-F]{16}$')


class HostError(Exception):
    pass


def commit():
    """The commit of this source tree: git's, or a release package's commit file (linux/release/README.md)"""
    if not (REPO / '.git').exists() and (REPO / 'commit').is_file():
        return (REPO / 'commit').read_text().strip() or 'local'
    try:
        c = subprocess.run(['git', '-C', str(REPO), 'rev-parse', '--short=12', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(['git', '-C', str(REPO), 'status', '--porcelain', '--untracked-files=no', '--', '.', ':!linux/launcher'],
                               capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return 'local'
    return c + ('-dirty' if dirty else '')


def _git(*args, log=None):
    r = subprocess.run(['git', '-C', str(REPO), *args], capture_output=True, text=True)
    if log:
        for line in (r.stdout + r.stderr).splitlines():
            log(line)
    return r


def update_checkout(log=print):
    """Brings this checkout to its upstream branch. The checkout is the manager's own: when it has commits the upstream lacks (a local merge, say),
    it is moved to the upstream anyway, as long as no tracked file has changes; the old commit stays in git's reflog. Returns (old, new) commit"""
    old = _git('rev-parse', 'HEAD').stdout.strip()
    if _git('fetch', '--quiet', log=log).returncode:
        raise HostError('git fetch failed')
    up = _git('rev-parse', '@{u}')
    if up.returncode:
        raise HostError('this checkout\'s branch has no upstream branch')
    up = up.stdout.strip()
    if _git('merge-base', '--is-ancestor', 'HEAD', up).returncode == 0:
        if _git('merge', '--ff-only', '--quiet', up, log=log).returncode:
            raise HostError('git merge --ff-only failed')
    elif _git('merge-base', '--is-ancestor', up, 'HEAD').returncode == 0:
        log('this checkout is ahead of its upstream branch: left as it is')
    else:
        if _git('status', '--porcelain', '--untracked-files=no').stdout.strip():
            raise HostError('this checkout has local changes and its own commits; not moving it (see git status)')
        log(f'this checkout had its own commits ({old[:12]}); moving it to the upstream branch')
        if _git('reset', '--keep', up, log=log).returncode:
            raise HostError('git reset --keep failed')
    new = _git('rev-parse', 'HEAD').stdout.strip()
    log(f'checkout: {old[:12]} -> {new[:12]}' if new != old else f'checkout: {new[:12]}, already up to date')
    return old, new


def current(dirs):
    """The folder of the host in use, or None"""
    link = dirs.host / 'current'
    if link.is_symlink() or link.is_dir():
        d = link.resolve()
        if (d / 'nxhost').is_file():
            return d
    return None


def use(dirs, name):
    d = dirs.host / name
    if not (d / 'nxhost').is_file():
        raise HostError(f'no host built at {d}')
    tmp = dirs.host / '.current.new'
    if tmp.is_symlink():
        tmp.unlink()
    os.symlink(name, tmp)
    os.replace(tmp, dirs.host / 'current')


def builds(dirs):
    # host/build is the container's build folder (it holds an nxhost too) and host/current a link: neither is a built host
    return sorted((p for p in dirs.host.iterdir() if p.name not in ('build', 'current') and not p.is_symlink() and (p / 'nxhost').is_file()),
                  key=lambda p: p.stat().st_mtime) if dirs.host.is_dir() else []


def profile_files(host_dir, tid):
    """DM_PROFILE_* for a title from a host folder; HostError when that host has no profile for it"""
    p = Path(host_dir) / 'profiles'
    prof = p / f'{tid}.profile.bin'
    if not prof.is_file():
        raise HostError(f'the host {Path(host_dir).name} has no profile for {tid}: build the host again (peanuts host build)')
    env = {'DM_PROFILE_PATH': str(prof)}
    for key, ext in (('DM_PROFILE_SEED', 'seed'), ('DM_PROFILE_PAIRS', 'pairs'), ('DM_PROFILE_PROGRAMS', 'programs')):
        f = p / f'{tid}.{ext}'
        env[key] = str(f) if f.is_file() and f.stat().st_size else ''
    return env


def make_profiles(out, repo=REPO, only=None, log=print):
    """Every profile's runtime files into out (or only the given title IDs); returns the title IDs made"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    gen = repo / 'dm/peanuts/profile/gen_runtime_profile.py'
    games = repo / 'dm/games'
    made = []
    for d in sorted(games.iterdir()):
        tid = d.name.upper()
        if not HEX16.match(d.name) or not (d / 'game.tsv').is_file() or (only and tid not in only):
            continue
        r = subprocess.run([sys.executable, str(gen), 'profile', d.name, str(out / f'{tid}.profile.bin')], capture_output=True, text=True)
        if r.returncode:
            log(f'profile {tid}: {(r.stderr or r.stdout).strip().splitlines()[-1:]}')
            continue
        subprocess.run([sys.executable, str(gen), 'seed', d.name, str(out / f'{tid}.seed')], capture_output=True)
        (out / f'{tid}.pairs').write_bytes(pairs(d))
        progs = d / 'vk_programs.bin'
        if progs.is_file() and progs.stat().st_size % 64 == 0:
            shutil.copyfile(progs, out / f'{tid}.programs')
        made.append(tid)
    return made


def pairs(profile_dir):
    """The vertex and pixel shader keys of shader_pairs.tsv and pso_pairs.tsv, 16 bytes a pair, each once, in the tables' order (as build.gradle makes .pairs)"""
    seen, out = set(), bytearray()
    for t in ('shader_pairs.tsv', 'pso_pairs.tsv'):
        f = Path(profile_dir) / t
        if not f.is_file():
            continue
        for line in f.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.startswith('#'):
                continue
            c = line.split()
            if len(c) >= 2 and HEX16.match(c[0]) and HEX16.match(c[1]) and (c[0] + c[1]) not in seen:
                seen.add(c[0] + c[1])
                out += bytes.fromhex(c[0] + c[1])
    return bytes(out)


def _run(cmd, log, **kw):
    log('$ ' + ' '.join(cmd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    for line in p.stdout:
        log(line.rstrip('\n'))
    if p.wait():
        raise HostError(f'{cmd[0]} {cmd[1]} failed (exit {p.returncode})')


def build(dirs, log=print, jobs=None):
    """Builds the generic host of this checkout's commit in the container, makes the profiles, and makes it current. Returns its folder"""
    podman, img = ensure_image(log)
    c = commit()
    out = dirs.host / c
    work = dirs.host / 'build'
    work.mkdir(parents=True, exist_ok=True)
    script = ('set -e; git config --global --add safe.directory /src; '
              'cmake -S /src/linux/host -B /build -G Ninja -DNX_GENERIC_HOST=ON -DCMAKE_BUILD_TYPE=Release >/build/configure.log 2>&1 || { tail -40 /build/configure.log; exit 1; }; '
              f'cmake --build /build {"-j " + str(jobs) if jobs else ""}; '
              # the importer too, as a release's host has it: the manager reads the icons of games that are only NSP files with it
              'cmake -S /src/dm/peanuts/import -B /build/import -G Ninja -DCMAKE_BUILD_TYPE=Release >/build/import-configure.log 2>&1 '
              f'&& cmake --build /build/import --target nximport_cli {"-j " + str(jobs) if jobs else ""} || echo "the importer was not built (game icons from NSP files need it)"')
    _run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-v', f'{REPO}:/src', '-v', f'{work}:/build', img, 'bash', '-c', script], log)
    built = work / 'nxhost'
    if not built.is_file():
        raise HostError(f'the build made no {built}')
    tmp = dirs.host / f'.{c}.new'
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    shutil.copy2(built, tmp / 'nxhost')
    if (work / 'import' / 'nximport_cli').is_file():
        shutil.copy2(work / 'import' / 'nximport_cli', tmp / 'nximport_cli')
    log('making the game profiles')
    made = make_profiles(tmp / 'profiles', log=log)
    log(f'{len(made)} profiles')
    (tmp / 'commit').write_text(c + '\n')
    shutil.rmtree(out, ignore_errors=True)
    os.replace(tmp, out)
    use(dirs, c)
    prune(dirs, keep=2)
    log(f'host {c} is current: {out / "nxhost"}')
    return out


def prune(dirs, keep=2):
    cur = current(dirs)
    for d in builds(dirs)[:-keep]:
        if cur is None or d.resolve() != cur:
            shutil.rmtree(d, ignore_errors=True)
