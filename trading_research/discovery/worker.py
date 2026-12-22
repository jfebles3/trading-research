"""Offline daily validator. The legacy journal note carries a versioned source tag."""
import json
import sys

from trading_research import config
from trading_research.backtest import skeptic
from trading_research.discovery import pipeline


def evaluate(cfg, job):
    source = job["origin"]
    if source not in pipeline.SOURCES:
        raise ValueError("Unknown proposal source.")
    note = pipeline.tag(source) + job["note"]
    return skeptic.check(cfg, job["name"], job["spec"], pipeline.group(cfg), note)


if __name__ == "__main__":
    print(json.dumps(evaluate(config.load(), json.load(sys.stdin))))
