"""Steam shortcuts (non-Steam games) for Peanuts games: shortcuts.vdf (Steam's binary key-value format) and the library artwork in config/grid.

A Peanuts entry is one whose LaunchOptions are `run <title ID>` and whose Exe is a `peanuts` launcher; sync() adds, updates and removes only those, and keeps
every other entry and every field it does not set (play time, tags, Steam's own fields) as it was. Each write keeps a backup of the file beside it first.
Steam reads shortcuts.vdf when it starts, so a change written there shows after Steam restarts. While Steam runs with its debug port open (ArmadaOS opens it), sync goes
through Steam's own shortcut calls instead (steamlive), Steam writes the file itself, and the change shows at once (sync_steam)."""
import base64
import os
import re
import shutil
import struct
import time
import zlib
from pathlib import Path

from . import lepton as leptonmod
from . import steamlive

T_MAP, T_STR, T_INT, T_FLOAT, T_PTR, T_WSTR, T_COLOR, T_U64, T_END, T_I64 = 0, 1, 2, 3, 4, 5, 6, 7, 8, 10
# ArmadaOS rewrites a shortcut's launch options after Steam starts ("/usr/libexec/armada/armada-game-launch %command% run <id>"): match the end
MANAGER = 'Peanuts Native'   # the manager's own entry
RUN = re.compile(r'(?:^|\s)run ([0-9A-Fa-f]{16})\s*$')
UI = re.compile(r'(?:^|\s)ui\s*$')
BACKUPS = 5


class VdfError(Exception):
    pass


# ---- binary VDF: a node is a list of (type, key bytes, value): a list for a map, bytes otherwise ----

def parse(b, i=0):
    items = []
    while True:
        if i >= len(b):
            raise VdfError('shortcuts.vdf ends inside a map')
        t = b[i]
        i += 1
        if t == T_END:
            return items, i
        j = b.index(b'\0', i)
        k = b[i:j]
        i = j + 1
        if t == T_MAP:
            v, i = parse(b, i)
        elif t == T_STR:
            j = b.index(b'\0', i)
            v = b[i:j]
            i = j + 1
        elif t in (T_INT, T_FLOAT, T_PTR, T_COLOR):
            v = b[i:i + 4]
            i += 4
        elif t in (T_U64, T_I64):
            v = b[i:i + 8]
            i += 8
        else:
            raise VdfError(f'shortcuts.vdf: unknown type {t} at byte {i - 1}')
        items.append((t, k, v))


def serialize(items):
    o = bytearray()
    for t, k, v in items:
        o += bytes([t]) + k + b'\0'
        o += serialize(v) if t == T_MAP else (v + b'\0' if t == T_STR else v)
    o.append(T_END)
    return bytes(o)


def load(path):
    path = Path(path)
    data = path.read_bytes() if path.is_file() else b'\x00shortcuts\x00\x08\x08'
    top, end = parse(data)
    if end != len(data) or serialize(top) != data:
        raise VdfError(f'{path}: the file does not read back as it is; not changing it')
    if not top or top[0][0] != T_MAP or top[0][1].lower() != b'shortcuts':
        raise VdfError(f'{path}: no shortcuts map')
    return top


# ---- one entry ----

def s32(u): return struct.unpack('<i', struct.pack('<I', u & 0xFFFFFFFF))[0]


def appid_for(exe, name):
    """The id Steam gives a non-Steam shortcut (unsigned 32 bits): its grid files are named after it, and steam://rungameid/ takes (id << 32) | 0x02000000"""
    return zlib.crc32((exe + name).encode('utf-8')) | 0x80000000


def get(entry, key, default=None):
    for t, k, v in entry:
        if k.lower() == key.lower().encode():
            if t == T_STR:
                return v.decode('utf-8', 'replace')
            if t == T_INT:
                return struct.unpack('<i', v)[0]
            return v
    return default


def put(entry, key, value):
    kb = key.encode()
    if isinstance(value, str):
        t, v = T_STR, value.encode('utf-8')
    else:
        t, v = T_INT, struct.pack('<i', value)
    for i, (et, k, _) in enumerate(entry):
        if k.lower() == kb.lower():
            entry[i] = (t, k, v)
            return
    entry.append((t, kb, v))


def new_entry(appid, name, exe, start, icon, options):
    e = []
    put(e, 'appid', s32(appid))
    for k, v in (('AppName', name), ('Exe', exe), ('StartDir', start), ('icon', icon), ('ShortcutPath', ''), ('LaunchOptions', options)):
        put(e, k, v)
    for k, v in (('IsHidden', 0), ('AllowDesktopConfig', 1), ('AllowOverlay', 1), ('OpenVR', 0), ('Devkit', 0)):
        put(e, k, v)
    put(e, 'DevkitGameID', '')
    put(e, 'DevkitOverrideAppID', 0)
    put(e, 'LastPlayTime', 0)
    put(e, 'FlatpakAppID', '')
    e.append((T_MAP, b'tags', []))
    return e


