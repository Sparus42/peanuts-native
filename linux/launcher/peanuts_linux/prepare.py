"""Getting a game a pack: copying the one the Android app made under Lepton (read only there), or building one here."""
import fcntl
import os
import re
import shlex
import shutil

from . import library, pack as packmod


class PrepareError(Exception):
    pass


def adopt(tid, dirs, lepton, log=print):
    """Copies Lepton's pack of tid into the data folder's packs/<tid> (a pack there is replaced only once the copy is whole). Returns the Pack"""
    tid = tid.upper()
    if lepton is None:
        raise PrepareError('this game cannot be built on Linux yet, and no Peanuts Android app data was found under Lepton to copy its pack from')
    src = lepton.pack(tid)
    if packmod.find(src) is None:
        raise PrepareError(f'Lepton has no usable pack for {tid} ({src})')
    dest = dirs.pack(tid)
    tmp = dest.with_name(dest.name + '.partial')
    shutil.rmtree(tmp, ignore_errors=True)
    dirs.packs.mkdir(parents=True, exist_ok=True)
    log(f'copying {src} to {dest}')
    shutil.copytree(src, tmp, symlinks=True)
    if packmod.find(tmp) is None:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PrepareError(f'the copy of {src} is not a whole pack')
    old = dest.with_name(dest.name + '.replaced')
    if dest.exists():
        shutil.rmtree(old, ignore_errors=True)
        os.replace(dest, old)
    os.replace(tmp, dest)
    shutil.rmtree(old, ignore_errors=True)
    return packmod.Pack(dest)


def folder_name(name):
    """A folder name for a game: marks such as ™ and ® dropped, other characters outside letters, digits and ' -_.' made '-'"""
    name = re.sub(r'[\u2122\u00ae\u00a9]', '', name)
    name = ''.join(c if c.isalnum() or c in ' -_.' else '-' for c in name)
    return re.sub(r'-{2,}', '-', name).strip(' -.')


def unknown_updates(game):
    """The update versions among the game's files that its profile has no build for (game.tsv's `build v<N>` rows), sorted. Prepare leaves them out
    unless the player chooses to try them (try_updates): the builder then packs the newest with --any-version, untested"""
    known = library.profile_versions(game.title_id)
    if known is None:
        return []
    return sorted({p.version for f in game.files for p in f.packages if p.kind == 'update' and p.version not in known})


def _inputs(game, settings, log=print, try_updates=False):
    """The files a build starts from: the .nup with the newest update, else every NSP / XCI of the title (base, updates, add-ons), when that has a
    newer update. Updates the profile has no build for are left out (the newest update it knows is used, or the base game) unless try_updates"""
    known = library.profile_versions(game.title_id)

    def ok(v):
        return v is None or v == 0 or known is None or v in known or try_updates
    have = ', '.join('base' if v == 0 else f'v{v}' for v in sorted(known or ()))
    files, newest = [], None
    for f in game.files:
        if f.path.suffix.lower() == '.nup':
            continue
        ups = [p.version for p in f.packages if p.kind == 'update']
        if ups and not ok(max(ups)):
            log(f'{f.path.name}: the profile has no build for update v{max(ups)} (it has {have}), so it is left out')
            continue
        files.append(f.path)
        newest = max([newest or 0] + ups) if ups else newest
    nups = [f for f in game.files if f.path.suffix.lower() == '.nup']
    good = [f for f in nups if ok(f.newest_update)]
    if nups and not good and not files:
        good = nups   # only .nup files, each with an update the profile does not know: the builder packs one anyway
    if good:
        n = max(good, key=lambda f: ((f.newest_update or 0), f.path.stat().st_mtime))
        if not files or (n.newest_update or 0) >= (newest or 0):
            return [n.path]
    return files


def direct_wanted(game, settings, try_updates=False):
    """Whether Prepare plays this game from its NSP / XCI files where they are (peanuts/docs/NSP-DIRECT.md) instead of importing them into a .nup: the
    setting nsp_direct (on by default) and inputs that are all uncompressed .nsp / .xci files. A file that holds compressed (.ncz) content inside is found by
    the extract, which then falls back to the .nup import"""
    if not settings.get('nsp_direct', True):
        return False
    files = _inputs(game, settings, lambda *a: None, try_updates)
    return bool(files) and all(f.suffix.lower() in ('.nsp', '.xci') for f in files)


