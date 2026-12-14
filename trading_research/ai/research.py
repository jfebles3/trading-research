"""AI research runs. `claude -p` on your Claude subscription proposes daily strategies, with web search for
published ideas, and the skeptic tries to break each one. A run stops after WANT Robust ideas or PASSES tries.
Robust ideas wait for approval. Proposals are data interpreted by a closed formula language.
"""
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Event, Thread

from trading_research import config
from trading_research.ai import registry
from trading_research.ai.picks import ask
from trading_research.backtest import skeptic, study
from trading_research.backtest.research import BENCHMARKS, PORTFOLIO
from trading_research.strategies import daily, formula

TYPES = Path(daily.__file__).parent
BUILTINS = {"breakout", "crossover", "relative_strength"}
MODEL = "opus"  # proposals are few and judged hard, so quality beats Pro plan usage
PASSES, WANT = 25, 3  # a run stops after this many tries, or once this many Robust ideas are found
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
SYSTEM = """You are a quant researcher for a long-only daily stock and ETF backtester. Propose ONE new strategy
idea worth testing. Prefer ideas from published research (search the web) over invented ones, and never repeat an
idea from the research log. Signals use daily closes only and fill at the next open.

Reply with one JSON object and nothing else:
{"name":"short unique name", "type":"formula", "periods":{"days":20},
 "formula":{"buy":"close > mean(close, days)", "sell":"close < mean(close, days)"},
 "idea":"rule and rationale", "source":"paper, book or URL"}
Use 1-12 positive whole-number periods. Expressions support close, spy, numeric literals, period names,
+ - * /, comparisons, & and | with parenthesized comparisons, and mean/std/highest/lowest/ema/lag/change
with arguments (price expression, positive window). change is fractional return. No Python or code.
Alternatively use one of the listed existing types with its periods and omit formula."""
progress = {}
STOP = Event()


def state(cfg):
    waiting = candidates()
    log = skeptic.history()
    count = sum(len(e["settings"]) for e in log if not any(r["check"] == "Locked years" for r in e["checks"]))
    for e in [*waiting.values(), *log]:
        if "p_value" in e:
            adjusted = min(1., e["p_value"] * max(1, count))
            e["confidence"] = f"Adjusted p = {adjusted:.4g} across {count} settings"
    return dict(added={n: cfg["strategies"][n] for n in cfg.get("added", [])}, candidates=waiting,
                progress=dict(progress, results=progress.get("results", [])[::-1]), log=log[::-1],
                passes=PASSES, want=WANT, group=group(cfg), lockbox=cfg["study"]["lockbox_start"])


def group(cfg):
    return cfg["ai"].get("research_group", cfg["study"]["default_group"])


def prompt(cfg, headlines=(), refused=()):
    types = {p.stem: p.read_text(encoding="utf8") for p in sorted(TYPES.glob("*.py"))
             if p.stem in BUILTINS}
    log = [dict(name=e["name"], spec=e["spec"], verdict=e["verdict"],
                failed=[r["check"] for r in e["checks"] if not r["passed"]]) for e in skeptic.history()[-30:]
           if "Locked years" not in {r["check"] for r in e["checks"]}]  # the AI never learns how the locked years went
    text = ("Existing strategy types (file name = type):\n" + "\n".join(f"--- {k}.py\n{v}" for k, v in types.items())
            + "\nCurrent strategies:\n" + json.dumps({k: v for k, v in cfg["strategies"].items() if k not in cfg.get("added", [])})
            + "\nResearch log (most recent last):\n" + json.dumps(log)
            + "\nTested on: " + ", ".join(cfg["groups"][group(cfg)])
            # Ideas known only from later years would carry hindsight into the locked years.
            + f"\nUse only research published before {cfg['study']['lockbox_start']}.")
    if headlines:
        text += ("\nRecent headlines, for context only (backtests cannot see news):\n"
                 + "\n".join(f"{h['time'][:10]} {h['headline']}" for h in headlines))
    if refused:
        text += ("\nYour earlier replies in this run were refused. Fix the problem or propose another idea:\n"
                 + "\n".join(refused))
    return text


def parse(text, cfg):
    match = re.search(r"\{.*\}", text, re.S)
    try:
        idea = json.loads(match.group()) if match else None
        name, kind, periods = idea["name"], idea["type"], idea["periods"]
        note = f"{idea['idea']} Source: {idea['source']}"
        code = idea.get("code") or ""
    except (ValueError, KeyError, TypeError):
        raise ValueError("The AI reply was not the expected JSON.") from None
    if (not isinstance(name, str) or not NAME.fullmatch(name) or name in cfg["strategies"]
            or name in (*BENCHMARKS, PORTFOLIO)):
        raise ValueError(f"The AI proposed an unusable or taken name: {name!r}.")
    if code or not isinstance(kind, str) or kind not in BUILTINS | {"formula"}:
        raise ValueError("Use a listed type or a formula. Python code is disabled.")
    if (not isinstance(periods, dict) or not 1 <= len(periods) <= 12
            or not all(re.fullmatch("[a-z][a-z0-9_]{0,30}", k) and type(v) is int and 1 <= v <= 2520
                       for k, v in periods.items()) or set(periods) & {*daily.GRADING, "formula"}):
        raise ValueError("Supply 1-12 named positive periods up to 2520.")
    spec = dict(type=kind, **periods, min_trades=10)
    if kind == "formula":
        spec["formula"] = idea.get("formula")
        used = {n.id for tree in formula.parse(spec["formula"]) for n in ast.walk(tree) if isinstance(n, ast.Name)} - formula.WINDOWS.keys()
        if not periods.keys() <= used:
            raise ValueError("Unused formula period.")
    daily.warmup(spec)
    return name, spec, note


