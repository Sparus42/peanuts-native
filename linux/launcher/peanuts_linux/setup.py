"""Setup: what a game needs besides its files, from what the player chooses (the manager's Setup page, or `peanuts setup`):

- the game folders (settings' game_dirs), only read;
- prod.keys (the player's own, dumped from their console): copied to the data folder's keys/prod.keys;
- the firmware's shared fonts: read from the player's firmware (a folder of its .nca files, or its .zip) by the importer (dm/peanuts/import, nximport_cli
  fonts) in the build container, or copied from a folder that already has them as .ttf files (standard.ttf, ...), into firmware/fonts;
- the Android app's data under Lepton, an optional source: its keys, fonts and packs can be imported, and a game's save is copied at its first start;
- the Eden emulator's data, the other optional source: its keys, firmware fonts, game folders and mods can be imported, and saves as Lepton's.
The player's files, Lepton's and Eden's are never written."""
import os
import shlex
import subprocess
import shutil
from pathlib import Path

from . import eden as edenmod, host as hostmod, lepton as leptonmod, library, prepare, release as relmod


class SetupError(Exception):
    pass


FIRMWARE_EXT = ('.zip',)


def _expand(p):
    return Path(os.path.expanduser(str(p))).resolve()


# ---- game folders ----

def add_game_dir(settings, path):
    p = _expand(path)
    if not p.is_dir():
        raise SetupError(f'{p} is not a folder')
    dirs = [d for d in settings['game_dirs'] if _expand(d) != p]
    settings['game_dirs'] = dirs + [str(p)]
    settings.save()
    return p


def remove_game_dir(settings, path):
    p = _expand(path)
    settings['game_dirs'] = [d for d in settings['game_dirs'] if _expand(d) != p]
    settings.save()


# ---- keys ----

def check_keys(path):
    """Raises SetupError when path does not look like a prod.keys file (name = hex lines, with header_key, which every NCA needs)"""
    p = _expand(path)
    if not p.is_file():
        raise SetupError(f'{p} is not a file')
    if p.stat().st_size > 1 << 20:
        raise SetupError(f'{p.name} is too big to be a keys file')
    try:
        text = p.read_text(encoding='utf-8', errors='replace')
    except OSError as e:
        raise SetupError(f'cannot read {p}: {e}') from None
    names = {line.partition('=')[0].strip().lower() for line in text.splitlines() if '=' in line}
    if 'header_key' not in names:
        raise SetupError(f'{p.name} has no header_key line: choose the prod.keys dumped from your console')
    return p


def import_keys(settings, dirs, path, log=print):
    src = check_keys(path)
    dirs.keys.mkdir(parents=True, exist_ok=True)
    tmp = dirs.keys / '.prod.keys.new'
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dirs.prod_keys)
    settings['keys_source'] = str(src)
    settings.save()
    log(f'keys: copied {src}')
    return dirs.prod_keys


# ---- firmware fonts ----

def _fonts_in(d):
    return (Path(d) / 'standard.ttf').is_file()


def _swap_fonts(dirs, new):
    """new (a complete fonts folder) becomes firmware/fonts"""
    dest = dirs.firmware / 'fonts'
    old = dirs.firmware / 'fonts.old'
    shutil.rmtree(old, ignore_errors=True)
    if dest.exists():
        os.replace(dest, old)
    os.replace(new, dest)
    shutil.rmtree(old, ignore_errors=True)
    return dest


def copy_fonts(dirs, src, log=print):
    """A folder that has the fonts as .ttf files (standard.ttf, nintendo_ext.ttf, cjk_*.ttf) → firmware/fonts"""
    src = Path(src)
    dirs.firmware.mkdir(parents=True, exist_ok=True)
    new = dirs.firmware / 'fonts.new'
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() == '.ttf':
            shutil.copyfile(f, new / f.name)
    if not _fonts_in(new):
        shutil.rmtree(new, ignore_errors=True)
        raise SetupError(f'{src} has no standard.ttf')
    dest = _swap_fonts(dirs, new)
    log(f'fonts: copied from {src}')
    return dest


