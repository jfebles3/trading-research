"""What this PC is doing for the app: power, sleep and Windows jobs. Read only, it never changes a setting."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess

PREFIX = "Trading Research - "
# What each saved Windows job does today, by the module it starts.
JOBS = {
    "trading_research.futures.loop": "Asks Claude for new ideas on weekdays. It stops by itself once the Big Search has run.",
    "trading_research.daily_update": "Retired with the old stock app. It starts and exits right away.",
    "trading_research.ai.picks": "Retired with the old stock app. It starts and exits right away.",
}
RETIRED = ("trading_research.daily_update", "trading_research.ai.picks")
SLEEP, LID = "29f6c1db-86da-48c5-9fdb-f2b67b1f44da", "5ca83367-6e45-459f-a27b-476b1d01c936"
LIST = """
$at = { param($t) if ($t -and $t.Year -gt 2000) { $t.ToString('s') } }
ConvertTo-Json -Compress @(Get-ScheduledTask -TaskName 'Trading Research - *' -ErrorAction SilentlyContinue | ForEach-Object {
    $i = $_ | Get-ScheduledTaskInfo
    [pscustomobject]@{ name = $_.TaskName; on = [string]$_.State -ne 'Disabled'; module = $_.Actions[0].Arguments
        last = & $at $i.LastRunTime; next = & $at $i.NextRunTime; code = $i.LastTaskResult }
})
"""


def _run(*command):
    return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def _power():
    class Status(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ubyte) for n in ("line", "flag", "percent", "saver")] + [("left", ctypes.c_uint32), ("full", ctypes.c_uint32)]
    now = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(now)):
        return {}
    return dict(plugged={0: False, 1: True}.get(now.line), battery=now.percent if now.percent <= 100 else None)


def plugged_in(text, guid):
    """One setting's value while plugged in, from powercfg's list. Windows translates the labels, so read the numbers."""
    block = re.split(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-", text.partition(guid)[2])[0]
    values = re.findall(r"0x([0-9a-fA-F]{8})\s*$", block, re.M)
    return int(values[-2], 16) if len(values) >= 2 else None


def jobs(text):
    out = []
    for r in json.loads(text):
        module = (r["module"] or "").rpartition("-m ")[2].strip()
        out.append(dict(name=r["name"].removeprefix(PREFIX), on=r["on"], last=r["last"], next=r["next"], ok=r["code"] == 0,
                        does=JOBS.get(module, "Unknown job."), retired=module in RETIRED))
    return out


def status():
    """Anything Windows did not answer stays None, so the screen can say so instead of guessing."""
    out = dict(plugged=None, battery=None, sleep=None, lid=None, jobs=None, routing=False)
    if os.name != "nt":
        return out
    out |= _power()
    try:
        out["sleep"] = plugged_in(_run("powercfg", "/qh", "SCHEME_CURRENT", "SUB_SLEEP"), SLEEP)
        out["lid"] = plugged_in(_run("powercfg", "/qh", "SCHEME_CURRENT", "SUB_BUTTONS"), LID)
        out["jobs"] = jobs(_run("powershell", "-NoProfile", "-NonInteractive", "-Command", LIST))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return out
