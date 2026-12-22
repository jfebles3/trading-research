# Offline XAU/USD research

Run from the **paper-trading-agent repository root** with Python 3.11 or later.
The Python standard library is sufficient. No desktop installation, credentials,
market feed, network, live mode or order routing is used. Open the HTML locally
in a current browser with JavaScript enabled. Select a scenario and hover over
either chart. Each command needs a fresh output path to protect older reports.

## Install and verify

Windows PowerShell, with the Python launcher installed

```powershell
py -3.11 -m venv .gold-env
.\.gold-env\Scripts\python.exe -m unittest tests.test_xauusd -v
.\.gold-env\Scripts\python.exe -m trading_research.xauusd --demo --out logs/demo
Start-Process logs/demo/report.html
```

macOS and Linux, with python3 pointing to Python 3.11+

```sh
python3 -m venv .gold-env
source .gold-env/bin/activate
python -m unittest tests.test_xauusd -v
python -m trading_research.xauusd --demo --out logs/demo
# macOS
open logs/demo/report.html
# Linux
xdg-open logs/demo/report.html
```

An existing Python 3.11+ interpreter also works directly. Optional report logic
test with Node 18+ and no npm packages

```sh
node tests/xauusd_report.mjs logs/demo/report.html
```

The deterministic demo includes mirrored long and short paths, gaps and losses.
All demo results are synthetic mechanics checks. They provide no evidence of
profitability. Do not append generated bars to historical data.

## Historical evaluation

Supply your own five-minute XAU/USD midpoint OHLC CSV in USD per troy ounce.
Copy the header from [template.csv](template.csv). Use ISO 8601 UTC bar opens
such as `2025-01-02T08:05:00Z` or an explicit +00:00 offset. Each row must be
unique, chronological, finite, positive and on the five-minute grid. At least
five rows are needed for splitting, and much longer history for useful signals.
Extra columns are ignored for prices. A `source` value of `SYNTHETIC` labels
the report, but only an exact match to the built-in demo's normalized timestamps
and OHLC values qualifies for the synthetic final. All other finals are disabled,
including local CSV files, cache exports and files with edited synthetic labels
whose candle content differs from the demo. Genuine data qualification, cost
calibration and approval remain outstanding. Do not substitute futures, ETF,
bid-only or equity bars.

For an authorized development input, use
`python -m trading_research.xauusd --csv XAUUSD_M5.csv --out logs/gold-dev`.
To override defaults add `--settings gold.json` with a JSON object such as
`{"tick":0.01,"width":2,"retrace":0.5,"spread":0.25}` and a new output path.
The Gold Desk links a matching cache version to its report by file hash.
Choose the report under Candles for its saved split and pivot width.
Non-synthetic candle charts omit the final 20% of each version. This per-version
cutoff cannot guarantee unseen dates across revisions or appended files.

To exercise the one-time claim on the generated example only, use fresh
output directories and initialize the separate synthetic store just once.

```sh
python -m trading_research.xauusd.claim init --synthetic
python -m trading_research.xauusd --csv logs/demo/SYNTHETIC.csv --out logs/gold-dev-demo
python -m trading_research.xauusd --csv logs/demo/SYNTHETIC.csv --final logs/gold-dev-demo/config.json --out logs/gold-final-demo
```

Development freezes the illustrative-cost baseline at the configured primary
target as the sole final variant. The frozen replay checks file hash, code,
settings, splits and variant definitions, then claims the last window before
simulation. It repeats development and validation and runs one test scenario.
Missing or unreadable claim stores block replay. Overlap with a previous claim,
including the warmup range, is refused even after interruption or renaming.
Keep the claim database intact. The generated `--demo` is exempt and shows
all scenarios for illustration.

Row boundaries are floor(60% N) and floor(80% N). Development validates and
hashes the whole file but computes indicators and results only through validation.
The demo displays all three splits immediately. Each split starts with fresh
cash and no position or setup. Previous bars may inform indicators and the prior
close of a cross. Trades are forced out at the last available close of each split.
No automatic optimization or variant selection is performed.

## Source and assumptions

The supplied TradingNoir reel description identifies four-hour trend, liquidity
and gaps, a five-minute break, retracement and second break, plus an unspecified
AI/GEX timing step. Its win-rate and losing-month claims are unverified. The
following choices implement the supplied research defaults independently of those
claims. AI and GEX are disabled. Future work needs the options instrument and
its relationship to spot, timestamped chains and open interest, publication
delays, exposure formula and dealer sign convention, model inputs, training
cutoffs, decision thresholds and executable timing.

