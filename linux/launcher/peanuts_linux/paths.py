"""Where the launcher keeps its files, and its settings.

Everything it writes is under the data folder (XDG_DATA_HOME/peanuts, else ~/.local/share/peanuts) and the settings file (XDG_CONFIG_HOME/peanuts/settings.json).
Game folders and the Android app's data under Lepton are only read."""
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
        if name in ('packs', 'saves', 'temp', 'aoc', 'logs', 'keys', 'fonts', 'host', 'profiles', 'games', 'work', 'icons', 'grid'):
            return self.root / name
        raise AttributeError(name)

    @property
    def sysroot(self): return self.root / 'root'   # DM_ROOT

    @property
    def companions(self): return self.root / 'companions'   # the host's own default search folder (linux/companions/README.md)

    def pack(self, tid): return self.packs / tid.upper()

    def save(self, tid): return self.saves / tid.upper()


DEFAULTS = {
    'game_dirs': [str(Path.home() / 'Games' / 'Switch')],
    'lepton_prefix': '',            # empty: found by lepton.find()
    'nup_beside_nsp': False,        # .nup files made from NSP files: beside them, or under the data folder's games/
    'steam_user': '',               # empty: the Steam user with the newest localconfig.vdf
    'games': {},                    # title ID -> {'steam': bool, 'env': [KEY=VALUE, ...], 'game': path of the chosen .nup / dump}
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
