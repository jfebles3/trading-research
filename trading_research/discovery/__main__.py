"""List experiments by default. Run only explicitly selected, bounded local batches."""
import argparse

from trading_research import config
from trading_research.backtest import skeptic
from trading_research.discovery import pipeline, quant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs="+", metavar="ID", help="Full signal IDs from the catalog")
    args = parser.parse_args()
    cfg = config.load()
    print("Daily equities /", pipeline.group(cfg))
    if not args.run:
        for item in quant.catalog(cfg, skeptic.history()):
            status = "known" if item["tested"] else "available"
            print(item["id"], item["name"], item["settings"], "settings", status)
        return
    try:
        jobs = quant.select(cfg, args.run)
    except ValueError as exc:
        parser.error(str(exc))
    pipeline.progress["results"] = []
    quant.batch(cfg, jobs, pipeline.STOP)
    for row in pipeline.progress["results"]:
        print(row["name"], row.get("verdict") or row["error"])
    if any("error" in row for row in pipeline.progress["results"]):
        raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit("Equity discovery retired in futures-only mode.")
