"""Replay the December registrations in a private copy of their original engine and journal."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from trading_research.config import ROOT

REVISION = "3eb683b609524479af25519daf9c992bd60029ae"
ENGINE = "9814e57a5b6e511e500d98373f406f171a559fdf364448f174c18f8fad54a734"
KINDS = ("breakout", "crossover", "relative_strength")

WORKER = """
from datetime import datetime
import json
import pandas as pd
from trading_research.backtest import forward
spec, previous, stamp = json.loads(input())
forward.now = lambda: datetime.fromisoformat(stamp)
with forward.connect() as db:
    forward.record(db, 'copy', 'Registered', spec)
    if previous:
        forward.record(db, 'copy', 'Evaluated', previous)
try:
    result = forward.evaluate('copy', lambda: pd.read_csv('prices.csv', float_precision='round_trip'))
    print(json.dumps(result))
except ValueError as exc:
    print(json.dumps(dict(error=str(exc))))
"""


def restore(root):
    package = root / "trading_research"

    def extract(name):
        # The original Windows registrations hashed CRLF bytes.
        content = subprocess.check_output(
            ["git", "--no-replace-objects", "show", f"{REVISION}:trading_research/{name}"],
            cwd=ROOT, stderr=subprocess.PIPE, timeout=10).replace(b"\n", b"\r\n")
        path = package / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)
        return content

    digest = hashlib.sha256()
    for path in ("backtest/research.py", "backtest/study.py", "strategies/daily.py"):
        digest.update(extract(path))
    for kind in KINDS:
        digest.update(kind.encode() + extract(f"strategies/{kind}.py"))
    if hashlib.sha256(extract("backtest/forward.py") + digest.hexdigest().encode()).hexdigest() != ENGINE:
        raise ValueError("Frozen engine failed verification.")
    (package / "__init__.py").touch()
    (package / "config.py").write_text("from pathlib import Path\nROOT = Path.cwd()\n")


def evaluate(spec, previous, source, stamp):
    if spec["engine"] != ENGINE or sorted({v["type"] for v in spec["plan"]["strategies"].values()}) != list(KINDS):
        raise ValueError("Engine changed. Restore the frozen version or register a new trial.")
    with TemporaryDirectory() as folder:
        try:
            restore(Path(folder))
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"Restore Git history including {REVISION} for this frozen trial.") from exc
        source().to_csv(Path(folder) / "prices.csv", index=False)
        run = subprocess.run([sys.executable, "-c", WORKER], cwd=folder, text=True, capture_output=True,
                             input=json.dumps([spec, previous, stamp.isoformat()]), timeout=180)
        if run.returncode:
            raise ValueError("Frozen trial failed: " + run.stderr.strip().splitlines()[-1])
        outcome = json.loads(run.stdout)
        if "error" in outcome:
            raise ValueError(outcome["error"])
        return outcome
