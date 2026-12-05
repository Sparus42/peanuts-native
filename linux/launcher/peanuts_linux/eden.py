"""The Eden emulator's data (a yuzu fork), read only. Eden is optional, like Lepton (lepton.py): a player who used it on this device can import its keys,
firmware fonts, game folders and mods from it (setup.import_eden), and a game's save is copied from it at the game's first start (run.first_save).

Eden's layout on Linux, as yuzu had it: the data folder is $XDG_DATA_HOME/eden (a Flatpak's under ~/.var/app/<id>/data/eden; a portable install's is the
user/ folder beside the program, with its config/ inside), and the settings are $XDG_CONFIG_HOME/eden/qt-config.ini. In the data folder:
- keys/prod.keys;
- nand/system/Contents/registered/*.nca: the installed firmware (the shared fonts are read from it);
- nand/user/save/0000000000000000/<user ID>/<title ID>/: a user's save (the user ID as 32 hex digits; all zero is the device save), or, where Eden
  found them first, nand/user/save/account/<user UUID>/<title ID>/0/ and nand/user/save/device/<title ID>/0/;
- load/<title ID>/<mod>/: mods (romfs/, exefs/ with .ips or .pchtxt, cheats/), the layout mods.py installs.
qt-config.ini can move nand/ and load/ ([Data%20Storage] nand_directory, load_directory), lists the game folders ([UI] Paths\\gamedirs\\<n>\\path) and
the mods turned off ([DisabledAddOns]). Nothing here ever writes there."""
import glob
import os
from pathlib import Path

OFF = 'off'
DEVICE_USER = '0' * 32
GAMEDIR_SPECIAL = ('SDMC', 'UserNAND', 'SysNAND')   # Eden's own game list entries, not folders


def _ini(path):
    """{section: {key: value}} of a Qt .ini file (QSettings' format: keys with backslashes, values maybe in quotes)"""
    out, sec = {}, ''
    try:
        lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if line.startswith('[') and line.endswith(']'):
            sec = line[1:-1].replace('%20', ' ')
        elif '=' in line and not line.startswith(';'):
            k, _, v = line.partition('=')
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] == '"':
                v = v[1:-1].replace('\\\\', '\\').replace('\\"', '"')
            out.setdefault(sec, {})[k.strip()] = v
    return out


def _newest(d):
    """The newest modification time of the files in folder d (a save's age), 0 when it has none"""
    t = 0
    for base, _, files in os.walk(d):
        for f in files:
            try:
                t = max(t, os.stat(os.path.join(base, f)).st_mtime)
            except OSError:
                pass
    return t


