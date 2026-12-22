"""Command-line provider boundary. No subscription, order or credential routes in HTTP."""
import argparse
from contextlib import closing
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3

from . import databento_feed as feed, development as dev, history, ideas, loop, study
from .contracts import contract
from .strategies import signals, volatility_regime
from .execution import exercise

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "logs/futures/synthetic/execution.sqlite3"


def credential(name):
    """Load only this setting, without mutating the process or logging a key."""
    if name in os.environ:
        return os.environ[name].strip()
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip().strip("\"'")
    return ""


def readiness():
    # Local-only status. Never import SDKs, authenticate, or reveal identifiers.
    return dict(routing=False, databento_installed=importlib.util.find_spec("databento") is not None,
                key_present=bool(credential("DATABENTO_API_KEY")),
                broker_installed=importlib.util.find_spec("ib_async") is not None,
                broker_configured=bool(credential("IBKR_PAPER_ACCOUNT")),
                development=dev.inventory(dev.DB), archive=history.inventory(history.DIRECTORY),
                loop=loop.status(history.DIRECTORY))


def rehearsal():
    snapshot = exercise(EXAMPLE)
    return dict(synthetic=True, routing=False, fills=snapshot["filled_count"],
                open_positions=len(snapshot["positions"]), unknown=snapshot["unknown_count"],
                unprotected=snapshot["unprotected_count"], halted=snapshot["kill_switch"])


def paper_check(ib, account, *, port=7497, flags=None):
    """Audit open paper positions and orders only. Keep identifying data local."""
    if not re.fullmatch(r"DU[0-9]+", account) or port not in (7497, 4002):
        raise ValueError("Expected an explicitly configured IBKR paper account and paper port")
    try:
        ib.connect("127.0.0.1", port, clientId=74, readonly=True, timeout=6,
                   raiseSyncErrors=True, **({"fetchFields": flags} if flags is not None else {}))
        if list(ib.managedAccounts()) != [account]:
            raise ValueError("Expected exactly the configured paper account")
        positions = ib.reqPositions()
        orders = ib.reqAllOpenOrders()
        if not ib.isConnected():
            raise ValueError("Paper connection dropped during reconciliation")
        if any(p.account != account for p in positions) or any(t.order.account != account for t in orders):
            raise ValueError("Mixed or unidentified account snapshot")
        def relevant(c):
            return c.secType == "FUT" and (c.symbol in ("MNQ", "MGC") or
                                           c.tradingClass in ("MNQ", "MGC"))
        count = sum(1 for p in positions if p.position and relevant(p.contract))
        pending = sum(1 for trade in orders if relevant(trade.contract))
        return dict(read_only=True, routing=False, open_positions=count, open_orders=pending,
                    review_required=bool(count or pending))
    finally:
        ib.disconnect()


def inspect_stream(client, symbol, raw_symbol, count, *, idea=None, now=None):
    """Observe completed minutes and optional close signals. Never creates an order."""
    if type(count) is not int or not 1 <= count <= 1440:
        raise ValueError("Expected 1 to 1440 completed minutes")
    bars = []
    with closing(feed.live_bars(client, symbol, raw_symbol=raw_symbol, now=now)) as stream:
        for bar in stream:
            bars.append(bar)
            yield dict(root=contract(symbol).root, at=bar.at.isoformat(), regime=volatility_regime(bars, len(bars)-1),
                       signal=signals(idea, bars)[-1] if idea else None, routing=False)
            if len(bars) == count:
                return


def provider(live=False):
    key = credential("DATABENTO_API_KEY")
    if not key:
        raise ValueError("Databento key is missing")
    import databento
    return (databento.Live if live else databento.Historical)(key=key)