* Each four-hour UTC bucket needs 48 consecutive bars and is published at its
  close. Missing intervals include market closures. No bars are invented. A
  discontinuity resets five-minute pivots and setups. Four-hour windows need
  consecutive complete bars for each pivot or gap. Previously confirmed four-hour
  levels and active gaps persist until superseded or observed filled. Existing
  positions face the next observed open. Unseen price paths remain unknown.
* Strict highs and lows require `width` bars on each side (2). Four-hour bias at
  a close uses the two most recent confirmed highs and lows. Both rising means
  long, both falling means short, otherwise flat. Prior confirmed levels proxy
  liquidity. The chart shows the latest confirmed high and low at break one.
  A three-bar upside gap lies between the first high and third low. Downside
  reverses this. Later midpoint lows/highs reaching the far edge fill a gap.
  The filter requires a same-side gap already active before the pullback and
  still unfilled at its close. Edge contact counts as overlap.
* A close crosses a previously confirmed five-minute high from at or below it.
  Freeze the latest confirmed low as origin, below the break level. Reject
  origin touches, including on the break bar. Track the highest high. On a
  later bar a low retracing at least `retrace` (0.5) of the prior move freezes
  the prior high. Discard simultaneous extensions, failed gap filters and bias
  changes. A still later close must cross that high by `expiry` (24) bars
  after break one. Track the minimum from pullback through confirmation.
  Shorts mirror all comparisons. One setup or position at a time. A reset
  requires another cross. Fill only at the immediately consecutive open.
* Set the stop beyond the pullback extreme by `buffer_ticks` (1) times `tick`
  (0.01 USD/oz). Reject opens touching origin, executable prices already through
  the stop, nonpositive prices and invalid distances. Each split starts at
  `cash` USD 10,000. Fractional ounces equal `risk` USD 100 divided by gross
  executable entry-to-stop distance. Halt new entries below planned risk.
  Targets use actual entry plus or minus that distance times `target` (2.5)
  or `comparison` (5). No lot or target rounding, leverage limits or compounding.
* All eight combinations of baseline/gap, both targets and illustrative/zero
  costs run separately. Illustrative defaults in USD per ounce are full
  `spread` 0.20, adverse `slip` 0.03 per market fill and `fee` 0.02 per side.
  These are assumptions, not broker quotes. Bid/ask are midpoint minus/plus
  half spread. Buy at ask and sell at bid, applying slippage to market entries,
  stops and forced exits. Stops and targets are executable price levels. Limit
  targets fill at target without improvement or slippage. Opening crossings
  take priority. Otherwise both exits touched means stop first and flagged,
  including entry bars. Stop gaps fill at the worse open plus adverse slippage.
  No financing, variable spread, latency, margin calls, taxes or partial fills.
* Net R divides realized P&L after both commissions by planned gross risk
  without clipping. At zero cost entry 3000 and stop 2998 give 50 oz, target
  3005 and +250 USD, or -150 USD at a 2997 stop gap. Equity and percentage
  drawdown use closed trades only. Monthly P&L uses exit bar UTC month.
  Wins and losses use strict net signs. Flat trades count in total and reset
  a losing streak. Profit factor divides total net wins by absolute net losses.
  Undefined ratios are blank in CSV and shown as a dash in HTML.

## Files

* `market.py` validates, aggregates, detects pivots and gaps and builds the demo.
  `engine.py` implements settings, signals, sizing and simulation.
  `__main__.py` freezes settings and orchestrates runs. `__init__.py` marks the package.
* `report.py` and `report.html` generate the offline report. Tests live in
  `tests/test_xauusd.py` and `tests/xauusd_report.mjs` at repository root.
* Each run writes `config.json`, `report.html`, `metrics.csv`, `monthly.csv`,
  `trades.csv`, `missing.csv`, `pivots.csv` and `gaps.csv`. The demo also
  writes `SYNTHETIC.csv`. Side +1 means long or bullish, -1 short or bearish.
  Trade timestamps identify bar opens. Breaks are known at bar close. Intrabar
  fills have no finer timestamp. Pivot confirmations and gap events use close times.
  Empty event files retain their column headings.