DIRECT_DIR = 'direct [{tid}]'   # under games/<name>/: the [title ID] tells the builder which game the folder is


def _container_build(game, settings, dirs, log, jobs, out, pack_args=(), env=None, try_updates=False):
    """One run of the PC builder (peanuts/scripts/peanuts_build.py) in the build container, its pack into out (a folder of the data folder's
    work/<title ID>-work). NSP files are imported into a .nup under the data folder's games/<name>/ first; the game folders are mounted read only.
    env: more settings for the builder, with paths of the container (/data/...). Returns the Pack"""
    from pathlib import Path
    from . import host as hostmod
    from .paths import REPO
    tid = game.title_id
    inputs = _inputs(game, settings, log, try_updates)
    if not inputs:
        raise PrepareError(f'{game.name}: no game files')
    direct = direct_wanted(game, settings, try_updates)
    if direct:
        log(f'{game.name}: played from its NSP / XCI files where they are, no .nup copy (they must stay where they are)')
    podman, img = hostmod.ensure_image(log)
    mounts, mapped = [], []
    roots = {}
    work = dirs.work / f'{tid}-work'
    work.mkdir(parents=True, exist_ok=True)
    for p in inputs:
        p = Path(p).resolve()
        if dirs.root.resolve() in p.parents and not direct:
            mapped.append('/data/' + str(p.relative_to(dirs.root.resolve())))
            continue
        if p.suffix.lower() == '.nup':
            # the packer keeps its NRO work beside the .nup (<folder>/<title ID>-work): the .nup alone, read only, in a folder of the container whose
            # <title ID>-work is this data folder's, so the game folder is never written to
            mounts += ['-v', f'{p}:/nupin/{p.name}:ro', '-v', f'{work}:/nupin/{tid.upper()}-work']
            mapped.append(f'/nupin/{p.name}')
            continue
        parent = p.parent
        if parent not in roots:
            # a direct game's manifest names its files by the paths the build sees, which the host reads later: the same paths in the container
            roots[parent] = str(parent) if direct else f'/in/{len(roots)}'
            mounts += ['-v', f'{parent}:{roots[parent]}:ro']
        mapped.append(f'{roots[parent]}/{p.name}')
    name = folder_name(game.name) or tid
    (dirs.games / name).mkdir(parents=True, exist_ok=True)
    q = shlex.quote
    args = ' '.join(q(a) for a in mapped)
    cout = '/data/' + str(Path(out).relative_to(dirs.root))
    script = 'set -e; git config --global --add safe.directory /src; '
    if direct:
        # ExeFS and nsp-direct.tsv into games/<name>/direct [<title ID>] (nximport_cli exefs), then the builder packs that folder as a dump, reading the RomFS
        # out of the files through libnximport (dm/peanuts/nsp_romfs.py). A file the extract refuses (compressed content inside, a personalized ticket)
        # gets the .nup import instead
        b = '/src/peanuts/.build/nximport'
        dd = q(f'/data/games/{name}/{DIRECT_DIR.format(tid=tid.upper())}')
        script += (f'cmake -S /src/dm/peanuts/import -B {b} -DCMAKE_BUILD_TYPE=Release >/dev/null && cmake --build {b} --target nximport_cli nximport >/dev/null; '
                   f'export DM_NXIMPORT_LIB={b}/libnximport.so DM_NX_KEYS=/data/keys/prod.keys; '
                   f'if {b}/nximport_cli --keys /data/keys/prod.keys exefs {dd} {tid.lower()} {args}; then set -- {dd}; '
                   f'else echo "[RED] these files cannot be read where they are: importing them into a .nup instead"; set -- {args}; fi; ')
        args = '"$@"'
    if ue_own_decoder(tid):
        # a game with Oodle archives the builder has no checked decoder for: the open-source Oodle worker it uses for its PC_DECODE games, built once into the
        # checkout's peanuts/.build (where the builder keeps it), is given to it, so it decodes the archives here; pack_android.py still takes the
        # result only when every shader key is the profile's
        u = '/src/peanuts/.build/ooz/unoodle'
        script += f'[ -x {u} ] || sh /src/dm/third_party/ooz/build.sh {u} g++; export DM_OODLE_OOZ={u}; '
    script += (f'PEANUTS_PYTHON=/opt/peanuts-env/bin/python /src/peanuts/scripts/peanuts-build.sh {args} '
              f"--keys /data/keys/prod.keys --nup {q('/data/games/' + name)}" + (' --any-version' if try_updates else '') + f" -- --out {q(cout)}"
              + (f' -j {jobs} -J {jobs}' if jobs else '') + ''.join(' ' + q(a) for a in pack_args))
    envs = []
    for k, v in (env or {}).items():
        envs += ['-e', f'{k}={v}']
    hostmod._run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-e', f'J={jobs or 8}', *envs, '-v', f'{REPO}:/src', '-v', f'{dirs.root}:/data',
                  *mounts, img, 'bash', '-c', script], log)
    p = packmod.find(out)
    if p is None:
        raise PrepareError(f'the build made no pack in {out}')
    return p


