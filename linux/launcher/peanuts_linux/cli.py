"""`peanuts`: the game manager's command line (linux/launcher/README.md). Steam's shortcuts run `peanuts run <title ID>`; the manager UI runs the rest."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import art, companion as compmod, host as hostmod, lepton as leptonmod, library, prepare, run as runmod, steam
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
    s, d, lp = context(args)
    if args.lepton:
        s['lepton_prefix'] = args.lepton
        lp = leptonmod.find(args.lepton)
    if args.game_dir:
        s['game_dirs'] = args.game_dir
    print(f'game folders: {", ".join(s["game_dirs"])}')
    print(f'Lepton: {lp.prefix if lp else "not found"}')
    print(f'data folder: {d.root}')
    done = runmod.setup_files(d, lp)
    print('copied: ' + (', '.join(done) if done else 'nothing (already there, or no Lepton)'))
    s.save()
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
    try:
        how = prepare.prepare(g, s, d, lp, source=args.source, companion=not args.no_companion, jobs=args.jobs)
    except (prepare.PrepareError, hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    print(f'{g.name}: pack {how}')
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
        print(('* ' if cur and b.resolve() == cur else '  ') + b.name)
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
    argv, env, problems = runmod.environment(g, s, d, lp, hd, log=lambda m: print(m, file=sys.stderr), prepare=False)
    for k in sorted(env):
        print(f'{k}={env[k]}')
    print(' '.join(argv))
    for p in problems:
        print(f'[RED] {p}', file=sys.stderr)
    return 0


def wanted(s, d, lp):
    games = library.scan(s, d, lp)
    return games, [steam.Wanted(t, g.name, {'_icon': g.icon}) for t, g in sorted(games.items())
                   if g.state in (library.READY, library.NEEDS_SHADERS) and s.game(t).get('steam', True)]


def cmd_update(args):
    """What the manager's Update Peanuts does: the checkout to its upstream, a host of the new commit, the Steam entries"""
    s, d, lp = context(args)
    try:
        hostmod.update_checkout()
        c = hostmod.commit()
        cur = hostmod.current(d)
        if cur is not None and cur.name == c:
            print(f'host {c} is already built')
        else:
            hostmod.build(d, jobs=args.jobs)
    except (hostmod.HostError, OSError) as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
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
    games, want = wanted(s, d, lp)
    maker = (lambda appid, w: art.make(cfg / 'grid', appid, w.name, w.art.get('_icon'))) if not args.dry_run else None
    try:
        changes = steam.sync(cfg, str(exe_path()), want, manager=not args.no_manager, art_maker=maker, dry_run=args.dry_run,
                             manager_art=lambda appid: art.make_manager(cfg / 'grid', appid))
    except steam.VdfError as e:
        print(f'peanuts: {e}', file=sys.stderr)
        return 1
    for c in changes:
        print(c)
    if not changes:
        print('Steam is up to date')
    elif not args.dry_run:
        print('Steam shows the change after it restarts (peanuts steam restart)')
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
    p = sub.add_parser('setup', help='find Lepton, copy the keys and fonts, set the game folders')
    p.add_argument('--lepton', help='the Lepton prefix (default: found under Steam compatdata)')
    p.add_argument('--game-dir', action='append', help='a game folder (repeat for more; replaces the list)')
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
    p.set_defaults(fn=cmd_prepare)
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
    p = sub.add_parser('update', help='update this checkout, build its host when it changed, sync Steam (the manager\'s Update Peanuts)')
    p.add_argument('-j', '--jobs', type=int)
    p.set_defaults(fn=cmd_update)
    p = sub.add_parser('steam', help='Steam shortcuts: sync (default), list, restart')
    p.add_argument('action', choices=('sync', 'list', 'restart'), nargs='?', default='sync')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--no-manager', action='store_true', help='leave out the Peanuts manager\'s own entry')
    p.set_defaults(fn=cmd_steam)
    p = sub.add_parser('ui', help='the manager (controller-friendly, for Game Mode)')
    p.set_defaults(fn=cmd_ui)
    args = ap.parse_args(argv)
    return args.fn(args) or 0