def identity(spec):
    """Ignore display names, whitespace, parameter names and grading criteria."""
    value = study.setting(spec)
    if spec["type"] == "formula":
        class Resolve(ast.NodeTransformer):
            def visit_Name(self, node):
                return ast.Constant(spec[node.id]) if type(spec.get(node.id)) is int else node
        value = json.dumps([ast.dump(Resolve().visit(t)) for t in formula.parse(spec["formula"])])
    return hashlib.sha256(value.encode()).hexdigest()


def trial(name, spec, note):
    """Limit each offline sweep to ten minutes. Only validated data goes to the worker."""
    try:
        done = subprocess.run([sys.executable, "-m", "trading_research.ai.research", "--check"],
                              input=json.dumps(dict(name=name, spec=spec, note=note)),
                              capture_output=True, text=True, encoding="utf8", timeout=600, cwd=config.ROOT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError(f"Testing {name} took over 10 minutes.") from None
    if done.returncode:
        raise ValueError(f"Testing {name} failed: " + (done.stderr.strip().splitlines() or ["no output"])[-1])
    return json.loads(done.stdout.strip().splitlines()[-1])


def candidates():
    return registry.waiting()


def run(cfg, ask=ask, headlines=(), refused=()):
    reply = ask(prompt(cfg, headlines, refused), SYSTEM, "WebSearch,WebFetch", MODEL)
    name, spec, note = parse(reply, cfg)
    key = identity(spec)
    with registry.transaction() as db:
        registry.check_available(db, key, name)
    if any(any(r["check"] == "Locked years" for r in e["checks"]) and identity(e["spec"]) == key
           for e in skeptic.history()):
        raise ValueError("This strategy already used its locked years.")
    entry = trial(name, spec, note)
    if entry["verdict"] == "Robust":
        with registry.transaction() as db:
            registry.check_available(db, key, name)
            db.execute("INSERT INTO candidates VALUES (?,?,?)", (name, key, json.dumps(entry)))
    return entry


def hunt(cfg, ask=ask, headlines=(), stop=None):
    """Research passes until WANT Robust ideas or PASSES tries. An unusable idea moves on to the next pass;
    a failed claude call (often the plan's usage limit) ends the run."""
    found = 0
    progress["results"] = []
    for n in range(1, PASSES + 1):
        if stop and stop.is_set():
            break
        progress["step"] = f"Pass {n} of {PASSES} · {found} of {WANT} found"
        try:
            # Refusals go back to the AI, or it repeats the same reply every pass.
            result = run(cfg, ask, headlines, [r["error"] for r in progress["results"] if "error" in r])
        except ValueError as exc:
            result = dict(error=str(exc))
        progress["results"].append(result)
        found += result.get("verdict") == "Robust"
        if found >= WANT:
            break
    progress["step"] = f"Done · {found} found in {len(progress['results'])} passes"
    return progress["results"]


def start(cfg, headlines=()):
    """Run hunt() in the background of the app. The page polls state() for progress."""
    if progress.get("running"):
        raise ValueError("A research run is already going.")
    STOP.clear()
    progress.update(running=True, step="Starting", error="", results=[])

    def work():
        try:
            hunt(cfg, headlines=headlines, stop=STOP)
        except Exception as exc:
            progress["error"] = str(exc)
        finally:
            progress["running"] = False
    Thread(target=work, name="ai-research", daemon=True).start()


def approve(name):
    cfg = config.load()
    entry = candidates().get(name)
    if entry is None:
        raise ValueError("Candidate was already processed.")
    spec = entry["spec"]
    key = identity(spec)
    if name in cfg["strategies"]:
        raise ValueError("Strategy name is already taken.")
    panel = skeptic.verify(cfg, entry, group(cfg))
    # Claim before evaluating. A crash after this point must never permit a second look.
    with registry.transaction() as db:
        if not db.execute("DELETE FROM candidates WHERE name=? AND identity=? AND entry=?",
                          (name, key, json.dumps(entry))).rowcount:
            raise ValueError("Candidate was changed or already processed.")
        db.execute("INSERT INTO claims(identity,name,entry) VALUES (?,?,?)", (key, name, json.dumps(entry)))
    row = skeptic.locked(cfg, name, spec, entry["group"], panel)
    result = dict(entry, time=datetime.now(timezone.utc).isoformat(), checks=[*entry["checks"], row],
                  verdict="Confirmed" if row["passed"] else "Failed")
    with registry.transaction() as db:
        db.execute("UPDATE claims SET result=? WHERE identity=?", (json.dumps(result), key))
        if row["passed"]:
            db.execute("INSERT INTO approved VALUES (?,?)", (name, json.dumps(spec)))
    skeptic.save(result)
    return row


def dismiss(name):
    with registry.transaction() as db:
        db.execute("DELETE FROM candidates WHERE name=?", (name,))


def remove(name):
    with registry.transaction() as db:
        db.execute("DELETE FROM approved WHERE name=?", (name,))


def headlines(client, symbols, days=3):
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return client.news(",".join(s for s in symbols if s != "SPY"), 50, start)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:  # the test process started by trial()
        job = json.load(sys.stdin)
        cfg = config.load()
        print(json.dumps(skeptic.check(cfg, job["name"], job["spec"], group(cfg), job["note"])))
    else:  # for Task Scheduler: a full run
        for result in hunt(config.load()):
            print(result.get("name", ""), result.get("verdict") or result.get("error"))
