"""Removing a game: its prepared files only (what Prepare made: the pack, builds with mods, shader cache, the direct folder, its companion), or the game
entirely (also its game files: the .nsp / .xci / .nup files of this title, its mods, logs, icon and settings). Saves are never removed, and nothing under
Lepton is touched. A game file that also holds another title's content stays."""
import fcntl
import json
import os
import shutil
from pathlib import Path

from . import mods as modsmod, nupinfo, pack as packmod


class RemoveError(Exception):
    pass


def _companions(dirs, tid):
    out = []
    for d in sorted(dirs.companions.iterdir()) if dirs.companions.is_dir() else []:
        try:
            m = json.loads((d / 'dualscreen' / 'manifest.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if str(m.get('title_id', '')).upper() == tid:
            out.append(d)
    return out


def prepared(game, dirs):
    """The paths Prepare made for the game, all under the data folder (those that exist)"""
    tid = game.title_id.upper()
    paths = [dirs.pack(tid), dirs.packs / f'{tid}.partial', dirs.packs / f'{tid}.replaced', *sorted(dirs.packs.glob(f'{tid}-mod-*')),
             dirs.work / f'{tid}-work', dirs.aoc / tid, dirs.temp / tid, dirs.root / 'ctl' / f'{tid}.txt', *_companions(dirs, tid)]
    if game.direct is not None:
        paths.append(Path(game.direct))
    return [p for p in paths if p.exists() or p.is_symlink()]


def _own(info, tid):
    return all(nupinfo.base_of(p.title_id) == tid for p in info.packages)


def game_files(game):
    """(the game files of this title, the ones left because they also hold another title's content)"""
    tid = game.title_id.upper()
    files, shared = [], []
    for f in game.files:
        (files if _own(f, tid) else shared).append(f.path)
    if game.direct is not None:   # a direct game's files, named by its manifest, even outside today's game folders
        try:
            files += [Path(f) for f in packmod.Direct(game.direct).files() if os.path.isfile(f) and Path(f) not in files and Path(f) not in shared]
        except (packmod.PackError, OSError):
            pass
    return files, shared


def everything(game, dirs):
    """prepared() and, under the data folder, the title's mods, logs and icon, and the work folder the packer keeps beside an imported .nup"""
    tid = game.title_id.upper()
    paths = prepared(game, dirs) + [modsmod.root(dirs, tid), dirs.icons / f'{tid}.png']
    paths += sorted(dirs.logs.glob(f'{tid}-*.log')) if dirs.logs.is_dir() else []
    for f in game_files(game)[0]:
        w = f.parent / f'{tid}-work'
        if dirs.root.resolve() in f.resolve().parents and w.is_dir():
            paths.append(w)
    return [p for p in dict.fromkeys(paths) if p.exists() or p.is_symlink()]


def size(p):
    p = Path(p)
    if p.is_symlink() or p.is_file():
        return p.lstat().st_size
    n = 0
    for top, _, names in os.walk(p):
        for name in names:
            try:
                n += os.lstat(os.path.join(top, name)).st_size
            except OSError:
                pass
    return n


def summary(game, dirs):
    """What the manager's Remove dialog shows: the bytes of the prepared files and of everything, and the game files' names"""
    prep = prepared(game, dirs)
    files, shared = game_files(game)
    rest = everything(game, dirs)
    return {'prepared': bool(prep), 'prepared_size': sum(size(p) for p in prep),
            'files': [str(f) for f in files], 'shared': [str(f) for f in shared],
            'all_size': sum(size(p) for p in rest) + sum(size(f) for f in files),
            'saves': dirs.save(game.title_id).is_dir()}


def _delete(p, log):
    p = Path(p)
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)   # links inside (aoc/) are removed, not followed
    else:
        p.unlink()
    log(f'removed {p}')


def _prune(folder, stop):
    """Removes folder and the folders above it while they are empty, up to (not including) one of stop; a folder under none of them stays"""
    folder = Path(folder)
    while folder not in stop and folder != folder.parent and any(s in folder.parents for s in stop):
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def remove(game, settings, dirs, all_files=False, log=print):
    """Deletes the game's prepared files, or (all_files) the game entirely. Its saves stay. Returns the number of paths removed"""
    tid = game.title_id.upper()
    root = dirs.root.resolve()
    dirs.work.mkdir(parents=True, exist_ok=True)
    with open(dirs.work / f'{tid}.lock', 'w') as lock:   # not while it is being prepared
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RemoveError(f'{game.name} is being prepared') from None
        paths = everything(game, dirs) if all_files else prepared(game, dirs)
        for p in paths:   # what remove() deletes itself is always under the data folder, never the saves
            r = p.parent.resolve() / p.name
            if root not in r.parents or r == dirs.saves.resolve() or dirs.saves.resolve() in r.parents:
                raise RemoveError(f'not removing {p}: it is outside the data folder')
        files, shared = game_files(game) if all_files else ([], [])
        n = 0
        for p in paths + files:
            _delete(p, log)
            n += 1
        for f in shared:
            log(f'kept {f}: it also holds another game')
        stop = {Path(os.path.expanduser(d)) for d in settings['game_dirs']} | {dirs.games}   # emptied game subfolders go, never a game folder itself
        for p in paths + files:
            _prune(p.parent, stop)
    (dirs.work / f'{tid}.lock').unlink(missing_ok=True)
    if all_files and settings['games'].pop(tid, None) is not None:
        settings.save()
    if dirs.save(tid).is_dir():
        log(f'its saves stay in {dirs.save(tid)}')
    return n