def command(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    sub.add_parser("status")
    sub.add_parser("exercise")
    register = sub.add_parser("register")
    register.add_argument("plan", type=Path)
    for action in ("estimate", "import-csv", "download", "study"):
        cmd = sub.add_parser(action)
        cmd.add_argument("root", choices=["MNQ", "MGC"])
        if action != "study":
            cmd.add_argument("session", type=int)
        if action == "import-csv":
            cmd.add_argument("csv", type=Path)
        if action == "download":
            cmd.add_argument("--max-usd", required=True, type=Decimal)
            cmd.add_argument("--confirm-billable", action="store_true", required=True)
        if action == "study":
            cmd.add_argument("--confirm-development", action="store_true", required=True)
            cmd.add_argument("--proposals", type=Path)
    for action in ("history-quote", "history-download", "history-study", "idea-prompt"):
        cmd = sub.add_parser(action)
        cmd.add_argument("root", choices=list(history.SOURCES))
        if action == "history-download":
            cmd.add_argument("--max-usd", required=True, type=Decimal)
            cmd.add_argument("--confirm-billable", action="store_true", required=True)
            cmd.add_argument("--retry-pending", action="store_true")
        if action == "history-study":
            cmd.add_argument("--confirm-development", action="store_true", required=True)
            cmd.add_argument("--proposals", type=Path)
    live = sub.add_parser("observe")
    live.add_argument("symbol")
    live.add_argument("raw_symbol")
    live.add_argument("--minutes", required=True, type=int)
    live.add_argument("--idea", type=Path)
    live.add_argument("--confirm-entitlement", action="store_true", required=True)
    paper = sub.add_parser("paper-check")
    paper.add_argument("--port", choices=[7497, 4002], type=int, default=7497)
    args = parser.parse_args(argv)
    if args.action == "status":
        return readiness()
    if args.action == "exercise":
        return exercise(EXAMPLE)
    if args.action == "paper-check":
        from ib_async import IB, StartupFetch
        return paper_check(IB(), credential("IBKR_PAPER_ACCOUNT"), port=args.port,
                           flags=StartupFetch.POSITIONS)
    if args.action == "observe":
        feed._raw_symbol(args.symbol, args.raw_symbol)
        idea = json.loads(args.idea.read_text(encoding="utf8")) if args.idea else None
        if idea is not None:
            signals(idea, [])
        for event in inspect_stream(provider(live=True), args.symbol, args.raw_symbol, args.minutes, idea=idea):
            print(json.dumps(event), flush=True)
        return dict(done=True, routing=False)
    if args.action == "idea-prompt":
        return dict(prompt=ideas.prompt(study.tested(args.root, history.DIRECTORY)))
    if args.action == "history-study":
        report = study.run(args.root, proposals=args.proposals.read_text(encoding="utf8") if args.proposals else None)
        return {k: report[k] for k in ("id", "root", "verdict", "reasons", "winner", "attempted", "days", "unseen", "routing")}
    if args.action == "history-quote":
        plan = history.quote(provider(), args.root)
        return dict(total_usd=str(plan["total"]), chunks=len(plan["chunks"]), pending=plan["pending"], submitted=False)
    if args.action == "history-download":
        plan = history.download(provider(), args.root, max_cost=args.max_usd, retry_pending=args.retry_pending)
        return dict(estimate_usd=str(plan["total"]), chunks=len(plan["chunks"]), submitted=True)
    if args.action == "register":
        return dev.register(dev.DB, json.loads(args.plan.read_text(encoding="utf-8-sig")))
    if args.action == "study":
        proposals = json.loads(args.proposals.read_text(encoding="utf8")) if args.proposals else None
        report = dev.study(dev.DB, args.root, proposals=proposals)
        return {k: report[k] for k in ("root", "origin", "registration", "trials", "verdict", "reasons", "routing")}
    if args.action == "import-csv":
        return dev.collect(dev.DB, args.root, args.session, csv=args.csv.read_bytes())
    return dev.collect(dev.DB, args.root, args.session, client=provider(), max_cost=getattr(args, "max_usd", None))


def main():
    try:
        print(json.dumps(command(), allow_nan=False, indent=2))
    except sqlite3.IntegrityError:
        raise SystemExit("Already recorded or pending. Review local evidence before retrying.") from None
    except (ValueError, PermissionError):
        # Avoid echoing vendor exceptions, private input rows or account identifiers.
        raise SystemExit("Request rejected. Check settings, permissions, input and the local journal.") from None
    except Exception:
        raise SystemExit("Connection or local data unavailable. No automatic retry.") from None


if __name__ == "__main__":
    main()
