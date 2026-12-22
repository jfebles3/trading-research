# Previous stock and spot gold app

Manual for the earlier version of this project, kept for reference. The desktop app no longer opens it, and its scheduled price updates and AI picks exit without running.

These instructions describe the previous app. Old task entry points for equity updates and AI picks now exit without running. Do not use the archived setup instructions for the futures workspace.

Personal Python project for comparing systematic trading strategies on the same data and budget. The current app runs local simulations. Cached prices and CSV imports work offline. Refreshing market data requires Alpaca data credentials.

## Start on Windows

Install Python 3.11 or later and double-click [start.bat](../../start.bat). The first run creates a virtual environment, installs dependencies and opens a desktop dashboard. Close the window to stop the server.

The desktop launcher serves the bundled React and TypeScript interface on loopback. TradingView Lightweight Charts runs locally using your simulation data. No Node installation is needed to run the checked-in build. To rebuild after editing the frontend, run `npm ci` and `npm run build` in `frontend/`. Styles, license notices and the HTML entry point live in `frontend/dist/` alongside the generated JavaScript.

For a browser window instead, run these commands from the project root and open http://127.0.0.1:8597.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m trading_research.dashboard.server 8597
```

The original Streamlit dashboard remains available with `python -m streamlit run dashboard.py --server.address 127.0.0.1` in the project environment.

## Dashboard navigation

- **Command Desk** opens with the review inbox, exchange calendar, latest performance and daily activity. It reads local order records without contacting the broker. The comparison uses the first shared date as its baseline and needs two shared dates. Backtest values are measured at the close, AI and SPY at the open.
- **Research Lab** opens on Quant Research. AI Research is optional. Shared Memory contains both sources, the approval queue and the experiment log. AI Forward Trial is a separate daily pick experiment.
- **Portfolio Desk** contains Strategy Manager.
- **Validation Lab** contains Performance (Overview and Strategies), Calendar, Quant Lab, Backtesting (Daily Backtest and Intraday CSV), Forward Testing and History (Saved Runs and Archived Study).
- **Trading & Operations** contains Paper Execution, Market, Data & Health and Settings & Limits. Check the broker connection on demand in Data & Health. Opening Paper Execution synchronizes outstanding orders and loads a preview.

Each view has a bookmarkable address, such as `#/validation/calendar`. Switching workspaces restores the last section used in this window.

## Phase 0 data separation

The desktop **Data & Health** page counts active research runs, development replays, archived runs, registered trials and paper portfolio sessions separately. Live trading is disabled. An empty research workspace shows no performance until a new comparison is saved.

- **Development** uses `logs/runs/development/` for daily CSV replays without a provider. The desktop shows the summary immediately. These runs stay out of saved research, performance, trial grading and strategy counts. Agent dry runs default to `logs/development/`.
- **Research** uses the Alpaca cache or an attributed daily CSV. Enter a market data provider only for observed prices you have checked. This is a user declaration, not independent verification. Uploaded daily backtests use the file's dates. The desktop Final check requires the cache. Forward trial CSV updates require a provider and the existing trial checks still apply. Successful CSV trial updates record the provider, trial ID, end date and evaluated data digest in `logs/trials.sources.jsonl`.
- **Paper** uses the separate SQLite order ledger and paper portfolio history. No backtest or research approval submits an order.
- **Local archive** lives under `logs/archive/phase-0/`. Keep this private, ignored directory with your backups. Its manifest maps original paths under `logs/` to paths under the archive. The protected file hashes describe the reset baseline. They will change as new data arrives. Archived Alpaca runs still count toward settings tried and warn about previous exposure to held-out dates. Untagged legacy runs remain excluded.

For recovery, close the app and copy the required archived folder back to its original path only if that path is unused. Keep the archive for the exposure audit. Do not overwrite a newer journal or merge the legacy demo order into the paper ledger.

## Run a comparison

