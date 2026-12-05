"""Steam's live shortcut calls (SteamClient.Apps in Steam's UI, the ones Decky plugins such as SteamGridDB use), so a new entry shows without restarting Steam.

They are reached through Steam's local debug port (127.0.0.1:8080), which is open when ~/.steam/steam/.cef-enable-remote-debugging exists; ArmadaOS's Steam
launcher (and Decky Loader) makes that file. The calls are not documented: when the port is closed or a call fails, Steam.connect() returns None or raises
LiveError, and the caller falls back to writing shortcuts.vdf (seen after a restart). Standard library only: a minimal WebSocket client for the one page."""
import base64
import json
import os
import socket
import struct
import urllib.request
from pathlib import Path

PORT = 8080
PAGE = 'SharedJSContext'
SGDB = 'SteamGridDB'   # the SteamGridDB Decky plugin's name; it adds a page /steamgriddb/<appid> that changes a game's artwork


def sgdb_enabled(home=None):
    """The SteamGridDB Decky plugin is installed and not turned off in Decky (its loader.json lists the plugins turned off)"""
    hb = Path(home or Path.home()) / 'homebrew'
    names = []
    for pj in (hb / 'plugins').glob('*/plugin.json'):
        try:
            names.append(json.loads(pj.read_text()).get('name'))
        except (OSError, ValueError, AttributeError):
            continue
    if SGDB not in names:
        return False
    try:
        return SGDB not in json.loads((hb / 'settings' / 'loader.json').read_text()).get('disabled_plugins', [])
    except (OSError, ValueError, AttributeError):
        return True   # no Decky settings yet: nothing is turned off


class LiveError(Exception):
    pass


class _WebSocket:
    """Just enough of RFC 6455 for the debugger: masked text frames out, text frames (maybe fragmented) in"""

    def __init__(self, url, timeout):
        rest = url.split('://', 1)[1]
        hostport, path = rest.split('/', 1)
        host, port = hostport.rsplit(':', 1)
        self.s = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f'GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                        f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = self.s.recv(1)
            if not chunk:
                raise LiveError('the debugger closed the connection')
            head += chunk
        if b' 101 ' not in head.split(b'\r\n', 1)[0]:
            raise LiveError(f'the debugger refused the connection: {head.splitlines()[0].decode(errors="replace")}')

    def _read(self, n):
        out = b''
        while len(out) < n:
            chunk = self.s.recv(n - len(out))
            if not chunk:
                raise LiveError('the debugger closed the connection')
            out += chunk
        return out

    def send(self, text):
        data = text.encode()
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n) if n < 65536
                                else bytes([0x80 | 127]) + struct.pack('>Q', n))
        mask = os.urandom(4)
        self.s.sendall(head + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

    def recv(self):
        msg = b''
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            data = self._read(n)
            op = b0 & 0x0F
            if op == 8:
                raise LiveError('the debugger closed the connection')
            if op in (0, 1, 2):
                msg += data
                if b0 & 0x80:
                    return msg.decode('utf-8', 'replace')

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class Steam:
    """A connection to the running Steam's UI. Steam.connect() is None when Steam (or its debug port) is not there"""

    def __init__(self, ws):
        self.ws, self.n = ws, 0

    @classmethod
    def connect(cls, timeout=5):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json', timeout=2) as r:
                pages = json.load(r)
            url = next(p['webSocketDebuggerUrl'] for p in pages if p.get('title') == PAGE)
            return cls(_WebSocket(url, timeout))
        except (OSError, ValueError, StopIteration, KeyError, LiveError):
            return None

    def close(self):
        self.ws.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def js(self, expr):
        """The value of a JavaScript expression in Steam's UI (a promise is awaited)"""
        self.n += 1
        self.ws.send(json.dumps({'id': self.n, 'method': 'Runtime.evaluate',
                                 'params': {'expression': expr, 'returnByValue': True, 'awaitPromise': True}}))
        while True:
            try:
                r = json.loads(self.ws.recv())
            except (OSError, ValueError) as e:
                raise LiveError(f'Steam did not answer: {e}') from e
            if r.get('id') == self.n:
                break
        res = r.get('result', {})
        if 'error' in r or 'exceptionDetails' in res:
            raise LiveError(f'Steam refused {expr[:80]}: {str(r.get("error") or res["exceptionDetails"].get("exception", {}).get("description", res["exceptionDetails"].get("text"))).splitlines()[0]}')
        return res.get('result', {}).get('value')

    def call(self, fn, *args):
        """SteamClient.Apps.<fn>(*args)"""
        return self.js(f'SteamClient.Apps.{fn}({", ".join(json.dumps(a) for a in args)})')

    def navigate(self, path):
        """Opens a page of Steam's UI (Game Mode's main window), as Decky's Navigation.Navigate does; over a running game (such as the manager)
        it shows as Steam's overlay, which B or the Steam button leaves"""
        self.js('(() => { const w = SteamUIStore.GetFocusedWindowInstance() || SteamUIStore.WindowStore.GamepadUIMainWindowInstance;'
                f' w.MenuStore.OpenMainMenu(); w.Navigate({json.dumps(path)}); w.MenuStore.CloseSideMenus() }})()')