class Eden:
    def __init__(self, root, config=None):
        self.root = Path(root)
        self.config = Path(config) if config else None
        self.ini = _ini(self.config) if self.config else {}

    def _dir(self, key, default):
        """A folder qt-config.ini may move ([Data Storage] <key>, used when its <key>\\default is false)"""
        ds = self.ini.get('Data Storage', {})
        v = ds.get(key, '')
        if v and ds.get(key + '\\default', 'false') != 'true' and Path(os.path.expanduser(v)).is_dir():
            return Path(os.path.expanduser(v))
        return self.root / default

    @property
    def prefix(self): return self.root   # what Setup shows, as Lepton's

    @property
    def nand(self): return self._dir('nand_directory', 'nand')

    @property
    def load(self): return self._dir('load_directory', 'load')

    @property
    def keys(self):
        f = self.root / 'keys' / 'prod.keys'
        return f if f.is_file() else None

    @property
    def firmware(self):
        """The installed firmware's NCAs (the shared fonts are read from them), or None"""
        d = self.nand / 'system' / 'Contents' / 'registered'
        try:
            return d if any(p.name.lower().endswith('.nca') for p in d.iterdir()) else None
        except OSError:
            return None

    def game_dirs(self):
        """The game folders Eden's game list has, that are there"""
        ui = self.ini.get('UI', {})
        out = []
        for k, v in sorted(ui.items()):
            if k.startswith('Paths\\gamedirs\\') and k.endswith('\\path') and v and v not in GAMEDIR_SPECIAL:
                p = Path(os.path.expanduser(v))
                if p.is_dir() and p not in out:
                    out.append(p)
        return out

    def save_folders(self, tid):
        """{folder name under Peanuts' saves/: Eden's folder} for a title: its user save as <title ID> (the newest, when several users have one), and its
        device save as <title ID>_device, or as <title ID> when it has no user save (the host gives a game that mounts only a device save DM_SAVE itself)"""
        tid = tid.upper()
        base = self.nand / 'user' / 'save'
        users, device = [], []

        def add(d, dev):
            if d.is_dir() and any(d.iterdir()):
                (device if dev else users).append(d.resolve())   # resolve: a save folder may be a link (to a synced folder)
        try:
            for u in (base / '0000000000000000').iterdir():
                add(u / tid, u.name == DEVICE_USER)
        except OSError:
            pass
        try:
            for u in (base / 'account').iterdir():
                add(u / tid / '0', False)
        except OSError:
            pass
        add(base / 'device' / tid / '0', True)
        user = max(users, key=_newest) if users else None
        dev = max(device, key=_newest) if device else None
        if user is None:
            return {tid: dev} if dev else {}
        return {tid: user, tid + '_device': dev} if dev else {tid: user}

    def mods(self):
        """{title ID: [mod folder, ...]} under load/"""
        out = {}
        try:
            tids = sorted(p for p in self.load.iterdir() if p.is_dir() and len(p.name) == 16)
        except OSError:
            return out
        for t in tids:
            ms = sorted((m for m in t.iterdir() if m.is_dir() and not m.name.startswith('.')), key=lambda m: m.name.lower())
            if ms:
                out[t.name.upper()] = ms
        return out

    def disabled(self):
        """{title ID: {names of the add-ons Eden has off}} ([DisabledAddOns]: title IDs in decimal)"""
        sec = self.ini.get('DisabledAddOns', {})
        out = {}
        for k, v in sec.items():
            parts = k.split('\\')
            if len(parts) == 3 and parts[0] == 'disabled' and parts[2] == 'title_id':
                try:
                    tid = f'{int(v):016X}'
                except ValueError:
                    continue
                n = parts[1]
                out[tid] = {w for kk, w in sec.items() if kk.startswith(f'disabled\\{n}\\disabled\\') and kk.endswith('\\d')}
        return out

    def __repr__(self): return f'Eden({self.root})'


def _data_home():
    v = os.environ.get('XDG_DATA_HOME', '')
    return Path(v) if v.startswith('/') else Path.home() / '.local/share'


def _config_home():
    v = os.environ.get('XDG_CONFIG_HOME', '')
    return Path(v) if v.startswith('/') else Path.home() / '.config'


def _looks_like(root):
    return (root / 'nand').is_dir() or (root / 'keys').is_dir() or (root / 'load').is_dir()


def _config_for(root):
    """qt-config.ini beside a data folder: a portable install's own config/, a Flatpak's config/eden, else the user's"""
    root = Path(root)
    for c in (root / 'config' / 'qt-config.ini', root.parent.parent / 'config' / 'eden' / 'qt-config.ini', _config_home() / 'eden' / 'qt-config.ini'):
        if c.is_file():
            return c
    return None


def find(setting=''):
    """Eden's data: the settings' own folder, else the first one found (the usual place, then a Flatpak's). None when there is none, or when the settings
    turned Eden off ('off')"""
    if setting == OFF:
        return None
    if setting:
        cands = [Path(os.path.expanduser(setting))]
    else:
        cands = [_data_home() / 'eden'] + [Path(p) for p in sorted(glob.glob(str(Path.home() / '.var/app/*/data/eden')))]
    for c in cands:
        if c.is_dir() and _looks_like(c):
            return Eden(c, _config_for(c))
    return None
