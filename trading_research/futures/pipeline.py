"""Synthetic-only research and forward simulation. No broker or provider imports."""
from dataclasses import asdict
from statistics import mean

from .contracts import contract
from .discovery import (CALIBRATION, DEVELOPMENT, FINAL, FORWARD, ROOTS,
                        catalogue, forward_sample, learn, regime, session, targets)
from .risk import run_session
from . import strategies
from .validation import validate
from .workspace import COSTS, STARTING

TRADE_CAP = 10_000
DAILY_CAP = 20_000
DRAWDOWN_CAP = 50_000
WEEKLY_CAP = 30_000
BOOK_CAPITAL = STARTING // len(ROOTS)
FINAL_START = CALIBRATION + DEVELOPMENT
FORWARD_START = FINAL_START + FINAL
IDEAS = catalogue()
IDEA_BUDGET = 12


def manifest():
    return dict(synthetic=True, routing=False, version=2, candidates=[asdict(i) for i in IDEAS.values()],
                proposal_budget=IDEA_BUDGET, stop_neighbors=[-1, 1],
                windows=[CALIBRATION, DEVELOPMENT, FINAL, FORWARD], capital_cents=STARTING,
                trade_cap_cents=TRADE_CAP, daily_cap_cents=DAILY_CAP, weekly_cap_cents=WEEKLY_CAP,
                drawdown_cap_cents=DRAWDOWN_CAP, costs=COSTS.copy(), paths=1000, seed=41,
                train=30, test=10, purge=1, minimum_trades=20, min_efficiency=0.5, min_dsr=0.95)


def trade(sample, idea, model, *, capital=BOOK_CAPITAL, risk=TRADE_CAP, baseline=False, costs=None):
    bars = sample.bars
    if isinstance(idea, dict):
        signals = strategies.signals(idea, bars)
        stop, reward, mode = idea["stop_ticks"], idea["reward_r"], idea["mode"]
        regime_name = strategies.volatility_regime(bars, next((i for i, x in enumerate(signals) if x), 0))
    else:
        signals = targets(idea, bars, model)
        stop, reward, mode = idea.stop, idea.reward, idea.mode
        regime_name = regime(bars, idea.minutes)
    if baseline:
        signals = [int(i >= 5) for i in range(len(bars))]
    result = run_session(bars, signals, stop_ticks=stop, reward_r=reward,
                         mode=mode, capital_cents=capital, risk_cents=risk, **(COSTS if costs is None else costs))
    return dict(date=bars[0].at.date().isoformat(), symbol=bars[0].symbol,
                regime=regime_name, digest=sample.provenance["sha256"], **result)


def summarize(daily):
    peak = total = drawdown = 0
    for value in daily:
        total += value
        peak = max(peak, total)
        drawdown = max(drawdown, peak - total)
    return dict(net_cents=total, drawdown_cents=drawdown)


def neighbors(winner, series, ideas):
    def params(idea):
        return {k: v for k, v in idea.items() if k != "name"} if isinstance(idea, dict) else asdict(idea)
    chosen = params(ideas[winner])
    return [dict(name=name, net_cents=sum(values)) for name, values in series.items()
            if type(ideas[name]) is type(ideas[winner]) and
            sum(chosen[k] != v for k, v in params(ideas[name]).items()) == 1]


def generate(calibration, proposals=None):
    """Only calibration data may shape this catalogue. Names cannot replace original rules."""
    generated = {}
    for idea in strategies.propose(calibration, proposals=proposals, budget=IDEA_BUDGET):
        for delta in (0, -1, 1):
            rule = dict(idea, stop_ticks=idea["stop_ticks"] + delta)
            if not 1 <= rule["stop_ticks"] <= 100:
                continue
            name = (f'{rule["family"]} · {rule["regime"]} · L{rule["lookback"]} '
                    f'T{rule["threshold_ticks"]} · {rule["stop_ticks"]}t · {rule["mode"]} · {rule["reward_r"]:g}R')
            generated[name] = dict(rule, name=name)
    return generated


def selected(market):
    name = market["winner"]
    return IDEAS[name] if name in IDEAS else market["generated"][name]


