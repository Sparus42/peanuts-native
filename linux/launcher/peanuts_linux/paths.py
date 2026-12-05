"""Where the launcher keeps its files, and its settings.

Everything it writes is under the data folder (XDG_DATA_HOME/peanuts, else ~/.local/share/peanuts) and the settings file (XDG_CONFIG_HOME/peanuts/settings.json).
Game folders, the player's keys and firmware, and the Android app's data under Lepton (an optional source) are only read."""
import json
import os
from pathlib import Path

# the repository this file is part of: linux/launcher/peanuts_linux/paths.py -> the checkout's root
REPO = Path(__file__).resolve().parents[3]


def _xdg(var, fallback):
    v = os.environ.get(var, '')
    return Path(v) if v.startswith('/') else Path.home() / fallback


def data_dir():
    v = os.environ.get('PEANUTS_DATA', '')
    return Path(v) if v else _xdg('XDG_DATA_HOME', '.local/share') / 'peanuts'


def config_file():
    v = os.environ.get('PEANUTS_CONFIG', '')
    return Path(v) if v else _xdg('XDG_CONFIG_HOME', '.config') / 'peanuts' / 'settings.json'


class Dirs:
    """The data folder's layout (linux/launcher/README.md, Folders)"""

    def __init__(self, root=None):
        self.root = Path(root) if root else data_dir()

    def __getattr__(self, name):
        if name in ('packs', 'saves', 'temp', 'aoc', 'logs', 'keys', 'host', 'profiles', 'games', 'work', 'icons', 'grid', 'firmware'):
            return self.root / name
        raise AttributeError(name)

    @property
    def fonts(self):
        """DM_FONT_DIR: firmware/fonts (the importer writes the console's other system data beside it, in firmware/); an older install's fonts/
        while it is the only one with the fonts"""
        new, old = self.root / 'firmware' / 'fonts', self.root / 'fonts'
        return old if (old / 'standard.ttf').is_file() and not (new / 'standard.ttf').is_file() else new

    @property
    def prod_keys(self): return self.root / 'keys' / 'prod.keys'

    @property
    def sysroot(self): return self.root / 'root'   # DM_ROOT

    @property
    def companions(self): return self.root / 'companions'   # the host's own default search folder (linux/companions/README.md)

    def pack(self, tid): return self.packs / tid.upper()

    def save(self, tid): return self.saves / tid.upper()


DEFAULTS = {
    'game_dirs': [str(Path.home() / 'Games' / 'Switch')],
    'lepton_prefix': '',            # empty: found by lepton.find() under Steam's compatdata; 'off': never used; else the prefix to use
    'eden_dir': '',                 # empty: found by eden.find() (Eden's usual data folder, or a Flatpak's); 'off': never used; else its data folder
    'keys_source': '',              # the prod.keys the player chose (copied to the data folder's keys/prod.keys)
    'firmware_source': '',          # the firmware folder or .zip (or a folder of fonts) the player chose (fonts read into firmware/fonts)
    'nsp_direct': True,             # Prepare plays uncompressed NSP / XCI files where they are (no .nup copy; they must stay there), as the Android app's Load NSP / XCI directly
    'nup_beside_nsp': False,        # .nup files made from NSP files: beside them, or under the data folder's games/
    'steam_user': '',               # empty: the Steam user with the newest localconfig.vdf
    'nickname': '',                 # the console user's name games see (DM_NICK); empty: the Steam user's name, else the host's default (Player)
    'mode': 'handheld',             # the operation mode games start in (DM_OPMODE): 'handheld' or 'docked'; a game's own 'mode' wins
    'games': {},                    # title ID -> {'steam': bool, 'mode': 'handheld' | 'docked', 'env': [KEY=VALUE, ...], 'game': path of the chosen .nup / dump}
}


class Settings(dict):
    def __init__(self, path=None):
        super().__init__(json.loads(json.dumps(DEFAULTS)))
        self.path = Path(path) if path else config_file()
        try:
            self.update(json.loads(self.path.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            raise SystemExit(f'peanuts: cannot read {self.path}: {e}')

    def game(self, tid):
        return self['games'].setdefault(tid.upper(), {})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps({k: v for k, v in self.items()}, indent=2, sort_keys=True) + '\n')
        os.replace(tmp, self.path)