def container_run(dirs, script, log=print, jobs=None):
    """Runs a bash script in the build container: this checkout at /src, the data folder at /data. HostError when it fails"""
    from . import host as hostmod
    from .paths import REPO
    podman, img = hostmod.ensure_image(log)
    hostmod._run([podman, 'run', '--rm', '--security-opt', 'label=disable', '-e', f'J={jobs or 8}', '-v', f'{REPO}:/src', '-v', f'{dirs.root}:/data',
                  img, 'bash', '-c', script], log)


def build_pack(game, settings, dirs, log=print, jobs=None, try_updates=False):
    """Builds the game's pack on this device in the build container (_container_build). A game that compiles some shaders at run time with its own GLSLC
    (Fire Emblem: Three Houses) gets them first: a pack without shaders, booted hidden in the host until it has compiled them (capture_glslc), as the
    Android app and the Mac script do. The new pack replaces packs/<title ID> only once it is whole. Returns the Pack"""
    tid = game.title_id
    if not dirs.prod_keys.is_file():
        raise PrepareError('no prod.keys: add your keys in Setup (or `peanuts setup --keys <prod.keys>`)')
    work = dirs.work / f'{tid}-work'
    out = work / 'android-pack'
    env = {}
    if glslc_wanted(tid):
        cap = capture_glslc(game, settings, dirs, log, jobs, try_updates)
        env['DM_GLSLC_CAPTURE'] = '/data/' + str(cap.relative_to(dirs.root))
    _container_build(game, settings, dirs, log, jobs, out, env=env, try_updates=try_updates)
    dest = dirs.pack(tid)
    old = dest.with_name(dest.name + '.replaced')
    shutil.rmtree(old, ignore_errors=True)
    if dest.exists():
        os.replace(dest, old)
    shutil.copytree(out, dest, symlinks=True)
    shutil.rmtree(old, ignore_errors=True)
    log(f'pack ready: {dest}')
    return packmod.Pack(dest)


# ---- shaders a game compiles at run time (GLSLC) ----

CAPTURE_SECS = 150   # the longest capture run (the Android app's): Three Houses compiles its 9 shaders within seconds of its first frame


def glslc_wanted(tid):
    """The capture files the profile's shader map names (/glslc_capture/<name>#GLSLC@...), an empty set for a game without them"""
    from .paths import REPO
    f = REPO / 'dm/games' / tid.upper() / 'shader_map.tsv'
    if not f.is_file():
        return set()
    return set(re.findall(r'/glslc_capture/([0-9a-f]{16}\.glslc)#', f.read_text(encoding='utf-8', errors='replace')))


def glslc_done(d):
    """The capture files written whole: a GLSLC output (magic 0x19866891) holds its own length at +0x44"""
    import struct
    from pathlib import Path
    got = set()
    for f in Path(d).glob('*.glslc') if Path(d).is_dir() else []:
        try:
            b = f.read_bytes()
        except OSError:
            continue
        if len(b) >= 0x48 and struct.unpack_from('<I', b, 0)[0] == 0x19866891 and struct.unpack_from('<I', b, 0x44)[0] == len(b):
            got.add(f.name)
    return got