def failures(stats, sensitivity, count, stressed):
    checks = [
        (all(f["is_sharpe"] is not None and f["oos_sharpe"] is not None for f in stats["folds"]),
         "One or more test windows lack a usable Sharpe ratio"),
        (count >= 20, "Fewer than 20 unseen trades"),
        (sum(stats["oos"]) > 0, "Unseen results did not beat cash"),
        (stressed > 0, "Higher slippage erased the gain"),
        (sum(p["net_cents"] > 0 for p in sensitivity) * 2 > len(sensitivity),
         "Most nearby settings did not make money"),
        (stats["efficiency"] is not None and stats["efficiency"] >= 0.5, "Low or missing walk-forward efficiency"),
        (stats["dsr"] is not None and stats["dsr"] >= 0.95, "Low or missing deflated Sharpe probability"),
        (all(stats[method]["p95_drawdown_cents"] < DRAWDOWN_CAP for method in ("shuffle", "bootstrap")),
         "Simulated drawdown reached the limit"),
    ]
    return [message for passed, message in checks if not passed]


def research(root, batch, check):
    calibration = [session(root, i, batch) for i in range(CALIBRATION)]
    samples = [session(root, i, batch) for i in range(CALIBRATION, FINAL_START)]
    return evaluate(root, calibration, samples, check, costs=COSTS)


def evaluate(root, calibration, samples, check, *, costs, proposals=None):
    if len(calibration) != CALIBRATION or len(samples) != DEVELOPMENT:
        raise ValueError("Unexpected training or development length")
    previous = None
    for sample in [*calibration, *samples]:
        if (not sample.accepted or not sample.bars or contract(sample.bars[0].symbol).root != root
                or len(sample.bars) < 8 or (previous and sample.bars[0].at <= previous)):
            raise ValueError("Unqualified, mixed or overlapping sessions")
        previous = sample.bars[-1].at
    model = learn(calibration)
    generated = generate(calibration, proposals)
    ideas = {**IDEAS, **generated}
    series = {}
    for name, idea in ideas.items():
        check()
        series[name] = [trade(sample, idea, model, costs=costs)["net_cents"] for sample in samples]
    stats = validate(series)
    sensitivity = neighbors(stats["winner"], series, ideas)
    unseen, stressed, baseline = [], [], []
    for fold in stats["folds"]:
        strategy = ideas[fold["chosen"]]
        for sample in samples[fold["test_start"]:fold["test_end"] + 1]:
            unseen.append(trade(sample, strategy, model, costs=costs))
            # Reprice exactly the same fills so worse costs cannot change exits or size.
            row = unseen[-1]
            tick = contract(row["symbol"]).tick_cents
            stressed.append(row["net_cents"] - tick * sum(abs(f["quantity"]) for f in row["fills"]))
            baseline.append(trade(sample, IDEAS["Breakout · 5m · 10t · fixed · 2R"], model,
                                  baseline=True, costs=costs)["net_cents"])
    if [row["net_cents"] for row in unseen] != stats["oos"]:
        raise ValueError("Walk-forward replay does not reconcile")
    executed = [row for row in unseen if row["fills"]]
    reasons = failures(stats, sensitivity, len(executed), sum(stressed))
    return dict(root=root, trials=len(series), model=model, generated=generated, series=series, sensitivity=sensitivity,
                sources=[s.provenance for s in calibration + samples], stress_cents=sum(stressed),
                control_cents=0, baseline_cents=sum(baseline), unseen=unseen, trades=len(executed),
                expectancy_cents=mean(r["net_cents"] for r in executed) if executed else None,
                turnover=sum(abs(f["quantity"]) for r in executed for f in r["fills"]),
                final_cents=None, final=[], forward=[], reasons=reasons, verdict="Rejected" if reasons else "Frozen",
                status="Blocked" if reasons else "Awaiting synthetic final", **summarize(stats["oos"]), **stats)


def final_exam(market, batch):
    if market["reasons"] or market["verdict"] != "Frozen":
        raise ValueError("Final requires an eligible frozen strategy")
    return [trade(session(market["root"], i, batch), selected(market), market["model"])
            for i in range(FINAL_START, FORWARD_START)]