def read_firmware(dirs, src, log=print):
    """The fonts (and the system data the importer takes beside them) out of a firmware folder or .zip, with the player's keys, in the build container"""
    src = _expand(src)
    if not dirs.prod_keys.is_file():
        raise SetupError('add your prod.keys first: the firmware is read with them')
    if src.is_dir():
        mount, fw = f'{src}:/fw:ro', '/fw'
    elif src.is_file() and src.suffix.lower() in FIRMWARE_EXT:
        mount, fw = f'{src.parent}:/fw:ro', f'/fw/{src.name}'
    else:
        raise SetupError(f'{src} is not a firmware folder or .zip')
    dirs.firmware.mkdir(parents=True, exist_ok=True)
    new = dirs.firmware / 'fonts.new'
    shutil.rmtree(new, ignore_errors=True)
    hd = hostmod.current(dirs)
    cli = hd / 'nximport_cli' if hd else None
    if cli is not None and cli.is_file():
        # a release's host comes with the importer (linux/release/README.md): no container needed
        log(f'reading the fonts from {src}')
        r = subprocess.run([str(cli), '--keys', str(dirs.prod_keys), 'fonts', str(src), str(new)], capture_output=True, text=True)
        for line in (r.stdout + r.stderr).splitlines()[-30:]:
            log(line)
        if r.returncode:
            shutil.rmtree(new, ignore_errors=True)
            raise SetupError(f'the fonts could not be read from {src.name} (is it a whole firmware, and are the keys from the same or a newer firmware?)')
        return _fonts_done(dirs, src, new, log)
    podman, img = hostmod.ensure_image(log)
    script = ('set -e; cmake -S /src/dm/peanuts/import -B /data/importer-build -DCMAKE_BUILD_TYPE=Release >/data/importer-build.log 2>&1 '
              '&& cmake --build /data/importer-build --target nximport_cli >>/data/importer-build.log 2>&1 || { tail -30 /data/importer-build.log; exit 1; }; '
              f"/data/importer-build/nximport_cli --keys /data/keys/prod.keys fonts {shlex.quote(fw)} /data/firmware/fonts.new")
    log(f'reading the fonts from {src}')
    try:
        hostmod._run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-v', f'{hostmod.REPO}:/src:ro', '-v', f'{dirs.root}:/data',
                      '-v', mount, img, 'bash', '-c', script], log)
    except hostmod.HostError:
        shutil.rmtree(new, ignore_errors=True)
        raise SetupError(f'the fonts could not be read from {src.name} (is it a whole firmware, and are the keys from the same or a newer firmware?)') from None
    return _fonts_done(dirs, src, new, log)


def _fonts_done(dirs, src, new, log):
    if not _fonts_in(new):
        shutil.rmtree(new, ignore_errors=True)
        raise SetupError(f'{src.name} gave no standard.ttf')
    dest = _swap_fonts(dirs, new)
    log(f'fonts: {", ".join(sorted(f.name for f in dest.iterdir()))}')
    return dest


def import_firmware(settings, dirs, path, log=print):
    """The player's choice: a folder of .ttf fonts is copied, a firmware folder or .zip is read"""
    src = _expand(path)
    if src.is_dir() and _fonts_in(src):
        dest = copy_fonts(dirs, src, log)
    else:
        dest = read_firmware(dirs, src, log)
    settings['firmware_source'] = str(src)
    settings.save()
    return dest


# ---- Lepton (optional) ----

def lepton_files(dirs, lepton, log=print):
    """keys/prod.keys and the fonts from Lepton, when the data folder has none yet. Returns what it copied"""
    done = []
    if lepton is None:
        return done
    if lepton.keys and not dirs.prod_keys.is_file():
        dirs.keys.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(lepton.keys, dirs.prod_keys)
        os.chmod(dirs.prod_keys, 0o600)
        done.append('keys')
    if lepton.fonts and not _fonts_in(dirs.fonts):
        copy_fonts(dirs, lepton.fonts, log=lambda m: None)
        done.append('fonts')
    for d in done:
        log(f'[peanuts] setup: copied the {d} from {lepton.prefix}')
    return done


def import_lepton(settings, dirs, lepton, log=print):
    """Everything Lepton can give: its keys and fonts (when the data folder has none) and the pack of each game that has none of its own. Saves come at
    each game's first start. Returns how many packs were copied"""
    if lepton is None:
        raise SetupError('the Peanuts Android app\'s data was not found under Lepton')
    got = lepton_files(dirs, lepton, log)
    if not got:
        log('keys and fonts: already there (or Lepton has none)')
    n = 0
    for tid, g in sorted(library.scan(settings, dirs, lepton).items()):
        if g.pack is None and g.lepton_pack is not None:
            prepare.adopt(tid, dirs, lepton, log)
            n += 1
    log(f'{n} pack{"s" if n != 1 else ""} copied from Lepton')
    return n