def capture_glslc(game, settings, dirs, log=print, jobs=None, try_updates=False):
    """work/<title ID>-work/glslc_capture with every file the profile names: kept from an earlier capture, else made by booting a pack without shaders in
    the current host, hidden and silent, with DM_GLSLC_CAPTURE (dm/host/hle_glslc.c) and its own save and temporary folders, until the files are there.
    Returns the folder"""
    import subprocess
    import time
    from . import host as hostmod, run as runmod
    tid = game.title_id
    want = glslc_wanted(tid)
    work = dirs.work / f'{tid}-work'
    cap = work / 'glslc_capture'
    if glslc_done(cap) >= want:
        log(f'reusing the {len(want)} captured run-time shaders in {cap}')
        return cap
    log(f'{game.name} compiles {len(want)} shaders at run time: making a pack without shaders, then booting it to capture them')
    pre = work / 'capture-pack'
    _container_build(game, settings, dirs, log, jobs, pre, pack_args=['--no-shaders'], try_updates=try_updates)
    hd = hostmod.current(dirs)
    if hd is None:
        log('building the host first (the capture runs the game in it)')
        hd = hostmod.build(dirs, log=log, jobs=jobs)
    g = library.scan(settings, dirs, None).get(tid) or game   # the .nup an NSP import has just made
    g.pack = packmod.Pack(pre)
    g.mods, g.variant_id = [], None   # the game as it is: no mods in the capture
    argv, env, problems = runmod.environment(g, settings, dirs, None, hd, log=log, prepare=False)
    argv[-1] = str(pre)
    part, rd = work / 'glslc_capture.partial', work / 'capture-run'
    shutil.rmtree(part, ignore_errors=True)
    shutil.rmtree(rd, ignore_errors=True)
    for sub in ('save', 'temp'):
        (rd / sub).mkdir(parents=True)
    packmod.make_links(dirs.aoc / tid, g.pack.aoc_links(g.game_file(settings.game(tid).get('game')), problems))
    env.update({'DM_SAVE': str(rd / 'save'), 'DM_TEMP': str(rd / 'temp'), 'DM_CTL': str(rd / 'ctl.txt'), 'DM_GLSLC_CAPTURE': str(part),
                'DM_HEADLESS': '1', 'DM_AUDIO': '0', 'PN_COMPANION_DISPLAY': 'off'})
    full = dict(os.environ)
    full.update(env)
    logf = work / 'glslc_capture.log'
    log(f'booting {game.name} hidden to capture its run-time shaders (host log: {logf})')
    t0 = time.time()
    with open(logf, 'w') as f:
        p = subprocess.Popen(argv, env=full, cwd=rd / 'temp', stdout=f, stderr=subprocess.STDOUT, preexec_fn=runmod._default_signals)
        try:
            while p.poll() is None and time.time() - t0 < CAPTURE_SECS and not glslc_done(part) >= want:
                time.sleep(0.25)
        finally:
            rc = p.poll()
            if rc is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
    got = glslc_done(part)
    if not got >= want:
        tail = ''.join(open(logf, errors='replace').readlines()[-15:])
        raise PrepareError(f'captured {len(got & want)} of the {len(want)} shaders {game.name} compiles at run time'
                           + (f' (the game stopped by itself, exit {rc})' if rc is not None else f' in {CAPTURE_SECS} s') + f'; the last lines of {logf}:\n{tail}')
    if got - want:
        log(f'[RED] captured files the profile\'s shader map does not name: {", ".join(sorted(got - want))}')
    shutil.rmtree(cap, ignore_errors=True)
    os.replace(part, cap)
    shutil.rmtree(rd, ignore_errors=True)
    shutil.rmtree(pre, ignore_errors=True)
    log(f'captured {len(want)} run-time shaders in {time.time() - t0:.1f} s')
    return cap


# ---- what the builder does on Linux ----

