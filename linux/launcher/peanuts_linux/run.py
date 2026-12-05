"""Starting a game: the host's environment as the Android launcher's GameActivity gives it, then the host, with one log per start."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import host as hostmod, library, pack as packmod

LOGS_KEPT = 5


class RunError(Exception):
    pass


def first_save(dirs, lepton, save_id, log=print):
    """A title's save folder; the first time, Lepton's save of it is copied in when there is one (Lepton's is only read)"""
    dest = dirs.save(save_id)
    if dest.exists():
        return dest
    srcs = lepton.saves(save_id) if lepton is not None else []
    dirs.saves.mkdir(parents=True, exist_ok=True)
    for s in srcs:
        d = dirs.saves / s.name
        tmp = dirs.saves / f'.{s.name}.copy'
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(s, tmp, symlinks=True)
        os.replace(tmp, d)
        log(f'[peanuts] save: copied {s} to {d}')
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def setup_files(dirs, lepton, log=print):
    """The keys and fonts from Lepton when the data folder has none yet (setup.lepton_files). Returns what it copied"""
    from .setup import lepton_files
    return lepton_files(dirs, lepton, log)


def nickname(settings):
    """The user name games see: the settings' own, else the Steam user's (PersonaName), cut to the console's 32 bytes on a character's edge"""
    from . import steam
    n = settings.get('nickname', '') or steam.persona_name(steam.user_config(settings.get('steam_user', '')))
    n = ''.join(c for c in n if c.isprintable()).strip()
    b = n.encode('utf-8')[:32]
    return b.decode('utf-8', errors='ignore')


def game_language(game, settings, gf):
    """DM_LANG: the game's or every game's "language" setting, else the system's language, fitted to the languages the game file says it has (lang.py)"""
    from . import lang, nupinfo
    choice = settings.game(game.title_id).get('language') or settings.get('language')
    info = nupinfo.read(gf) if gf is not None else None
    flags = (info.meta('languages') if info is not None else None) or 0
    return lang.choose(choice, lang.system_tag(), flags)


def console_mode(game, settings):
    """The game's or every game's "mode" setting: 'handheld' (the default: the Thor is one, and docked turns off the touchscreen) or 'docked'"""
    m = settings.game(game.title_id).get('mode') or settings.get('mode')
    return 'docked' if m == 'docked' else 'handheld'


def environment(game, settings, dirs, lepton, host_dir, log=print, prepare=True):
    """(argv, env, problems) for a ready game. prepare=False only says what a start would use: no save copied, no links or folders made.
    The pack is the game's build with mods while code mods are on (library.Game.play_pack), and the romfs of its mods that are on lie over the game's"""
    from . import mods as modsmod
    p = game.play_pack
    gf = game.game_file(settings.game(game.title_id).get('game'))
    if p is None or gf is None:
        raise RunError(f'{game.name}: {library.STATE_TEXT.get(game.state, game.state)}. {game.note}')
    problems = []
    save_id = p.application or game.title_id
    env = {
        'DM_ROMFS': p.romfs_spec(gf),
        'DM_SAVE': str(first_save(dirs, lepton, save_id, log) if prepare else dirs.save(save_id)),
        'DM_TEMP': str(_mk(dirs.temp / game.title_id) if prepare else dirs.temp / game.title_id),
        'DM_ROOT': str(_mk(dirs.sysroot) if prepare else dirs.sysroot),
        'DM_CTL': str(dirs.root / 'ctl' / f'{game.title_id}.txt'),
    }
    if packmod.is_direct(gf):
        env['DM_NX_KEYS'] = str(dirs.prod_keys)   # the host decrypts the game's files as it reads them (peanuts/docs/NSP-DIRECT.md)
    links = p.aoc_links(gf, problems)
    if prepare:
        problems += packmod.make_links(dirs.aoc / game.title_id, links)
    env['DM_AOC_DIR'] = str(dirs.aoc / game.title_id)
    if (dirs.fonts / 'standard.ttf').is_file():
        env['DM_FONT_DIR'] = str(dirs.fonts)
    else:
        problems.append('no firmware fonts (Setup reads them from your firmware): the host uses the system font, Latin only')
    nick = nickname(settings)
    if nick:
        env['DM_NICK'] = nick
    lang = game_language(game, settings, gf)
    if lang:
        env['DM_LANG'] = lang
    env['DM_OPMODE'] = '1' if console_mode(game, settings) == 'docked' else '0'   # never from the screen's size: the host scales to the screen instead (front_linux.c)
    env['PN_COMPANION_DIR'] = str(dirs.companions)   # where companion.install puts them (the host's default is only right for the default data folder)
    env.update(hostmod.profile_files(host_dir, game.title_id))
    if (p.dir / 'profile.bin').is_file():   # a build with mods that adds a module, or has memory numbers of its own, has its own profile (pack_android.py)
        env['DM_PROFILE_PATH'] = str(p.dir / 'profile.bin')
    mods = modsmod.contributing(game.mods, game.variant_id is not None)
    for k, v in (('DM_ROMFS_OVERLAY', modsmod.romfs_overlay(mods)), ('DM_SDCARD_OVERLAY', modsmod.sdcard_overlay(mods)),
                 ('DM_VK_SHLIB_MODS', modsmod.shaders_env(mods, library.chain_version())),
                 *((f'DM_AOC_OVERLAY_{i}', v) for i, v in modsmod.add_on_overlays(mods).items())):
        if v:
            env[k] = v
    env['DM_SDCARD'] = str(_mk(modsmod.sdcard_dir(dirs, game.title_id)) if prepare else modsmod.sdcard_dir(dirs, game.title_id))   # what the game writes to the card
    env['DM_BUILD_COMMIT'] = host_dir.name
    if prepare:
        _mk(Path(env['DM_CTL']).parent)
        Path(env['DM_CTL']).write_text('')
    for line in settings.game(game.title_id).get('env', []):
        k, eq, v = line.partition('=')
        if eq and k.strip():
            env[k.strip()] = v
    return [str(host_dir / 'nxhost'), str(p.dir)], env, problems


def _mk(d):
    Path(d).mkdir(parents=True, exist_ok=True)
    return Path(d)


def _default_signals():
    for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, signal.SIG_DFL)


