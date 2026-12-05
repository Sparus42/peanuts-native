"""Prebuilt releases (linux/release/README.md): a GitHub release whose files include peanuts-linux-<version>-aarch64.tar.gz (the generic nxhost, every
game's profile and nximport_cli, built in CI from the release's tag). Releases are looked for in every repository of settings 'release_repos' (default:
this checkout's origin and the upstream Peanuts Native repository, which this port may be merged into); a release counts when it has that archive,
whatever its tag is called, and the newest published one wins. The manager follows a channel (settings 'channel'):

  release      the newest release (the default of a release package): it is installed, or a git clone moved to its tag and its host downloaded
  prerelease   the same, releases GitHub marks as prereleases included
  main         a git clone's own branch (pulled from its upstream; main after a release's tag when there was none), its host built here in
               the build container (a git clone only, and its default)

Two kinds of install:
- a release package (what testers get; no git): the archive holds the host and the Linux part of the source tree (src/), unpacked into
  <data>/app/<commit> with <data>/app/current pointing at the one ~/.local/bin/peanuts runs, and the host into host/<commit>. An update replaces both.
- a git clone (development, and the main channel): the checkout is moved to the release's tag and only the archive's host is used.
A source tree and a host always come from the same commit."""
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
ARCHIVE = re.compile(r'^peanuts-linux-(?:.+-)?aarch64\.tar\.gz$')
DEFAULT_REPO = 'Sparus42/peanuts-native'
UPSTREAM = 'igawa6/peanuts-native'


class ReleaseError(Exception):
    pass


def channel(settings):
    """The settings' channel; without one, release for a release package and main for a git clone (running from the repository follows main)"""
    c = settings.get('channel')
    if c in CHANNELS:
        return c
    return 'release' if packaged() else 'main'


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
    if f is None or not f.is_file() or hd.name != current_commit(dirs):
        return None
    c = f.read_text().split()
    return (c[0], c[1]) if len(c) == 2 else None


def describe(dirs):
    """What the manager shows: the release, or main and the commit"""
    cur = installed(dirs)
    if cur:
        return label({'repo': cur[0], 'tag': cur[1]})
    return f'main {current_commit(dirs)}'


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
    """The `main` channel: the checkout follows its own branch's upstream (`git pull`, as before releases). A checkout left at a release's tag
    (detached) goes back to the branch it was on before (git's @{-1}), else to main"""
    if hostmod._git('symbolic-ref', '-q', 'HEAD').returncode:
        if _tracked_changes():
            raise ReleaseError('this checkout has local changes; not moving it (see git status)')
        old = hostmod.commit()
        prev = hostmod._git('rev-parse', '--abbrev-ref', '@{-1}').stdout.strip()
        if prev and prev != 'HEAD' and hostmod._git('show-ref', '--verify', '-q', f'refs/heads/{prev}').returncode == 0:
            if hostmod._git('checkout', '--quiet', prev, log=log).returncode:
                raise ReleaseError(f'git checkout {prev} failed')
        else:
            prev = 'main'
            hostmod._git('fetch', '--quiet', 'origin', 'main', log=log)
            if hostmod._git('checkout', '--quiet', '-B', 'main', '--track', 'origin/main', log=log).returncode:
                raise ReleaseError('git checkout main failed')
        log(f'checkout: {old} (a release) -> {prev} {hostmod.commit()}')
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


def packaged():
    """True when this source tree is a release package (no git): updates replace the whole package, not only the host"""
    return not (REPO / '.git').exists()


def current_commit(dirs):
    """The commit of the source tree games and the next start of the manager use: the current package, else this tree"""
    f = dirs.root / 'app' / 'current' / 'commit'
    if packaged() and f.is_file():
        return f.read_text().strip()
    return hostmod.commit()


def download(dirs, rel, log=print):
    """The release's archive into the data folder, checked against its sha256; returns its path"""
    names = [n for n in rel['assets'] if ARCHIVE.match(n)]
    if len(names) != 1:
        raise ReleaseError(f'{label(rel)} has no Linux archive')
    name = names[0]
    want = _sums(rel).get(name)
    if not want:
        raise ReleaseError(f'{label(rel)} has no checksum for {name}')
    dirs.root.mkdir(parents=True, exist_ok=True)
    part = dirs.root / '.download.tar.gz'
    h, n = hashlib.sha256(), 0
    log(f'downloading {name}')
    try:
        with _get(rel['assets'][name][0], 'application/octet-stream') as r, open(part, 'wb') as f:
            while chunk := r.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
                n += len(chunk)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if h.hexdigest() != want:
        part.unlink()
        raise ReleaseError(f'{name}: checksum mismatch (got {h.hexdigest()}, expected {want})')
    log(f'{n >> 20} MB, sha256 checked')
    return part


def _top(folder):
    """The package folder of an unpacked archive (host/nxhost and commit in it)"""
    tops = [p for p in Path(folder).iterdir() if p.is_dir()]
    if len(tops) == 1 and (tops[0] / 'host' / 'nxhost').is_file() and (tops[0] / 'commit').is_file():
        return tops[0]
    raise ReleaseError('the archive is not a Peanuts Linux package (no host/nxhost)')


def _move_or_copy(src, dest, copy):
    tmp = dest.parent / f'.{dest.name}.new'
    shutil.rmtree(tmp, ignore_errors=True)
    if copy:
        shutil.copytree(src, tmp, symlinks=True)
    else:
        os.replace(src, tmp)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)
    os.utime(dest)   # hosts and packages are ordered by this: the archive's own time is the CI build's


