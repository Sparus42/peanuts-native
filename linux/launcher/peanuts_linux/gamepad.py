"""Controller input for the manager: SDL3's gamepads (ArmadaOS ships libSDL3), read through ctypes and turned into key presses, so the QML screens
handle a controller and a keyboard alike. Qt 6 has no gamepad module.

South (A on an Xbox layout) = Enter, East = Escape (back), North = Y, West = X, Start = Menu, the D-pad and the left stick = the arrows (held: repeated),
the shoulder buttons = Page Up / Page Down. Without libSDL3 the manager works with the keyboard only."""
import ctypes
import ctypes.util
import os
import time

INIT_GAMEPAD = 0x00002000
EV_AXIS, EV_DOWN, EV_UP, EV_ADDED, EV_REMOVED = 0x650, 0x651, 0x652, 0x653, 0x654
SOUTH, EAST, WEST, NORTH, BACK, GUIDE, START = 0, 1, 2, 3, 4, 5, 6
LSHOULDER, RSHOULDER, UP, DOWN, LEFT, RIGHT = 9, 10, 11, 12, 13, 14
DEAD = 16000
REPEAT_FIRST, REPEAT_NEXT = 0.40, 0.11


class Event(ctypes.Structure):
    _fields_ = [('type', ctypes.c_uint32), ('reserved', ctypes.c_uint32), ('timestamp', ctypes.c_uint64), ('which', ctypes.c_uint32),
                ('b0', ctypes.c_uint8), ('b1', ctypes.c_uint8), ('b2', ctypes.c_uint8), ('b3', ctypes.c_uint8), ('value', ctypes.c_int16),
                ('pad', ctypes.c_uint8 * 98)]   # SDL_Event is 128 bytes


class Gamepads:
    """poll() returns the names of the keys pressed since the last poll: 'enter', 'back', 'up', 'down', 'left', 'right', 'x', 'y', 'menu', 'pageup', 'pagedown'"""

    BUTTONS = {SOUTH: 'enter', EAST: 'back', WEST: 'x', NORTH: 'y', START: 'menu', BACK: 'menu', LSHOULDER: 'pageup', RSHOULDER: 'pagedown',
               UP: 'up', DOWN: 'down', LEFT: 'left', RIGHT: 'right'}
    REPEATS = {'up', 'down', 'left', 'right'}

    def __init__(self):
        self.sdl = None
        self.pads = {}
        self.held = {}   # key -> next repeat time
        self.axes = [0, 0]
        os.environ.setdefault('SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD', '1')   # the Thor's built-in controls (as dm/host/linux/input_sdl.c)
        name = ctypes.util.find_library('SDL3') or 'libSDL3.so.0'
        try:
            sdl = ctypes.CDLL(name)
        except OSError:
            return
        sdl.SDL_Init.argtypes = [ctypes.c_uint32]
        sdl.SDL_Init.restype = ctypes.c_bool
        sdl.SDL_PollEvent.argtypes = [ctypes.POINTER(Event)]
        sdl.SDL_PollEvent.restype = ctypes.c_bool
        sdl.SDL_OpenGamepad.argtypes = [ctypes.c_uint32]
        sdl.SDL_OpenGamepad.restype = ctypes.c_void_p
        sdl.SDL_CloseGamepad.argtypes = [ctypes.c_void_p]
        if not sdl.SDL_Init(INIT_GAMEPAD):
            return
        self.sdl = sdl

    @property
    def available(self): return self.sdl is not None

    def poll(self):
        out = []
        if self.sdl is None:
            return out
        ev = Event()
        now = time.monotonic()
        while self.sdl.SDL_PollEvent(ctypes.byref(ev)):
            if ev.type == EV_ADDED:
                if ev.which not in self.pads:
                    self.pads[ev.which] = self.sdl.SDL_OpenGamepad(ev.which)
            elif ev.type == EV_REMOVED:
                p = self.pads.pop(ev.which, None)
                if p:
                    self.sdl.SDL_CloseGamepad(p)
            elif ev.type == EV_DOWN:
                k = self.BUTTONS.get(ev.b0)
                if k:
                    out.append(k)
                    if k in self.REPEATS:
                        self.held[k] = now + REPEAT_FIRST
            elif ev.type == EV_UP:
                self.held.pop(self.BUTTONS.get(ev.b0), None)
            elif ev.type == EV_AXIS and ev.b0 in (0, 1):
                self._axis(ev.b0, ev.value, now, out)
        for k, t in list(self.held.items()):
            if now >= t:
                out.append(k)
                self.held[k] = now + REPEAT_NEXT
        return out

    def _axis(self, axis, value, now, out):
        neg, pos = ('left', 'right') if axis == 0 else ('up', 'down')
        old = self.axes[axis]
        new = -1 if value < -DEAD else 1 if value > DEAD else 0
        self.axes[axis] = new
        if new == old:
            return
        self.held.pop(neg, None)
        self.held.pop(pos, None)
        if new:
            k = neg if new < 0 else pos
            out.append(k)
            self.held[k] = now + REPEAT_FIRST