def peanuts_tid(entry):
    """The title ID a Peanuts entry runs, else None"""
    m = RUN.search(get(entry, 'LaunchOptions', '') or '')
    exe = (get(entry, 'Exe', '') or '').strip('"')
    return m.group(1).upper() if m and Path(exe).name in ('peanuts', 'peanuts.sh') else None


def is_legacy(entry):
    """A shortcut made by hand before the manager (named "Peanuts: <game>", running a shell script): a sync replaces it with its own"""
    exe = (get(entry, 'Exe', '') or '').strip('"')
    return (get(entry, 'AppName', '') or '').startswith('Peanuts: ') and exe.endswith('.sh') and Path(exe).name not in ('peanuts', 'peanuts.sh')


def is_manager(entry):
    exe = (get(entry, 'Exe', '') or '').strip('"')
    return Path(exe).name in ('peanuts', 'peanuts.sh') and bool(UI.search(get(entry, 'LaunchOptions', '') or ''))


# ---- where Steam keeps them ----

def user_config(user=''):
    """userdata/<id>/config of the given Steam user, else of the user with the newest localconfig.vdf"""
    root = leptonmod.steam_root()
    if root is None:
        return None
    ud = root / 'userdata'
    if user:
        return ud / str(user) / 'config'
    best = None
    for d in ud.iterdir() if ud.is_dir() else []:
        lc = d / 'config' / 'localconfig.vdf'
        if d.name.isdigit() and d.name != '0' and lc.is_file() and (best is None or lc.stat().st_mtime > best[0]):
            best = (lc.stat().st_mtime, d / 'config')
    return best[1] if best else None


STEAMID64_BASE = 76561197960265728


def parse_text_vdf(text):
    """Steam's text key-values (loginusers.vdf, ...) as nested dicts; escapes kept as they are"""
    toks = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    root, stack, key = {}, [], None
    cur = root
    for q, brace in toks:
        if brace == '{':
            d = {}
            cur[key if key is not None else ''] = d
            stack.append(cur)
            cur, key = d, None
        elif brace == '}':
            cur = stack.pop() if stack else root
            key = None
        elif key is None:
            key = q
        else:
            cur[key] = q
            key = None
    return root


def persona_name(config):
    """The Steam name (PersonaName in config/loginusers.vdf) of the user whose userdata/<id>/config this is, or ''"""
    if config is None:
        return ''
    root = leptonmod.steam_root()
    try:
        uid = int(Path(config).parent.name)
        users = parse_text_vdf((root / 'config/loginusers.vdf').read_text(encoding='utf-8', errors='replace'))
    except (TypeError, ValueError, OSError):
        return ''
    for k, v in users.get('users', {}).items():
        if isinstance(v, dict) and k.isdigit() and int(k) - STEAMID64_BASE == uid:
            return v.get('PersonaName', '') or ''
    return ''


def backup(path):
    path = Path(path)
    if not path.is_file():
        return None
    b = path.with_name(f'shortcuts.vdf.peanuts-{time.strftime("%Y%m%d-%H%M%S")}')
    shutil.copy2(path, b)
    olds = sorted(path.parent.glob('shortcuts.vdf.peanuts-*'))
    for o in olds[:-BACKUPS]:
        o.unlink()
    return b


def write(path, top):
    path = Path(path)
    out = serialize(top)
    parse(out)
    tmp = path.with_suffix('.vdf.tmp')
    tmp.write_bytes(out)
    os.replace(tmp, path)


class Wanted:
    """A shortcut sync wants: a title ID, its name, and its artwork ({'icon': path, 'grid': path, 'portrait': path, 'hero': path, 'logo': path})"""

    def __init__(self, tid, name, art=None):
        self.tid, self.name, self.art = tid.upper(), name, art or {}


