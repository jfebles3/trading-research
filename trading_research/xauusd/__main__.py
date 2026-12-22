"""Run from the repository root with python -m trading_research.xauusd."""
import argparse
import csv
from functools import cache
from dataclasses import asdict, replace
from hashlib import sha256
from contextlib import nullcontext
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import claim
from .claim import final_claim
from .engine import Settings, simulate
from .market import analyze, demo, load
from .report import write_report


def digest(path):
    with path.open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream, "sha256").hexdigest()


@cache
def demo_digest():
    """Only the deterministic built-in candle sequence qualifies for a disposable final."""
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.csv"
        demo(path)
        return claim.window_digest(load(path)[0])


def run(source, folder, settings=None, frozen=None, claims=None):
    is_demo = source is None
    if is_demo:
        folder.mkdir(exist_ok=True, parents=True)
        source = folder / "SYNTHETIC.csv"
        demo(source)
    bars, holes = load(source)
    verified = is_demo or claim.window_digest(bars) == demo_digest()
    with source.open("r", encoding="utf-8-sig") as stream:
        marked = any(str(row.get("source")).strip().upper() == "SYNTHETIC" for row in csv.DictReader(stream))
    label = "SYNTHETIC DEMO" if verified else ("SYNTHETIC · UNVERIFIED" if marked else "LOCAL CSV · UNVERIFIED")
    n = len(bars)
    train, validation = n*3//5, n*4//5
    snapshot = json.loads(frozen.read_text(encoding="utf-8")) if frozen else {}
    params = json.loads(settings.read_text(encoding="utf-8-sig")) if settings else snapshot.get("settings", {})
    cfg = Settings(**params)
    variants = {}
    for costly, filtered, target in product([True, False], [False, True], [cfg.target, cfg.comparison]):
        c = replace(cfg, target=target)
        if not costly:
            c = replace(c, spread=0, slip=0, fee=0)
        name = f"{'Illustrative' if costly else 'Zero cost'} / {'Gap' if filtered else 'Baseline'} / {target:g}R"
        variants[name] = (c, filtered)
    code = sha256()
    for filename in ("__main__.py", "market.py", "engine.py", "report.py", "claim.py"):
        code.update(Path(__file__).with_name(filename).read_text(encoding="utf-8").encode())
    config = dict(source=label, sha256=digest(source), code=code.hexdigest(),
                  settings=asdict(cfg), splits=[0, train, validation, n],
                  final_variant=f"Illustrative / Baseline / {cfg.target:g}R",
                  variants={k: dict(**asdict(c), require_gap=g) for k, (c, g) in variants.items()})
    if frozen and config != snapshot:
        raise ValueError("Data, settings, variants or code differ from snapshot")
    parts = [("Development", 0, train), ("Validation", train, validation)]
    if frozen or is_demo:
        parts.append(("Test", validation, n))
    limit = parts[-1][2]
    # User-supplied metadata is a warning label, never provenance or authority to switch stores.
    store = claims or (claim.SYNTHETIC_STORE if verified else claim.STORE)
    if frozen and not verified:
        raise ValueError("Final disabled for unverified input. Only the built-in synthetic sequence is eligible.")
    if not (frozen or is_demo):
        claim.check_clear(store, bars[:limit])  # a development run must not see a claimed final window
    # The claim precedes every final candle evaluation. Only the generated --demo is exempt.
    guard = (final_claim(store, bars[validation:n], config["sha256"], source.name, config, label, replay_start=bars[0].time)
             if frozen else nullcontext("exempt: --demo is synthetic" if is_demo else None))
    with guard as claim_id:
        bars = bars[:limit]
        holes = [h for h in holes if h[1] <= bars[-1].time]
        frames, events, gaps = analyze(bars, cfg.width)
        runs = [(f"{split} / {name}", a, b, c, simulate(bars, frames, a, b, c, g))
                for split, a, b in parts for name, (c, g) in variants.items()
                if not frozen or split != "Test" or name == config["final_variant"]]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
        write_report(folder, label, bars, holes, events, gaps, runs)
    print(f"{label} | {limit} evaluated bars | {len(holes)} missing intervals | {len(runs)} runs")
    if claim_id is not None:
        print(f"Final window claim: {claim_id}")
    print((folder / "report.html").resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", type=Path)
    src.add_argument("--demo", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--settings", type=Path, help="JSON overrides")
    mode.add_argument("--final", type=Path, help="Frozen config.json from development")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.demo and args.final:
        parser.error("Demo already includes all splits")
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("Use a new or empty output directory")
    try:
        run(args.csv, args.out, args.settings, args.final)
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit("Spot gold retired in futures-only mode.")
