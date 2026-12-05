"""`peanuts`: the game manager's command line (linux/launcher/README.md). Steam's shortcuts run `peanuts run <title ID>`; the manager UI runs the rest."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import art, companion as compmod, eden as edenmod, host as hostmod, lepton as leptonmod, library, mods as modsmod, prepare, release as relmod, run as runmod, setup as setupmod, steam, steamlive
from .paths import Dirs, REPO, Settings


def context(args):
    s = Settings()
    d = Dirs()
    lp = leptonmod.find(s.get('lepton_prefix', ''))
    return s, d, lp


def exe_path():
    """The `peanuts` command Steam's shortcuts run: the installed one when there is one, else this checkout's"""
    inst = Path.home() / '.local/bin/peanuts'
    return inst if inst.is_file() else REPO / 'linux/launcher/peanuts'


def cmd_setup(args):
    """Sets what was given, then shows what is set and what a game still needs"""
    s, d, lp = context(args)
    try:
        if args.lepton is not None:
            lp = setupmod.set_lepton(s, '' if args.lepton == 'auto' else args.lepton)
        if args.game_dir:
            s['game_dirs'] = []
            for g in args.game_dir:
                setupmod.add_game_dir(s, g)
        for g in args.add_game_dir or []:
            setupmod.add_game_dir(s, g)
        if args.keys:
            setupmod.import_keys(s, d, args.keys)
        if args.import_lepton:
            setupmod.import_lepton(s, d, lp)
        elif lp is not None:
            setupmod.lepton_files(d, lp)
        if args.firmware:
            setupmod.import_firmware(s, d, args.firmware)
        if args.eden is not None:
            setupmod.set_eden(s, '' if args.eden == 'auto' else args.eden)
        if args.import_eden:
            print(setupmod.import_eden(s, d, edenmod.find(s.get('eden_dir', '')), lp))
    except (setupmod.SetupError, hostmod.HostError, prepare.PrepareError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    s.save()
    st = setupmod.status(s, d, lp)
    yes = lambda b: 'yes' if b else 'no'
    print(f'data folder:   {d.root}')
    for f in st['game_dirs']:
        print(f'game folder:   {f["path"]}' + ('' if f['exists'] else '  (missing)'))
    if not st['game_dirs']:
        print('game folder:   none (--add-game-dir <folder>)')
    print(f'games found:   {st["games"]}')
    print(f'prod.keys:     {yes(st["keys"])}' + (f' (from {st["keys_source"]})' if st['keys_source'] else '') + ('' if st['keys'] else '  (--keys <prod.keys>)'))
    print(f'fonts:         {yes(st["fonts"])}' + (f' (from {st["firmware_source"]})' if st['firmware_source'] else '')
          + ('' if st['fonts'] else '  (--firmware <firmware folder or .zip>; optional: without them games use a Latin-only font)'))
    print(f'Lepton:        ' + (st['lepton'] or ('off' if st['lepton_setting'] == 'off' else 'not found')) + ' (optional)')
    print(f'Eden:          ' + (st['eden'] or ('off' if st['eden_setting'] == 'off' else 'not found')) + ' (optional)')
    print(f'version:       {relmod.describe(d)} (channel {relmod.channel(s)})')
    print(f'host:          {st["host"] or "not installed (peanuts update)"}')
    print(f'podman:        {yes(st["podman"])}')
    print(f'Steam:         {"found" if st["steam"] else "no Steam user found"}')
    if st['missing']:
        print('still needed:  ' + ', '.join(st['missing']))
    return 0


def cmd_list(args):
    s, d, lp = context(args)
    games = library.scan(s, d, lp)
    if args.json:
        json.dump([g.to_json() for g in sorted(games.values(), key=lambda g: g.name.lower())], sys.stdout, indent=1)
        print()
        return 0
    for g in sorted(games.values(), key=lambda g: g.name.lower()):
        steam_on = s.game(g.title_id).get('steam', True)
        print(f'{g.title_id}  {library.STATE_TEXT.get(g.state, g.state):24} {g.name}' + ('' if steam_on else '  (not in Steam)'))
        if g.note and args.verbose:
            print(f'{"":18}{g.note}')
    return 0


def cmd_adopt(args):
    s, d, lp = context(args)
    games = library.scan(s, d, lp)
    ids = [t.upper() for t in args.title_id] if args.title_id else [t for t, g in games.items() if g.pack is None and g.lepton_pack is not None]
    if not ids:
        print('nothing to copy: every game with a Lepton pack has its own')
    rc = 0
    for t in ids:
        try:
            p = prepare.adopt(t, d, lp)
            print(f'{t}: {p.name}: pack copied')
        except prepare.PrepareError as e:
            print(f'{t}: {e}', file=sys.stderr)
            rc = 1
    return rc


def cmd_prepare(args):
    s, d, lp = context(args)
    g = library.scan(s, d, lp).get(args.title_id.upper())
    if g is None:
        print(f'{args.title_id} is not in the library', file=sys.stderr)
        return 1
    unknown = prepare.unknown_updates(g)
    try_updates = args.updates == 'try'
    if unknown and args.updates == 'ask' and args.source != 'lepton':
        if sys.stdin.isatty():
            ans = input(f'{g.name}: the profile has no build for update v{unknown[-1]}. Try building with it anyway (untested)? '
                        'No leaves it out and builds the newest update the profile knows [y/N] ')
            try_updates = ans.strip().lower() in ('y', 'yes')
        else:
            print(f'{g.name}: update v{unknown[-1]} is left out (the profile has no build for it); --updates try builds with it')
    try:
        how = prepare.prepare(g, s, d, lp, source=args.source, companion=not args.no_companion, jobs=args.jobs, try_updates=try_updates)
    except (prepare.PrepareError, hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    print(f'{g.name}: pack {how}')
    return 0


def cmd_mods(args):
    """A game's mods: list them, add one (a folder, .zip or .pchtxt), turn one on or off, move it, remove it, or make the build with the code mods that are on"""
    s, d, lp = context(args)
    g = library.scan(s, d, lp).get(args.title_id.upper())
    if g is None:
        print(f'{args.title_id} is not in the library', file=sys.stderr)
        return 1
    tid, a, name = g.title_id, args.action, args.name
    try:
        if a in ('add', 'on', 'off', 'up', 'down', 'remove') and not name:
            raise modsmod.ModError(f'mods {a} needs ' + ('a folder, .zip or .pchtxt file' if a == 'add' else 'the mod\'s folder name (peanuts mods <title ID> lists them)'))
        if a == 'add':
            m = modsmod.install(d, tid, name, g.pack)
            if m.kind == modsmod.KIND_CODE:
                print(f'{m.name} changes the game\'s code: make the build with mods with `peanuts mods {tid} build`')
        elif a in ('on', 'off'):
            modsmod.set_enabled(d, tid, name, a == 'on')
        elif a in ('up', 'down'):
            modsmod.move(d, tid, name, -1 if a == 'up' else 1)
        elif a == 'remove':
            modsmod.remove(d, tid, name)
        elif a == 'build':
            if modsmod.build_variant(g, s, d, jobs=args.jobs) is None:
                print('no code mod is on: nothing to build')
            return 0
    except (modsmod.ModError, prepare.PrepareError, hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    g = library.scan(s, d, lp).get(tid)
    if not g.mods:
        print(f'{g.name} has no mods (peanuts mods {tid} add <folder, .zip or .pchtxt>)')
    for m in g.mods:
        parts = [p for p, on in (('romfs', m.has_romfs()), ('code', m.kind == modsmod.KIND_CODE), ('cheats', m.has_cheats())) if on]
        print(f'{m.order + 1:2}. {"on " if m.enabled else "off"}  {m.folder}' + (f' ({", ".join(parts)})' if parts else ''))
    if g.variant_id:
        print(f'build with mods: {"ready" if g.variant else g.variant_problem} ({g.variant_id})')
    return 0


def cmd_companion(args):
    s, d, lp = context(args)
    try:
        r = compmod.install(args.title_id.upper(), d)
    except (compmod.CompanionError, hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    return 0 if r is not None else 1


def cmd_host(args):
    s, d, lp = context(args)
    if args.action == 'build':
        try:
            hostmod.build(d, jobs=args.jobs)
        except hostmod.HostError as e:
            print(f'peanuts: {e}', file=sys.stderr)
            return 1
        return 0
    if args.action == 'use':
        hostmod.use(d, args.name)
        return 0
    cur = hostmod.current(d)
    for b in hostmod.builds(d):
        v = (b / 'version').read_text().strip() if (b / 'version').is_file() else ''
        print(('* ' if cur and b.resolve() == cur else '  ') + b.name + (f'  (linux-v{v})' if v else ''))
    if not hostmod.builds(d):
        print('no host built yet: peanuts host build')
    print(f'this checkout: {hostmod.commit()}')
    return 0


def cmd_run(args):
    s, d, lp = context(args)
    return runmod.run(args.title_id, s, d, lp)


def cmd_env(args):
    s, d, lp = context(args)
    g = library.scan(s, d, lp).get(args.title_id.upper())
    if g is None:
        print(f'{args.title_id} is not in the library', file=sys.stderr)
        return 1
    hd = hostmod.current(d)
    if hd is None:
        print('no host built yet', file=sys.stderr)
        return 1
    try:
        argv, env, problems = runmod.environment(g, s, d, lp, hd, log=lambda m: print(m, file=sys.stderr), prepare=False)
    except (runmod.RunError, hostmod.HostError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    for k in sorted(env):
        print(f'{k}={env[k]}')
    print(' '.join(argv))
    for p in problems:
        print(f'[RED] {p}', file=sys.stderr)
    return 0


def turned_off(s):
    """The title IDs the player turned off in Steam: a sync removes only their entries"""
    return {t.upper() for t, v in s['games'].items() if isinstance(v, dict) and v.get('steam') is False}


def wanted(s, d, lp):
    games = library.scan(s, d, lp)
    return games, [steam.Wanted(t, g.name, {'_icon': g.icon}) for t, g in sorted(games.items())
                   if g.state in library.IN_STEAM and s.game(t).get('steam', True)]


def cmd_update(args):
    """What the manager's Update does: the checkout to the channel's newest release (or main), its host (downloaded, or built here on main),
    the Steam entries. --to <tag> goes to that release (going back included); --channel sets the channel first"""
    s, d, lp = context(args)
    try:
        if args.channel:
            if args.channel == 'main' and relmod.packaged():
                raise relmod.ReleaseError('the main channel needs a git clone of the source (linux/launcher/README.md): this is a release package')
            s['channel'] = args.channel
            s.save()
        if args.list:
            cur = relmod.installed(d)
            rels = relmod.releases(s)
            for r in rels:
                mark = '* ' if cur and (r['repo'].lower(), r['tag']) == (cur[0].lower(), cur[1]) else '  '
                print(mark + relmod.label(r) + f'  {r["published"][:10]}' + ('  (prerelease)' if r['prerelease'] else ''))
            for e in rels.errors:
                print(f'not checked: {e}', file=sys.stderr)
            print(f'channel: {relmod.channel(s)}; looked in: {", ".join(relmod.sources(s))}; this is: {relmod.describe(d)}')
            return 0
        if args.install_from:
            relmod.install_from(d, args.install_from)
        elif not args.no_host:
            if relmod.update(s, d, to=args.to, jobs=args.jobs, build=not args.no_build):
                print('Peanuts was updated: the next start of the manager uses the new version')
    except (relmod.ReleaseError, hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    if args.no_steam:
        return 0
    args.action, args.dry_run, args.no_manager = 'sync', False, False
    return cmd_steam(args)


def cmd_steam(args):
    s, d, lp = context(args)
    cfg = steam.user_config(s.get('steam_user', ''))
    if cfg is None:
        print('peanuts: no Steam user found', file=sys.stderr)
        return 1
    if args.action == 'list':
        for appid, name, tid in steam.entries(cfg):
            if tid:
                print(f'{appid:>10}  {tid:16}  {name}')
        return 0
    if args.action == 'restart':
        subprocess.run(['steam', '-shutdown'])
        return 0
    if args.action == 'artwork':
        return steam_artwork(cfg, args.title_id)
    if args.action == 'remove':
        live = None if args.dry_run else steamlive.Steam.connect()
        try:
            try:
                changes = steam.remove_all(cfg, dry_run=args.dry_run, live=live)
            except steamlive.LiveError as e:
                print(f'Steam could not be updated while it runs ({e}); writing shortcuts.vdf instead')
                live = None
                changes = steam.remove_all(cfg, dry_run=args.dry_run)
        except steam.VdfError as e:
            print(f'peanuts: {e}', file=sys.stderr)
            return 1
        finally:
            if live:
                live.close()
        for c in changes:
            print(c)
        if not changes:
            print('no Peanuts entries in Steam')
        elif not live and not args.dry_run:
            print('Steam shows the change after it restarts (peanuts steam restart)')
        return 0
    games, want = wanted(s, d, lp)
    maker = (lambda appid, w: art.make(cfg / 'grid', appid, w.name, w.art.get('_icon'))) if not args.dry_run else None
    try:
        changes, restart = steam.sync_steam(cfg, str(exe_path()), want, manager=not args.no_manager, art_maker=maker, dry_run=args.dry_run,
                                            manager_art=lambda appid: art.make_manager(cfg / 'grid', appid), remove=turned_off(s))
    except steam.VdfError as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    for c in changes:
        print(c)
    if not changes:
        print('Steam is up to date')
    elif restart:
        print('Steam shows the change after it restarts (peanuts steam restart)')
    return 0


def steam_artwork(cfg, tid):
    """Opens the SteamGridDB Decky plugin's page for a game's Steam entry (the manager's Change Artwork)"""
    ids = [a for a, _, t in steam.entries(cfg) if tid and t == tid.upper()]
    if not ids:
        print(f'peanuts: {tid or "a title ID is needed"}{" is not in Steam" if tid else ""}', file=sys.stderr)
        return 1
    if not steamlive.sgdb_enabled():
        print('peanuts: the SteamGridDB Decky plugin is not installed or is turned off', file=sys.stderr)
        return 1
    live = steamlive.Steam.connect()
    if not live:
        print('peanuts: Steam\'s UI cannot be reached (its debug port is closed)', file=sys.stderr)
        return 1
    try:
        with live:
            live.navigate(f'/steamgriddb/{ids[0]}')
    except steamlive.LiveError as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    return 0


def cmd_ui(args):
    from . import ui
    return ui.main()


def main(argv=None):
    # a log redirected to a file should show each line as it comes
    for f in (sys.stdout, sys.stderr):
        try:
            f.reconfigure(line_buffering=True)
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog='peanuts', description='Peanuts Native game manager for Linux')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('setup', help='the game folders, keys and firmware fonts (and Lepton or Eden, optional); without options: what is set')
    p.add_argument('--game-dir', action='append', help='a game folder (repeat for more; replaces the list)')
    p.add_argument('--add-game-dir', action='append', help='a game folder to add to the list')
    p.add_argument('--keys', help='your prod.keys (copied into the data folder)')
    p.add_argument('--firmware', help='your firmware: a folder of its .nca files or its .zip (the fonts are read from it), or a folder of the fonts as .ttf files')
    p.add_argument('--lepton', help='the Peanuts Android app under Lepton, an optional source: auto (found under Steam, the default), off, or its prefix')
    p.add_argument('--import-lepton', action='store_true', help='copy Lepton\'s keys, fonts and packs (of games that have none)')
    p.add_argument('--eden', help='the Eden emulator\'s data, an optional source: auto (the default), off, or its data folder')
    p.add_argument('--import-eden', action='store_true', help='copy Eden\'s keys and firmware fonts (when there are none here), game folders and mods')
    p.set_defaults(fn=cmd_setup)
    p = sub.add_parser('list', help='the library and each game\'s state')
    p.add_argument('--json', action='store_true')
    p.add_argument('-v', '--verbose', action='store_true')
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser('adopt', help='copy packs the Android app made under Lepton (default: every game without one)')
    p.add_argument('title_id', nargs='*')
    p.set_defaults(fn=cmd_adopt)
    p = sub.add_parser('prepare', help='get a game its pack (built here, or from Lepton when it cannot be built here) and its companion')
    p.add_argument('title_id')
    p.add_argument('--source', choices=('auto', 'build', 'lepton'), default='auto')
    p.add_argument('--no-companion', action='store_true')
    p.add_argument('-j', '--jobs', type=int, help='parallel jobs for the rewrite and the shader library (default: the builder\'s)')
    p.add_argument('--updates', choices=('ask', 'skip', 'try'), default='ask',
                   help='updates the profile has no build for: ask (on a terminal; else skip), skip them, or try building with the newest (untested)')
    p.set_defaults(fn=cmd_prepare)
    p = sub.add_parser('mods', help='a game\'s mods: list, add <folder, .zip or .pchtxt>, on|off|up|down|remove <mod>, build (the build with its code mods)')
    p.add_argument('title_id')
    p.add_argument('action', choices=('list', 'add', 'on', 'off', 'up', 'down', 'remove', 'build'), nargs='?', default='list')
    p.add_argument('name', nargs='?', help='the mod\'s folder name; for add, what to install')
    p.add_argument('-j', '--jobs', type=int)
    p.set_defaults(fn=cmd_mods)
    p = sub.add_parser('companion', help='install or update a game\'s Eden Duo companion (its module built for linux-aarch64)')
    p.add_argument('title_id')
    p.set_defaults(fn=cmd_companion)
    p = sub.add_parser('host', help='the generic host: list, build, use <commit>')
    p.add_argument('action', choices=('list', 'build', 'use'), nargs='?', default='list')
    p.add_argument('name', nargs='?')
    p.add_argument('-j', '--jobs', type=int)
    p.set_defaults(fn=cmd_host)
    p = sub.add_parser('run', help='start a game (what Steam runs)')
    p.add_argument('title_id')
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser('env', help='print the environment a game would start with')
    p.add_argument('title_id')
    p.set_defaults(fn=cmd_env)
    p = sub.add_parser('update', help='to the newest release and its prebuilt host (or main, built here), then sync Steam (the manager\'s Update)')
    p.add_argument('--channel', choices=relmod.CHANNELS, help='release, prerelease, or main (a git clone: pull and build here); kept for later updates. Default: release for a release package, main for a git clone')
    p.add_argument('--to', metavar='TAG', help='a release to go to, an older one too: its tag (linux-v0.1.0), or <owner>/<repo>@<tag> (--list shows them); the channel is kept, so the next plain update goes to its newest again')
    p.add_argument('--list', action='store_true', help='the releases, and which one this is')
    p.add_argument('--no-steam', action='store_true', help='leave the Steam entries as they are')
    p.add_argument('--no-host', action='store_true', help='only set --channel (install.sh)')
    p.add_argument('--no-build', action='store_true', help='download the host, never build it here (install.sh)')
    p.add_argument('--install-from', metavar='FOLDER', help='install the unpacked release package in FOLDER (its install.sh)')
    p.add_argument('-j', '--jobs', type=int)
    p.set_defaults(fn=cmd_update)
    p = sub.add_parser('steam', help='Steam shortcuts: sync (default), list, restart, remove (every Peanuts entry, for uninstall.sh), '
                                     'artwork <title ID> (the SteamGridDB Decky plugin\'s page for it)')
    p.add_argument('action', choices=('sync', 'list', 'restart', 'remove', 'artwork'), nargs='?', default='sync')
    p.add_argument('title_id', nargs='?', help='artwork: the game')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--no-manager', action='store_true', help='leave out the Peanuts manager\'s own entry')
    p.set_defaults(fn=cmd_steam)
    p = sub.add_parser('ui', help='the manager (controller-friendly, for Game Mode)')
    p.set_defaults(fn=cmd_ui)
    args = ap.parse_args(argv)
    return args.fn(args) or 0