def sync(config, exe, wanted, manager=True, art_maker=None, dry_run=False, replace_legacy=False, manager_art=None, remove=None, live=None):
    """Makes the Peanuts entries of config/shortcuts.vdf the wanted ones (and the manager's own when manager). art_maker(appid, Wanted) -> {kind: path}
    writes artwork into config/grid. replace_legacy: hand-made "Peanuts: <game>" script shortcuts go (is_legacy; off by default: only the very first install had them). remove: the title IDs whose entries go when they are not wanted (the games turned off in Steam); an entry of a game this library does not have
    ready (a memory card that is out, a game not prepared in this data folder) stays. None: every entry that is not wanted goes.
    live: a steamlive.Steam: the changes go through it (Steam then writes the file) instead of into the file; raises steamlive.LiveError when a call fails.
    Returns a list of what changed ('added X', 'updated X', 'removed X')"""
    config = Path(config)
    path = config / 'shortcuts.vdf'
    top = load(path)
    sc = top[0][2]
    was = {get(e, 'appid', 0) & 0xFFFFFFFF: list(e) for t, _, e in sc if t == T_MAP}
    adds = []   # live: (name, launch options, art maker) of the entries Steam adds
    drawn = []   # live: (appid, {kind: path}) of the artwork made now for entries Steam has, which it shows only once it is told
    exe_q = f'"{exe}"'
    start = f'"{Path(exe).parent}/"'
    want = {w.tid: w for w in wanted}
    changes = []
    keep = []
    seen = set()
    have_manager = False
    for t, k, e in sc:
        tid = peanuts_tid(e) if t == T_MAP else None
        if t == T_MAP and is_manager(e):
            have_manager = True
            if not manager:
                changes.append(f'removed {MANAGER}')
                continue
            if get(e, 'AppName') != MANAGER:
                put(e, 'AppName', MANAGER)
                changes.append(f'renamed the manager to {MANAGER}')
            if manager_art and not dry_run:
                art = manager_art(get(e, 'appid') & 0xFFFFFFFF) or {}
                if art.get('icon') and not get(e, 'icon', ''):   # an icon the player chose in Steam stays
                    put(e, 'icon', str(art['icon']))
                    changes.append(f'updated {MANAGER}')
                if any(k in LIVE_ART or k == 'logo_position' for k in art):
                    drawn.append((get(e, 'appid') & 0xFFFFFFFF, art))
                    if f'updated {MANAGER}' not in changes:
                        changes.append(f'updated {MANAGER}')
        if t == T_MAP and replace_legacy and is_legacy(e):
            changes.append(f'removed the hand-made {get(e, "AppName")}')
            continue
        if tid is None:
            keep.append((t, k, e))
            continue
        if tid in seen or (tid not in want and (remove is None or tid in remove)):
            changes.append(f'removed {get(e, "AppName")}')
            continue
        if tid not in want:
            keep.append((t, k, e))
            continue
        seen.add(tid)
        w = want[tid]
        before = serialize(e)
        put(e, 'AppName', w.name)
        put(e, 'Exe', exe_q)
        put(e, 'StartDir', start)
        if art_maker:
            appid = get(e, 'appid') & 0xFFFFFFFF
            w.art = art_maker(appid, w) or w.art
            if any(k in LIVE_ART for k in w.art):
                drawn.append((appid, w.art))
        if w.art.get('icon') and not get(e, 'icon', ''):   # an icon the player chose in Steam stays
            put(e, 'icon', str(w.art['icon']))
        if serialize(e) != before or (drawn and drawn[-1][1] is w.art):
            changes.append(f'updated {w.name}')
        keep.append((t, k, e))
    for tid, w in want.items():
        if tid in seen:
            continue
        changes.append(f'added {w.name}')
        if live:
            adds.append((w.name, f'run {tid}', (lambda appid, w=w: art_maker(appid, w)) if art_maker else None))
            continue
        appid = appid_for(exe_q, w.name)
        if art_maker:
            w.art = art_maker(appid, w) or w.art
        e = new_entry(appid, w.name, exe_q, start, str(w.art.get('icon', '')), f'run {tid}')
        put(e, 'LastPlayTime', int(time.time()))   # as if just played: Steam's home screen shows it first, like a game just bought
        keep.append((T_MAP, b'', e))
    if manager and not have_manager and live:
        adds.append((MANAGER, 'ui', manager_art if not dry_run else None))
        changes.append(f'added {MANAGER}')
    elif manager and not have_manager:
        appid = appid_for(exe_q, MANAGER)
        art = (manager_art(appid) or {}) if manager_art and not dry_run else {}
        keep.append((T_MAP, b'', new_entry(appid, MANAGER, exe_q, start, str(art.get('icon', '')), 'ui')))
        changes.append(f'added {MANAGER}')
    # Steam numbers the entries 0, 1, 2...
    top[0] = (top[0][0], top[0][1], [(t, str(i).encode(), e) for i, (t, _, e) in enumerate(keep)])
    if changes and not dry_run:
        config.mkdir(parents=True, exist_ok=True)
        backup(path)
        if live:
            _apply_live(live, path, was, [e for t, _, e in keep if t == T_MAP], adds, exe, start, drawn)
        else:
            write(path, top)
    return changes


# Steam's artwork kinds (SetCustomArtworkForApp): the art module's portrait, wide grid, hero and logo
LIVE_ART = {'portrait': 0, 'hero': 1, 'logo': 2, 'grid': 3}