def prune_logs(dirs, tid):
    logs = sorted(dirs.logs.glob(f'{tid}-*.log'))
    for f in logs[:-LOGS_KEPT]:
        f.unlink()


def run(tid, settings, dirs, lepton, wait=True):
    tid = tid.upper()
    dirs.logs.mkdir(parents=True, exist_ok=True)
    log_path = dirs.logs / f'{tid}-{time.strftime("%Y%m%d-%H%M%S")}.log'
    with open(log_path, 'w', buffering=1) as logf:
        def log(s):
            logf.write(s + '\n')
        try:
            setup_files(dirs, lepton, log)
            games = library.scan(settings, dirs, lepton)
            g = games.get(tid)
            if g is None:
                raise RunError(f'{tid} is not in the library (game folders: {", ".join(settings["game_dirs"])})')
            if g.state not in (library.READY,) and not os.environ.get('PEANUTS_FORCE'):
                raise RunError(f'{g.name}: {library.STATE_TEXT.get(g.state, g.state)}. {g.note}')
            hd = hostmod.current(dirs)
            if hd is None:
                raise RunError('no host built yet: open Peanuts Native and finish Setup, or run `peanuts host build`')
            argv, env, problems = environment(g, settings, dirs, lepton, hd, log)
        except (RunError, packmod.PackError, hostmod.HostError, OSError) as e:
            log(f'[RED] [peanuts] {e}')
            print(f'peanuts: {e}', file=sys.stderr)
            return 1
        log(f'[peanuts] {g.name} ({tid}), host {hd.name}, pack {g.pack.dir}')
        for k in sorted(env):
            log(f'[peanuts] {k}={env[k]}')
        for pr in problems:
            log(f'[RED] [peanuts] {pr}')
        prune_logs(dirs, tid)
        full = dict(os.environ)
        full.update(env)
        # Steam's reaper starts shortcuts with SIGINT and SIGQUIT ignored, and an ignored signal stays ignored across exec: give the host the defaults back
        proc = subprocess.Popen(argv, env=full, stdout=logf, stderr=subprocess.STDOUT, cwd=env['DM_TEMP'], preexec_fn=_default_signals)
        if not wait:
            return proc
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, lambda n, f: proc.send_signal(n))
        rc = proc.wait()
        log(f'[peanuts] the host ended: exit {rc}')
        return rc
