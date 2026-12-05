"""The manager (`peanuts ui`): a fullscreen, controller-driven Qt Quick app for Game Mode, over the same backend as the command line.
PySide6 is ArmadaOS's own (python3-pyside6); the controller comes through gamepad.py."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Qt, Signal, Slot, QCoreApplication, QEvent
from PySide6.QtGui import QGuiApplication, QImage, QKeyEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickImageProvider

from . import art, companion as compmod, eden as edenmod, gamepad, host as hostmod, lepton as leptonmod, library, mods as modsmod, prepare, progress as progmod, release as relmod, remove as removemod, run, setup as setupmod, steam, steamlive
from .cli import exe_path, turned_off
from .paths import Dirs, REPO, Settings

KEYS = {'enter': Qt.Key_Return, 'back': Qt.Key_Escape, 'up': Qt.Key_Up, 'down': Qt.Key_Down, 'left': Qt.Key_Left, 'right': Qt.Key_Right,
        'x': Qt.Key_X, 'y': Qt.Key_Y, 'menu': Qt.Key_Menu, 'pageup': Qt.Key_PageUp, 'pagedown': Qt.Key_PageDown}


class Icons(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image)
        self.data = {}

    def requestImage(self, ident, size, requested):
        tid = ident.split('?')[0]
        d = self.data.get(tid)
        img = QImage()
        if isinstance(d, (bytes, bytearray)):
            img.loadFromData(bytes(d))
        elif d is not None:
            img.load(str(d))
        if img.isNull():
            img = QImage(8, 8, QImage.Format_RGB32)
            img.fill(0x303030)
        return img


def _bytes(n):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit in ('bytes', 'KB') else f'{n:.1f} {unit}'
        n /= 1024


class Backend(QObject):
    gamesChanged = Signal()
    busyChanged = Signal()
    messageChanged = Signal()
    logChanged = Signal()
    hostChanged = Signal()
    setupChanged = Signal()
    versionChanged = Signal()
    launchChanged = Signal()
    taskChanged = Signal()
    progressChanged = Signal()
    _line = Signal(str)
    _finished = Signal(str)
    _iconsFound = Signal()

    def __init__(self, icons):
        super().__init__()
        self.icons = icons
        self.settings = Settings()
        self.dirs = Dirs()
        self.lepton = leptonmod.find(self.settings.get('lepton_prefix', ''))
        self.eden = edenmod.find(self.settings.get('eden_dir', ''))
        self._games = []
        self._setup = {}
        self._busy = False
        self._message = ''
        self._log = []
        self._task = ('', '', '')   # the task screen's title, the game it is for (or ''), and that game's icon
        self._progress = None       # progress.Progress of a Prepare that builds its pack, else None (the bar then only shows that it is working)
        self._icon_tried = set()    # games whose icon was looked for in their NSP files this run
        self._launch = None   # the Prepare task's title ID while it offers "Launch when ready"
        self._launch_on = False
        self._launch_appid = None
        self._sgdb = False
        self._second = compmod.second_screen()
        self._ready = None   # the title ID of the game a Prepare just made ready: the task screen offers Launch and Change Artwork
        self._restart = False   # the last Steam sync wrote shortcuts.vdf, which Steam shows after a restart
        self._relaunch = False   # an update changed this manager's code: the task screen counts down to its restart
        self.relaunch_now = False   # main() starts the manager again once the window has closed
        self._line.connect(self._append)
        self._finished.connect(self._done)
        self._iconsFound.connect(self.refresh)
        self._version, self._available = relmod.describe(self.dirs), ''
        self.refresh()
        self._check_release()

    def _check_release(self):
        """Asks GitHub for a newer release in the background (nothing shown when it cannot be reached)"""
        def body():
            self._available = relmod.available(self.settings, self.dirs)
            self.versionChanged.emit()
        threading.Thread(target=body, daemon=True).start()

    # ---- properties QML reads ----
    @Property('QVariantList', notify=gamesChanged)
    def games(self): return self._games

    @Property(bool, notify=busyChanged)
    def busy(self): return self._busy

    @Property(str, notify=messageChanged)
    def message(self): return self._message

    @Property(bool, notify=launchChanged)
    def launchOffered(self): return self._launch is not None

    def _get_launch_on(self): return self._launch_on

    def _set_launch_on(self, on):
        self._launch_on = bool(on)
        self.launchChanged.emit()

    launchWhenReady = Property(bool, _get_launch_on, _set_launch_on, notify=launchChanged)

    @Property(bool, notify=launchChanged)
    def readyOffered(self): return self._ready is not None

    @Property(str, notify=launchChanged)
    def readyGame(self): return self._ready or ''

    @Property(bool, notify=launchChanged)
    def artworkOffered(self): return self._ready is not None and self._sgdb

    @Property(bool, constant=True)
    def hasSecondScreen(self):
        """A second screen for companions: games offer Companion only then"""
        return self._second

    @Property(bool, notify=gamesChanged)
    def hasSgdb(self):
        """The SteamGridDB Decky plugin is there and on: games in Steam offer Change Artwork"""
        return self._sgdb

    @Property(bool, notify=versionChanged)
    def relaunchOffered(self): return self._relaunch

    @Property('QVariantList', notify=logChanged)
    def log(self): return self._log

    @Property(str, notify=taskChanged)
    def taskTitle(self): return self._task[0]

    @Property(str, notify=taskChanged)
    def taskGame(self): return self._task[1]

    @Property(str, notify=taskChanged)
    def taskIcon(self): return self._task[2]

    @Property(float, notify=progressChanged)
    def progress(self):
        """0..1, or -1 when the task's progress is not known"""
        if self._progress is None:
            return 1.0 if not self._busy and self._log else -1.0
        return 1.0 if not self._busy and not self._message.startswith('Failed') else self._progress.fraction

    @Property(str, notify=progressChanged)
    def progressStep(self): return self._progress.label if self._progress else ''

    @Property(str, notify=progressChanged)
    def progressDetail(self): return self._progress.detail if self._progress else ''

    @Property(str, notify=hostChanged)
    def hostName(self):
        h = hostmod.current(self.dirs)
        return h.name if h else ''

    @Property(str, constant=True)
    def checkout(self): return hostmod.commit()

    @Property(str, notify=versionChanged)
    def version(self): return self._version

    @Property(str, notify=versionChanged)
    def available(self): return self._available

    @Property(bool, notify=setupChanged)
    def hasLepton(self): return self.lepton is not None

    @Property(bool, constant=True)
    def hasDecky(self):
        """Decky Loader is installed: it keeps Steam's debug port open, so syncs show at once and the manager needs no Restart Steam button"""
        return (Path.home() / 'homebrew/services/PluginLoader').exists()

    @Property('QVariantMap', notify=setupChanged)
    def setup(self): return self._setup

    def _set_message(self, m):
        self._message = m
        self.messageChanged.emit()

    # ---- the library ----
    @Slot()
    def refresh(self):
        games = library.scan(self.settings, self.dirs, self.lepton)
        appids = self._appids()
        self._sgdb = steamlive.sgdb_enabled()
        out = []
        for tid, g in sorted(games.items(), key=lambda kv: kv[1].name.lower()):
            self.icons.data[tid] = g.icon
            d = g.to_json()
            d['steam'] = bool(self.settings.game(tid).get('steam', True))
            d['mode'] = run.console_mode(g, self.settings)
            d['action'] = self._action(g)
            d['unknown_update'] = (f'v{u[-1]}' if (u := prepare.unknown_updates(g)) and prepare.pc_buildable(tid) else '')
            d['icon'] = f'image://icon/{tid}?{int(time.time())}'
            d['in_steam'] = tid in appids   # Launch (when ready) and Change Artwork
            d['removable'] = bool(removemod.prepared(g, self.dirs) or removemod.game_files(g)[0])
            out.append(d)
        self._games = out
        self._find_icons(games)
        self._setup = setupmod.status(self.settings, self.dirs, self.lepton)
        self.gamesChanged.emit()
        self.hostChanged.emit()
        self.setupChanged.emit()

    def _appids(self):
        """{title ID: its Steam entry's appid}, as shortcuts.vdf has them (Steam's own appids, written by Steam itself after a live add)"""
        cfg = steam.user_config(self.settings.get('steam_user', ''))
        try:
            return {t: a for a, _, t in steam.entries(cfg) if t and t != 'ui'} if cfg else {}
        except (OSError, steam.VdfError):
            return {}

    def _find_icons(self, games):
        """Reads the icons of the games that have none (only NSP files so far) in the background, then shows them"""
        todo = [g for t, g in games.items() if g.icon is None and g.files and t not in self._icon_tried]
        if not todo:
            return
        self._icon_tried.update(g.title_id for g in todo)

        def body():
            if any([library.fetch_icon(g, self.dirs) for g in todo]):
                self._iconsFound.emit()
        threading.Thread(target=body, daemon=True).start()

    def _action(self, g):
        """The game page's main button label, or '' when it has none"""
        if g.state in (library.NO_PROFILE, library.NO_FILE):
            return ''
        if prepare.pc_buildable(g.title_id):
            return 'Build again' if g.state in (library.READY, library.NEEDS_MOD_BUILD) else 'Prepare'
        if g.lepton_pack is not None:
            return 'Copy the pack from Lepton' + (' again' if g.state in (library.READY, library.NEEDS_MOD_BUILD) else '')
        return ''

    # ---- tasks (one at a time, off the UI thread) ----
    def _start(self, title, fn, game=None, progress=None):
        """title: what the task does, as the task screen's heading; game: the library entry it is for"""
        if self._busy:
            return
        self._busy = True
        self._ready = None
        self._log = []
        self._message = ''
        self._task = (title, game.name if game else '', f'image://icon/{game.title_id}?{int(time.time())}' if game and game.icon is not None else '')
        self._progress = progress
        self.busyChanged.emit()
        self.logChanged.emit()
        self.taskChanged.emit()
        self.progressChanged.emit()

        def body():
            try:
                msg = fn(lambda s: self._line.emit(str(s))) or 'Done'
            except Exception as e:   # shown to the player; the log has the rest
                self._line.emit(f'[RED] {e}')
                msg = f'Failed: {e}'
            self._finished.emit(msg)
        threading.Thread(target=body, daemon=True).start()

    @Slot(str)
    def _append(self, s):
        self._log = self._log[-400:] + [s]
        self.logChanged.emit()
        if self._progress is not None and self._progress.line(s):
            self.progressChanged.emit()

    @Slot(str)
    def _done(self, msg):
        tid, appid, self._launch, self._launch_appid = self._launch, self._launch_appid, None, None
        ok = appid is not None and not msg.startswith('Failed')
        if ok and self._launch_on:
            self._start_in_steam(appid)
            return
        self._ready = tid if ok else None
        self.launchChanged.emit()
        self._busy = False
        self._log = self._log + [msg]
        self._set_message(msg)
        self.busyChanged.emit()
        self.logChanged.emit()
        self.progressChanged.emit()
        self.refresh()

    def _sync(self, log, drop=()):
        """drop: title IDs whose entries go now (removed games)"""
        cfg = steam.user_config(self.settings.get('steam_user', ''))
        if cfg is None:
            log('No Steam user found: Steam entries not changed')
            return []
        games = library.scan(self.settings, self.dirs, self.lepton)
        want = [steam.Wanted(t, g.name, {'_icon': g.icon}) for t, g in sorted(games.items())
                if g.state in library.IN_STEAM and self.settings.game(t).get('steam', True)]
        changes, self._restart = steam.sync_steam(cfg, str(exe_path()), want, log=log,
                                                  art_maker=lambda appid, w: art.make(cfg / 'grid', appid, w.name, w.art.get('_icon')),
                                                  manager_art=lambda appid: art.make_manager(cfg / 'grid', appid), remove=turned_off(self.settings) | set(drop))
        for c in changes:
            log(f'Steam: {c}')
        return changes

    def _after_sync(self, changes):
        return 'Steam entries changed: restart Steam to see them' if changes and self._restart else 'Done; Steam is up to date'

    @Slot(str)
    def prepare(self, tid):
        self.prepareWith(tid, False)

    @Slot(str, bool)
    def prepareWith(self, tid, try_updates):
        """try_updates: build with the updates the profile has no build for (the game page asks when there are some)"""
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return
        if not self._action(g):
            return

        def fn(log):
            how = prepare.prepare(g, self.settings, self.dirs, self.lepton, log, try_updates=bool(try_updates))
            log(f'pack {how}')
            msg = self._after_sync(self._sync(log))
            appid = None if self._restart else self._appids().get(tid)
            if appid is not None:
                self._launch_appid = appid   # Launch when ready starts it; else the task screen offers Launch and Change Artwork
            elif self._launch_on:
                msg += ('. Not launched: Steam shows the game after it restarts' if self._restart else '. Not launched: the game is not in Steam')
            return msg
        if self._busy:
            return
        self._launch, self._launch_on, self._launch_appid = tid, False, None
        self.launchChanged.emit()
        builds = prepare.pc_buildable(tid)
        self._start('Preparing', fn, g, progmod.Progress(bool(prepare.glslc_wanted(tid))) if builds else None)

    def _start_in_steam(self, appid):
        """Quits the manager and has Steam start the game a few seconds later, so Steam counts it as played (its home screen shows it first).
        systemd-run starts it outside Steam's process tree: Steam sees the manager end first, which it waits for before it starts another game"""
        url = f'steam://rungameid/{steam.rungameid(appid)}'
        cmd = ['systemd-run', '--user', '--quiet', '--collect', '--on-active=3', 'steam', url]
        try:
            subprocess.run(cmd, check=True, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            subprocess.Popen(['sh', '-c', f'sleep 3; exec steam {url}'], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        QGuiApplication.quit()

    @Slot(str)
    def launch(self, tid):
        """Launch: quits the manager and has Steam start the game"""
        appid = self._appids().get(tid)
        if appid is not None:
            self._start_in_steam(appid)

    @Slot(str)
    def changeArtwork(self, tid):
        """Opens the SteamGridDB plugin's page for the game in Steam's UI, over the manager, which stays open (B in Steam returns to it)"""
        from .cli import steam_artwork
        cfg = steam.user_config(self.settings.get('steam_user', ''))
        if cfg is not None:
            threading.Thread(target=steam_artwork, args=(cfg, tid), daemon=True).start()

    @Slot(str)
    def updateCompanion(self, tid):
        from . import companion
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        self._start('Installing the companion', lambda log: (companion.install(tid, self.dirs, log), 'Done')[1], g)

    @Slot(str, result='QVariantMap')
    def removeInfo(self, tid):
        """What Remove would delete (remove.summary), with the sizes as text"""
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return {}
        d = removemod.summary(g, self.dirs)
        d['prepared_text'], d['all_text'] = _bytes(d['prepared_size']), _bytes(d['all_size'])
        d['lepton'] = g.lepton_pack is not None
        return d

    @Slot(str, bool)
    def removeGame(self, tid, all_files):
        """Deletes the game's prepared files, or (all_files) the game entirely, then its Steam entry. Saves stay"""
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return

        def fn(log):
            cfg = steam.user_config(self.settings.get('steam_user', ''))
            appid = self._appids().get(tid)
            n = removemod.remove(g, self.settings, self.dirs, all_files, log)   # it logs that the saves stay
            msg = self._after_sync(self._sync(log, drop={tid}))
            if appid is not None and cfg is not None and appid not in self._appids().values():
                steam.drop_art(cfg / 'grid', appid)   # a removed shortcut's artwork, which Steam leaves
            return ('Removed' if all_files else 'Prepared files removed; the game files stay') + f' ({n} files and folders). {msg}'
        self._start('Removing', fn, g)

    # ---- mods ----
    @Slot(str, result='QVariantList')
    def modList(self, tid):
        return [m.to_json() for m in modsmod.listing(self.dirs, tid)]

    def _mods_changed(self, fn):
        try:
            fn()
        except (modsmod.ModError, OSError) as e:
            self._set_message(str(e))
        self.refresh()

    @Slot(str, str, bool)
    def setModEnabled(self, tid, folder, on):
        self._mods_changed(lambda: modsmod.set_enabled(self.dirs, tid, folder, on))

    @Slot(str, str, int)
    def moveMod(self, tid, folder, delta):
        self._mods_changed(lambda: modsmod.move(self.dirs, tid, folder, delta))

    @Slot(str, str)
    def removeMod(self, tid, folder):
        self._mods_changed(lambda: modsmod.remove(self.dirs, tid, folder, log=lambda m: None, background=True))

    @Slot(str)
    def buildMods(self, tid):
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return

        def fn(log):
            modsmod.build_variant(g, self.settings, self.dirs, log)
            return 'Build with mods ready: start the game from Steam'
        self._start('Building with mods', fn, g)

    def _install_mod(self, tid, path):
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return f'{tid} is not in the library'
        if self._busy:
            return 'Wait for the task that is running'

        def fn(log):
            m = modsmod.install(self.dirs, tid, path, g.pack, log)
            if m.kind != modsmod.KIND_CODE:
                return f'{m.name} installed: it is on from the game\'s next start'
            return f'{m.name} installed. It changes the game\'s code, so the game needs a build with it: it starts when you leave the Mods page'
        self._start('Installing a mod', fn, g)
        return 'task'

    @Slot(str, bool)
    def setSteam(self, tid, on):
        self.settings.game(tid)['steam'] = bool(on)
        self.settings.save()
        self._start('Updating Steam', lambda log: self._after_sync(self._sync(log)))

    @Slot(str, str)
    def setMode(self, tid, mode):
        self.settings.game(tid)['mode'] = 'docked' if mode == 'docked' else 'handheld'
        self.settings.save()
        self._games = [dict(d, mode=self.settings.game(tid)['mode']) if d.get('title_id') == tid else d for d in self._games]
        self.gamesChanged.emit()

    @Slot()
    def syncSteam(self):
        self._start('Updating Steam', lambda log: self._after_sync(self._sync(log)))

    @Slot()
    def restartSteam(self):
        subprocess.Popen(['steam', '-shutdown'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot()
    def updatePeanuts(self):
        def fn(log):
            before = relmod.current_commit(self.dirs)
            relmod.update(self.settings, self.dirs, log=log)
            msg = self._after_sync(self._sync(log))
            # a package, a release tag or main: whichever moved, this manager still runs the code it started with
            self._relaunch = relmod.current_commit(self.dirs) != before
            self._version, self._available = relmod.describe(self.dirs), ''
            self.versionChanged.emit()
            return 'Updated: Peanuts Native restarts to use the new version. ' + msg if self._relaunch else msg
        self._relaunch = False
        self.versionChanged.emit()
        self._start('Updating Peanuts', fn)

    @Slot()
    def relaunch(self):
        self.relaunch_now = True
        QGuiApplication.quit()

    @Slot()
    def stayOpen(self):
        self._relaunch = False
        self.versionChanged.emit()

    @Slot()
    def buildHost(self):
        self._start('Getting the game host', lambda log: (relmod.ensure_host(self.settings, self.dirs, log=log), 'Host ready')[1])

    @Slot(str, result=str)
    def lastLog(self, tid):
        logs = sorted(self.dirs.logs.glob(f'{tid}-*.log')) if self.dirs.logs.is_dir() else []
        if not logs:
            return 'No log yet: this game has not been started from Peanuts.'
        lines = logs[-1].read_text(errors='replace').splitlines()
        return logs[-1].name + '\n\n' + '\n'.join(lines[-120:])

    # ---- Setup: the player's folders and files ----
    @Slot(result='QVariantList')
    def places(self):
        """Where the file browser starts: home, its game and download folders, memory cards and USB drives, the whole system"""
        home = Path.home()
        out = [{'name': 'Home', 'path': str(home), 'kind': 'place'}]
        for name, p in (('Games', home / 'Games'), ('Downloads', home / 'Downloads'), ('Keys (~/.switch)', home / '.switch')):
            if p.is_dir():
                out.append({'name': name, 'path': str(p), 'kind': 'place'})
        user = os.environ.get('USER') or home.name
        for base in (Path('/run/media') / user, Path('/run/media'), Path('/media'), Path('/mnt')):
            try:
                kids = sorted(p for p in base.iterdir() if p.is_dir() and not (base == Path('/run/media') and p.name == user))
            except OSError:
                continue
            for p in kids:
                out.append({'name': f'Drive: {p.name}', 'path': str(p), 'kind': 'place'})
        out.append({'name': 'The whole system (/)', 'path': '/', 'kind': 'place'})
        return out

    @Slot(str, str, result='QVariantList')
    def listDir(self, path, mode):
        """A folder's entries for the browser: folders first, then the files the mode takes (file: any file; any: .zip files; mod: .zip and .pchtxt
        files; dir: none). mode any, mod and dir begin with a row that chooses the folder itself"""
        d = Path(path)
        out = []
        if mode in ('dir', 'any', 'mod'):
            out.append({'name': 'Use this folder', 'path': str(d), 'kind': 'use'})
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except OSError as e:
            return out + [{'name': f'Cannot open this folder: {e.strerror}', 'path': '', 'kind': 'note'}]
        dirs, files = [], []
        for e in entries:
            if e.name.startswith('.') and e.name != '.switch':
                continue
            try:
                if e.is_dir():
                    dirs.append({'name': e.name + '/', 'path': str(e), 'kind': 'dir'})
                elif mode == 'file' or (mode == 'any' and e.suffix.lower() in setupmod.FIRMWARE_EXT) or (mode == 'mod' and e.suffix.lower() in ('.zip', '.pchtxt')):
                    files.append({'name': e.name, 'path': str(e), 'kind': 'file'})
            except OSError:
                continue
        return out + dirs + files

    @Slot(str, result=str)
    def parentDir(self, path):
        """The folder above, or '' (the places) from / or a place's own folder above which there is nothing to choose"""
        p = Path(path)
        return '' if p == p.parent else str(p.parent)

    @Slot(str, str, result=str)
    def choose(self, purpose, path):
        """The browser's choice: '' when it is done, 'task' when it started a task (shown on the task page), else what went wrong"""
        try:
            if purpose.startswith('mod:'):
                return self._install_mod(purpose[4:], path)
            if purpose == 'keys':
                setupmod.import_keys(self.settings, self.dirs, path)
            elif purpose == 'gamedir':
                setupmod.add_game_dir(self.settings, path)
            elif purpose == 'lepton':
                self.lepton = setupmod.set_lepton(self.settings, path)
            elif purpose == 'eden':
                self.eden = setupmod.set_eden(self.settings, path)
            elif purpose == 'firmware':
                p = Path(path)
                if not (p.is_dir() and (p / 'standard.ttf').is_file()) and not self.dirs.prod_keys.is_file():
                    return 'Add your prod.keys first: the firmware is read with them'
                if self._busy:
                    return 'Wait for the task that is running'
                self._start('Reading the firmware', lambda log: (setupmod.import_firmware(self.settings, self.dirs, path, log), 'Fonts added')[1])
                return 'task'
            else:
                return f'unknown choice {purpose}'
        except (setupmod.SetupError, OSError) as e:
            return str(e)
        self.refresh()
        return ''

    @Slot(str)
    def removeGameDir(self, path):
        setupmod.remove_game_dir(self.settings, path)
        self.refresh()

    @Slot(str)
    def setLepton(self, value):
        """'' finds it under Steam, 'off' never uses it"""
        self.lepton = setupmod.set_lepton(self.settings, value)
        self.refresh()

    @Slot()
    def importLepton(self):
        self._start('Importing from Lepton', lambda log: f'{setupmod.import_lepton(self.settings, self.dirs, self.lepton, log)} packs copied from Lepton')

    @Slot(str)
    def setEden(self, value):
        """'' finds it, 'off' never uses it"""
        self.eden = setupmod.set_eden(self.settings, value)
        self.refresh()

    @Slot()
    def importEden(self):
        self._start('Importing from Eden', lambda log: setupmod.import_eden(self.settings, self.dirs, self.eden, self.lepton, log))

    @Slot()
    def quit(self):
        QGuiApplication.quit()


def main():
    if os.environ.get('SteamGameId') and not os.environ.get('WAYLAND_DISPLAY'):
        os.environ.setdefault('QT_QPA_PLATFORM', 'xcb')   # Steam's Game Mode starts shortcuts on its X display (DISPLAY=:1)
    os.environ.setdefault('QT_QUICK_CONTROLS_STYLE', 'Basic')
    app = QGuiApplication(sys.argv)
    app.setApplicationName('Peanuts')
    icons = Icons()
    engine = QQmlApplicationEngine()
    engine.addImageProvider('icon', icons)
    backend = Backend(icons)
    engine.rootContext().setContextProperty('backend', backend)
    engine.rootContext().setContextProperty('windowed', bool(os.environ.get('PEANUTS_WINDOWED')))
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parent / 'qml' / 'Main.qml')))
    if not engine.rootObjects():
        return 1
    win = engine.rootObjects()[0]
    # Steam's Exit game sends SIGTERM (and its reaper leaves SIGINT ignored): Python runs its handlers only between bytecodes, so a timer wakes it
    import signal
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: app.quit())
    wake = QTimer()
    wake.timeout.connect(lambda: None)
    wake.start(200)
    pads = gamepad.Gamepads()
    timer = QTimer()

    def pump():
        for k in pads.poll():
            code = KEYS.get(k)
            if code is None:
                continue
            for t in (QEvent.KeyPress, QEvent.KeyRelease):
                QCoreApplication.postEvent(win, QKeyEvent(t, code, Qt.NoModifier))
    if pads.available:
        timer.timeout.connect(pump)
        timer.start(16)
    shot = os.environ.get('PEANUTS_SCREENSHOT')   # checks without a screen: PEANUTS_KEYS=down,enter PEANUTS_SCREENSHOT=out.png peanuts ui
    if shot:
        keys = [k for k in os.environ.get('PEANUTS_KEYS', '').split(',') if k]

        def step():
            if keys:
                k = keys.pop(0)
                if k == 'wait':
                    QTimer.singleShot(1500, step)
                    return
                for t in (QEvent.KeyPress, QEvent.KeyRelease):
                    QCoreApplication.postEvent(win, QKeyEvent(t, KEYS[k], Qt.NoModifier))
                QTimer.singleShot(250, step)
            else:
                win.grabWindow().save(shot)
                app.quit()
        QTimer.singleShot(1200, step)
    code = app.exec()
    if backend.relaunch_now:
        relaunch()
    return code


def relaunch():
    """Starts the manager again in this process, so Steam keeps counting it as the same running shortcut. A package runs from app/current (the
    update moved it; the folder this one runs from may be gone), a git checkout from itself (its files changed in place)"""
    from .release import packaged
    cur = Dirs().root / 'app' / 'current' / 'linux' / 'launcher' / 'peanuts'
    exe = str(cur) if packaged() and cur.is_file() else os.path.realpath(sys.argv[0])
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, exe] + sys.argv[1:])
