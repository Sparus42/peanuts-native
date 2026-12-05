"""The library: every game found in the game folders, grouped by base title ID, with its files, its pack and its state."""
import os
from pathlib import Path

from . import nupinfo, pack as packmod
from .paths import REPO

GAME_EXT = ('.nup', '.nsp', '.xci', '.nsz', '.xcz')

READY, NEEDS_PACK, NEEDS_SHADERS, NEEDS_NUP, NO_PROFILE, NO_FILE = 'ready', 'needs-pack', 'needs-shaders', 'needs-import', 'no-profile', 'no-game-file'
NEEDS_MOD_BUILD = 'needs-mod-build'
STATE_TEXT = {READY: 'Ready', NEEDS_PACK: 'Prepare', NEEDS_SHADERS: 'Shaders need rebuilding', NEEDS_NUP: 'Prepare (import)',
              NO_PROFILE: 'No profile', NO_FILE: 'Game file missing', NEEDS_MOD_BUILD: 'Build with mods'}
IN_STEAM = (READY, NEEDS_SHADERS, NEEDS_MOD_BUILD)   # the states that keep (or get) a Steam entry


def profile_dir(tid):
    d = REPO / 'dm' / 'games' / tid.upper()
    return d if (d / 'game.tsv').is_file() else None


def profile_name(tid):
    d = profile_dir(tid)
    if d is None:
        return None
    for line in (d / 'game.tsv').read_text(encoding='utf-8').splitlines():
        k, _, v = line.partition('\t')
        if k == 'name':
            return v.strip()
    return None


def profile_versions(tid):
    """The update versions the profile has a build for (game.tsv's `build v<N>` rows; 0 = the base game), or None when it has no such rows"""
    d = profile_dir(tid)
    if d is None:
        return None
    vs = set()
    for line in (d / 'game.tsv').read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if len(f) >= 2 and f[0] == 'build' and f[1][:1] == 'v' and f[1][1:].isdigit():
            vs.add(int(f[1][1:]))
    return vs or None


def chain_version():
    """The host's shader chain version (DMSH_VK_CHAIN), which a pack's shaders/v-<V> must match"""
    h = REPO / 'dm/gfx/nvn/dmsh_chain_vk.h'
    for line in h.read_text().splitlines():
        if line.startswith('#define DMSH_VK_CHAIN '):
            return line.split('"')[1]
    return None


class Game:
    def __init__(self, tid):
        self.title_id = tid
        self.files = []          # nupinfo.Info of every file of this title (base, updates, add-ons)
        self.pack = None         # packmod.Pack in use
        self.pack_source = None  # 'own' | 'lepton'
        self.lepton_pack = None  # a Lepton pack that can be copied
        self.direct = None       # the folder of a game played from its NSP / XCI files where they are (pack.DIRECT), when Prepare made one
        self.icon = None         # bytes or a Path
        self.state = None
        self.note = ''
        self.mods = []           # mods.Mod of this title, in order
        self.variant_id = None   # the build with the code mods that are on (mods.variant_id), None when none is on
        self.variant = None      # its Pack once it can be played
        self.variant_problem = None
        self.mod_shaders_todo = []   # names of the mods it starts with whose shaders are not translated for this host yet

    @property
    def play_pack(self):
        """The pack a start takes: the build with mods while code mods are on, else the game's own"""
        return self.variant if self.variant_id else self.pack

    @property
    def name(self):
        if self.pack is not None:
            return self.pack.name
        for f in self.files:
            t = f.meta('title')
            if t:
                return t
        return profile_name(self.title_id) or self.title_id

    @property
    def nups(self):
        return [f for f in self.files if f.path.suffix.lower() == '.nup']

    def game_file(self, chosen=None):
        """The file the host plays: the chosen one, else the .nup with the RomFS the pack names, else the .nup with the newest update"""
        if chosen and Path(chosen).exists():
            return Path(chosen)
        nups = self.nups
        if self.direct is not None and (not nups or (self.pack is not None and self.pack.romfs.startswith(packmod.DIRECT))):
            return self.direct
        if not nups:
            return None
        if self.pack is not None:
            sel = self.pack.romfs_selector()
            for f in nups:
                if f.package(sel) is not None:
                    return f.path
        return max(nups, key=lambda f: ((f.newest_update or 0), f.base_title_id == self.title_id)).path

    def to_json(self):
        return {'title_id': self.title_id, 'name': self.name, 'state': self.state, 'state_text': STATE_TEXT.get(self.state, self.state),
                'note': self.note, 'files': [str(f.path) for f in self.files],
                'pack': str(self.pack.dir) if self.pack else None, 'pack_source': self.pack_source,
                'lepton_pack': str(self.lepton_pack.dir) if self.lepton_pack else None,
                'profile': profile_dir(self.title_id) is not None,
                'mods': len(self.mods), 'mods_on': sum(1 for m in self.mods if m.enabled), 'variant': self.variant_id,
                'variant_problem': self.variant_problem, 'mod_shaders_todo': self.mod_shaders_todo}


def walk(roots, depth=2):
    for r in roots:
        r = Path(os.path.expanduser(r))
        if not r.is_dir():
            continue
        stack = [(r, 0)]
        while stack:
            d, lvl = stack.pop()
            try:
                entries = sorted(d.iterdir())
            except OSError:
                continue
            for e in entries:
                if e.name.startswith('.') or e.name.endswith('-work'):
                    continue
                if e.is_file() and e.suffix.lower() in GAME_EXT:
                    yield e
                elif e.is_dir() and lvl < depth:
                    stack.append((e, lvl + 1))


