"""Prebuilt releases (linux/release/README.md): a GitHub release whose files include peanuts-linux-<version>-aarch64.tar.gz (the generic nxhost, every
game's profile and nximport_cli, built in CI from the release's tag). Releases are looked for in every repository of settings 'release_repos' (default:
this checkout's origin and the upstream Peanuts Native repository, which this port may be merged into); a release counts when it has that archive,
whatever its tag is called, and the newest published one wins. The manager follows a channel (settings 'channel'):

  release      the newest release (the default): the checkout is moved to its tag and its host downloaded, so nothing is built here
  prerelease   the same, releases GitHub marks as prereleases included
  main         origin's main branch, its host built here in the build container (as before releases)

A checkout and a host always come from the same commit: a downloaded host goes to host/<commit>/, the folder `peanuts host build` would make for it.
A release without an archive (or none at all yet) falls back to building here."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

from . import host as hostmod
from .paths import REPO

CHANNELS = ('release', 'prerelease', 'main')
ARCHIVE = re.compile(r'^peanuts-linux-.+-aarch64\.tar\.gz$')
DEFAULT_REPO = 'Sparus42/peanuts-native'
UPSTREAM = 'igawa6/peanuts-native'


class ReleaseError(Exception):
    pass


def channel(settings):
    c = settings.get('channel', 'release')
    return c if c in CHANNELS else 'release'


def repo_slug():
    """owner/name of the checkout's origin on GitHub (a fork's own releases), else this repository"""
    url = hostmod._git('config', '--get', 'remote.origin.url').stdout.strip()
    m = re.search(r'github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$', url)
    return f'{m.group(1)}/{m.group(2)}' if m else DEFAULT_REPO


def _get(url, accept='application/vnd.github+json'):
    req = urllib.request.Request(url, headers={'Accept': accept, 'User-Agent': 'peanuts-linux'})
    try:
        return urllib.request.urlopen(req, timeout=60)
    except (urllib.error.URLError, OSError) as e:
        raise ReleaseError(f'cannot reach GitHub ({e})') from None


def sources(settings):
    """The repositories releases are looked for in: settings 'release_repos', else origin and upstream"""
    repos = settings.get('release_repos') or [repo_slug(), UPSTREAM]
    return list(dict.fromkeys(r.strip('/') for r in repos if re.fullmatch(r'[\w.-]+/[\w.-]+', r.strip('/'))))


def releases(settings):
    """The published releases with a Linux archive in every source, newest first:
    {'repo', 'tag', 'prerelease', 'published', 'assets': {name: (url, sha256 or None)}}. A source that cannot be reached is left out (with
    the error in the result's .errors); ReleaseError when none can be"""
    out, errors = [], []
    for repo in sources(settings):
        try:
            with _get(f'https://api.github.com/repos/{repo}/releases?per_page=100') as r:
                body = json.loads(r.read())
        except (ReleaseError, ValueError) as e:
            errors.append(f'{repo}: {e}')
            continue
        for r in body if isinstance(body, list) else []:
            assets = {}
            for a in r.get('assets', []):
                dig = a.get('digest') or ''
                assets[a['name']] = (a['browser_download_url'], dig[7:] if dig.startswith('sha256:') else None)
            if r.get('draft') or not r.get('tag_name') or not any(ARCHIVE.match(n) for n in assets):
                continue
            out.append({'repo': repo, 'tag': r['tag_name'], 'prerelease': bool(r.get('prerelease')),
                        'published': r.get('published_at') or '', 'assets': assets})
    if errors and len(errors) == len(sources(settings)):
        raise ReleaseError('; '.join(errors))
    out = Releases(sorted(out, key=lambda r: r['published'], reverse=True))
    out.errors = errors
    return out


class Releases(list):
    errors = ()


def newest(ch, rels):
    for r in rels:
        if ch == 'prerelease' or not r['prerelease']:
            return r
    return None


def find(rels, name):
    """A release by tag, or by <owner>/<repo>@<tag>; origin's first when two repositories have the tag"""
    repo, _, tag = name.rpartition('@')
    hits = [r for r in rels if r['tag'] == tag and (not repo or r['repo'].lower() == repo.lower())]
    hits.sort(key=lambda r: r['repo'] != repo_slug())
    return hits[0] if hits else None


def label(rel):
    """How a release is shown: its tag, with its repository when it is not origin's"""
    return rel['tag'] if rel['repo'].lower() == repo_slug().lower() else f'{rel["repo"]}@{rel["tag"]}'


def installed(dirs):
    """(repo, tag) of the release the current host came from, when the checkout is still at its commit; else None"""
    hd = hostmod.current(dirs)
    f = hd / 'release' if hd else None
    if f is None or not f.is_file() or hd.name != hostmod.commit():
        return None
    c = f.read_text().split()
    return (c[0], c[1]) if len(c) == 2 else None


def describe(dirs):
    """What the manager shows: the release, or main and the commit"""
    cur = installed(dirs)
    if cur:
        return label({'repo': cur[0], 'tag': cur[1]})
    return f'main {hostmod.commit()}'


def _tracked_changes():
    return hostmod._git('status', '--porcelain', '--untracked-files=no').stdout.strip()


def checkout(rel, log=print):
    """Moves the checkout to a release's tag (detached), fetched from the release's repository"""
    tag = rel['tag']
    if hostmod._git('fetch', '--quiet', '--force', f'https://github.com/{rel["repo"]}', f'+refs/tags/{tag}:refs/tags/{tag}', log=log).returncode:
        raise ReleaseError(f'git fetch of {tag} failed')
    if _tracked_changes():
        raise ReleaseError('this checkout has local changes; not moving it (see git status)')
    old = hostmod.commit()
    if hostmod._git('checkout', '--quiet', '--detach', f'refs/tags/{tag}', log=log).returncode:
        raise ReleaseError(f'git checkout {tag} failed')
    new = hostmod.commit()
    log(f'checkout: {label(rel)} ({new}), already there' if new == old else f'checkout: {old} -> {label(rel)} ({new})')


def to_main(log=print):
    """Back on the main branch (after releases), then to its upstream"""
    if hostmod._git('symbolic-ref', '-q', 'HEAD').returncode:
        if _tracked_changes():
            raise ReleaseError('this checkout has local changes; not moving it (see git status)')
        old = hostmod.commit()
        hostmod._git('fetch', '--quiet', 'origin', 'main', log=log)
        if hostmod._git('checkout', '--quiet', '-B', 'main', '--track', 'origin/main', log=log).returncode:
            raise ReleaseError('git checkout main failed')
        log(f'checkout: {old} (a release) -> main {hostmod.commit()}')
    hostmod.update_checkout(log)


def _sums(rel):
    """name -> sha256 from the release's SHA256SUMS, and the digests GitHub keeps of each file"""
    out = {n: d for n, (u, d) in rel['assets'].items() if d}
    if 'SHA256SUMS' in rel['assets']:
        with _get(rel['assets']['SHA256SUMS'][0], 'application/octet-stream') as r:
            for line in r.read().decode('utf-8', 'replace').splitlines():
                c = line.split()
                if len(c) == 2 and re.fullmatch(r'[0-9a-f]{64}', c[0]):
                    name = c[1].lstrip('*')
                    if name in out and out[name] != c[0]:
                        raise ReleaseError(f'SHA256SUMS and GitHub disagree about {name}')
                    out[name] = c[0]
    return out


def install_host(dirs, rel, log=print):
    """Downloads the release's archive (checked against its sha256), unpacks it into host/<commit> and makes it current. The checkout must be at the
    release's tag. Returns the host folder"""
    c = hostmod.commit()
    have = dirs.host / c
    if (have / 'nxhost').is_file():
        log(f'host {c} ({label(rel)}) is already here')
        (have / 'release').write_text(f'{rel["repo"]} {rel["tag"]}\n')
        hostmod.use(dirs, c)
        return have
    names = [n for n in rel['assets'] if ARCHIVE.match(n)]
    if len(names) != 1:
        raise ReleaseError(f'{label(rel)} has no Linux archive')
    name = names[0]
    want = _sums(rel).get(name)
    if not want:
        raise ReleaseError(f'{label(rel)} has no checksum for {name}')
    dirs.host.mkdir(parents=True, exist_ok=True)
    part = dirs.host / '.download.tar.gz'
    h, n = hashlib.sha256(), 0
    log(f'downloading {name}')
    with _get(rel['assets'][name][0], 'application/octet-stream') as r, open(part, 'wb') as f:
        while chunk := r.read(1 << 20):
            h.update(chunk)
            f.write(chunk)
            n += len(chunk)
    if h.hexdigest() != want:
        part.unlink()
        raise ReleaseError(f'{name}: checksum mismatch (got {h.hexdigest()}, expected {want})')
    log(f'{n >> 20} MB, sha256 checked')
    tmp = dirs.host / f'.{c}.new'
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        with tarfile.open(part, 'r:gz') as t:
            t.extractall(tmp, filter='data')
        tops = [p for p in tmp.iterdir() if p.is_dir()]
        if len(tops) != 1 or not (tops[0] / 'nxhost').is_file():
            raise ReleaseError(f'{name} has no nxhost')
        top = tops[0]
        built = (top / 'commit').read_text().strip() if (top / 'commit').is_file() else ''
        if built != c:
            raise ReleaseError(f'{name} was built from {built or "an unknown commit"}, the checkout is at {c}')
        (top / 'release').write_text(f'{rel["repo"]} {rel["tag"]}\n')
        for exe in ('nxhost', 'nximport_cli'):
            if (top / exe).is_file():
                os.chmod(top / exe, 0o755)
        shutil.rmtree(have, ignore_errors=True)
        os.replace(top, have)
        os.utime(have)   # builds() orders hosts by this: the archive's own time is the CI build's
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        part.unlink(missing_ok=True)
    hostmod.use(dirs, c)
    hostmod.prune(dirs, keep=2)
    log(f'host {c} ({label(rel)}) installed')
    return have


def _build_if_needed(dirs, log, jobs=None):
    c = hostmod.commit()
    cur = hostmod.current(dirs)
    if cur is not None and cur.name == c:
        log(f'host {c} is already built')
    elif (dirs.host / c / 'nxhost').is_file():
        hostmod.use(dirs, c)
        log(f'host {c}: using the one built before')
    else:
        hostmod.build(dirs, log=log, jobs=jobs)


def update(settings, dirs, to=None, log=print, jobs=None, build=True):
    """What Update Peanuts does before the Steam sync: the checkout to the channel's newest (or to the tag `to`, for going back), and its host.
    build=False (install.sh) leaves a host that cannot be downloaded to Setup's build"""
    ch = channel(settings)

    def here():
        if build:
            _build_if_needed(dirs, log, jobs)
        else:
            log('the host is built later: Setup, Get Peanuts')
    if to is None and ch == 'main':
        to_main(log)
        return here()
    rels = releases(settings)
    for e in rels.errors:
        log(f'releases not checked in {e}')
    rel = find(rels, to) if to else newest(ch, rels)
    if rel is None:
        if to:
            raise ReleaseError(f'no release {to} (peanuts update --list shows them)')
        log('no Linux release yet: following main')
        to_main(log)
        return here()
    checkout(rel, log)
    try:
        install_host(dirs, rel, log)
    except ReleaseError as e:
        log(f'{e}: building the host here instead' if build else str(e))
        here()


def ensure_host(settings, dirs, log=print, jobs=None):
    """Setup's host step: on a release channel, what Update Peanuts does (a fresh clone of main moves to the newest release); on main, a build here"""
    if channel(settings) == 'main':
        return hostmod.build(dirs, log=log, jobs=jobs)
    return update(settings, dirs, log=log, jobs=jobs)


def available(settings, dirs):
    """The newer release the channel offers (as label() shows it), or '' (also on main, and when GitHub cannot be reached)"""
    ch = channel(settings)
    if ch == 'main':
        return ''
    try:
        rels = releases(settings)
    except ReleaseError:
        return ''
    rel = newest(ch, rels)
    if rel is None:
        return ''
    cur = installed(dirs)
    if cur:
        if (rel['repo'].lower(), rel['tag']) == (cur[0].lower(), cur[1]):
            return ''
        mine = next((r for r in rels if (r['repo'].lower(), r['tag']) == (cur[0].lower(), cur[1])), None)
        if mine is not None and mine['published'] >= rel['published']:
            return ''
    return label(rel)