1. Use **Backtesting → Refresh Alpaca data** to download the latest completed sessions, or bring a CSV from another permitted source.
2. In **Backtesting**, choose a group from `[groups]` in [config.toml](../../config.toml) (Sector ETFs by default) and a risk profile. Groups under `[study] hindsight_groups` (the Watchlist) show a warning: they hold today's winners, so their past results look better than anyone could have achieved.
3. Upload a daily CSV you have permission to use, or select the local Alpaca SIP cache. Each group needs all the symbols listed, including SPY. Extra symbols are ignored.
4. Select **Compare strategies**. Each rule starts with its own balance. The chart includes SPY, an equal starting basket and cash. Check the order log for skipped trades. The **Equal portfolio** row is the `[paper] strategies` (or every strategy, before any is admitted) splitting one balance, with the portfolio-wide pause at `[drawdown] combined`.
   Backtests on the Alpaca cache stop the day before `[study] holdout_start` (2023-01-01). **Final check** runs only the held-out years since then and is saved as a final-check run. The page counts every strategy setting tried so far and warns when settings were already final-checked: each extra look at the same years makes them a weaker test.
5. **Overview** shows the latest replay. Change the strategy, chart range or comparison lines. **Strategies** ranks rules by Sharpe, net return or smallest drop. **History** lets you reopen runs and compare two summaries side by side.

## Market data

### Independent closing-price checks

