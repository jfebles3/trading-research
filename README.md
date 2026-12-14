# Trading Research

Personal Python project for comparing systematic trading strategies on the same data and budget. The current app runs local simulations. Cached prices and CSV imports work offline. Refreshing market data requires Alpaca data credentials.

## Start on Windows

Install Python 3.11 or later and double-click [start.bat](start.bat). The first run creates a virtual environment, installs dependencies and opens a desktop dashboard. Close the window to stop the server.

The desktop launcher serves the bundled React and TypeScript interface on loopback. TradingView Lightweight Charts runs locally using your simulation data. No Node installation is needed to run the checked-in build. To rebuild after editing the frontend, run `npm ci` and `npm run build` in `frontend/`. Styles, license notices and the HTML entry point live in `frontend/dist/` alongside the generated JavaScript.

For a browser window instead, run these commands from the project root and open http://127.0.0.1:8597.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m trading_research.dashboard.server 8597
```

The original Streamlit dashboard remains available with `python -m streamlit run dashboard.py --server.address 127.0.0.1` in the project environment.

## Run a comparison

1. Use **Backtesting ? Refresh Alpaca data** to download the latest completed sessions, or bring a CSV from another permitted source.
2. In **Backtesting**, choose a group from `[groups]` in [config.toml](config.toml) (Watchlist and Sector ETFs by default) and a risk profile.
3. Upload a daily CSV you have permission to use, or select the local Alpaca SIP cache. Each group needs all the symbols listed, including SPY. Extra symbols are ignored.
4. Select **Compare strategies**. Each rule starts with its own balance. The chart includes SPY, an equal starting basket and cash. Check the order log for skipped trades.
5. **Overview** shows the latest replay. Change the strategy, chart range or comparison lines. **Strategies** ranks rules by Sharpe, net return or smallest drop. **History** lets you reopen runs and compare two summaries side by side.

## Market data

### Independent closing-price checks

Set `MASSIVE_API_KEY` in the ignored local `.env` using a [Massive API key](https://massive.com/dashboard/api-keys). **Backtesting** and **Settings** show the comparison and offer **Check closes** for a manual retry. The scheduled update and desktop catch-up check the newest cached session even when the Alpaca cache is already current. Successful comparisons are reused until the cache changes.

The [Massive Python client](https://github.com/massive-com/client-python) requests one [daily market summary](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary) per check. It uses unadjusted closes because the last date in the Alpaca archive has no subsequent splits applied. Differences greater than $0.01 and missing symbols appear separately. The latest report lives in `logs/alpaca/massive.json`. A discrepancy is a reason to review the source data. It never overwrites prices, changes saved simulations or switches the live stream.

### Alpaca history and live charts

The desktop refresh button and `python -m trading_research.alpaca_history` use the existing `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` environment variables or local .env file. Refresh only sends read requests to Alpaca market data for the configured symbols. It requests [SIP bars](https://docs.alpaca.markets/us/reference/stockbars) and [corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1). It stops on permission or validation errors and only replaces `logs/alpaca/prices.zip` after validation.

If an Alpaca refresh fails and a cache exists, the update appends only the missing completed sessions from Massive daily bars and dividends. Earlier rows and the morning bars stay unchanged. A split during the gap, a missing symbol or any validation error stops the fallback and keeps the previous cache. Filled sessions are listed in the cache manifest, flagged in the header and in saved comparisons, and skipped by the independent close check. Forward trials wait until Alpaca replaces them. The update retries Alpaca every 15 minutes, and the next success rebuilds the full archive from Alpaca. The free Massive plan covers two years and five requests a minute, so a fill takes about 13 seconds per call. The live IEX stream has no fallback because the free plan has no real-time trades.

The desktop server checks for missing completed sessions on startup and every 15 minutes. To check once, run `python -m trading_research.daily_update`. On Windows, [schedule-prices.ps1](schedule-prices.ps1) registers **Trading Research - Alpaca daily prices** for 00:20 local time while signed in, even with the dashboard closed. It catches up after missed starts. Disable that task in Task Scheduler to stop closed-app downloads. Downloads leave saved backtests and forward trials unchanged.

Open **Market** to select a stock or ETF. Drag horizontally to load earlier candles, use the wheel to zoom, and choose **Latest** to return. Intraday candles use regular-session IEX data in Eastern time. The app shares one [IEX connection](https://docs.alpaca.markets/docs/real-time-stock-pricing-data) across tabs and disconnects after 30 seconds of inactivity. Trades build provisional candles until minute bars arrive. IEX covers one exchange, so prices and volume can differ from consolidated SIP data. Watchlist entries labeled **Close** use cached SIP prices. Provisional daily candles stay out of the research cache.

The Market list starts with the watchlist and sector ETFs. Add any active US stock or ETF, or remove any entry, from the panel beside the chart. The list is saved to `logs/chart-symbols.json`. Editing it never changes research groups, trials or paper order limits. Its size is capped by `stream_limit` in the `[market]` section of [config.toml](config.toml), which is 30 for Alpaca's free IEX stream. Tickers outside the research cache load daily SIP history from Alpaca for the chart only.

The daily panel begins in 2016 and ends before today in New York. The configured symbols must cover the entire calendar. Raw daily prices, volumes, share lots and cash dividends are normalized for forward and reverse splits. Identical distributions by type, symbol, ex-date and rate are counted once. Unusual events such as spin-offs and vendor revisions remain limitations. One anomalous NVDA high on June 10, 2024 is checked against 390 regular-session minute bars and recorded in the cache manifest. A split or revised dividend can change historical rows and prevent an existing trial from accepting a refresh. Preserve the previous cache if needed for reproducibility.

Historical files under `logs/history/` and `docs/archive/` are retained for reference only. The dashboard lists comparisons tagged Alpaca SIP or Imported CSV. Only upload CSVs whose origin you have verified.

## Quant Lab

Open **Quant Lab** after a daily backtest. Select a strategy and 21, 63, 126 or 252 sessions. The chart shows trailing volatility, Sharpe, beta against SPY or drawdown since the running high. Hover for values, drag to pan, scroll to zoom and use the reset control to fit the full period. Timeframe buttons affect only the chart.

Daily changes include the first close relative to starting cash. Volatility uses sample standard deviation times the square root of 252. Sharpe uses the same annualization and zero cash rate. Beta divides sample covariance by SPY variance. Undefined ratios and incomplete windows have no value. The histogram counts all daily changes including flat sessions. Monthly and yearly percentages compound daily changes over available dates only. The correlation table uses paired daily returns. The archive's monthly snapshots are excluded from daily analytics.

## Calendar

Open **Calendar** under Quant Lab and select a saved daily run and a strategy. Switch between dollar P&L, percentage return and closing balance. Select a session to see fills, blocked orders, fees and realized results. The **Year** heatmap opens the corresponding month when you select a day.

Daily P&L is the change in closing account value, including open positions. The first session uses starting cash. Displayed dollar totals reconcile to the cent. Returns use unrounded balances. Weekly results cover the visible part of each Monday–Friday week. Winning-day percentages include flat sessions, which interrupt streaks. Days without data are excluded. A fill is an executed buy or sell, and a sell's realized result covers the whole holding period.

## Forward testing

1. Open **Forward testing** and review the universe, risk profile, trial length and trade minimums. Select **Freeze and register** before collecting results. Registration saves the rules' code fingerprint, settings, evaluation criteria and NYSE session dates. The first session is strictly after registration in New York. Each rule begins in cash. Earlier prices warm up indicators only.
2. After the first session, supply a daily CSV or update your local snapshots. Include the full date range shown in the app, including warm-up and all previously evaluated rows. Use completed dates through yesterday in New York. Click **Update trial** after adding sessions. Updates are manual. Gaps, changes to previously evaluated prices and changed engine code are rejected. Preserve your original prices and code locally.
3. Review progress, trade counts and results. The defaults are **252 sessions**, **3** separate trades for each crossover rule and **10** for Breakout. Set `min_trades` per strategy and `sessions` under `[trials]` in [config.toml](config.toml). These are research assumptions. Count closed positions in exit order, skipping any whose entry overlaps a counted position, including its exit day. This reduces double-counting but does not establish statistical independence.
4. Results stay **Inconclusive** until the window ends and the rule meets its trade minimum. A short sample at the end stays inconclusive. To pass, net return must strictly exceed every benchmark in `[trials] benchmarks` (cash, SPY and the equal basket by default) and the strategy's `control` without triggering a drawdown pause. By default Crossover is the control for Relative strength and Breakout, and Breakout is the control for Crossover. A strategy without a control needs at least one benchmark. Other adequately sampled results are **Failed**. The window never extends to improve a score.

The local experiment log in `logs/trials.sqlite3` retains registrations, successful evaluations, failed attempts and simulated order logs. Keep the database private. Registration relies on the local clock and prices you provide. This is an offline replay of newly collected sessions. A pass does not enable trading. Intraday research remains exploratory.

### Daily CSV

```csv
date,symbol,open,high,low,close,volume
2024-01-02,SPY,470,473,469,472,1000000
```

Use split-adjusted prices, one row per symbol per session and a common calendar. The default rules require at least 202 sessions including warm-up. Optional columns are `dividend` (cash per adjusted share) and `lot` (adjusted units per historical share). Defaults are zero and one respectively. Keep the source data locally for reproducibility.

**Intraday CSV** retains the exploratory opening-range replay. Use the 42 cached Alpaca mornings or supply five-minute bar start times in New York time from 09:30 through 11:00 inclusive. It is separate from daily comparisons and does not apply daily drawdown profiles.

## AI trial

Open **AI trial** and select **Get next session's pick** before 09:30 New York time. `claude -p` runs on your signed-in Claude subscription, with no tools and with `ANTHROPIC_API_KEY` removed so it never bills the paid API. It reads the cached daily data for the `[ai] group` (returns, moving averages, RSI and ATR) and picks up to `max_picks` long positions, or cash. The prices must run through the last completed session.

Each pick is saved in `logs/ai-picks.sqlite3` with a timestamp and can never be redone, so a poor pick cannot be swapped for a better one. A reply that arrives after the open is discarded. Grading holds the picks from the session's open to the next open, charges `[study] bps` on every change, and counts a session without a saved pick as cash. After `[trials] sessions`, the trial passes only if it beat every `[trials] benchmarks` entry. The page also shows returns over picked sessions only. To pick unattended, schedule `python -m trading_research.ai.picks` before the open. It uses your subscription's usage limits. Nothing here sends orders.

## Paper trading

List strategies under `[paper] strategies` in config.toml to admit them. They split `[paper] budget` equally: that is the portfolio. Open **Paper trading** during market hours, check the preview, then select **Send today's paper orders**. Orders use the signals from the last completed close and go to the Alpaca paper account only, once per session. A second click on the same day is refused, and a run stops while earlier strategy orders are still unconfirmed.

Each strategy's cash and holdings come from its own filled orders, so several strategies stay separate in one paper account. Use a paper account for this alone. Exits stay pending until filled. Each strategy pauses new buys at the `[study] default_risk` drawdown, and the whole portfolio pauses at `[drawdown] combined`. Every order still passes the guardrails in [guardrails.py](trading_research/paper/guardrails.py). Change the admitted list only while every strategy holds nothing.

**Run on cached Watchlist** backtests the equal portfolio: each strategy replays on its share of the budget. The portfolio-wide pause is not simulated.

## Configuration

Use **Settings** for session-only overrides or edit [config.toml](config.toml) for persistent defaults. Changes apply to new simulations and registrations. Default daily settings include $5,000 per strategy, 5 basis points per fill, whole shares, a 10% entry cap per symbol and three fills per session. The rules are long-only. SPY serves as a benchmark.

Each `[strategies.<Name>]` block in config.toml adds a strategy to every comparison. `type` names a file in [trading_research/strategies/](trading_research/strategies/) (`crossover`, `relative_strength` or `breakout`), and the other whole numbers are its periods in sessions. Copy a block to test the same type with other periods. To add a new type, create a file there with `warmup(**periods)`, which returns the sessions of history needed, and `signals(close, spy, **periods)`, which returns entry and exit masks shaped like `close`. A forward trial fingerprints only the strategy files it uses, so editing an unused type never invalidates it.

The daily loss check blocks new entries when the opening value falls 2% from the previous close. Drawdown profiles compare opening and closing values with peak closing equity including the starting balance. A pause blocks new entries for the remainder of that replay. Exit signals still run. These checks cannot guarantee a maximum loss.

Each comparison saves settings, data and engine fingerprints, equity curves, metrics and an order log under `logs/runs/`. Keep account details, private data and local results out of Git. Refreshing the price cache does not recalculate saved results.

## Code layout

| Path | Responsibility |
| --- | --- |
| [app.py](app.py), [frontend](frontend/) and [server.py](trading_research/dashboard/server.py) | Desktop launcher, React interface and loopback API |
| [dashboard.py](dashboard.py) | Legacy Streamlit interface |
| [trading_research/data.py](trading_research/data.py) | Local historical snapshot reader |
| [strategies](trading_research/strategies/) | Daily rules and indicators |
| [backtest](trading_research/backtest/) | Simulation, comparison, metrics and run storage |
| [dashboard](trading_research/dashboard/) | Report presentation and archive viewer |
| [paper](trading_research/paper/) | Alpaca paper adapter, limits, order reconciliation and the strategy runner |
| [ai](trading_research/ai/) | AI forward-trial picks and experimental model adapters |
| [tests](tests/) | Offline tests with simulated brokers and models |

Run `python -m unittest -q` in the project environment. After refreshing the default universes, run `python -m trading_research.backtest.audit_run` to rebuild **Archived study** from Alpaca under `logs/alpaca/audit/`. Its early window starts in 2017 after indicator warm-up.

## Scope

The dashboard submits Alpaca paper orders only for admitted strategies, only when you click Send. It never trades real money. The old coaching interface, manual tickets and standalone submission command have been retired. See the [research plan](docs/roadmap.md) for the next stages.

Historical results are exploratory. The current watchlist was selected with hindsight, opening prices approximate fills, and changing the rules after seeing results introduces selection bias.
