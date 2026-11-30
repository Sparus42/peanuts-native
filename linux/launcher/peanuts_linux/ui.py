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

from . import art, gamepad, host as hostmod, lepton as leptonmod, library, prepare, steam
from .cli import exe_path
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


class Backend(QObject):
    gamesChanged = Signal()
    busyChanged = Signal()
    messageChanged = Signal()
    logChanged = Signal()
    hostChanged = Signal()
    _line = Signal(str)
    _finished = Signal(str)

    def __init__(self, icons):
        super().__init__()
        self.icons = icons
        self.settings = Settings()
        self.dirs = Dirs()
        self.lepton = leptonmod.find(self.settings.get('lepton_prefix', ''))
        self._games = []
        self._busy = False
        self._message = ''
        self._log = []
        self._line.connect(self._append)
        self._finished.connect(self._done)
        self.refresh()

    # ---- properties QML reads ----
    @Property('QVariantList', notify=gamesChanged)
    def games(self): return self._games

    @Property(bool, notify=busyChanged)
    def busy(self): return self._busy

    @Property(str, notify=messageChanged)
    def message(self): return self._message

    @Property('QVariantList', notify=logChanged)
    def log(self): return self._log

    @Property(str, notify=hostChanged)
    def hostName(self):
        h = hostmod.current(self.dirs)
        return h.name if h else ''

    @Property(str, constant=True)
    def checkout(self): return hostmod.commit()

    @Property(bool, constant=True)
    def hasLepton(self): return self.lepton is not None

    def _set_message(self, m):
        self._message = m
        self.messageChanged.emit()

    # ---- the library ----
    @Slot()
    def refresh(self):
        games = library.scan(self.settings, self.dirs, self.lepton)
        out = []
        for tid, g in sorted(games.items(), key=lambda kv: kv[1].name.lower()):
            self.icons.data[tid] = g.icon
            d = g.to_json()
            d['steam'] = bool(self.settings.game(tid).get('steam', True))
            d['action'] = self._action(g)
            d['icon'] = f'image://icon/{tid}?{int(time.time())}'
            out.append(d)
        self._games = out
        self.gamesChanged.emit()
        self.hostChanged.emit()

    def _action(self, g):
        """The game page's main button label, or '' when it has none"""
        if g.state in (library.NO_PROFILE, library.NO_FILE):
            return ''
        if prepare.pc_buildable(g.title_id):
            return 'Build again' if g.state == library.READY else 'Prepare'
        if g.lepton_pack is not None:
            return 'Copy the pack from Lepton' + (' again' if g.state == library.READY else '')
        return ''

    # ---- tasks (one at a time, off the UI thread) ----
    def _start(self, title, fn):
        if self._busy:
            return
        self._busy = True
        self._log = [title]
        self.busyChanged.emit()
        self.logChanged.emit()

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

    @Slot(str)
    def _done(self, msg):
        self._busy = False
        self._log = self._log + [msg]
        self.busyChanged.emit()
        self.logChanged.emit()
        self._set_message(msg)
        self.refresh()

    def _sync(self, log):
        cfg = steam.user_config(self.settings.get('steam_user', ''))
        if cfg is None:
            log('No Steam user found: Steam entries not changed')
            return []
        games = library.scan(self.settings, self.dirs, self.lepton)
        want = [steam.Wanted(t, g.name, {'_icon': g.icon}) for t, g in sorted(games.items())
                if g.state in (library.READY, library.NEEDS_SHADERS) and self.settings.game(t).get('steam', True)]
        changes = steam.sync(cfg, str(exe_path()), want, art_maker=lambda appid, w: art.make(cfg / 'grid', appid, w.name, w.art.get('_icon')),
                              manager_art=lambda appid: art.make_manager(cfg / 'grid', appid))
        for c in changes:
            log(f'Steam: {c}')
        return changes

    def _after_sync(self, changes):
        return 'Steam entries changed: restart Steam to see them' if changes else 'Done; Steam is up to date'

    @Slot(str)
    def prepare(self, tid):
        g = library.scan(self.settings, self.dirs, self.lepton).get(tid)
        if g is None:
            return
        if not self._action(g):
            return

        def fn(log):
            how = prepare.prepare(g, self.settings, self.dirs, self.lepton, log)
            log(f'pack {how}')
            return self._after_sync(self._sync(log))
        self._start(f'{g.name}: preparing', fn)

    @Slot(str)
    def updateCompanion(self, tid):
        from . import companion
        self._start('Companion', lambda log: (companion.install(tid, self.dirs, log), 'Done')[1])

    @Slot(str, bool)
    def setSteam(self, tid, on):
        self.settings.game(tid)['steam'] = bool(on)
        self.settings.save()
        self._start('Updating Steam entries', lambda log: self._after_sync(self._sync(log)))

    @Slot()
    def syncSteam(self):
        self._start('Updating Steam entries', lambda log: self._after_sync(self._sync(log)))

    @Slot()
    def restartSteam(self):
        subprocess.Popen(['steam', '-shutdown'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot()
    def updatePeanuts(self):
        def fn(log):
            r = subprocess.run(['git', '-C', str(REPO), 'pull', '--ff-only'], capture_output=True, text=True)
            for line in (r.stdout + r.stderr).splitlines():
                log(line)
            if r.returncode:
                raise RuntimeError('git pull failed')
            c = hostmod.commit()
            if hostmod.current(self.dirs) is not None and hostmod.current(self.dirs).name == c:
                log(f'host {c} is already built')
            else:
                hostmod.build(self.dirs, log=log)
            return self._after_sync(self._sync(log))
        self._start('Updating Peanuts', fn)

    @Slot()
    def buildHost(self):
        self._start('Building the host', lambda log: (hostmod.build(self.dirs, log=log), 'Host built')[1])

    @Slot(str, result=str)
    def lastLog(self, tid):
        logs = sorted(self.dirs.logs.glob(f'{tid}-*.log')) if self.dirs.logs.is_dir() else []
        if not logs:
            return 'No log yet: this game has not been started from Peanuts.'
        lines = logs[-1].read_text(errors='replace').splitlines()
        return logs[-1].name + '\n\n' + '\n'.join(lines[-120:])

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
    return app.exec()
