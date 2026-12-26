"""Opens the research dashboard in its own window, like a desktop app: no browser, tabs or address bar.

The Trading Research shortcuts run this, and so does start.bat. It starts the local dashboard in the background on
this PC only, shows it in a window drawn by Microsoft Edge WebView2 (built into Windows 10 and 11), and stops it when you
close the window. "python app.py --install" adds the desktop shortcut, which
start.bat also copies to the Start menu.
"""
import ctypes
import json
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import webview

from trading_research.notify import APP_ID

ROOT = Path(__file__).resolve().parent
TITLE = "Trading Research"
ICON = ROOT / "assets" / "candles.ico"  # Windows remembers icons by this name and by APP_ID, so a new design needs both changed
PLACE = ROOT / "logs" / "futures" / "window.json"  # where the window was, and the screen it showed
BACK, QUIET = "#0b0b0c", "#9ba7b0"  # --bg and --dim in night.css
SPLASH = ROOT / "assets" / "splash.html"
FAILED = f"""<body style="margin:0;padding:48px;background:{BACK};color:#f3f7f9;font:15px/24px 'Segoe UI',sans-serif">
<h2>The dashboard didn't start</h2><p>Details are in <code>logs\\futures\\dashboard.log</code>. Close this window and open
Trading Research again.</p></body>"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def already_open():
    """True when the app is running. Brings its window forward, since two copies would share one practice account."""
    if sys.platform != "win32":
        return False
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
    user.FindWindowW.restype = ctypes.c_void_p
    kernel.CreateMutexW(None, False, "TradingResearchApp")  # Windows drops it when this process ends
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    window = ctypes.c_void_p(user.FindWindowW(None, TITLE))
    user.ShowWindow(window, 9)  # SW_RESTORE
    user.SetForegroundWindow(window)
    return True


def wait_until_ready(url, server, timeout=90):
    """True once the dashboard answers, False if it stopped or took too long."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and server.poll() is None:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.5)
    return False


def style_window(window):
    """Gives the window our taskbar identity, and a title bar and border in the app's color. Windows 10 keeps its own bar."""
    handle = ctypes.c_void_p(window.native.Handle.ToInt64())
    set_app_id("SHGetPropertyStoreForWindow", handle)
    for attribute, color in ((34, BACK), (35, BACK), (36, QUIET)):  # border, title bar, title text
        value = ctypes.c_int(int(color[5:7] + color[3:5] + color[1:3], 16))  # Windows wants blue first
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(value), 4)


def last_place():
    try:
        place = json.loads(PLACE.read_text(encoding="utf-8"))
        return place if isinstance(place, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(window):
    """Saves the window's size, position and screen as it closes."""
    form = window.native
    state, screen = str(form.WindowState), str(window.get_current_url()).partition("#")[2]
    box = form.Bounds if state == "Normal" else form.RestoreBounds
    PLACE.write_text(json.dumps(dict(x=box.X, y=box.Y, width=box.Width, height=box.Height, maximized=state == "Maximized",
                                     screen=screen or last_place().get("screen", ""))), encoding="utf-8")


def put_back(window):
    """Opens the window where it was last closed. Stays centered if that spot is gone, like an unplugged monitor."""
    from System.Drawing import Rectangle
    from System.Windows.Forms import FormWindowState, Screen
    place = last_place()
    if not all(type(place.get(k)) is int for k in ("x", "y", "width", "height")):
        return
    box = Rectangle(place["x"], place["y"], place["width"], place["height"])
    if Screen.FromRectangle(box).WorkingArea.IntersectsWith(Rectangle(box.X + 60, box.Y + 10, box.Width - 120, 20)):  # its title bar
        window.native.Bounds = box
    if place.get("maximized") is True:
        window.native.WindowState = FormWindowState.Maximized


def set_app_id(opener, *target):
    """Writes APP_ID on a window or shortcut. Setting it for the whole process does nothing under Microsoft Store Python."""
    class Key(ctypes.Structure):
        _fields_ = [("group", ctypes.c_byte * 16), ("id", ctypes.c_ulong)]

    class Value(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]

    def guid(text):
        return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    ctypes.windll.ole32.CoInitialize(None)
    store = ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))()
    getattr(ctypes.oledll.shell32, opener)(*target, guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), ctypes.byref(store))

    def call(method, *args):
        ctypes.WINFUNCTYPE(ctypes.HRESULT, *[ctypes.c_void_p] * (len(args) + 1))(store[0][method])(store, *args)

    key = Key(guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5)  # System.AppUserModel.ID
    try:
        call(6, ctypes.byref(key), ctypes.byref(Value(31, text=APP_ID)))  # SetValue, 31 is text
        call(7)  # Commit
    finally:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(store[0][2])(store)  # Release


def install():
    """Adds a desktop shortcut that opens the app directly, with no black console window first, and returns its path."""
    name, target, root, icon = (str(v).replace("'", "''") for v in (TITLE, ROOT / ".venv" / "Scripts" / "pythonw.exe", ROOT, ICON))
    script = f"""$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8
$s = New-Object -ComObject WScript.Shell; $path = Join-Path $s.SpecialFolders('Desktop') '{name}.lnk'; $l = $s.CreateShortcut($path)
$l.TargetPath = '{target}'; $l.Arguments = 'app.py'; $l.WorkingDirectory = '{root}'; $l.IconLocation = '{icon}'; $l.Save(); $path"""
    path = subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True, encoding="utf-8",
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    set_app_id("SHGetPropertyStoreFromParsingName", ctypes.c_wchar_p(path), None, 2)  # 2 opens it for writing
    return path


def main():
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    log = open(ROOT / "logs" / "futures" / "dashboard.log", "w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "-m", "trading_research.futures.server", str(port)],
        cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        window = webview.create_window(TITLE, html=SPLASH.read_text(encoding="utf-8"), width=1440, height=920, min_size=(1000, 700), background_color=BACK)
        if sys.platform == "win32":
            window.events.before_show += style_window
            window.events.before_show += put_back
            window.events.closing += remember

        def open_dashboard():
            ready = wait_until_ready(url, server)
            if ready and window in webview.windows:
                time.sleep(window.evaluate_js("finish()") or 0)  # lets the loading screen play its ending
            if window not in webview.windows:  # closed while it was still opening
                return
            if ready:
                screen = str(last_place().get("screen", ""))
                window.load_url(url + ("#" + screen if screen.isalpha() else ""))
            else:
                window.load_html(FAILED)

        webview.start(open_dashboard, icon=str(ICON))
    finally:
        server.terminate()
        log.close()


if __name__ == "__main__":
    (ROOT / "logs" / "futures").mkdir(parents=True, exist_ok=True)
    if "--install" in sys.argv:
        print(install())
    elif not already_open():
        main()
