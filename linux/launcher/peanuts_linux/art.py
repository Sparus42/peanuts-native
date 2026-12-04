"""Steam library artwork for a game, made from its icon (the 256x256 image in its .nup, or the one the Android app kept): the capsule (portrait), the
wide capsule, the hero and the icon, in config/grid named after the shortcut's app id. Drawn with Qt (PySide6, which ArmadaOS ships) when it is there;
without it only the icon is written, and Steam shows its own placeholder capsules. A file already there (artwork the player chose in Steam, which Steam
keeps under the same names, or one made before) is never replaced."""
import json
import os
from pathlib import Path

SIZES = {'portrait': ('p.png', 600, 900), 'grid': ('.png', 920, 430), 'hero': ('_hero.png', 1920, 620)}


def existing(grid, appid, suffix):
    """The artwork file for <appid><suffix> already in grid, whatever its type (Steam keeps the player's own as .png or .jpg), else None"""
    base = f'{appid}{suffix.removesuffix(".png")}'
    for p in sorted(Path(grid).glob(base + '.*')) if Path(grid).is_dir() else []:
        if p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
            return p
    return None


def _icon_bytes(icon):
    if icon is None:
        return None
    if isinstance(icon, (bytes, bytearray)):
        return bytes(icon)
    try:
        return Path(icon).read_bytes()
    except OSError:
        return None


def _qt():
    try:
        if not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY'):
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6 import QtCore, QtGui
    except ImportError:
        return None
    if QtGui.QGuiApplication.instance() is None:
        _qt.app = QtGui.QGuiApplication([])
    return QtCore, QtGui


def make(grid, appid, name, icon):
    """Writes the artwork; returns {kind: path}"""
    grid = Path(grid)
    data = _icon_bytes(icon)
    if not data:
        return {}
    grid.mkdir(parents=True, exist_ok=True)
    ext = '.jpg' if data[:2] == b'\xff\xd8' else '.png'
    out = {}
    icon_path = existing(grid, appid, '_icon')
    if icon_path is None:
        icon_path = grid / f'{appid}_icon{ext}'
        icon_path.write_bytes(data)
    out['icon'] = icon_path
    todo = {k: v for k, v in SIZES.items() if existing(grid, appid, v[0]) is None}
    if not todo:
        return out
    qt = _qt()
    if qt is None:
        return out
    QtCore, QtGui = qt
    img = QtGui.QImage.fromData(data)
    if img.isNull():
        return out
    for kind, (suffix, w, h) in todo.items():
        canvas = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
        p = QtGui.QPainter(canvas)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        # the background: the icon covering the canvas, blurred (scaled down and up) and darkened
        small = img.scaled(24, 24, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
        p.drawImage(QtCore.QRect(0, 0, w, h), small.scaled(w, h, QtCore.Qt.KeepAspectRatioByExpanding, QtCore.Qt.SmoothTransformation))
        p.fillRect(0, 0, w, h, QtGui.QColor(0, 0, 0, 110))
        side = int(min(w, h) * (0.62 if kind != 'hero' else 0.7))
        x, y = (w - side) // 2, (h - side) // 2 - (int(h * 0.06) if kind == 'portrait' else 0)
        if kind == 'hero':
            x = int(w * 0.08)
        p.drawImage(QtCore.QRect(x, y, side, side), img)
        if kind == 'portrait':
            f = p.font()
            f.setPixelSize(40)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QtGui.QColor('white'))
            p.drawText(QtCore.QRect(30, y + side + 24, w - 60, h - (y + side + 24) - 20), QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop | QtCore.Qt.TextWordWrap, name)
        p.end()
        path = grid / f'{appid}{suffix}'
        canvas.save(str(path))
        out[kind] = path
    return out


ACCENT, INK = '#f2b134', '#121417'
LOGO_POSITION = {'nVersion': 1, 'logoPosition': {'pinnedPosition': 'CenterCenter', 'nWidthPct': 85, 'nHeightPct': 45}}


def _manager_image(QtCore, QtGui, kind, w, h, old_hero=False):
    """One of the manager's pictures: the capsules and the icon carry its name; the hero is only the background, since Steam lays the logo (the name,
    on a clear background) over it. old_hero: the hero as it was before, with the name drawn in, to know it when replacing it"""
    logo = kind == 'logo'
    canvas = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32 if logo else QtGui.QImage.Format_RGB32)
    canvas.fill(QtGui.QColor(0, 0, 0, 0) if logo else QtGui.QColor(ACCENT))
    if kind == 'hero' and not old_hero:
        return canvas
    p = QtGui.QPainter(canvas)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    f = p.font()
    f.setBold(True)
    f.setPixelSize(int(h * 0.8) if logo else int(min(w / (5.5 if kind == 'portrait' else 9), h / 2.2)))
    p.setFont(f)
    p.setPen(QtGui.QColor(INK))
    p.drawText(QtCore.QRect(0, 0, w, h), QtCore.Qt.AlignCenter, 'Peanuts\nNative' if kind == 'portrait' else 'P' if kind == 'icon' else 'Peanuts Native')
    p.end()
    return canvas


def _is_old_hero(QtCore, QtGui, path, w, h):
    """True when the hero is the one an earlier manager made, with the name drawn in (Steam now shows the logo over it)"""
    img = QtGui.QImage(str(path))
    return not img.isNull() and img.size() == QtCore.QSize(w, h) and \
        img.convertToFormat(QtGui.QImage.Format_RGB32) == _manager_image(QtCore, QtGui, 'hero', w, h, old_hero=True)


def make_manager(grid, appid):
    """Artwork for the manager's own entry, on the accent colour: its name on the capsules and the icon, and as the logo Steam shows over the plain hero
    (Qt only; nothing without it). Returns {kind: path}: the icon, and the pictures written now"""
    qt = _qt()
    if qt is None:
        return {}
    QtCore, QtGui = qt
    grid = Path(grid)
    grid.mkdir(parents=True, exist_ok=True)
    out = {}
    # the logo is only as tall as the name, and so Steam scales the name and not empty space, and big enough that it is not scaled up
    f = QtGui.QFont()
    f.setBold(True)
    f.setPixelSize(int(320 * 0.8))
    logo_w = QtGui.QFontMetrics(f).horizontalAdvance('Peanuts Native') + 80
    kinds = list(SIZES.items()) + [('logo', ('_logo.png', logo_w, 320)), ('icon', ('_icon.png', 256, 256))]
    for kind, (suffix, w, h) in kinds:
        if (have := existing(grid, appid, suffix)) is not None:
            if kind == 'icon':
                out['icon'] = have
            if kind != 'hero' or not _is_old_hero(QtCore, QtGui, have, w, h):
                continue
        path = grid / f'{appid}{suffix}'
        _manager_image(QtCore, QtGui, kind, w, h).save(str(path))
        out[kind] = path
    # where Steam puts the logo on the hero (the file Steam writes when the player moves it): centred and as big as the name was in the old hero
    pos = grid / f'{appid}.json'
    if not pos.is_file():
        pos.write_text(json.dumps(LOGO_POSITION))
        out['logo_position'] = pos
    return out
