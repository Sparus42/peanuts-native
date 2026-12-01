"""Getting a game a pack: copying the one the Android app made under Lepton (read only there), or building one here."""
import fcntl
import os
import re
import shlex
import shutil

from . import pack as packmod


class PrepareError(Exception):
    pass


def adopt(tid, dirs, lepton, log=print):
    """Copies Lepton's pack of tid into the data folder's packs/<tid> (a pack there is replaced only once the copy is whole). Returns the Pack"""
    tid = tid.upper()
    if lepton is None:
        raise PrepareError('this game cannot be built on Linux yet, and no Peanuts Android app data was found under Lepton to copy its pack from')
    src = lepton.pack(tid)
    if packmod.find(src) is None:
        raise PrepareError(f'Lepton has no usable pack for {tid} ({src})')
    dest = dirs.pack(tid)
    tmp = dest.with_name(dest.name + '.partial')
    shutil.rmtree(tmp, ignore_errors=True)
    dirs.packs.mkdir(parents=True, exist_ok=True)
    log(f'copying {src} to {dest}')
    shutil.copytree(src, tmp, symlinks=True)
    if packmod.find(tmp) is None:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PrepareError(f'the copy of {src} is not a whole pack')
    old = dest.with_name(dest.name + '.replaced')
    if dest.exists():
        shutil.rmtree(old, ignore_errors=True)
        os.replace(dest, old)
    os.replace(tmp, dest)
    shutil.rmtree(old, ignore_errors=True)
    return packmod.Pack(dest)


def folder_name(name):
    """A folder name for a game: marks such as ™ and ® dropped, other characters outside letters, digits and ' -_.' made '-'"""
    name = re.sub(r'[\u2122\u00ae\u00a9]', '', name)
    name = ''.join(c if c.isalnum() or c in ' -_.' else '-' for c in name)
    return re.sub(r'-{2,}', '-', name).strip(' -.')


def _inputs(game, settings):
    """The files a build starts from: the newest .nup that holds the game, else every NSP / XCI of the title (base, updates, add-ons)"""
    nups = [f for f in game.files if f.path.suffix.lower() == '.nup']
    if nups:
        return [max(nups, key=lambda f: ((f.newest_update or 0), f.path.stat().st_mtime)).path]
    return [f.path for f in game.files]


def build_pack(game, settings, dirs, log=print, jobs=None):
    """Builds the game's pack on this device with the PC builder (peanuts/scripts/peanuts_build.py) in the build container: NSP files are imported
    into a .nup under the data folder's games/<name>/ first. The game folders are mounted read only. The new pack replaces packs/<title ID> only
    once it is whole. Returns the Pack"""
    import subprocess
    from pathlib import Path
    from . import host as hostmod
    from .paths import REPO
    tid = game.title_id
    if not dirs.prod_keys.is_file():
        raise PrepareError('no prod.keys: add your keys in Setup (or `peanuts setup --keys <prod.keys>`)')
    inputs = _inputs(game, settings)
    if not inputs:
        raise PrepareError(f'{game.name}: no game files')
    podman, img = hostmod.ensure_image(log)
    mounts, mapped = [], []
    roots = {}
    work = dirs.work / f'{tid}-work'
    out = work / 'android-pack'
    work.mkdir(parents=True, exist_ok=True)
    for p in inputs:
        p = Path(p).resolve()
        if dirs.root.resolve() in p.parents:
            mapped.append('/data/' + str(p.relative_to(dirs.root.resolve())))
            continue
        if p.suffix.lower() == '.nup':
            # the packer keeps its NRO work beside the .nup (<folder>/<title ID>-work): the .nup alone, read only, in a folder of the container whose
            # <title ID>-work is this data folder's, so the game folder is never written to
            mounts += ['-v', f'{p}:/nupin/{p.name}:ro', '-v', f'{work}:/nupin/{tid.upper()}-work']
            mapped.append(f'/nupin/{p.name}')
            continue
        parent = p.parent
        if parent not in roots:
            roots[parent] = f'/in/{len(roots)}'
            mounts += ['-v', f'{parent}:{roots[parent]}:ro']
        mapped.append(f'{roots[parent]}/{p.name}')
    name = folder_name(game.name) or tid
    (dirs.games / name).mkdir(parents=True, exist_ok=True)
    q = shlex.quote
    args = ' '.join(q(a) for a in mapped)
    script = ('set -e; git config --global --add safe.directory /src; '
              f'PEANUTS_PYTHON=/opt/peanuts-env/bin/python /src/peanuts/scripts/peanuts-build.sh {args} '
              f"--keys /data/keys/prod.keys --nup {q('/data/games/' + name)} -- --out {q(f'/data/work/{tid}-work/android-pack')}"
              + (f' -j {jobs} -J {jobs}' if jobs else ''))
    hostmod._run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-e', f'J={jobs or 8}', '-v', f'{REPO}:/src', '-v', f'{dirs.root}:/data', *mounts,
                  img, 'bash', '-c', script], log)
    p = packmod.find(out)
    if p is None:
        raise PrepareError(f'the build made no pack in {out}')
    dest = dirs.pack(tid)
    old = dest.with_name(dest.name + '.replaced')
    shutil.rmtree(old, ignore_errors=True)
    if dest.exists():
        os.replace(dest, old)
    shutil.copytree(out, dest, symlinks=True)
    shutil.rmtree(old, ignore_errors=True)
    log(f'pack ready: {dest}')
    return packmod.Pack(dest)


def pc_buildable(tid):
    """Whether the PC builder can make this game's pack: not when its shaders need a boot step on the device (GLSLC capture, Unreal archives), BUILDER.md"""
    from .paths import REPO
    f = REPO / 'dm/games' / tid.upper() / 'shader_map.tsv'
    if not f.is_file():
        return False
    text = f.read_text(encoding='utf-8', errors='replace')
    return '/glslc_capture/' not in text and '/ue_shaders/' not in text


def prepare(game, settings, dirs, lepton, log=print, source='auto', companion=True, jobs=None):
    """Gets the game a pack (built here, or copied from Lepton when it cannot be built here or source='lepton'), then its companion. Returns how"""
    tid = game.title_id
    # one prepare per game at a time (the command line and the manager can both start one)
    dirs.work.mkdir(parents=True, exist_ok=True)
    with open(dirs.work / f'{tid}.lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PrepareError(f'{game.name} is already being prepared') from None
        return _prepare(game, settings, dirs, lepton, log, source, companion, jobs)


def _prepare(game, settings, dirs, lepton, log, source, companion, jobs):
    tid = game.title_id
    if source == 'lepton' or (source == 'auto' and not pc_buildable(tid)):
        if source == 'auto':
            log(f'{game.name}: its shaders need a step on the device, so this device cannot build its pack yet; copying the one from Lepton')
        adopt(tid, dirs, lepton, log)
        how = 'copied from Lepton'
    else:
        build_pack(game, settings, dirs, log, jobs)
        how = 'built'
    if companion:
        from . import companion as comp
        try:
            comp.install(tid, dirs, log)
        except Exception as e:   # a companion never stops a game from being prepared
            log(f'[RED] companion: {e}')
    return how