def _builder_table(name):
    """A dict literal of peanuts/scripts/peanuts_build.py (PC_DECODE, PC_REFUSE), read without running the builder"""
    import ast
    from .paths import REPO
    try:
        tree = ast.parse((REPO / 'peanuts/scripts/peanuts_build.py').read_text(encoding='utf-8'))
    except (OSError, SyntaxError):
        return {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return {}
    return {}


def _shader_map(tid):
    from .paths import REPO
    f = REPO / 'dm/games' / tid.upper() / 'shader_map.tsv'
    return f.read_text(encoding='utf-8', errors='replace') if f.is_file() else None


def ue_own_decoder(tid):
    """Whether the builder needs the open-source Oodle worker (DM_OODLE_OOZ) given to it for this game: Unreal archives it does not decode by itself (not
    in its PC_DECODE list), and the games it refuses for want of a checked decoder (PC_REFUSE: New Pokémon Snap's DRPF archives, which drp.py decodes with
    the worker). pack_android.py takes the worker's output only when every shader key is the profile's"""
    text = _shader_map(tid)
    if not text:
        return False
    return tid.upper() in _builder_table('PC_REFUSE') or ('/ue_shaders/' in text and tid.upper() not in _builder_table('PC_DECODE'))


def guest_vulkan(tid):
    """Whether the game draws with its own Vulkan (game.tsv guest_vulkan, Hades II): the Android host hands it the device's Vulkan (dm/gfx/vk_android/vka_guest.c),
    which the Linux host does not have yet, so such a game cannot run here"""
    from .paths import REPO
    f = REPO / 'dm/games' / tid.upper() / 'game.tsv'
    try:
        return any(line.split('\t', 1)[0] == 'guest_vulkan' for line in f.read_text(encoding='utf-8', errors='replace').splitlines())
    except OSError:
        return False


def pc_buildable(tid):
    """Whether this device can make the game's pack: every game with a profile (shader_map.tsv). Games with Oodle archives the builder has no checked
    decoder for get the Oodle worker (ue_own_decoder); a game that compiles shaders at run time is booted to capture them (capture_glslc)"""
    return _shader_map(tid) is not None


def prepare(game, settings, dirs, lepton, log=print, source='auto', companion=True, jobs=None, try_updates=False):
    """Gets the game a pack (built here, or copied from Lepton when it cannot be built here or source='lepton'), then its companion. try_updates: build
    with the updates the profile has no build for (unknown_updates) instead of leaving them out. Returns how"""
    tid = game.title_id
    # one prepare per game at a time (the command line and the manager can both start one)
    dirs.work.mkdir(parents=True, exist_ok=True)
    with open(dirs.work / f'{tid}.lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PrepareError(f'{game.name} is already being prepared') from None
        return _prepare(game, settings, dirs, lepton, log, source, companion, jobs, try_updates)


def _prepare(game, settings, dirs, lepton, log, source, companion, jobs, try_updates=False):
    tid = game.title_id
    if guest_vulkan(tid):
        raise PrepareError(f'{game.name} draws with its own Vulkan, which the Linux host cannot run yet (it plays on Android only for now)')
    if source == 'lepton' or (source == 'auto' and not pc_buildable(tid)):
        if source == 'auto':
            log(f'{game.name}: its shaders need a step on the device, so this device cannot build its pack yet; copying the one from Lepton')
        adopt(tid, dirs, lepton, log)
        how = 'copied from Lepton'
    else:
        if try_updates and unknown_updates(game):
            log(f'[RED] building with update v{unknown_updates(game)[-1]}, which the profile has no build for: untested; Prepare again without it if the game fails')
        build_pack(game, settings, dirs, log, jobs, try_updates)
        how = 'built'
        from . import mods as modsmod
        if modsmod.listing(dirs, tid):   # the build with the code mods that are on, and the shaders the mods bring, follow the game's own
            try:
                how += '; ' + modsmod.bring_up_to_date(game, settings, dirs, log, jobs)
            except Exception as e:   # noqa: BLE001 -- the game's own pack is ready: the mods' step failing does not undo it
                log(f'[RED] mods: {e}')
                how += f'; the build with its code mods failed: {e}'
    if companion:
        from . import companion as comp
        try:
            comp.install(tid, dirs, log)
        except Exception as e:   # a companion never stops a game from being prepared
            log(f'[RED] companion: {e}')
    return how
