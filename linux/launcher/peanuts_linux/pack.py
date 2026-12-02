"""A pack folder (pack.tsv, as android/app's Pack.java reads it) and what the host needs from it with a game file: DM_ROMFS and the DLC links."""
import os
import re
from pathlib import Path

from . import nupinfo

FORMAT = '1'
DIRECT = 'nsp-direct.tsv'   # a game played from its NSP / XCI files where they are (peanuts/docs/NSP-DIRECT.md): ExeFS and this manifest only
NUP_REF = re.compile(r'^(?P<file>.*?\.(?:nup|nsp)):(?P<sel>base|update/\d+|addon/[0-9a-fA-F]{16})(?:/(?P<rest>.*))?$', re.I)


class PackError(Exception):
    pass


class Direct:
    """A direct game's folder (nximport_cli exefs): nsp-direct.tsv names the base, the update and the add-ons' files, which stay where they are"""
    def __init__(self, folder):
        self.dir = Path(folder)
        self.base = self.update = None
        self.aoc = {}   # add-on index -> its file
        rows = {}
        for line in (self.dir / DIRECT).read_text(encoding='utf-8').splitlines():
            k, _, v = line.partition('\t')
            rows.setdefault(k, []).append(v)
        if (rows.get('format') or [''])[0] != '1':
            raise PackError(f'{self.dir / DIRECT}: not format 1')
        self.title_id = (rows.get('title_id') or [''])[0].upper()
        self.base = (rows.get('base') or [None])[0]
        self.update = (rows.get('update') or [None])[0]
        for v in rows.get('aoc', []):
            n, _, rest = v.partition('\t')
            _, _, path = rest.partition('\t')
            if n.isdigit() and path:
                self.aoc[int(n)] = path

    def files(self):
        return [f for f in (self.base, self.update, *self.aoc.values()) if f]

    def missing(self):
        return [f for f in self.files() if not os.path.isfile(f)]

    def romfs_spec(self):
        """DM_ROMFS: nsp:<base>[|<update>], the host reads the RomFS out of the files (it needs DM_NX_KEYS)"""
        return 'nsp:' + '|'.join(f for f in (self.base, self.update) if f)


def is_direct(path):
    return Path(path).is_dir() and (Path(path) / DIRECT).is_file()