def _push_art(live, appid, art):
    for kind, asset in LIVE_ART.items():
        if art.get(kind):
            data = Path(art[kind]).read_bytes()
            live.call('SetCustomArtworkForApp', appid, base64.b64encode(data).decode(), 'jpg' if data[:2] == b'\xff\xd8' else 'png', asset)
    if art.get('logo_position'):   # Steam reads the file only when it starts; without this call it shows there from the next start
        try:
            live.call('SetCustomLogoPositionForApp', appid, Path(art['logo_position']).read_text())
        except steamlive.LiveError:
            pass


def _apply_live(live, path, before, after, adds, exe, start_q, drawn=()):
    """Makes the running Steam's shortcuts what sync worked out: before {appid: entry} -> after [entry] plus adds. The Set calls store their value as it
    is (so Exe and StartDir go in quoted, as in the file); AddShortcut quotes the exe itself, and names the shortcut after it and drops the launch options
    whatever it is given, so those are set after it is added"""
    mtime = path.stat().st_mtime_ns if path.exists() else 0
    now = {get(e, 'appid', 0) & 0xFFFFFFFF: e for e in after}
    for appid in before:
        if appid not in now:
            live.call('RemoveShortcut', appid)
            drop_art(path.parent / 'grid', appid)
    for appid, e in now.items():
        old = before.get(appid)
        if old is None:
            continue
        for key, fn in (('AppName', 'SetShortcutName'), ('Exe', 'SetShortcutExe'), ('StartDir', 'SetShortcutStartDir'), ('icon', 'SetShortcutIcon')):
            if get(e, key, '') != get(old, key, ''):
                live.call(fn, appid, get(e, key, '') or '')
    for name, options, art_maker in adds:
        appid = live.call('AddShortcut', name, exe, start_q.strip('"'), options)
        if not isinstance(appid, int) or appid <= 0:
            raise steamlive.LiveError(f'Steam did not add {name} (it answered {appid!r})')
        time.sleep(0.5)   # Decky plugins wait this long before the Set calls, which can be lost earlier
        live.call('SetShortcutName', appid, name)
        live.call('SetShortcutStartDir', appid, start_q)
        live.call('SetShortcutLaunchOptions', appid, options)
        art = (art_maker(appid) or {}) if art_maker else {}
        if art.get('icon'):
            live.call('SetShortcutIcon', appid, str(art['icon']))
        _push_art(live, appid, art)
    for appid, art in drawn:
        if appid in now:
            _push_art(live, appid, art)
    # Steam writes shortcuts.vdf about a second after a change: wait for it, so the next sync reads what Steam has
    for _ in range(50):
        if path.exists() and path.stat().st_mtime_ns != mtime:
            break
        time.sleep(0.1)


def sync_steam(config, exe, wanted, log=print, **kw):
    """sync(), through the running Steam when its debug port is open (the change shows at once), else into shortcuts.vdf.
    Returns (changes, whether Steam needs a restart to show them)"""
    live = None if kw.get('dry_run') else steamlive.Steam.connect()
    if live:
        try:
            with live:
                return sync(config, exe, wanted, live=live, **kw), False
        except steamlive.LiveError as e:
            log(f'Steam could not be updated while it runs ({e}); writing shortcuts.vdf instead')
            time.sleep(1.5)   # let Steam write what it has done so far
    changes = sync(config, exe, wanted, **kw)
    return changes, bool(changes) and not kw.get('dry_run')


def remove_all(config, dry_run=False, live=None):
    """Removes every Peanuts entry (each game's and the manager's) and the artwork the manager made for them (uninstall.sh); other shortcuts stay.
    Returns what changed"""
    config = Path(config)
    gone = [appid for appid, _, tid in entries(config) if tid]
    changes = sync(config, '/nonexistent/peanuts', [], manager=False, dry_run=dry_run, remove=None, live=live)
    if not dry_run:
        for appid in gone:
            drop_art(config / 'grid', appid)
    return changes


def drop_art(grid, appid):
    """Deletes the artwork files of a shortcut (Steam leaves them when it removes one)"""
    for f in grid.glob(f'{appid}*') if grid.is_dir() else []:
        if f.name[len(str(appid)):].split('.')[0] in ('', 'p', '_hero', '_icon', '_logo'):
            f.unlink()


def entries(config):
    """[(appid unsigned, name, title ID or 'ui' or None)] of config/shortcuts.vdf"""
    top = load(Path(config) / 'shortcuts.vdf')
    out = []
    for t, _, e in top[0][2]:
        if t == T_MAP:
            out.append((get(e, 'appid', 0) & 0xFFFFFFFF, get(e, 'AppName', ''), 'ui' if is_manager(e) else peanuts_tid(e)))
    return out


def rungameid(appid):
    return (appid << 32) | 0x02000000