def direct_folders(dirs):
    root = Path(dirs.games)
    return sorted(f.parent for f in root.glob('*/*/' + packmod.DIRECT)) if root.is_dir() else []


def scan(settings, dirs, lepton=None):
    """{base title ID: Game}"""
    games = {}
    roots = list(settings['game_dirs']) + [str(dirs.games)]
    for f in walk(roots):
        info = nupinfo.read(f)
        if info is None or not info.packages:
            continue
        tid = info.base_title_id
        games.setdefault(tid, Game(tid)).files.append(info)
    for d in direct_folders(dirs):   # Prepare's direct games (games/<name>/direct [<title ID>]), shown even when their files are gone, so the note says which
        try:
            tid = packmod.Direct(d).title_id
        except (packmod.PackError, OSError):
            continue
        if tid:
            games.setdefault(tid, Game(tid)).direct = d
    if lepton is not None:   # games with a Lepton pack but no file found yet still show, so the folder can be fixed
        for p in lepton.packs():
            games.setdefault(p.name.upper(), Game(p.name.upper()))
    chain = chain_version()
    for tid, g in games.items():
        evaluate(g, settings, dirs, lepton, chain)
    return games


def evaluate(g, settings, dirs, lepton, chain=None):
    chain = chain or chain_version()
    own = packmod.find(dirs.pack(g.title_id))
    lp = packmod.find(lepton.pack(g.title_id)) if lepton is not None else None
    g.lepton_pack = lp
    g.pack, g.pack_source = (own, 'own') if own else (None, None)
    from . import mods as modsmod
    g.mods = modsmod.listing(dirs, g.title_id)
    for f in g.files:
        if g.icon is None and f.meta('icon'):
            g.icon = f.meta('icon')
    if g.icon is None and lepton is not None:
        g.icon = lepton.icon(g.title_id)
    if g.icon is None and (dirs.icons / f'{g.title_id}.png').is_file():
        g.icon = dirs.icons / f'{g.title_id}.png'
    if profile_dir(g.title_id) is None:
        g.state, g.note = NO_PROFILE, 'This checkout has no profile for this game (dm/games/' + g.title_id + ')'
        return g
    gf = g.game_file(settings.game(g.title_id).get('game'))
    if gf is not None and packmod.is_direct(gf) and packmod.Direct(gf).missing():
        gone = Path(packmod.Direct(gf).missing()[0])
        g.state, g.note = NO_FILE, f'{gone.name} is gone from {gone.parent}: put it back, or Prepare the game again'
        return g
    if gf is None:
        if g.files:
            from .prepare import direct_wanted
            g.state, g.note = NEEDS_NUP, ('Only NSP / XCI files: Prepare plays them where they are' if direct_wanted(g, settings) else
                                          'Only NSP files: Prepare imports them into a .nup first')
        else:
            g.state, g.note = NO_FILE, 'No game file in the game folders'
        return g
    if g.pack is None:
        g.state = NEEDS_PACK
        from .prepare import pc_buildable
        g.note = ('Prepare builds its pack on this device' if pc_buildable(g.title_id) else
                  'Prepare copies the pack the Android app made under Lepton (its shaders need a step on the device)' if lp else
                  'Its shaders need a step Linux cannot do yet: it needs a pack made by the Peanuts Android app (under Lepton)')
        return g
    if g.pack.shader_version != chain:
        g.state = NEEDS_SHADERS
        g.note = f'The pack\'s shaders are version {g.pack.shader_version or "none"}, this host needs {chain}'
        return g
    g.state, g.note = READY, ''
    g.variant_id, g.variant, g.variant_problem = modsmod.status(dirs, g, g.mods)
    if g.variant_id and g.variant is None:
        g.state = NEEDS_MOD_BUILD
        g.note = (('Code mods are on, so the game needs a build with them' if g.variant_problem == 'not built' else
                   f'Code mods are on, and their build is {g.variant_problem}') + ': make it on the Mods page, or turn them off. Until then the game '
                  'does not start, so a save made with the mods is never played without them')
        return g
    g.mod_shaders_todo = [m.name for m in modsmod.shaders_todo(modsmod.contributing(g.mods, g.variant_id is not None), chain)]
    if g.mod_shaders_todo:
        g.note = (f'The new shaders of {", ".join(g.mod_shaders_todo)} are not translated yet, so some of its models may not draw: leaving the Mods page '
                  'translates them')
    return g


def fetch_icon(g, dirs):
    """Reads the icon of a game that has none yet (only encrypted NSP / XCI files, which Prepare has not imported) out of its base file, else an update, with the
    player's keys and the importer a release's host comes with, into the data folder's icons/<title ID>.png. Returns the path, or None (no keys, no importer,
    or the file has none)"""
    import subprocess
    from . import host as hostmod
    hd = hostmod.current(dirs)
    cli = hd / 'nximport_cli' if hd else None
    if cli is None or not cli.is_file() or not dirs.prod_keys.is_file():
        return None
    out = dirs.icons / f'{g.title_id}.png'
    tmp = out.with_suffix('.tmp')
    dirs.icons.mkdir(parents=True, exist_ok=True)
    tries = [(f.path, g.title_id) for f in g.files if f.package('base')] + [(f.path, '-') for f in g.files if any(p.kind == 'update' for p in f.packages)]
    for path, tid in tries:
        if path.suffix.lower() == '.nup':
            continue
        try:
            r = subprocess.run([str(cli), '--keys', str(dirs.prod_keys), 'icon', str(path), tid, str(tmp)], capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
            os.replace(tmp, out)
            return out
    tmp.unlink(missing_ok=True)
    return None
