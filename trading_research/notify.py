"""Runs approved tests in the background, then shows a Windows notification, even when the app is closed."""
import os
from pathlib import Path
import subprocess
import sys
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
APP_ID = "TradingResearch.Desktop"  # the window, its shortcuts and its notifications share this, so Windows shows them as one app
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SHOW = """$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$xml = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]::new()
$xml.LoadXml($env:TOAST)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:TOAST_APP).Show([Windows.UI.Notifications.ToastNotification]::new($xml))"""


def toast(title, text):
    if sys.platform != "win32":
        return
    lines = "".join(f"<text>{escape(line)}</text>" for line in (title, text))
    xml = f'<toast><visual><binding template="ToastGeneric">{lines}</binding></visual></toast>'
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SHOW], env=os.environ | {"TOAST": xml, "TOAST_APP": APP_ID},
                   creationflags=QUIET, check=True, timeout=60)


def message(status):
    """The title and text for how the tests ended. None when the owner pressed Stop, or another worker has them."""
    if status["state"] == "finished":
        passed = sum(i["passed"] for i in status["ideas"])
        return "Tests finished", f"{passed or 'None'} of {status['total']} ideas passed every test. Open Trading Research to see why."
    if status["state"] == "stopped" and status["error"]:
        return "Tests stopped early", f"{status['done']} of {status['total']} ideas are done and saved. Open Trading Research to carry on."
    return None


def run(plan):
    from .futures import lab  # slow to load, and app.py only wants APP_ID
    lab.work(plan)
    if note := message(lab.status()):
        toast(*note)


def spawn(plan):
    """Starts the tests as their own process, so they outlive the app."""
    subprocess.Popen([sys.executable, "-m", "trading_research.notify", plan], cwd=ROOT,
                     creationflags=QUIET | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    run(sys.argv[1])
