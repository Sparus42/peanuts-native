"""A game's mods, as the Android app has them (android/app's dev.peanuts.mods ModStore, ModImporter and ModRuntime, and dev.peanuts.build.ModBuild and
ModdedBuild), so a mod behaves the same on both:

- A mod is a folder <data>/mods/<title ID>/<name>/ with any of romfs/, exefs/, exefs_patches/<set>/ and cheats/, and a mod.json with the same five fields
  Android writes (name, version, enabled, order, kind). A folder put there by hand without a mod.json counts too (on, in name order).
- Files mods (romfs, cheats) apply at play time: the host reads the romfs folders of the mods that are on over the game's own (DM_ROMFS_OVERLAY, the first
  folder that has a file wins), so a lower order wins.
- Code mods (exefs modules, IPS/IPS32 patches, and yuzu/Eden .pchtxt patches, which are made into IPS32 here) need a build with mods: the game's pack built
  again with them (scripts/pack_android.py --modules/--mod-exefs/--mod-patches) into a pack of its own, packs/<title ID>-mod-<hash>, so the game's own pack
  stays and turning the mods off needs no build. While code mods are on the game starts only with that build: on Android a code mod's save played without
  its code was written over before the first picture (ModdedBuild.waitText), so a code mod's files also apply only with its build (ModStore.contributing).

The .pchtxt reading follows yuzu's IPSwitch compiler; the idea of converting them came from christianball123/peanuts-native-linux (GPL-3.0-or-later)."""
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path

from . import pack as packmod

KIND_FILES, KIND_CODE = 'files', 'code'
PARTS = ('romfs', 'exefs', 'exefs_patches', 'cheats')
# the modules a mod's exefs/ can replace or add (dev.peanuts.build.ModBuild.KNOWN_MODULE_NAMES), in the order Horizon's loader maps them (dm/tools/xmod.py)
CONSOLE_ORDER = ('rtld', 'main', 'subsdk0', 'subsdk1', 'subsdk2', 'subsdk3', 'subsdk4', 'subsdk5', 'subsdk6', 'subsdk7', 'subsdk8', 'subsdk9', 'sdk')
MODULES_CAP = 8   # the generic host's module slots (dm/peanuts/profile/profile_rt.h DM_PROFILE_MODULES_CAP)
SKIP = ('__macosx',)
HEX16 = re.compile(r'^[0-9A-Fa-f]{16}$')
DELETING, INSTALLING, VARIANT_MARK = '.deleting-', '.installing', '.variant'


class ModError(Exception):
    pass


def root(dirs, tid):
    return dirs.root / 'mods' / tid.upper()


def _nonempty(d):
    try:
        return d.is_dir() and any(True for _ in d.iterdir())
    except OSError:
        return False


def is_ips(name):
    return name.lower().endswith(('.ips', '.ips32'))


def _files(d, test):
    try:
        return sorted(f for f in d.iterdir() if f.is_file() and test(f.name))
    except OSError:
        return []


def _patch_sets(d):
    """The folders under exefs_patches/ that hold .ips/.ips32 files"""
    try:
        return sorted(s for s in d.iterdir() if s.is_dir() and _files(s, is_ips))
    except OSError:
        return []


class Mod:
    def __init__(self, folder):
        self.dir = Path(folder)
        self.name, self.version, self.enabled, self.order, self.kind = self.dir.name, '', True, 0, None

    romfs = property(lambda self: self.dir / 'romfs')
    exefs = property(lambda self: self.dir / 'exefs')
    exefs_patches = property(lambda self: self.dir / 'exefs_patches')
    cheats = property(lambda self: self.dir / 'cheats')

    @property
    def folder(self): return self.dir.name

    def modules(self):
        """The modules this mod's exefs/ replaces or adds (files named main, subsdk1, ...)"""
        return [f.name for f in _files(self.exefs, lambda n: n in CONSOLE_ORDER)]

    def pchtxts(self): return _files(self.exefs, lambda n: n.lower().endswith('.pchtxt'))

    def patch_dirs(self):
        """Where its IPS patches are: each exefs_patches/<set>/, and exefs/ itself when it holds .ips files (the emulators' layout)"""
        return _patch_sets(self.exefs_patches) + ([self.exefs] if _files(self.exefs, is_ips) else [])

    def has_code(self): return bool(self.modules() or self.patch_dirs() or self.pchtxts())

    def has_romfs(self): return _nonempty(self.romfs)

    def has_cheats(self): return _nonempty(self.cheats)

    def to_json(self):
        return {'folder': self.folder, 'name': self.name, 'version': self.version, 'enabled': self.enabled, 'order': self.order, 'kind': self.kind,
                'romfs': self.has_romfs(), 'cheats': self.has_cheats(), 'code': self.kind == KIND_CODE}