def reconcile(row, capital, allowance):
    """Independent signed cash-flow check. Reject a missing exit or mismatched ledger."""
    fills = row["fills"]
    if len(fills) not in (0, 2) or not 0 <= row["risk_cents"] <= allowance:
        raise ValueError("Invalid trade count or risk")
    if fills and not row["risk_cents"]:
        raise ValueError("Missing protective risk")
    tick = contract(row["symbol"]).tick_cents
    cash = capital
    for i, fill in enumerate(fills):
        if fill["symbol"] != row["symbol"] or not fill["quantity"]:
            raise ValueError("Mismatched execution")
        cash -= fill["fee_cents"]
        if i:
            entry = fills[0]
            if entry["quantity"] != -fill["quantity"] or entry["at"] > fill["at"]:
                raise ValueError("Unresolved position")
            cash += (fill["price_ticks"] - entry["price_ticks"]) * entry["quantity"] * tick
        if cash != fill["balance_cents"]:
            raise ValueError("Unreconciled fill")
    if cash - capital != row["net_cents"]:
        raise ValueError("Unreconciled daily cash")


def forward_book(markets, batch, stage):
    """Replay one new session per step. Each market receives its own reserved cash."""
    active = [m for m in markets if m["verdict"] == "Passed synthetic final"]
    ledger = []
    paused = False
    for day in range(FORWARD):
        if not active or paused:
            break
        prior = [d["net_cents"] for d in ledger]
        weekly = sum(prior[day - day % 5:])
        equity = STARTING + sum(prior)
        peak = max([STARTING] + [d["balance_cents"] for d in ledger])
        remaining = min(DAILY_CAP, WEEKLY_CAP + min(0, weekly), DRAWDOWN_CAP - (peak - equity))
        if remaining <= 0:
            paused = True
            break
        # Split before either simultaneous outcome is known. Never reuse another book's margin.
        allowance = min(TRADE_CAP, remaining // len(active))
        if allowance < 1:
            paused = True
            break
        changes = {}
        for market in active[:]:
            root = market["root"]
            capital = BOOK_CAPITAL + sum(r["net_cents"] for r in market["forward"])
            def step():
                sample = forward_sample(root, FORWARD_START + day, batch)
                row = trade(sample, selected(market), market["model"], capital=capital, risk=allowance)
                reconcile(row, capital, allowance)
                return row
            row = stage(f"forward/{day}/{root}", step)
            if contract(row["symbol"]).root != root:
                raise ValueError("Wrong market in forward ledger")
            reconcile(row, capital, allowance)
            market["forward"].append(row)
            changes[root] = row["net_cents"]
            market["monitor"] = strategies.monitor(market["forward"])
            if market["monitor"]["paused"]:
                market["status"] = "Paused · " + ", ".join(market["monitor"]["reasons"]).replace("_", " ")
                active.remove(market)
        net = sum(changes.values())
        ledger.append(dict(day=day, net_cents=net, balance_cents=equity + net, changes=changes))
        paused = net <= -DAILY_CAP or weekly + net <= -WEEKLY_CAP or peak - equity - net >= DRAWDOWN_CAP
    for market in active:
        market["status"] = "Portfolio paused" if paused else "Synthetic simulation finished"
    return dict(ledger=ledger, paused=paused, **summarize([d["net_cents"] for d in ledger]))


def cycle(batch, stage, check):
    markets = [stage(f"development/{root}", lambda: research(root, batch, check)) for root in ROOTS]
    for market in markets:
        if market["reasons"]:
            continue
        final = stage("final/" + market["root"], lambda: final_exam(market, batch))
        market["final"] = final
        market["final_cents"] = sum(row["net_cents"] for row in final)
        if market["final_cents"] <= 0:
            market["reasons"].append("Synthetic final did not beat cash")
            market.update(verdict="Rejected", status="Blocked")
        else:
            market.update(verdict="Passed synthetic final", status="Ready for local simulation")
    portfolio = forward_book(markets, batch, stage)
    return dict(synthetic=True, routing=False, markets=markets, portfolio=portfolio)