def set_lepton(settings, value):
    """'' finds Lepton under Steam, 'off' never uses it, else a prefix (a folder that holds external/ and internal/)"""
    if value not in ('', leptonmod.OFF):
        p = _expand(value)
        if leptonmod.find(str(p)) is None:
            raise SetupError(f'{p} has no Peanuts app data (external/Android/data/... or internal/...)')
        value = str(p)
    settings['lepton_prefix'] = value
    settings.save()
    return leptonmod.find(value)


# ---- Eden (optional) ----

def import_eden(settings, dirs, eden, lepton=None, log=print):
    """What Eden can give besides saves (they come at each game's first start, as Lepton's): its keys and firmware fonts when the data folder has none,
    its game folders, and its mods (each one once, off when Eden has it off). Returns what it did, in a line"""
    from . import mods as modsmod
    if eden is None:
        raise SetupError('Eden\'s data was not found')
    done = []
    if eden.keys and not dirs.prod_keys.is_file():
        import_keys(settings, dirs, eden.keys, log)
        done.append('keys')
    if eden.firmware and dirs.prod_keys.is_file() and not _fonts_in(dirs.fonts):
        try:
            import_firmware(settings, dirs, eden.firmware, log)
            done.append('fonts')
        except (SetupError, hostmod.HostError) as e:
            log(f'fonts: {e}')
    have = [_expand(d) for d in settings['game_dirs']]
    added = [d for d in eden.game_dirs() if _expand(d) not in have]
    for d in added:
        add_game_dir(settings, d)
        log(f'game folder: {d}')
    if added:
        done.append(f'{len(added)} game folder{"s" if len(added) != 1 else ""}')
    games = library.scan(settings, dirs, lepton)
    off = eden.disabled()
    n = 0
    for tid, folders in eden.mods().items():
        names = {m.name for m in modsmod.listing(dirs, tid)} | {m.folder for m in modsmod.listing(dirs, tid)}
        g = games.get(tid)
        for f in folders:
            if f.name in names:
                continue
            try:
                m = modsmod.install(dirs, tid, f, pack=g.pack if g else None, log=log)
            except (modsmod.ModError, OSError) as e:
                log(f'mod {tid}/{f.name}: not imported: {e}')
                continue
            if f.name in off.get(tid, ()):
                m.enabled = False
                modsmod.save(m)
            n += 1
    if n:
        done.append(f'{n} mod{"s" if n != 1 else ""}')
    return ', '.join(done) + ' imported from Eden' if done else 'Nothing new to import from Eden (saves come at each game\'s first start)'


def set_eden(settings, value):
    """'' finds Eden's data, 'off' never uses it, else its data folder (the one with nand/ and keys/)"""
    if value not in ('', edenmod.OFF):
        p = _expand(value)
        if edenmod.find(str(p)) is None:
            raise SetupError(f'{p} has no Eden data (nand/, keys/ or load/)')
        value = str(p)
    settings['eden_dir'] = value
    settings.save()
    return edenmod.find(value)


# ---- the whole picture ----

def status(settings, dirs, lepton):
    """What the Setup page shows, and what a first start still lacks (`missing`: the steps a game cannot start without)"""
    from . import steam
    folders = []
    for d in settings['game_dirs']:
        p = _expand(d)
        folders.append({'path': str(p), 'exists': p.is_dir()})
    games = library.scan(settings, dirs, lepton)
    hd = hostmod.current(dirs)
    st = {
        'game_dirs': folders,
        'games': len(games),
        'keys': dirs.prod_keys.is_file(),
        'keys_source': settings.get('keys_source', ''),
        'fonts': _fonts_in(dirs.fonts),
        'firmware_source': settings.get('firmware_source', ''),
        'lepton_setting': settings.get('lepton_prefix', ''),
        'lepton': str(lepton.prefix) if lepton else '',
        'eden_setting': settings.get('eden_dir', ''),
        'eden': str(eden.root) if (eden := edenmod.find(settings.get('eden_dir', ''))) else '',
        'lepton_packs': sum(1 for g in games.values() if g.pack is None and g.lepton_pack is not None),
        'host': hd.name if hd else '',
        'checkout': hostmod.commit(),
        'version': relmod.describe(dirs),
        'channel': relmod.channel(settings),
        'podman': bool(shutil.which('podman')),
        'steam': bool(steam.user_config(settings.get('steam_user', ''))),
    }
    missing = []
    if not any(f['exists'] for f in folders):
        missing.append('game folder')
    if not st['keys']:
        missing.append('keys')
    if not st['host']:
        missing.append('host')
    st['missing'] = missing
    return st
