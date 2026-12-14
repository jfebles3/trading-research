# Trading Research

Personal Python project for comparing systematic trading strategies on the same data and budget. The current app runs local simulations. It needs no brokerage login, AI subscription or API key.

## Start on Windows

Install Python 3.11 or later and double-click [start.bat](start.bat). The first run creates a virtual environment, installs dependencies and opens a desktop dashboard. Close the window to stop the server.

For a browser window instead, run these commands from the project root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1
```

## Run a comparison

1. Open **Archived study** to explore the original results without downloading prices.
2. In **Daily comparison**, choose the original watchlist or the separate sector ETF group and a risk profile.
3. Upload a daily CSV you have permission to use, or select saved local snapshots when available. Each group needs all the symbols listed, including SPY. Extra symbols are ignored.
4. Select **Compare strategies**. Each rule starts with its own balance. The chart includes SPY, an equal starting basket and cash. Check the order log for skipped trades.
5. Reopen a comparison under **Saved runs**. Changes to settings apply only to subsequent runs.

### Daily CSV

```csv
date,symbol,open,high,low,close,volume
2024-01-02,SPY,470,473,469,472,1000000
```

Use split-adjusted prices, one row per symbol per session and a common calendar. The default rules require at least 202 sessions including warm-up. Optional columns are `dividend` (cash per adjusted share) and `lot` (adjusted units per historical share). Defaults are zero and one respectively. Keep the source data locally for reproducibility.

**Intraday CSV** retains the exploratory opening-range replay. Supply five-minute bar start times in New York time from 09:30 through 11:00 inclusive. It is separate from daily comparisons and does not apply daily drawdown profiles.

## Configuration

Edit [config.toml](config.toml) and rerun the study. Default daily settings include $5,000 per strategy, 5 basis points per fill, whole shares, a 10% entry cap per symbol and three fills per session. The rules are long-only. SPY serves as a benchmark.

The daily loss check blocks new entries when the opening value falls 2% from the previous close. Drawdown profiles compare opening and closing values with peak closing equity including the starting balance. A pause blocks new entries for the remainder of that replay. Exit signals still run. These checks cannot guarantee a maximum loss.

Each comparison saves settings, data and engine fingerprints, equity curves, metrics and an order log under `logs/runs/`. Keep account details, private data and local results out of Git. No automatic data downloader is included.

## Code layout

| Path | Responsibility |
| --- | --- |
| [dashboard.py](dashboard.py) and [app.py](app.py) | Streamlit entry point and desktop launcher |
| [trading_research/data.py](trading_research/data.py) | Local historical snapshot reader |
| [strategies](trading_research/strategies/) | Daily rules and indicators |
| [backtest](trading_research/backtest/) | Simulation, comparison, metrics and run storage |
| [dashboard](trading_research/dashboard/) | Report presentation and archive viewer |
| [paper](trading_research/paper/) | Isolated Alpaca paper adapter, limits and order reconciliation |
| [ai](trading_research/ai/) | Experimental model adapters, disconnected from the app |
| [tests](tests/) | Offline tests with simulated brokers and models |

Run `python -m unittest -q` in the project environment. To reproduce the [original audit](docs/archive/AUDIT.md) with the original snapshots already in `logs/history/`, run `python -m trading_research.backtest.audit_run`. Results go to `logs/audit/`. The archived plan stays fixed when current settings change.

## Scope

The dashboard does not submit orders. The old coaching interface, manual tickets and standalone submission command have been retired. The paper and AI modules remain available for development. See the [research plan](docs/roadmap.md) for the next stages.

Historical results are exploratory. The current watchlist was selected with hindsight, opening prices approximate fills, and changing the rules after seeing results introduces selection bias.
