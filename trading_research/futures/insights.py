"""Read-only descriptive analysis of finished, saved futures lab reports."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from math import sqrt

from . import archive_reports, history, lab, probability


def _saved_reports(directory, run_id):
    return {key: json.loads(report) for key, report in
            lab._read(directory, "SELECT key,report FROM results WHERE plan=?", (run_id,))}


def _wilson(wins, n, z=1.959963984540054):
    if not n:
        return None, None
    p = wins / n
    d = 1 + z * z / n
    center = (p + z * z / (2 * n)) / d
    half = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n) / d
    return center - half, center + half


def _bucket(minute):
    try:
        minute = int(minute)
    except (TypeError, ValueError):
        return "unknown"
    return "morning" if minute <= 120 else "midday" if minute <= 240 else "afternoon"


def _calibration(report):
    return [{"predicted": float(row[0]), "observed": float(row[1]), "n": int(row[2])}
            for row in report.get("calibration", [])
            if isinstance(row, (list, tuple)) and len(row) == 3]


def summary(directory=history.DIRECTORY):
    """Summarize the current lab plan, or the last finished run until it has results. Never touches market data.

    Report logs are grouped by the saved entry minute and direction. Comparisons are
    descriptive and do not alter the lab's pre-existing grades.
    """
    status = lab.status(directory)
    status = archive_reports.last(directory, status) or status
    if not status.get("ready"):
        return {"ready": False, "state": status.get("state", "no data"), "run_id": None,
                "counts": {"ideas": 0, "reports": 0, "failures": 0}, "failure_tallies": [],
                "grades": [], "findings": [], "conditional_rates": [], "scores": {},
                "calibration": [], "routing": False}

    run_id = status.get("id")
    if status.get("state") != "finished":
        ideas = status.get("ideas", [])
        return {"ready": True, "state": status.get("state", "incomplete"), "run_id": run_id,
                "counts": {"ideas": len(ideas), "reports": int(status.get("done", 0)), "failures": 0},
                "failure_tallies": [], "grades": [], "findings": [], "conditional_rates": [],
                "scores": {}, "calibration": [], "routing": False}
    saved = _saved_reports(directory, run_id) if run_id else {}
    ideas = status.get("ideas", [])
    if set(saved) != {idea["key"] for idea in ideas}:
        return {"ready": True, "state": "incomplete", "run_id": run_id,
                "counts": {"ideas": len(ideas), "reports": len(saved), "failures": 0},
                "failure_tallies": [], "grades": [], "findings": [], "conditional_rates": [],
                "scores": {}, "calibration": [], "routing": False}
    groups = defaultdict(lambda: {"wins": 0, "n": 0, "net_cents": 0, "target": 0, "stop": 0, "other": 0})
    baselines = defaultdict(lambda: {"wins": 0, "n": 0, "net_cents": 0})
    failures = Counter()
    grades = []
    scores = {}
    calibration = []
    idea_names = {}
    positive_net = positive_stressed = 0
    positive_net_gate_failures = Counter()

    for idea in ideas:
        key = idea.get("key")
        idea_names[key] = idea.get("name", key)
        report = saved.get(key)
        if idea.get("checks") is not None:
            grades.append({"idea_key": key, "idea_name": idea_names[key],
                           "checks": [{"name": name, "passed": bool(value)}
                                      for name, value in zip(lab.CHECKS, idea["checks"])],
                           "passed": idea.get("passed")})
        if report is None:
            continue
        scores[key] = probability.score(report.get("log", []), _bucket)
        for check, passed in zip(lab.CHECKS, idea.get("checks", [])):
            if passed is False:
                failures[check] += 1
        if report.get("net", 0) > 0:
            positive_net += 1
            positive_net_gate_failures.update(name for name, passed in zip(lab.CHECKS, idea.get("checks", []))
                                               if passed is False)
        if report.get("stressed", 0) > 0:
            positive_stressed += 1
        bins = _calibration(report)
        if bins:
            calibration.append({"idea_key": key, "idea_name": idea_names[key], "bins": bins})
        for row in report.get("log", []):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            _, side, minute, _, net, reason = row[:6]
            try:
                net = int(net)
            except (TypeError, ValueError):
                continue
            side_label = "long" if side == 1 else "short" if side == -1 else str(side)
            tod = _bucket(minute)
            g = groups[(key, tod, side_label)]
            base = baselines[key]
            profitable = net > 0
            g["n"] += 1
            g["wins"] += int(profitable)
            g["net_cents"] += net
            base["n"] += 1
            base["wins"] += int(profitable)
            base["net_cents"] += net
            outcome = str(reason).lower()
            g["target" if outcome == "target" else "stop" if outcome == "stop" else "other"] += 1

    rates = []
    for (key, tod, side), g in sorted(groups.items()):
        base = baselines[key]
        low, high = _wilson(g["wins"], g["n"])
        target_low, target_high = _wilson(g["target"], g["n"])
        rates.append({"idea_key": key, "idea_name": idea_names[key], "time_of_day": tod, "side": side,
                      "n": g["n"], "wins": g["wins"], "rate": g["wins"] / g["n"],
                      "wilson_low": low, "wilson_high": high, "net_cents": g["net_cents"],
                      "expectancy_cents": g["net_cents"] / g["n"],
                      "baseline_rate": base["wins"] / base["n"] if base["n"] else None,
                      "baseline_expectancy_cents": base["net_cents"] / base["n"] if base["n"] else None,
                      "targets": g["target"], "stops": g["stop"], "other": g["other"],
                      "target_rate": g["target"] / g["n"], "target_low": target_low,
                      "target_high": target_high})

    failures_list = [{"reason": k, "count": v} for k, v in sorted(failures.items())]
    blockers = ", ".join(f"{name} ({count})" for name, count in positive_net_gate_failures.most_common())
    noun = "idea" if positive_net == 1 else "ideas"
    findings = [{"kind": "summary", "text": f"{positive_net} {noun} finished net positive. "
                f"{positive_stressed} stayed positive with one extra tick per fill."}]
    if blockers:
        findings.append({"kind": "blockers", "text": f"Profitable ideas still failed these checks — {blockers}."})
    if positive_net and all(i.get("family") == "retest" for i in ideas if saved[i["key"]]["net"] > 0):
        findings.append({"kind": "retests", "text": "Only previously tested finalists made money. "
                         "Their performance on reused dates is not independent confirmation."})
    if not any(i.get("passed") for i in ideas):
        findings.append({"kind": "next", "text": "Keep the final period locked. Review the failed checks "
                         "before proposing another test plan."})
    return {"ready": True, "state": "finished",
            "run_id": run_id, "counts": {"ideas": len(ideas), "reports": len(saved),
                                           "failures": sum(f["count"] for f in failures_list)},
            "failure_tallies": failures_list, "grades": grades, "findings": findings,
            "conditional_rates": rates, "scores": scores,
            "calibration": calibration, "routing": False}
