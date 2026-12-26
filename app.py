"""Opens the research dashboard in its own window, like a desktop app: no browser, tabs or address bar.

start.bat runs this. It starts the local dashboard in the background on this PC only, shows it in a
window drawn by Microsoft Edge WebView2 (built into Windows 10 and 11), and stops it when you close the window.
"""
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import webview

ROOT = Path(__file__).parent
TITLE = "Trading Research"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def already_open():
    """True when the app is running. Brings its window forward, since two copies would share one practice account."""
    if sys.platform != "win32":
        return False
    import ctypes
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


def main():
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    log = open(ROOT / "logs" / "futures" / "dashboard.log", "w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "-m", "trading_research.futures.server", str(port)],
        cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        if wait_until_ready(url, server):
            webview.settings["ALLOW_DOWNLOADS"] = True
            webview.create_window(TITLE, url, width=1440, height=920, min_size=(1000, 700))
        else:
            webview.create_window(TITLE, html="<body style='font-family:sans-serif;padding:2em'><h2>The dashboard "
                                  "didn't start.</h2><p>Details are in <code>logs\\futures\\dashboard.log</code>. Close this "
                                  "window and double-click start.bat again.</p></body>", width=640, height=300)
        if sys.platform == "win32":  # group under our own taskbar icon, not Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TradingResearch")
        webview.start(icon=str(ROOT / "assets" / "icon.ico"))
    finally:
        server.terminate()
        log.close()


if __name__ == "__main__":
    (ROOT / "logs" / "futures").mkdir(parents=True, exist_ok=True)
    if not already_open():
        main()