class Pack:
    def __init__(self, folder):
        self.dir = Path(folder)
        f = self.dir / 'pack.tsv'
        if not f.is_file():
            raise PackError(f'{self.dir} has no pack.tsv')
        rows = {}
        for line in f.read_text(encoding='utf-8').splitlines():
            k, t, v = line.partition('\t')
            if t and k:
                rows.setdefault(k, []).append(v)
        self.rows = rows
        if self.one('format') != FORMAT:
            raise PackError(f'{self.dir}: pack format {self.one("format")}, this launcher reads {FORMAT}')
        if self.one('target') != 'android':
            raise PackError(f'{self.dir}: not an Android-target pack (target {self.one("target")})')
        self.title_id = self.one('title_id').upper()
        self.name = self.one('name')
        self.version = self.one('version')
        self.romfs = self.one('romfs')
        self.modules = self.one('modules').split()
        self.application = (rows.get('application') or [''])[0].upper()
        sh = rows.get('shaders') or ['']
        self.shaders = sh[0] or None
        self.aoc = {}
        for v in rows.get('aoc', []):
            n, _, path = v.partition('\t')
            if n.isdigit() and path:
                self.aoc[int(n)] = path
        missing = [m for m in self.modules if not (self.dir / f'{m}.patched.bin').is_file()]
        if missing:
            raise PackError(f'{self.dir}: the pack has no {", ".join(m + ".patched.bin" for m in missing)}')

    def one(self, key):
        v = self.rows.get(key)
        if not v:
            raise PackError(f'{self.dir}/pack.tsv has no {key}')
        return v[0]

    @property
    def shader_version(self):
        """The shader chain version of the pack's library (shaders/v-<V>/dmsh_vk.lib), or None when it has none"""
        if not self.shaders:
            return None
        m = re.search(r'(?:^|/)v-([0-9a-f]+)/', self.shaders)
        return m.group(1) if m and (self.dir / self.shaders).is_file() else None

    def romfs_selector(self):
        m = NUP_REF.match(self.romfs)
        if m:
            return m.group('sel')
        v = int(self.version) if self.version.isdigit() else 0
        return f'update/{v}' if v else 'base'

    def romfs_spec(self, game):
        """DM_ROMFS for this pack with game (a .nup or .nsp file, or a dump folder)"""
        game = Path(game)
        if is_direct(game):
            d = Direct(game)
            gone = d.missing()
            if gone:
                raise PackError(f'{Path(gone[0]).name} is gone from {Path(gone[0]).parent}: put it back, or Prepare the game again')
            return d.romfs_spec()
        if game.is_dir():
            p = game / self.romfs
            if p.is_dir():
                return str(p)
            raise PackError(f'{game} has no {self.romfs}')
        sel = self.romfs_selector()
        info = nupinfo.read(game)
        if info is not None:
            pk = info.package(sel)
            if pk is not None and not pk.has_romfs and sel.startswith('update/'):
                pk, sel = info.package('base'), 'base'   # an update without a RomFS of its own: the base's
            if pk is None or not pk.has_romfs:
                raise PackError(f'{game.name} has no RomFS in {sel} (it has {", ".join(info.selectors()) or "no packages"})')
        return f'{game.resolve()}:{sel}/romfs'

    def aoc_links(self, game, problems=None):
        """DM_AOC_DIR's links, name -> target, as Pack.aocLinks makes them: <n>.nup -> the .nup that holds add-on n (the low 12 bits of its title ID)"""
        game = Path(game)
        out = {}
        if is_direct(game):   # <n>.nsp -> the add-on's own file, as Pack.aocLinks makes them for a direct game
            files = Direct(game).aoc
            for n in sorted(self.aoc):
                if n in files and os.path.isfile(files[n]):
                    out[f'{n}.nsp'] = files[n]
                elif problems is not None:
                    problems.append(f'add-on {n}: its file {files.get(n, "(not in " + DIRECT + ")")} is not there: the game runs without it')
            return out
        if game.is_dir():
            for n, rel in sorted(self.aoc.items()):
                t = game / rel
                if t.is_dir():
                    out[str(n)] = str(t)
                elif problems is not None:
                    problems.append(f'add-on {n}: no folder {rel} in {game.name}: the game runs without it')
            return out
        candidates = [game]
        for n, rel in sorted(self.aoc.items()):
            m = NUP_REF.match(rel)
            if m:
                other = game.parent / m.group('file')
                if other not in candidates:
                    candidates.append(other)
        for f in sorted(game.parent.iterdir()) if game.parent.is_dir() else []:
            if f.suffix.lower() in ('.nup', '.nsp') and f not in candidates:
                candidates.append(f)
        for n, rel in sorted(self.aoc.items()):
            hit = None
            for c in candidates:
                info = nupinfo.read(c) if c.is_file() else None
                if info is not None and info.has_addon(n):
                    hit = c
                    break
            if hit is not None:
                out[f'{n}{".nsp" if hit.suffix.lower() == ".nsp" else ".nup"}'] = str(hit.resolve())
            elif problems is not None:
                problems.append(f'add-on {n} (pack.tsv aoc row {rel}) is in none of the game files beside {game.name}: the game runs without it')
        return out


def make_links(folder, links):
    """Replaces the links in folder (a folder of links only) with links; returns the ones that failed"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    failed = []
    for f in folder.iterdir():
        try:
            if f.is_symlink() or f.is_file():
                f.unlink()
        except OSError as e:
            failed.append(f'cannot remove {f}: {e}')
    for name, target in links.items():
        try:
            os.symlink(target, folder / name)
        except OSError as e:
            failed.append(f'cannot link {folder / name} -> {target}: {e}')
    return failed


def find(path):
    """A Pack, or None when path holds no readable pack"""
    try:
        return Pack(path)
    except (PackError, OSError, ValueError):
        return None
