"""The Peanuts Android app's data under Lepton (Steam's compatdata for the Lepton Android container), read only. Lepton is optional: a player who has the
Android app there can import its keys, fonts, packs and saves from it; everything else comes from what the player chooses in Setup (setup.py).

Under a Lepton prefix the app's external files are external/Android/data/<package>/files (packs/<title ID>, saves/<title ID>) and its internal files
internal/<package>/files (keys/prod.keys, firmware/fonts, icons/<title ID>.png). Nothing here ever writes there."""
import os
from pathlib import Path

PACKAGES = ('dev.nxnative.android.peanuts', 'dev.nxnative.android', 'dev.bananative.android')


class Lepton:
    def __init__(self, prefix, package):
        self.prefix, self.package = Path(prefix), package

    @property
    def external(self): return self.prefix / 'external/Android/data' / self.package / 'files'

    @property
    def internal(self): return self.prefix / 'internal' / self.package / 'files'

    def pack(self, tid): return self.external / 'packs' / tid.upper()

    def packs(self):
        d = self.external / 'packs'
        return sorted(p for p in d.iterdir() if p.is_dir() and len(p.name) == 16) if d.is_dir() else []

    def saves(self, tid):
        """The save folders of a title (the save, and the device save beside it when there is one)"""
        out = []
        for base in (self.external / 'saves', self.external / 'save', self.internal / 'saves', self.internal / 'save'):
            for name in (tid.upper(), tid.upper() + '_device'):
                if (base / name).is_dir():
                    out.append(base / name)
            if out:
                return out
        return out

    def save_folders(self, tid):
        """{folder name under Peanuts' saves/: Lepton's folder}: the app keeps them as Peanuts on Linux does"""
        return {p.name: p for p in self.saves(tid)}

    @property
    def keys(self):
        f = self.internal / 'keys' / 'prod.keys'
        return f if f.is_file() else None

    @property
    def fonts(self):
        d = self.internal / 'firmware' / 'fonts'
        return d if (d / 'standard.ttf').is_file() else None

    def icon(self, tid):
        for d in (self.internal / 'icons', self.external / 'icons'):
            for ext in ('.png', '.jpg'):
                if (d / (tid.upper() + ext)).is_file():
                    return d / (tid.upper() + ext)
        return None

    def __repr__(self): return f'Lepton({self.prefix}, {self.package})'


def steam_root():
    for p in (Path.home() / '.local/share/Steam', Path.home() / '.steam/steam'):
        if p.is_dir():
            return p
    return None


OFF = 'off'


def find(prefix=''):
    """The Lepton prefix that holds the Peanuts app's data: the settings' own, else the one under Steam's compatdata with the newest packs folder.
    None when there is none, or when the settings turned Lepton off ('off')"""
    if prefix == OFF:
        return None
    cands = []
    if prefix:
        cands.append(Path(os.path.expanduser(prefix)))
    else:
        root = steam_root()
        if root is not None and (root / 'steamapps/compatdata').is_dir():
            cands.extend(sorted((root / 'steamapps/compatdata').iterdir()))
    best = None
    for c in cands:
        for pkg in PACKAGES:
            lp = Lepton(c, pkg)
            if lp.external.is_dir() or lp.internal.is_dir():
                t = (lp.external / 'packs').stat().st_mtime if (lp.external / 'packs').is_dir() else 0
                if best is None or t > best[0]:
                    best = (t, lp)
    return best[1] if best else None