def _switch(link, name):
    tmp = link.parent / f'.{link.name}.new'
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    os.symlink(name, tmp)
    os.replace(tmp, link)


def place(dirs, top, release_id, with_src, log=print, copy=False):
    """Installs an unpacked package: its host into host/<commit> and, with_src, its source tree into app/<commit>; both made current.
    release_id: 'owner/repo tag'. copy: leave the package folder as it is (install.sh runs from it). Returns the commit"""
    top = Path(top)
    c = (top / 'commit').read_text().strip()
    if not with_src and c != hostmod.commit():
        raise ReleaseError(f'the package was built from {c}, this checkout is at {hostmod.commit()}')
    hd = dirs.host / c
    if not (hd / 'nxhost').is_file():
        dirs.host.mkdir(parents=True, exist_ok=True)
        _move_or_copy(top / 'host', hd, copy)
        for exe in ('nxhost', 'nximport_cli'):
            if (hd / exe).is_file():
                os.chmod(hd / exe, 0o755)
    (hd / 'release').write_text(release_id + '\n')
    hostmod.use(dirs, c)
    hostmod.prune(dirs, keep=2)
    if with_src:
        app = dirs.root / 'app'
        app.mkdir(parents=True, exist_ok=True)
        if not (app / c / 'commit').is_file():
            _move_or_copy(top / 'src', app / c, copy)
            (app / c / 'commit').write_text(c + '\n')
        _switch(app / 'current', c)
        prune_app(dirs)
    log(f'Peanuts {label(dict(zip(("repo", "tag"), release_id.split())))} ({c}) installed')
    return c


def prune_app(dirs, keep=2):
    """Old packages: the newest `keep`, the current one and the one this manager runs from stay"""
    app = dirs.root / 'app'
    cur = (app / 'current').resolve()
    pkgs = sorted((p for p in app.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith('.')), key=lambda p: p.stat().st_mtime)
    for p in pkgs[:-keep]:
        if p.resolve() not in (cur, REPO.resolve()):
            shutil.rmtree(p, ignore_errors=True)


def install_release(dirs, rel, log=print, with_src=None):
    """Downloads a release and installs its host (and, for a package install, its source tree). Returns the commit"""
    with_src = packaged() if with_src is None else with_src
    part = download(dirs, rel, log)
    tmp = dirs.root / '.unpack'
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        with tarfile.open(part, 'r:gz') as t:
            t.extractall(tmp, filter='data')
        return place(dirs, _top(tmp), f'{rel["repo"]} {rel["tag"]}', with_src, log)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        part.unlink(missing_ok=True)


def install_from(dirs, folder, log=print):
    """install.sh of an unpacked package: installs it from where it was unpacked (copied, so that folder stays usable)"""
    top = Path(folder).resolve()
    rid = (top / 'release').read_text().split() if (top / 'release').is_file() else []
    if len(rid) != 2:
        rid = [DEFAULT_REPO, 'local']
    return place(dirs, top, ' '.join(rid), True, log, copy=True)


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
    """What Update does before the Steam sync: the channel's newest release (or the release `to`, for going back). A release package is
    replaced as a whole; a git checkout is moved to the release's tag and gets its host. On main (a git checkout only), the checkout follows main and
    its host is built here. build=False (install.sh) leaves a host that cannot be downloaded to Setup's build. Returns True when the package changed"""
    ch = channel(settings)
    pkg = packaged()

    def here():
        if build:
            _build_if_needed(dirs, log, jobs)
        else:
            log('the host is built later: Setup, Get Peanuts')
    if to is None and ch == 'main':
        if pkg:
            raise ReleaseError('the main channel needs a git clone of the source (linux/launcher/README.md): this is a release package')
        to_main(log)
        return here()
    rels = releases(settings)
    for e in rels.errors:
        log(f'releases not checked in {e}')
    rel = find(rels, to) if to else newest(ch, rels)
    if rel is None:
        if to:
            raise ReleaseError(f'no release {to} (peanuts update --list shows them)')
        if pkg:
            log('no release found: nothing to update')
            return False
        log('no Linux release yet: following main')
        to_main(log)
        return here()
    cur = installed(dirs)
    if cur and (cur[0].lower(), cur[1]) == (rel['repo'].lower(), rel['tag']):
        log(f'Peanuts {label(rel)} is already installed')
        return False
    if pkg:
        install_release(dirs, rel, log, with_src=True)
        return True
    checkout(rel, log)
    if (dirs.host / hostmod.commit() / 'nxhost').is_file():
        hostmod.use(dirs, hostmod.commit())
        (dirs.host / hostmod.commit() / 'release').write_text(f'{rel["repo"]} {rel["tag"]}\n')
        log(f'host {hostmod.commit()} is already here')
        return False
    try:
        install_release(dirs, rel, log, with_src=False)
    except ReleaseError as e:
        log(f'{e}: building the host here instead' if build else str(e))
        here()
    return False


def ensure_host(settings, dirs, log=print, jobs=None):
    """Setup's host step: on a release channel, what Update does (a fresh clone of main moves to the newest release); on main, or for a git
    checkout whose host was built from another commit (a developer's branch switch), a build here"""
    cur = hostmod.current(dirs)
    if channel(settings) == 'main' or (cur is not None and cur.name != hostmod.commit() and not packaged()):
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