def _read(m):
    f = m.dir / 'mod.json'
    try:
        j = json.loads(f.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        j = {}   # a manifest that cannot be read: the mod stays, on, as a folder put there by hand
    if isinstance(j, dict):
        m.name = str(j.get('name') or m.dir.name)
        m.version = str(j.get('version') or '')
        m.enabled = j.get('enabled', True) is True
        m.order = j['order'] if isinstance(j.get('order'), int) else 0
        m.kind = j.get('kind') if j.get('kind') in (KIND_FILES, KIND_CODE) else None
    return True


def listing(dirs, tid):
    """Every mod of the title, in order (the first wins a file two mods have). A folder without mod.json that has a mod's parts counts too, after the others"""
    out, loose = [], []
    try:
        kids = sorted(root(dirs, tid).iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for k in kids:
        if not k.is_dir() or k.name.startswith('.') or (k / INSTALLING).exists():
            continue
        m = Mod(k)
        if _read(m):
            out.append(m)
        elif any((k / p).is_dir() for p in PARTS):
            m.order = 1 << 30
            loose.append(m)
        else:
            continue
        if m.kind is None:
            m.kind = KIND_CODE if m.has_code() else KIND_FILES
    out = sorted(out, key=lambda m: (m.order, m.folder.lower())) + loose
    for i, m in enumerate(out):
        m.order = i
    return out


def save(m):
    tmp = m.dir / 'mod.json.tmp'
    tmp.write_text(json.dumps({'name': m.name, 'version': m.version or '', 'enabled': bool(m.enabled), 'order': m.order,
                               'kind': m.kind or KIND_FILES}, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, m.dir / 'mod.json')


def _find(dirs, tid, folder):
    mods = listing(dirs, tid)
    for m in mods:
        if m.folder == folder:
            return mods, m
    raise ModError(f'no mod {folder!r} for {tid}')


def set_enabled(dirs, tid, folder, on):
    mods, m = _find(dirs, tid, folder)
    m.enabled = bool(on)
    save(m)


def move(dirs, tid, folder, delta):
    """Moves a mod up (delta < 0: it wins over more of the others) or down the order, and writes every mod's place"""
    mods, m = _find(dirs, tid, folder)
    i = mods.index(m)
    j = max(0, min(len(mods) - 1, i + delta))
    mods.insert(j, mods.pop(i))
    for n, x in enumerate(mods):
        if x.order != n or not (x.dir / 'mod.json').is_file():
            x.order = n
            save(x)


def remove(dirs, tid, folder, log=print, background=False):
    """Deletes a mod: renamed to a dot name first (no list and no start takes it from then on), then its files (on a thread of their own with background:
    a romfs mod can be GBs; what an ended process leaves, sweep removes)"""
    _, m = _find(dirs, tid, folder)
    trash = m.dir.with_name(f'{DELETING}{m.folder}-{os.getpid()}')
    os.replace(m.dir, trash)
    if background:
        import threading
        threading.Thread(target=shutil.rmtree, args=(trash,), kwargs={'ignore_errors': True}, daemon=True).start()
    else:
        shutil.rmtree(trash, ignore_errors=True)
    log(f'removed {m.name}')


def sweep(dirs, tid):
    """Removes what an interrupted delete or install left"""
    try:
        kids = list(root(dirs, tid).iterdir())
    except OSError:
        return
    for k in kids:
        if k.is_dir() and (k.name.startswith(DELETING) or k.name.startswith('.unpack-') or (k / INSTALLING).exists()):
            shutil.rmtree(k, ignore_errors=True)


# ---- installing ----

class Layout:
    def __init__(self, base=None, name=None):
        self.romfs = self.exefs = self.exefs_patches = self.cheats = None
        self.name = name
        if base is not None:
            for p in PARTS:
                setattr(self, p, base / p)


def _has_part(d):
    return (d / 'romfs').is_dir() or _nonempty(d / 'exefs') or _nonempty(d / 'cheats') or bool(_patch_sets(d / 'exefs_patches'))


def _subdirs(d):
    try:
        return sorted(k for k in d.iterdir() if k.is_dir() and not k.name.startswith('.') and k.name.lower() not in SKIP)
    except OSError:
        return []


GENERIC = ('load', 'mods', 'mod', 'contents', 'atmosphere', 'romfs', 'exefs')


def detect(top, tid, depth=0):
    """The mod's parts in a picked folder (or an unpacked zip): the Atmosphère layout (atmosphere/contents/<title ID>/..., atmosphere/exefs_patches/...),
    a mod folder (romfs/, exefs/, exefs_patches/, cheats/ in it), or such a folder inside wrapper folders (a zip's own folder, yuzu's load/<title ID>/<mod>/).
    -> Layout (its name: the mod folder's own, when it has one), None when nothing is found, or ModError (another game's, several mods in one)"""
    tid = tid.upper()
    if depth > 5:
        return None
    atm = top if top.name.lower() == 'atmosphere' else top / 'atmosphere'
    if atm.is_dir():
        ids = [k for k in _subdirs(atm / 'contents') if HEX16.match(k.name)]
        mine = [k for k in ids if k.name.upper() == tid]
        if mine:
            lay = Layout(mine[0])
            lay.exefs_patches = atm / 'exefs_patches'
            return lay
        if ids:
            raise ModError(f'This mod is for another game (title ID {ids[0].name.upper()}), not this one ({tid}). Not installed.')
        if _patch_sets(atm / 'exefs_patches'):
            lay = Layout()
            lay.exefs_patches = atm / 'exefs_patches'
            return lay
    if _has_part(top):
        own = depth > 0 and not HEX16.match(top.name) and top.name.lower() not in GENERIC
        return Layout(top, top.name if own else None)
    kids = _subdirs(top)
    ids = [k for k in kids if HEX16.match(k.name)]
    if ids and not any(k.name.upper() == tid for k in ids):
        raise ModError(f'This mod is for another game (title ID {ids[0].name.upper()}), not this one ({tid}). Not installed.')
    found = [(k, lay) for k in kids if (not HEX16.match(k.name) or k.name.upper() == tid) and (lay := detect(k, tid, depth + 1)) is not None]
    if len(found) == 1:
        lay = found[0][1]
        k = found[0][0]
        if lay.name is None and depth > 0 and not HEX16.match(k.name) and k.name.lower() not in GENERIC:
            lay.name = k.name
        return lay
    if len(found) > 1:
        raise ModError('This holds several mods (' + ', '.join(k.name for k, _ in found[:6]) + '): install the one you want by choosing its own folder'
                       + (' (unpack the zip first)' if depth == 0 else ''))
    return None


def npdm_title_id(f):
    """The program ID a main.npdm is for (its ACI0's), as 16 hex digits; None when there is none to read"""
    try:
        if not f.is_file() or f.stat().st_size > 1 << 20:
            return None
        b = f.read_bytes()
    except OSError:
        return None
    if len(b) < 0x80 or b[:4] != b'META':
        return None
    aci = struct.unpack_from('<I', b, 0x70)[0]
    if aci < 0x80 or aci + 0x18 > len(b) or b[aci:aci + 4] != b'ACI0':
        return None
    return f'{struct.unpack_from("<Q", b, aci + 0x10)[0]:016X}'


def _build32(s):
    return (s.strip().upper() + '0' * 32)[:32]


def named_builds(lay):
    """The build IDs a mod's patches are named for (.ips stems, .pchtxt @nsobid lines)"""
    out = []
    dirs = ([lay.exefs] if lay.exefs else []) + (_patch_sets(lay.exefs_patches) if lay.exefs_patches else [])
    for d in dirs:
        for f in _files(d, is_ips):
            stem = f.name.rsplit('.', 1)[0]
            if re.fullmatch(r'[0-9A-Fa-f]{8,}', stem):
                out.append(stem.upper())
    for f in _files(lay.exefs, lambda n: n.lower().endswith('.pchtxt')) if lay.exefs else []:
        try:
            bid = pchtxt_build(f.read_text(encoding='utf-8', errors='replace'))
        except ModError:
            continue
        if bid:
            out.append(bid)
    return out


def build_problem(lay, builds):
    """Why a mod's patches do not fit this game (builds: the pack's module -> build ID), or None (they fit, or there is nothing to compare).
    As ModImporter.buildIdProblem: one patch for a module of this build is enough (a mod may ship several versions' patches)"""
    named = named_builds(lay)
    if not builds or not named:
        return None
    for gid in builds.values():
        g = _build32(gid)
        for n in named:
            if (g.startswith(n) if len(n) == 16 else _build32(n) == g):
                return None
    main = builds.get('main') or next(iter(builds.values()))
    return (f'This mod is for another game, or another version of this game: its patches are for build {_build32(named[0])[:16]}, and this game is build '
            f'{_build32(main)[:16]}. Not installed: use the mod made for this game and version.')


def pack_builds(p):
    """A pack's module -> build ID (pack.tsv build rows)"""
    out = {}
    for v in (p.rows.get('build', []) if p is not None else []):
        k, eq, b = v.partition('=')
        if eq:
            out[k.strip()] = b.strip()
    return out


def _safe_unzip(z, dest):
    base = dest.resolve()
    for i in z.infolist():
        n = i.filename.replace('\\', '/')
        if any(part == '..' for part in n.split('/')) or (i.external_attr >> 16) & 0o170000 == 0o120000:
            raise ModError(f'the zip has an unsafe entry: {i.filename}')
        t = (dest / n.lstrip('/')).resolve()
        if t != base and base not in t.parents:
            raise ModError(f'the zip has an unsafe entry: {i.filename}')
        if n.endswith('/'):
            t.mkdir(parents=True, exist_ok=True)
            continue
        t.parent.mkdir(parents=True, exist_ok=True)
        with z.open(i) as src, open(t, 'wb') as out:
            shutil.copyfileobj(src, out, 1 << 20)


def _size(p):
    if p.is_file():
        return p.stat().st_size
    n = 0
    for dp, _, fns in os.walk(p):
        for f in fns:
            try:
                n += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return n


def free_name(d, wanted):
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', wanted or '').strip().strip('.').strip() or 'Mod'
    name, n = base, 2
    while (d / name).exists():
        name, n = f'{base} ({n})', n + 1
    return name


def install(dirs, tid, src, pack=None, log=print):
    """Installs a mod from a folder, a .zip or a single .pchtxt file, on and last in the order. pack: the game's pack, whose build IDs the mod's patches are
    checked against (none: not checked). -> the Mod"""
    tid, src = tid.upper(), Path(src)
    if not src.exists():
        raise ModError(f'{src} is not there')
    rd = root(dirs, tid)
    rd.mkdir(parents=True, exist_ok=True)
    sweep(dirs, tid)
    free = shutil.disk_usage(rd).free
    need = int(_size(src) * (2.2 if src.suffix.lower() == '.zip' else 1.1))
    if need > free:
        raise ModError(f'Not enough space: it needs about {need / 1e9:.1f} GB, and {free / 1e9:.1f} GB is free')
    with tempfile.TemporaryDirectory(prefix='.unpack-', dir=rd) as tmp:
        tmp = Path(tmp)
        top, picked, moved = src, src.stem if src.is_file() else src.name, False
        if src.is_file() and src.suffix.lower() == '.zip':
            log(f'unpacking {src.name}')
            try:
                with zipfile.ZipFile(src) as z:
                    _safe_unzip(z, tmp)
            except (zipfile.BadZipFile, OSError) as e:
                raise ModError(f'{src.name} could not be unpacked: {e}') from None
            top, moved = tmp, True
        elif src.is_file() and src.suffix.lower() == '.pchtxt':
            (tmp / 'exefs').mkdir()
            shutil.copy2(src, tmp / 'exefs' / src.name)
            top, moved = tmp, True
        elif src.is_file():
            raise ModError(f'{src.name}: a mod is a folder, a .zip or a .pchtxt file (unpack .7z and .rar files first)')
        lay = detect(top, tid)
        if lay is None:
            raise ModError('No romfs, exefs, exefs_patches or cheats folder found. Choose the mod\'s own folder (the one with romfs/ or exefs/ in it), '
                           'an Atmosphère-layout folder (atmosphere/contents/' + tid + '/...), or its .zip')
        npdm = npdm_title_id(lay.exefs / 'main.npdm') if lay.exefs else None
        if npdm and npdm != tid:
            raise ModError(f'This mod is for another game: its exefs/main.npdm is for title ID {npdm}, not this game ({tid}). Not installed.')
        why = build_problem(lay, pack_builds(pack))
        if why:
            raise ModError(why)
        for f in (lay.exefs and lay.exefs.is_dir() and list(lay.exefs.glob('*.pchtxt')) or []):
            pchtxt_to_ips(f.read_text(encoding='utf-8', errors='replace'), f.name)   # one that cannot be read is said now, not at the build
        name = free_name(rd, lay.name or picked)
        dest = rd / name
        dest.mkdir()
        (dest / INSTALLING).write_text('')
        try:
            for part in PARTS:
                s = getattr(lay, part)
                if s is None or not s.is_dir() or (part != 'romfs' and not _nonempty(s)):
                    continue
                if part == 'exefs_patches':
                    for st in _patch_sets(s):
                        _copy(st, dest / part / st.name, moved, log)
                else:
                    _copy(s, dest / part, moved, log)
            if not any((dest / p).exists() for p in PARTS):
                raise ModError('The mod\'s folders are empty: nothing was installed')
            m = Mod(dest)
            m.name, m.enabled, m.order = name, True, len(listing(dirs, tid))
            m.kind = KIND_CODE if m.has_code() else KIND_FILES
            save(m)
            (dest / INSTALLING).unlink()
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
    log(f'installed {name} ({"code: it needs a build with mods" if m.kind == KIND_CODE else "files"})')
    return m


def _copy(s, d, moved, log):
    if moved:
        shutil.move(str(s), str(d))
    else:
        log(f'copying {s}')
        shutil.copytree(s, d, symlinks=False)


# ---- .pchtxt (yuzu / Eden IPSwitch text patches) ----

def pchtxt_build(text):
    for line in text.splitlines():
        s = line.strip()
        if s.lower().startswith('@nsobid-'):
            bid = re.sub(r'[^0-9A-Fa-f]', '', s[8:]).upper()
            if bid:
                return bid
    return None


_ESC = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v', '\\': '\\', "'": "'", '"': '"', '?': '?'}


def pchtxt_to_ips(text, name='patch.pchtxt'):
    """A .pchtxt as Atmosphère's IPS32 file: (the build ID it names, its bytes). As yuzu reads one: a patch starts at an @enabled or @disabled line and
    ends at the next of them or at a line too short to be a patch line; only enabled patches apply; an offset is 8 hex digits plus @flag offset_shift,
    counted from the NSO's start (as an IPS offset); a value is hex bytes (reversed after @little-endian) or a "string". Nothing after @stop"""
    bid, shift, le, on, recs = None, 0, False, None, []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        low = line.lower()
        if low.startswith('@stop'):
            break
        if low.startswith('@nsobid-'):
            bid = pchtxt_build(line)
        elif low.startswith('@little-endian'):
            le = True
        elif low.startswith('@big-endian'):
            le = False
        elif low.startswith('@flag'):
            f = line.split()
            if len(f) >= 3 and f[1].lower() == 'offset_shift':
                try:
                    shift = int(f[2], 0)
                except ValueError:
                    raise ModError(f'{name}:{n}: offset_shift {f[2]} is not a number') from None
        elif low.startswith('@enabled') or low.startswith('@disabled'):
            on = low.startswith('@enabled')
        elif line.startswith('#') or line.startswith('//') or on is None:
            continue
        elif len(line) < 11:
            on = None   # the patch ended
        elif on:
            m = re.match(r'([0-9A-Fa-f]{8})\s+("(?:[^"\\]|\\.)*"|[0-9A-Fa-f]+)', line)
            if not m:
                raise ModError(f'{name}:{n}: not a patch line: {raw.strip()}')
            v = m.group(2)
            if v.startswith('"'):
                data = re.sub(r'\\(.)', lambda e: _ESC.get(e.group(1), e.group(1)), v[1:-1]).encode('utf-8')
            else:
                if len(v) % 2:
                    raise ModError(f'{name}:{n}: an odd number of hex digits: {v}')
                data = bytes.fromhex(v)[::-1] if le else bytes.fromhex(v)
            recs.append((int(m.group(1), 16) + shift, data))
    if not bid:
        raise ModError(f'{name}: no @nsobid- line (the build of the game it is for)')
    if len(bid) % 2 or len(bid) > 64:
        raise ModError(f'{name}: @nsobid-{bid} is not a build ID')
    body = bytearray(b'IPS32')
    for off, data in recs:
        for i in range(0, len(data), 0xFFFF):
            chunk = data[i:i + 0xFFFF]
            body += struct.pack('>IH', off + i, len(chunk)) + chunk
    body += b'EEOF'
    return bid, bytes(body)


# ---- code mods: the build with mods ----

def code_mods(mods):
    """The code mods that are on and have something to build, first wins"""
    return [m for m in mods if m.enabled and m.kind == KIND_CODE and m.has_code()]


def contributing(mods, variant):
    """The mods a start takes files from: a code mod only when the start plays its build with mods (ModStore.contributing)"""
    return [m for m in mods if m.enabled and (variant or m.kind != KIND_CODE)]


def romfs_overlay(mods):
    """DM_ROMFS_OVERLAY's value for these mods (the first wins), or ''"""
    return ':'.join(str(m.romfs) for m in mods if m.enabled and m.has_romfs())


def _signature(m):
    """What the build with a code mod is made from: its code files' names, sizes and times"""
    h = hashlib.sha256()
    for d in [m.exefs] + _patch_sets(m.exefs_patches):
        for f in _files(d, lambda n: True):
            st = f.stat()
            h.update(f'{f.relative_to(m.dir).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\n'.encode())
    return h.hexdigest()[:16]


def variant_id(tid, code):
    """<TITLE ID>-mod-<hash> for a set of code mods in their order: another set (or a mod installed again) gets its own build, the same set reuses one"""
    if not code:
        return None
    h = hashlib.sha256(''.join(f'{m.folder}\0{m.version}\0{i}\0{_signature(m)}\n' for i, m in enumerate(code)).encode()).hexdigest()[:12]
    return f'{tid.upper()}-mod-{h}'


def reachable(tid, mods):
    """The variant ids any choice of the code mods' switches gives (the builds worth keeping), or None with too many code mods to tell"""
    code = [m for m in mods if m.kind == KIND_CODE and m.has_code()]
    if len(code) > 10:
        return None
    return {variant_id(tid, [m for i, m in enumerate(code) if s >> i & 1]) for s in range(1, 1 << len(code))}


def insert_in_console_order(modules, name):
    rank = lambda n: CONSOLE_ORDER.index(n) if n in CONSOLE_ORDER else len(CONSOLE_ORDER)
    at = next((i for i, m in enumerate(modules) if rank(m) > rank(name)), len(modules))
    modules.insert(at, name)


def plan(profile_modules, code):
    """(modules, {module: the mod that supplies it}, the IPS patch folders, .pchtxt files) for a build with these code mods (ModBuild.compose: the first
    mod to name a module wins it; an added module goes where the console loads it). ModError when it cannot be built"""
    modules, source, patch_dirs, pchtxts = list(profile_modules), {}, [], []
    for m in code:
        patch_dirs += m.patch_dirs()
        pchtxts += [(m, f) for f in m.pchtxts()]
        for name in m.modules():
            if name in source:
                continue
            if name not in modules:
                insert_in_console_order(modules, name)
            source[name] = m
    if len(modules) > MODULES_CAP:
        raise ModError(f'The code mods that are on add too many parts of the game\'s code: {len(modules)} ({" ".join(modules)}), and Peanuts can load '
                       f'{MODULES_CAP}. Turn a mod off.')
    if not source and not patch_dirs and not pchtxts:
        raise ModError('The code mods that are on have no module (main, subsdk...) and no patch in them: nothing to build')
    return modules, source, patch_dirs, pchtxts


def _mark_of(normal):
    """What a build with mods is stamped with: the game's own pack it was made from (its pack.tsv), so a pack built again makes it out of date"""
    return hashlib.sha256((normal.dir / 'pack.tsv').read_bytes()).hexdigest()[:16]


def variant_problem(vdir, vid, normal):
    """None when the build with mods in vdir can be played, else why not in a few words ('not built' when there is none)"""
    if not (vdir / 'pack.tsv').is_file():
        return 'not built'
    try:
        mark = (vdir / VARIANT_MARK).read_text().split()
    except OSError:
        mark = []
    if mark[:1] != [vid]:
        return 'not complete'
    if normal is None or mark[1:2] != [_mark_of(normal)]:
        return 'made from an earlier build of the game'
    p = packmod.find(vdir)
    if p is None:
        return 'not complete'
    gaps = [m for m in p.modules if not (vdir / f'{m}.android.key').is_file()]
    return f'its build did not finish ({", ".join(gaps)})' if gaps else None


def status(dirs, game, mods):
    """(the variant id of the code mods that are on or None, its Pack when it can be played, why it cannot or None)"""
    vid = variant_id(game.title_id, code_mods(mods))
    if vid is None:
        return None, None, None
    vdir = dirs.packs / vid
    why = variant_problem(vdir, vid, game.pack)
    return vid, (packmod.find(vdir) if why is None else None), why


def sweep_variants(dirs, tid, mods):
    keep = reachable(tid, mods)
    if keep is None:
        return
    pre = f'{tid.upper()}-mod-'
    for d in dirs.packs.glob(pre + '*') if dirs.packs.is_dir() else []:
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)


def build_variant(game, settings, dirs, log=print, jobs=None):
    """Builds the game's pack with the code mods that are on into packs/<variant id> (the game's own pack stays as it is). The game's rewritten modules are
    copied in first, so only the ones a mod changes are rewritten, and the shader library is the game's own from the build cache. Returns the Pack, or None
    when no code mod is on"""
    from . import library, prepare
    tid = game.title_id
    normal = packmod.find(dirs.pack(tid))
    if normal is None:
        raise ModError(f'{game.name} has no pack yet: Prepare it first')
    mods = listing(dirs, tid)
    code = code_mods(mods)
    sweep_variants(dirs, tid, mods)
    if not code:
        return None
    vid = variant_id(tid, code)
    modules, source, patch_dirs, pchtxts = plan(normal.modules, code)
    log(f'building {game.name} with its code mods: {", ".join(m.name for m in code)}')
    work = dirs.work / f'{tid}-work'
    conv = work / 'mod-pchtxt'
    shutil.rmtree(conv, ignore_errors=True)
    for i, (m, f) in enumerate(pchtxts):
        bid, ips = pchtxt_to_ips(f.read_text(encoding='utf-8', errors='replace'), f.name)
        d = conv / str(i)
        d.mkdir(parents=True)
        (d / f'{bid}.ips32').write_bytes(ips)
        log(f'{m.name}: {f.name} made into an IPS32 patch for build {bid[:16]}')
        patch_dirs.append(d)
    c = lambda p: '/data/' + Path(p).resolve().relative_to(dirs.root.resolve()).as_posix()
    args = ['--modules', ','.join(modules)]
    for name in modules:
        if name in source:
            args += ['--mod-exefs', f'{name}={c(source[name].exefs / name)}']
        for d in patch_dirs:
            args += ['--mod-patches', f'{name}={c(d)}']
    out = work / 'mod-pack'
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(normal.dir, out, symlinks=True, ignore=lambda d, names: {'shaders', 'profile.bin', VARIANT_MARK} & set(names) if Path(d) == normal.dir else set())
    env = {}
    if prepare.glslc_wanted(tid) and prepare.glslc_done(work / 'glslc_capture') >= prepare.glslc_wanted(tid):
        env['DM_GLSLC_CAPTURE'] = c(work / 'glslc_capture')
    known = library.profile_versions(tid)
    try_updates = bool(known) and normal.version.isdigit() and int(normal.version) not in known
    prepare._container_build(game, settings, dirs, log, jobs, out, pack_args=args, env=env, try_updates=try_updates)
    (out / VARIANT_MARK).write_text(f'{vid}\n{_mark_of(normal)}\n')
    dest = dirs.packs / vid
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(out, dest)
    log(f'build with mods ready: {dest}')
    return packmod.Pack(dest)
