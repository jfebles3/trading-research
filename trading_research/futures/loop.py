"""Daily idea search: the AI proposes a few rules, the saved study tests them, coarse lessons go back.

One AI request per market per weekday on the Claude subscription. It only reads development
history that is already stored. It never buys data, opens the final exam or places orders.
"""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3

from . import history, ideas, study

BATCH = 3
LIMIT = 100
MARKETS = {"MNQ": "Nasdaq-100 futures", "MGC": "gold futures"}
SYSTEM = "You design simple, testable trading rules. Reply with the requested JSON array and nothing else."
DB = "loop.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS days (root TEXT NOT NULL, day TEXT NOT NULL, reply TEXT NOT NULL, ideas TEXT NOT NULL,
    dropped INTEGER NOT NULL, result TEXT, PRIMARY KEY(root, day));
CREATE TABLE IF NOT EXISTS problems (root TEXT PRIMARY KEY, day TEXT NOT NULL, text TEXT NOT NULL);
"""


def _ask(text):
    from trading_research.ai.claude import ask  # only the scheduled run may load an AI module
    return ask(text, SYSTEM, model="opus")


def _connect(directory):
    Path(directory).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(directory) / DB, timeout=10)
    db.executescript(SCHEMA)
    return db


def _read(directory, sql, values=()):
    path = Path(directory) / DB
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        return db.execute(sql, values).fetchall()


def select(reply, seen, limit):
    """Return (accepted, dropped). Bad, repeated and extra ideas are dropped, never repaired."""
    start, end = reply.find("["), reply.rfind("]")
    try:
        rows = json.loads(reply[start:end + 1]) if start >= 0 else None
    except ValueError:
        rows = None
    if not isinstance(rows, list):
        raise ValueError("The AI reply was not a list of ideas.")
    seen, out = set(seen), []
    for row in rows:
        try:
            idea = ideas.check(row)
        except ValueError:
            continue
        if len(out) < limit and ideas.key(idea) not in seen:
            seen.add(ideas.key(idea))
            out.append(idea)
    return out, len(rows) - len(out)


def _added(root, directory):
    return len(set(study.trials(root, directory)) - {ideas.key(i) for i in ideas.catalogue()})


def _state(root, directory):
    results = _read(directory, "SELECT result FROM days WHERE root=? AND result IS NOT NULL", (root,))
    if any(json.loads(r)["verdict"] == "Passed development" for (r,) in results):
        return "passed"
    if study._read(directory, "SELECT name FROM sqlite_master WHERE name='sweeps'", ()) and \
            study._read(directory, "SELECT 1 FROM sweeps WHERE root=?", (root,)):
        return "big search"
    return "limit" if _added(root, directory) >= LIMIT else "searching"


def _test(root, day, directory):
    ((saved,),) = _read(directory, "SELECT ideas FROM days WHERE root=? AND day=?", (root, day))
    proposals = json.loads(saved)
    report = study.run(root, proposals=proposals, directory=directory)
    result = dict(study=report["id"], verdict=report["verdict"], reasons=report["reasons"], winner=report["winner"],
                  ideas=[dict(label=ideas.label(i), rationale=i["rationale"],
                              outcome=report["outcomes"][ideas.label(i)]) for i in proposals])
    with closing(_connect(directory)) as db, db:
        db.execute("UPDATE days SET result=? WHERE root=? AND day=? AND result IS NULL",
                   (study.encode(result), root, day))


def run_market(root, today, directory, ask=_ask):
    unfinished = "SELECT day FROM days WHERE root=? AND result IS NULL AND ideas<>'[]' ORDER BY day"
    for (day,) in _read(directory, unfinished, (root,)):  # an interrupted test never needs a second AI request
        _test(root, day, directory)
    if _read(directory, "SELECT 1 FROM days WHERE root=? AND day=?", (root, today)) or _state(root, directory) != "searching":
        return
    history.fingerprint(root, directory)  # refuse before spending an AI request if the archive is incomplete
    room = min(BATCH, LIMIT - _added(root, directory))
    reply = ask(ideas.prompt(study.lessons(root, directory), room, MARKETS[root]))
    chosen, dropped = select(reply, study.trials(root, directory), room)
    with closing(_connect(directory)) as db, db:
        db.execute("INSERT INTO days VALUES (?,?,?,?,?,NULL)", (root, today, reply, study.encode(chosen), dropped))
    if chosen:
        _test(root, today, directory)


def run(today=None, directory=history.DIRECTORY, ask=_ask):
    today = today or date.today()
    if today.weekday() < 5:
        for root in MARKETS:
            try:
                run_market(root, today.isoformat(), directory, ask)
                problem = None
            except (ValueError, RuntimeError) as exc:
                problem = str(exc)
            except Exception as exc:  # one market must not stop the other; the cause shows in the app
                problem = type(exc).__name__
            with closing(_connect(directory)) as db, db:
                db.execute("DELETE FROM problems WHERE root=?", (root,))
                if problem:
                    db.execute("INSERT INTO problems VALUES (?,?,?)", (root, today.isoformat(), problem))
    return status(directory)


def status(directory=history.DIRECTORY):
    """Read-only summary for the app. Never calls the AI or creates files."""
    out = []
    for root in MARKETS:
        last = _read(directory, "SELECT day,dropped,result FROM days WHERE root=? ORDER BY day DESC LIMIT 1", (root,))
        problem = _read(directory, "SELECT day,text FROM problems WHERE root=?", (root,))
        out.append(dict(root=root, state=_state(root, directory), added=_added(root, directory), limit=LIMIT,
                        day=last[0][0] if last else None, dropped=last[0][1] if last else 0,
                        result=json.loads(last[0][2]) if last and last[0][2] else None,
                        problem=dict(day=problem[0][0], text=problem[0][1]) if problem else None))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
