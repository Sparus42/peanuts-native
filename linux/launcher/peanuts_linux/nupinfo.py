"""What a game file holds: the packages of a .nup (or a plaintext .nsp), read with the repository's dm/tools/nup.py, else what its file name says.

An encrypted .nsp (as dumped) cannot be read without keys; for those the title ID, version and kind come from the name's tags,
`Name [<title ID>][v<version>]...`, which is how dump tools name them."""
import functools
import os
import re
import struct
import sys
from pathlib import Path

from .paths import REPO

sys.path.insert(0, str(REPO / 'dm' / 'tools'))
import nup  # noqa: E402  (dm/tools/nup.py, read-only)

TAG_TID = re.compile(r'\[([0-9A-Fa-f]{16})\]')
TAG_VER = re.compile(r'\[v(\d+)\]')
REC = struct.Struct('<HHI')


def base_of(tid):
    """The base game's title ID of a base, update (…800) or add-on (…1xxx and up) title ID"""
    t = int(tid, 16) if isinstance(tid, str) else tid
    if (t & 0xFFF) == 0x800:
        return f'{t & ~0xFFF:016X}'
    if t & 0xFFF:
        return f'{(t - 0x1000) & ~0xFFF:016X}'
    return f'{t:016X}'


class Pkg:
    def __init__(self, kind, title_id, version, has_romfs, meta=None):
        self.kind, self.title_id, self.version, self.has_romfs, self.meta = kind, title_id, version, has_romfs, meta or {}

    @property
    def selector(self):
        return {'base': 'base', 'update': f'update/{self.version}', 'addon': f'addon/{self.title_id.lower()}'}.get(self.kind)


class Info:
    """A game file: its packages, and where they came from ('toc': read from the file, 'name': from its file name only)"""

    def __init__(self, path, packages, source):
        self.path, self.packages, self.source = Path(path), packages, source

    def package(self, sel):
        for p in self.packages:
            if p.selector == sel:
                return p
        return None

    def selectors(self):
        return [p.selector for p in self.packages if p.selector]

    def has_addon(self, index):
        return any(p.kind == 'addon' and (int(p.title_id, 16) & 0xFFF) == index and p.has_romfs for p in self.packages)

    @property
    def base_title_id(self):
        for p in self.packages:
            if p.kind == 'base':
                return p.title_id
        return base_of(self.packages[0].title_id) if self.packages else None

    @property
    def newest_update(self):
        ups = [p.version for p in self.packages if p.kind == 'update']
        return max(ups) if ups else None

    def meta(self, key):
        """title / publisher / version / icon (bytes) / languages from the base package's meta block, else the newest update's (languages: the newest update's first)"""
        order = (lambda p: (p.kind != 'update', -p.version)) if key == 'languages' else (lambda p: (p.kind != 'base', -p.version))
        for p in sorted(self.packages, key=order):
            if key in p.meta and not (key == 'languages' and p.kind == 'addon'):
                return p.meta[key]
        return None


def _meta(path, moff, msize):
    if not moff or not msize or msize > (8 << 20):
        return {}
    with open(path, 'rb') as f:
        f.seek(moff)
        b = f.read(msize)
    recs, o = [], 0
    while o + REC.size <= len(b):
        t, _, n = REC.unpack_from(b, o)
        if n > len(b) - o - REC.size:
            break
        recs.append((t, b[o + REC.size:o + REC.size + n]))
        o += REC.size + n
    shift = 1 if any(t == 0 for t, _ in recs) else 0   # android/NUP.md: a block with a type 0 record numbers the rest one lower
    names = {2 - shift: 'nacp', 3 - shift: 'icon', 4 - shift: 'version', 5 - shift: 'title', 6 - shift: 'publisher'}
    out = {}
    for t, d in recs:
        k = names.get(t)
        if k == 'nacp':   # the control.nacp: only its SupportedLanguageFlag (bit i: lang.NACP_LANGUAGES[i]) is kept, as the Android app's Nup.Meta.languages
            if len(d) >= 0x3030 and struct.unpack_from('<I', d, 0x302C)[0]:
                out['languages'] = struct.unpack_from('<I', d, 0x302C)[0]
        elif k == 'icon':
            out[k] = d
        elif k:
            out[k] = d.decode('utf-8', 'replace').rstrip('\0')
    return out


def _from_toc(path):
    n = nup.Nup(str(path))
    pkgs = []
    for i, p in enumerate(n.packages):
        kind = nup.KINDS.get(p.kind)
        if kind not in ('base', 'update', 'addon'):
            continue
        meta = {}
        if not n.synthetic:
            moff, msize = nup.PKG.unpack_from(n.toc, n.o_pkg + nup.PKG.size * i)[9:11]
            try:
                meta = _meta(path, moff, msize)
            except OSError:
                meta = {}
        pkgs.append(Pkg(kind, f'{p.title_id:016X}', p.version, p.romfs != nup.NONE, meta))
    return Info(path, pkgs, 'toc')


def from_name(path):
    """Info from a file or folder name's tags, or None when it has no title ID tag"""
    name = Path(path).name
    m = TAG_TID.search(name)
    if not m:
        return None
    tid = m.group(1).upper()
    v = TAG_VER.search(name)
    ver = int(v.group(1)) if v else 0
    t = int(tid, 16)
    kind = 'update' if (t & 0xFFF) == 0x800 else 'addon' if t & 0xFFF else 'base'
    title = re.sub(r'\s*\[.*$', '', Path(name).stem if Path(path).suffix else name).strip()
    return Info(path, [Pkg(kind, tid, ver, True, {'title': title} if title else {})], 'name')


@functools.lru_cache(maxsize=256)
def _read(path, mtime, size):
    try:
        return _from_toc(path)
    except (nup.Error, OSError, ValueError, ImportError):
        return from_name(path)


def read(path):
    """Info of a .nup / .nsp, or None when it is neither readable nor named with a title ID"""
    p = Path(path)
    try:
        st = os.stat(p)
    except OSError:
        return None
    if p.suffix.lower() not in ('.nup', '.nsp', '.xci', '.nsz', '.xcz'):
        return None
    if p.suffix.lower() not in ('.nup', '.nsp'):
        return from_name(p)
    return _read(str(p.resolve()), st.st_mtime_ns, st.st_size)