Set `MASSIVE_API_KEY` in the ignored local `.env` using a [Massive API key](https://massive.com/dashboard/api-keys). **Backtesting** and **Settings** show the comparison and offer **Check closes** for a manual retry. The scheduled update and desktop catch-up check the newest cached session even when the Alpaca cache is already current. Successful comparisons are reused until the cache changes.

The [Massive Python client](https://github.com/massive-com/client-python) requests one [daily market summary](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary) per check. It uses unadjusted closes because the last date in the Alpaca archive has no subsequent splits applied. Differences greater than $0.01 and missing symbols appear separately. The latest report lives in `logs/alpaca/massive.json`. A discrepancy is a reason to review the source data. It never overwrites prices, changes saved simulations or switches the live stream.

### Alpaca history and live charts

The desktop refresh button and `python -m trading_research.alpaca_history` use the existing `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` environment variables or local .env file. Refresh only sends read requests to Alpaca market data for the configured symbols. It requests [SIP bars](https://docs.alpaca.markets/us/reference/stockbars) and [corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1). It stops on permission or validation errors and only replaces `logs/alpaca/prices.zip` after validation.

If an Alpaca refresh fails and a cache exists, the update appends only the missing completed sessions from Massive daily bars and dividends. Earlier rows and the morning bars stay unchanged. A split during the gap, a missing symbol or any validation error stops the fallback and keeps the previous cache. Filled sessions are listed in the cache manifest, flagged in the header and in saved comparisons, and skipped by the independent close check. Forward trials wait until Alpaca replaces them. The update retries Alpaca every 15 minutes, and the next success rebuilds the full archive from Alpaca. The free Massive plan covers two years and five requests a minute, so a fill takes about 13 seconds per call. The live IEX stream has no fallback because the free plan has no real-time trades.

The desktop server checks for missing completed sessions on startup and every 15 minutes. To check once, run `python -m trading_research.daily_update`. On Windows, [schedule-prices.ps1](../../schedule-prices.ps1) registers **Trading Research - Alpaca daily prices** for 00:20 local time while signed in, even with the dashboard closed. It catches up after missed starts. Disable that task in Task Scheduler to stop closed-app downloads. Downloads leave saved backtests and forward trials unchanged.

Open **Market** to select a stock or ETF. Drag horizontally to load earlier candles, use the wheel to zoom, and choose **Latest** to return. Intraday candles use regular-session IEX data in Eastern time. The app shares one [IEX connection](https://docs.alpaca.markets/docs/real-time-stock-pricing-data) across tabs and disconnects after 30 seconds of inactivity. Trades build provisional candles until minute bars arrive. IEX covers one exchange, so prices and volume can differ from consolidated SIP data. Watchlist entries labeled **Close** use cached SIP prices. Provisional daily candles stay out of the research cache.

The Market list starts with the watchlist and sector ETFs. Add any active US stock or ETF, or remove any entry, from the panel beside the chart. The list is saved to `logs/chart-symbols.json`. Editing it never changes research groups, trials or paper order limits. Its size is capped by `stream_limit` in the `[market]` section of [config.toml](../../config.toml), which is 30 for Alpaca's free IEX stream. Tickers outside the research cache load daily SIP history from Alpaca for the chart only.

The daily panel begins in 2016 and ends before today in New York. The configured symbols must cover the entire calendar. Raw daily prices, volumes, share lots and cash dividends are normalized for forward and reverse splits. Identical distributions by type, symbol, ex-date and rate are counted once. Unusual events such as spin-offs and vendor revisions remain limitations. One anomalous NVDA high on June 10, 2024 is checked against 390 regular-session minute bars and recorded in the cache manifest. A split or revised dividend can change historical rows and prevent an existing trial from accepting a refresh. Preserve the previous cache if needed for reproducibility.

Historical files under `logs/history/` and `docs/archive/` are retained for reference only. The dashboard lists Alpaca SIP comparisons and attributed CSV research runs.

## Quant Lab

Open **Quant Lab** after a daily backtest. Select a strategy and 21, 63, 126 or 252 sessions. The chart shows trailing volatility, Sharpe, beta against SPY or drawdown since the running high. Hover for values, drag to pan, scroll to zoom and use the reset control to fit the full period. Timeframe buttons affect only the chart.

Daily changes include the first close relative to starting cash. Volatility uses sample standard deviation times the square root of 252. Sharpe uses the same annualization and zero cash rate. Beta divides sample covariance by SPY variance. Undefined ratios and incomplete windows have no value. The histogram counts all daily changes including flat sessions. Monthly and yearly percentages compound daily changes over available dates only. The correlation table uses paired daily returns. The archive's monthly snapshots are excluded from daily analytics.

## Calendar

Open **Calendar** under Quant Lab and select a saved daily run and a strategy. Switch between dollar P&L, percentage return and closing balance. Select a session to see fills, blocked orders, fees and realized results. The **Year** heatmap opens the corresponding month when you select a day.

Daily P&L is the change in closing account value, including open positions. The first session uses starting cash. Displayed dollar totals reconcile to the cent. Returns use unrounded balances. Weekly results cover the visible part of each Monday–Friday week. Winning-day percentages include flat sessions, which interrupt streaks. Days without data are excluded. A fill is an executed buy or sell, and a sell's realized result covers the whole holding period.

## Forward testing

1. Open **Forward testing** and review the universe, risk profile, trial length and trade minimums. Select **Freeze and register** before collecting results. Registration saves the rules' code fingerprint, settings, evaluation criteria and NYSE session dates. The first session is strictly after registration in New York. Each rule begins in cash. Earlier prices warm up indicators only.
2. After the first session, supply a daily CSV or update your local snapshots. Include the full date range shown in the app, including warm-up and all previously evaluated rows. Use completed dates through yesterday in New York. Open trials are graded automatically after each Alpaca update that adds sessions, and **Update trial** still works with a CSV. Sessions filled from Massive wait until Alpaca replaces them. Gaps, changes to previously evaluated prices and changed engine code are rejected. Preserve your original prices and code locally.
3. Review progress, trade counts and results. The defaults are **252 sessions**, **3** separate trades for each crossover rule and **10** for Breakout. Set `min_trades` per strategy and `sessions` under `[trials]` in [config.toml](../../config.toml). These are research assumptions. Count closed positions in exit order, skipping any whose entry overlaps a counted position, including its exit day. This reduces double-counting but does not establish statistical independence.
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

Open **AI trial** and select **Get next session's pick** before 09:30 New York time. `claude -p` runs on your signed-in Claude subscription, with no tools and with `ANTHROPIC_API_KEY` removed so it never bills the paid API. It reads the cached daily data for the `[ai] group` (returns, moving averages, RSI and ATR) and picks up to `max_picks` long positions, or cash. The prompt also lists the last three days of headlines from the free Alpaca News API, and they are saved with the pick. The prices must run through the last completed session.

Each pick is saved in `logs/ai-picks.sqlite3` with a timestamp and can never be redone, so a poor pick cannot be swapped for a better one. A reply that arrives after the open is discarded. Grading holds the picks from the session's open to the next open, charges `[study] bps` on every change, and counts a session without a saved pick as cash. It is graded by the same rule as the forward trials: after `[trials] sessions` and at least `[ai] min_trades` separate positions, it passes only if it beat every `[trials] benchmarks` entry. The page also shows returns over picked sessions only. A Task Scheduler task, **Trading Research - AI pick**, runs `python -m trading_research.ai.picks` at 08:00 local time on weekdays and catches up after missed starts; a run after the open picks for the next session. It has no window, so a failed run shows only as a missing pick. Disable it in Task Scheduler to pick by hand. It uses your subscription's usage limits. Nothing here sends orders.

## Paper trading

List strategies under `[paper] strategies` in config.toml to admit them. They split `[paper] budget` equally: that is the portfolio. Open **Trading & Operations** and select **Paper Execution** during market hours, check the preview, then select **Send today's paper orders**. Orders use the signals from the last completed close and go to the Alpaca paper account only, once per session. A second click on the same day is refused, and a run stops while earlier strategy orders are still unconfirmed.

Each strategy's cash and holdings come from its own filled orders, so several strategies stay separate in one paper account. Use a paper account for this alone. Exits stay pending until filled. Each strategy pauses new buys at the `[study] default_risk` drawdown, and the whole portfolio pauses at `[drawdown] combined`. Every order still passes the guardrails in [guardrails.py](../../trading_research/paper/guardrails.py). Change the admitted list only while every strategy holds nothing.

The paper runner sizes buys and applies pauses with the same code as the backtest. Each new backtest includes the **Equal portfolio** row for these strategies.

## Strategy Manager

Open **Portfolio Desk → Strategy Manager** or follow the Command Desk link. Search by rule, family, universe or signal ID. Filter by operational status or the latest review decision. Refresh reloads local evidence. Export a profile as JSON to retain its settings, metrics and review history.

Profiles share the same signal identity used by the approval registry. Renaming a signal preserves its history. Changing signal parameters creates a separate profile. Grading criteria can differ across trials, so each trial displays its own thresholds, progress, benchmark lead and verdict. A profile's status prioritizes paper activity, pending approvals and forward trials over earlier research. A forward pass never admits a strategy to paper trading. The daily AI pick experiment remains separate from rule profiles.

Only active, sourced backtests are included. Paper sessions follow the configured strategy name because the existing paper ledger has no signal fingerprint. Check earlier settings before attributing paper performance to a revised rule. Viewing profiles requires no broker or Claude calls.

**Monitor**, **Pause review** and **Retire from review** append a dated note to the private local file `logs/strategy-reviews.sqlite3`. Choose Monitor again to resume a review. These decisions never change trials, approvals, risk pauses or orders. Dismissing a candidate or removing an approved rule in Shared Memory records the action in the strategy registry. Earlier exits may lack a date or reason. Retain both databases with the other local records.

## Quant-first research

Open **Research Lab → Quant Research**. The initial library offers relative momentum, trend pullbacks and volatility filters at 63 and 126 sessions. Inspect each formula and hypothesis before selecting it. Each batch accepts up to three experiments and 75 total sweep settings. The first local release uses a finite library and explicit selections. There is no continuous search or automatic admission.

Run `python -m trading_research.discovery` to list IDs offline. Add `--run ID [ID ...]` to evaluate selected IDs on the local Alpaca cache. Each evaluation consumes a held-out comparison and is recorded in shared research history. Stop in the desktop finishes the current experiment before ending its batch. The dashboard runs one batch at a time. A separate SQLite lock rejects concurrent proposal evaluations across processes.

The common universe is `[research] group`. Older configurations can still supply `[ai] research_group`. Both proposal paths use the same signal identity, duplicate checks, isolated worker, skeptic, cumulative settings count, manual approval and Strategy Manager. Source tags are stored in the existing journal note to keep the validation engine and frozen snapshots unchanged. Untagged records display as Unattributed. The existing journal and registry filenames are retained. Approved strategies join comparisons only.

The [multi-asset research roadmap](../multi-asset-research.md) covers the [standalone gold engine](../../trading_research/xauusd/README.md), provider qualification, dashboard integration and validation gates. Spot XAU/USD has no route into daily ETF experiments, order submission or headline performance.

## Shared research and optional AI

### Offline research memory

Open **Research Lab → Shared Memory** to review the active group or all groups and export a JSON summary. Viewing and exporting use the local experiment log and cached prices. They require no Claude quota. Only the AI proposal path uses Claude for discovery. The separate scheduled AI pick also uses Claude.

The summary counts attempts before approval and excludes entire locked evaluation records. Each failure count uses the number of attempts that actually ran that check. Families are approximate labels inferred from strategy types and formula functions. The three checks with the most failures supply questions for the next proposal. These questions use fixed templates. Repeated variants, changing criteria and small samples limit what the counts can establish.

The market table uses only dates before the training cutoff in the current group. It groups daily returns by the previous close relative to SPY’s 200-session average and by prior 21-session annualized SPY volatility, with 20% as the high threshold. It averages pairwise asset return correlations excluding SPY and omits groups with fewer than 21 sessions. These descriptive settings do not affect validation.

Each proposal receives refreshed summaries and the last 30 eligible attempts. The repeat check compares the proposed signal against all primary proposals in the same group, including older entries. Exact repeats are rejected unless a recorded snapshot needs retesting. Numeric variations of the same expression structure require a hypothesis. The rationale is saved with the experiment. The comparison does not prove mathematical equivalence or assess whether a hypothesis is convincing. Locked claims and grading rules still apply.

### Starting a run

Open **AI research** and select **Start Claude research**. A run repeats research passes until 3 ideas are Robust or 25 passes are used; **Stop** ends it after the current pass. Each pass, `claude -p` (Opus, on your subscription, web search and fetch only) proposes one daily strategy for `[research] group` (Asset classes: stocks, bonds, gold, commodities and real estate), preferably from research published before `lockbox_start`, using the existing strategy types and the recent research log to discourage repeated ideas. The skeptic in [skeptic.py](../../trading_research/backtest/skeptic.py) then tries to break it on the years before `holdout_start`, which must leave at least 3 years after warmup: the chosen settings must beat SPY's Sharpe ratio, and at least 60% of nearby settings (each period ±20%) must keep 80% of its Sharpe. It must also beat SPY on the held-out years up to `lockbox_start`, another group (`[study] other_group`, Global assets for Asset classes), 20bp costs, without its best stock and with one more day of delay, and stay unpaused with the conservative drawdown limit. **Robust** passes all checks, **Fragile** passes the training length, training years and held-out years only, and **Failed** misses one of those.

The model can choose a built-in rule or supply buy and sell expressions for the [formula interpreter](../../trading_research/strategies/formula.py). It only accepts arithmetic, comparisons, boolean combinations and a fixed list of backward-looking price functions. The app rejects Python code. New ideas run in a separate process with a 10-minute limit. The settings sweep samples at most 125 combinations directly, including the proposed settings.

Training, held-out evaluation and the locked check each require the strategy's minimum number of non-overlapping closed positions (10 for AI proposals). For new entries the dashboard shows an approximate one-sided test of the held-out Sharpe advantage over SPY, using paired daily returns with a 10-lag Bartlett variance estimate. The Bonferroni adjustment counts every logged sweep setting, including earlier attempts. This diagnostic does not determine approval. Adaptive research can still overfit.

**Approve** checks the frozen engine, settings, groups and price fingerprints. A change requires a new test. Later sessions stay outside the frozen window. A SQLite transaction reserves the rule's identity before opening the locked years. Renaming, removing or concurrently approving the same rule cannot unlock another look. An interrupted locked check consumes the reservation. Passing rules join comparisons automatically. Use **Dismiss** or **Remove** on the research page to manage the list.

Keep both local databases under `logs/` when moving the app. `ai-strategies.sqlite3` stores the queue, claims and approvals. `research.sqlite3` imports the previous JSONL log on first write and stores attempts. The JSONL and [research.md](../../research.md) exports continue. Legacy Python candidates must be proposed again as formulas. Run `python -m trading_research.backtest.skeptic "<name>"` to check any configured strategy, or schedule `python -m trading_research.ai.research` for unattended passes. Each pass uses your plan's usage limits. Nothing here sends orders.

The December 15 forward trials use their original engine from Git revision `3eb683b`. Keep that revision available locally. The app verifies the original file fingerprint, runs the frozen engine against a temporary journal and appends the resulting evaluation to the existing trial. Unknown engine changes and missing history produce a visible trial error.

## Configuration

Use **Settings** for session-only overrides or edit [config.toml](../../config.toml) for persistent defaults. Changes apply to new simulations and registrations. Default daily settings include $5,000 per strategy, 5 basis points per fill, whole shares, a 10% entry cap per symbol and three fills per session. The rules are long-only. SPY serves as a benchmark.

Each `[strategies.<Name>]` block in config.toml adds a strategy to every comparison. `type` names a file in [trading_research/strategies/](../../trading_research/strategies/) (`crossover`, `relative_strength` or `breakout`), and the other whole numbers are its periods in sessions. Copy a block to test the same type with other periods. To add a new type, create a file there with `warmup(**periods)`, which returns the sessions of history needed, and `signals(close, spy, **periods)`, which returns entry and exit masks shaped like `close`. A forward trial fingerprints only the strategy files it uses, so editing an unused type never invalidates it.

The daily loss check blocks new entries when the opening value falls 2% from the previous close. Drawdown profiles compare opening and closing values with peak closing equity including the starting balance. A pause blocks new entries for the remainder of that replay. Exit signals still run. These checks cannot guarantee a maximum loss.

Each comparison saves settings, data and engine fingerprints, equity curves, metrics and an order log under `logs/runs/`. Keep account details, private data and local results out of Git. Refreshing the price cache does not recalculate saved results.

## Code layout

| Path | Responsibility |
| --- | --- |
| [app.py](../../app.py), [frontend](../../frontend/) and [server.py](../../trading_research/dashboard/server.py) | Desktop launcher, React interface and loopback API |
| [dashboard.py](../../dashboard.py) | Legacy Streamlit interface |
| [trading_research/data.py](../../trading_research/data.py) | Local historical snapshot reader |
| [strategies](../../trading_research/strategies/) | Daily rules and indicators |
| [backtest](../../trading_research/backtest/) | Simulation, portfolio, comparison, skeptic checks and run storage |
| [dashboard](../../trading_research/dashboard/) | Report presentation and archive viewer |
| [paper](../../trading_research/paper/) | Alpaca paper adapter, limits, order reconciliation and the strategy runner |
| [discovery](../../trading_research/discovery/) | Daily formula catalog, shared research memory, validation worker and human review |
| [ai](../../trading_research/ai/) | AI forward-trial picks, research passes and experimental model adapters |
| [tests](../../tests/) | Offline tests with simulated brokers and models |

Run `python -m unittest -q` in the project environment. After refreshing the default universes, run `python -m trading_research.backtest.audit_run` to rebuild **Archived study** from Alpaca under `logs/alpaca/audit/`. Its early window starts in 2017 after indicator warm-up.

## Scope

The dashboard submits Alpaca paper orders only for admitted strategies, only when you click Send. It never trades real money. The old coaching interface, manual tickets and standalone submission command have been retired. See the [research plan](../roadmap.md) for the next stages.

Historical results are exploratory. The Watchlist was selected with hindsight, the AI research pass tries many ideas (some will pass by luck), opening prices approximate fills, and changing the rules after seeing results introduces selection bias.
