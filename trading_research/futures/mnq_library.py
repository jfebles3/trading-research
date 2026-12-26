"""Local research index and reproducible Markdown summaries. Journals own the evidence."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit

from . import archive_reports, history

ROOT = Path(__file__).resolve().parents[2] / "vault/Trading Research/09 - MNQ Research"
FINDINGS = "06 - Experiment Findings"
INBOX = "07 - Research Opportunities"
_LOCK = Lock()
_STOP = set("the a to and of for when after if it this from with before mnq futures source rules on or".split())


def _terms(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - _STOP


def search(query, root=ROOT, limit=5):
    """Only read the dedicated library. No development logs, personal notes or raw prices."""
    words = _terms(query)
    matches = []
    for path in root.glob("*/*.md"):
        if not path.resolve().is_relative_to(root.resolve()) or path.stem.startswith("Scout sources"):
            continue
        heading, best = path.stem, None
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("#"):
                heading = line.strip("# ")
                continue
            if len(line) < 25 or line.startswith(("<!--", "[[", "| ---")):
                continue
            line = re.sub(r"\[([^]]+)\]\(https?://[^)]+\)", r"\1", line)
            score = len(words & _terms(line)) + 2 * len(words & _terms(heading + " " + path.stem))
            if score and (not best or score > best[0]):
                best = (score, dict(title=path.stem, section=heading, excerpt=line[:400]))
        if best:
            matches.append(best)
    matches.sort(key=lambda row: (-row[0], row[1]["title"]))
    return [item for _, item in matches[:limit]]


def lookup(query):
    if not 1 <= len(query.strip()) <= 160:
        raise ValueError("Search with 1 to 160 characters.")
    return dict(routing=False, matches=search(query))


def _publish(root, folder, name, body):
    # Respect handwritten edits and atomically replace only our own unchanged output.
    path = root / folder / (name + ".md")
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("Invalid library path")
    def signed(text):
        return "<!-- scout-generated " + sha256(text.encode()).hexdigest() + " -->"
    body = body.strip() + "\n"
    if path.exists():
        header, _, old = path.read_text(encoding="utf8").partition("\n")
        if header != signed(old):
            raise ValueError(f"Edited generated note preserved. Resolve changes in {name}.")
        if old == body:
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as tmp:
        tmp.write(signed(body) + "\n" + body)
    Path(tmp.name).replace(path)


def _archive(run, directory):
    failed = Counter()
    rows = []
    for grade in run["grades"]:
        report = archive_reports.report(run["run_id"], grade["key"], directory)
        if report["key"] != grade["key"] or not report["checks"]:
            raise ValueError("Incomplete archived checks")
        misses = [check["name"] for check in report["checks"] if not check["passed"]]
        failed.update(misses)
        verdict = "Qualified in development" if grade["passed"] else "Rejected"
        rows.extend([f"## {grade['name']} · {grade['key']}", "", grade["rule"], "",
                     f"{verdict}. Target {grade['reward']}R. Recorded trades {report['trades']:,}. "
                     f"Net after costs ${report['net']/100:,.2f}. Stressed net ${report['stressed']/100:,.2f}.", "",
                     *[f"- {c['name']} — {c['detail']}" for c in report["checks"] if not c["passed"]], ""])
    return "\n".join([f"# MNQ archived results {run['run_id'][:12]}", "", "[[../MNQ Research Library]]", "",
        "Evidence class • Historical development results. Generated from the frozen reports in Report. "
        "The original checks determine rejection. Rejection of one specification leaves other formulations unproven.",
        "", f"Run `{run['run_id']}`. {sum(g['passed'] for g in run['grades'])} of {len(run['grades'])} passed. "
        "NQ development bars with simulated MNQ costs. No protected observations or live trades.", "",
        "## Failed checks across ideas", "", *[f"- {k} — {v}" for k, v in failed.most_common()], "", *rows])


def public_url(url):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == "https" and parsed.hostname in {"arxiv.org", "www.reddit.com", "reddit.com",
                "github.com", "www.tradingview.com", "youtu.be"} and parsed.netloc == parsed.hostname
                and re.fullmatch(r"/[a-zA-Z0-9_./%~-]+", parsed.path)):
            return "https://" + parsed.hostname + parsed.path
    except ValueError:
        pass
    return ""


def _plain(value):
    return re.sub(r"[^\w .,!?+%/-]", " ", value or "")[:180].strip()


def conflicts(rows):
    """Compare like entry conditions only. This flags disagreements for inspection."""
    seen, flags = {}, []
    for row in rows:
        if not row["card"] or row["parent"] is not None or row["status"] in ("duplicate", "rejected"):
            continue
        item = json.loads(row["card"])
        key = tuple(sorted((r["field"], r["operator"], r["value"], r["unit"], r["timeframe"])
                           for r in item["entry"]["conditions"]))
        previous, number = seen.setdefault(key, (item, row["id"]))
        if {previous["entry"]["side"], item["entry"]["side"]} == {"long", "short"}:
            flags.append(f"Sources {number} and {row['id']} take opposite sides under the same entry conditions.")
        elif previous["stop"] != item["stop"] or previous["exit"] != item["exit"]:
            flags.append(f"Sources {number} and {row['id']} specify different exits for the same signal.")
    return flags


def _journal(root, db):
    rows = db.execute("SELECT i.*,s.provider,s.digest,s.related,s.review FROM items i "
                      "LEFT JOIN source_notes s ON i.id=s.item_id ORDER BY i.id").fetchall()
    flags = conflicts(rows)
    papers = ["# Scout sources and disagreements", "", "[[../MNQ Research Library]]", "",
              "Unverified leads from public discovery. A fingerprint identifies the fetched text. "
              "An exact quotation check confirms wording only. Verify meaning and applicability independently. "
              "User imports stay in the local journal.", "", "## Potential conflicts", "",
              *["- " + f for f in flags[-50:]], "", "## Latest public leads", ""]
    results = ["# MNQ Scout screening outcomes", "", "[[../MNQ Research Library]]", "",
               "Preliminary development screens. No result grants qualification or live access. "
               "Open the local journal for the full protocol and source. AI variations count separately.", ""]
    unique = set()
    for row in reversed(rows):
        link = public_url(row["url"]) if row["provider"] else ""
        if row["result"]:
            r = json.loads(row["result"])
            results.extend([f"## Trial {row['id']} · {row['trial_night']}", "",
                f"{'Local variation' if row['parent'] else 'Source rule'} · {row['status']} · "
                f"{r['trades']} trades · net ${r['net_cents']/100:,.2f} · simulated annual prop net ${r['payout_cents']/100:,.2f}.",
                "", _plain(r["reason"]), "", link, ""])
        if not link or link in unique or len(unique) >= 100:
            continue
        unique.add(link)
        papers.extend([f"### Lead {row['id']} · {row['night']}", "",
                       f"[{_plain(row['title'])}]({link}) · {row['status']} · source digest `{row['digest'][:16]}`", ""])
        if row["related"]:
            papers.extend(["Related notes — " + ", ".join(_plain(t) for t in json.loads(row["related"])), ""])
        if row["review"]:
            review = json.loads(row["review"])
            papers.extend(["Local AI review, unverified — " + _plain(review["concern"]), ""])
    _publish(root, INBOX, "Scout sources and disagreements", "\n".join(papers))
    _publish(root, FINDINGS, "MNQ Scout screening outcomes", "\n".join(results))
    return flags


def sync(directory=history.DIRECTORY, *, root=None, db=None):
    if root is None:
        if Path(directory).resolve() != history.DIRECTORY.resolve() or not ROOT.is_dir():
            return []
        root = ROOT
    with _LOCK:
        if db is not None:
            return _journal(root, db)
        for run in archive_reports.list_runs(directory):
            if run["available"] and re.fullmatch("[a-f0-9]{64}", run["run_id"]):
                name = "MNQ archived results " + run["run_id"][:12]
                if not (root / FINDINGS / (name + ".md")).exists():
                    _publish(root, FINDINGS, name, _archive(run, directory))
    return []
