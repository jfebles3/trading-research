# Multi-asset research plan

## Decision and scope

Use the offline XAU/USD engine at revision `035ceca` as a second research engine. Keep the current daily US ETF replay, its SPY comparisons and its frozen trials intact. Share experiment records, review tools and validation protocols. Each engine owns its calendar, observable prices, position units, fills, benchmarks and risk model. The discovery source (local rules or optional AI) cannot grant approval. Live routing stays unavailable.

Gold has no verified historical performance. The synthetic demo checks mechanics only. The reported 75% win rate is unverified. Neither a gold ETF nor a futures contract substitutes for spot midpoint prices.

## Review of the current implementation

- [Market data](../trading_research/xauusd/market.py) enforces ordered UTC five-minute opens, validates OHLC, reports missing intervals and publishes four-hour candles only after 48 consecutive bars. Swings require right-side confirmation. Previously confirmed higher-timeframe levels can persist across a closure. The loader cannot distinguish an expected closure from a feed outage.
- [Simulation](../trading_research/xauusd/engine.py) supports one long or short position, next-open entry, costs, adverse gap fills, stop-first ambiguity and forced split exits. Fractional ounces and constant costs are assumptions. The sizing formula does not cap gross exposure, enforce margin or model financing. A gap or fees can exceed nominal trade risk.
- [CLI](../trading_research/xauusd/__main__.py) computes eight variants per split. Development computes the first 80% only. A frozen run verifies the data, code and settings but opens **every** variant on the last 20%. A new output directory allows another look. Freeze one primary variant and reserve the test before running it on genuine data. Pin boundaries by timestamp because percentages move when data grows.
- [Reports](../trading_research/xauusd/report.py) show closed-trade equity and drawdown, monthly realized P&L and a first-trade example. Add mark-to-market equity and open risk before comparing drawdowns with daily equity portfolios. Preserve the original offline HTML export.

## Delivery order and acceptance gates

### 0. Shared research foundation, before platform Phase 3

Daily-equity proposals from local formulas and optional Claude use one identity, duplicate check, skeptic, cumulative trial counts, human approval queue and Strategy Manager. Bound each run and log failed ideas too. Count signal variants separately from research attempts. Prior records with unknown origin remain unattributed. Keep the daily AI picks experiment independent.

Gate: run the local path with model and network calls disabled. A robust result only enters the review queue. A failed result informs both discovery sources. Existing lockbox and forward-trial tests pass. Gold stays outside the daily formula interpreter and the equity order ledger.

### 1. Gold feed qualification and cache

Start with a licensed historical export. Evaluate these options before buying or scheduling a feed.

| Candidate | Engineering fit | Evidence required |
| --- | --- | --- |
| [Dukascopy tick export](https://wiki.dukascopy.com/en/development/data-export) | Paired bid and ask observations allow per-tick midpoint aggregation and historical spread estimates. | Confirm XAUUSD symbol scale, coverage, timestamp precision, quote quality, access rights and local retention terms. |
| [OANDA v20 candles](https://developer.oanda.com/rest-live-v20/instrument-df/) | M5 midpoint candles have a completion flag. Request unsmoothed bars. | Confirm XAU_USD in the [account instrument list](https://developer.oanda.com/rest-live-v20/account-ep/), division eligibility, licensing and available history. Compare sampled opens and spreads with an independent source. |

Choose a primary feed only after a sample spans ordinary sessions, rollover, weekends, daylight-saving transitions and volatile intervals. Keep raw files immutable. Derive midpoint OHLC from synchronized bid/ask ticks before aggregation. Averaging independently timed bid and ask highs or lows can create false extremes. Retain provider-native midpoints as a separate source. Never silently splice feeds.

Store gold separately under its own instrument, interval, provider and immutable dataset version. Record retrieval time, entitlement, quote convention, units, source hash, UTC coverage, precision, missing intervals and calendar version. Refresh completed bars with overlap, deduplicate identical rows, quarantine revisions and replace the current pointer atomically. Pin trial inputs to previous versions. Estimate session-specific spread from paired quotes. Document slippage, commissions, financing and lot constraints independently.

Gate: reimport is idempotent, bad input leaves the old cache usable, unexpected gaps are explained or quarantined, and sampled bars reproduce vendor quotes. Reject crossed quotes, partial candles, duplicate times and mismatched instruments. Missing data stays missing. Synthetic and unverified files cannot become evidence through a label change.

### 2. Research dashboard and common records

Depends on the dataset contract. Keep provider access out of React. Add a Gold Research view in Research Lab with feed coverage, gap inspection, configuration and a development-only launch. Reuse chart controls, lists, exports and review notes. Plot linked M5 and H4 charts with confirmed-at timestamps, active gaps, trade markers, costs, equity and trade history. Open matching reports from Validation Lab and profiles from Portfolio Desk. Show empty states until genuine data qualifies.

Use a versioned record with asset, instrument, interval, engine version, proposal source, hypothesis, signal fingerprint, input hash, cost model, frozen split dates, experiment family, attempt ID, stage, exposure count and artifact references. Preserve existing equity IDs. Namespace gold IDs separately. Show USD, R, percentages and realized versus marked equity explicitly. Aggregate failures only across comparable validators. Shared records contain no broker credentials.

Gate: a synthetic fixture stays visibly isolated and cannot enter research counts, approvals, forward trials or orders. Reload reproduces the same report. An equity and gold rule with the same name never merge. Opening a view performs no network or trading action. Test chart timestamps, empty data, export parity and responsive layouts.

### 3. Validation and untouched evaluation

Depends on qualified prices, cost calibration and a durable attempt ledger. Register the hypothesis, risk limits, required sample size, benchmark, primary outcome and rejection criteria before inspecting validation. Use the first 60% for development and rolling walk-forward folds, then the next 20% for the specified validation. Fit costs and parameters only on information then available. Warm up from the past, reset positions and setups, and prevent a trade outcome crossing fold boundaries. Count every target, filter and parameter variation. Treat zero-cost runs as diagnostics.

Compare 2.5R and 5R with and without gap filtering before the final split. Report uncertainty, turnover, losses, forced exits, drawdown and sensitivity to costs, outages and ambiguity. Use time-block resampling with recorded seeds in platform Phase 4. Freeze one primary configuration before opening the last 20%. Atomically claim the dataset lineage and reserved interval across CLI and dashboard. Renaming, changing a parameter, appending data or retrying after interruption must not reset exposure. An exposed interval becomes historical evidence only.

Gate: changing future bars cannot change prior decisions. Concurrent final requests yield one claim. Replaying a frozen run reproduces hashes and metrics. Inadequate samples remain inconclusive. No pass changes routing. Platform Phase 3 can start with equities while gold data work proceeds.

### 4. Forward simulation and optional extensions

After validation, run an isolated shadow book driven by completed M5 observations. Persist setup state, quote timestamps and simulated fills. Check restart equivalence, stale feeds, spread spikes, duplicate events, gaps and reconciliation. Freeze the forward protocol and compare observed execution against the original cost model. No Alpaca equity orders or live gold orders.

Only after the deterministic baseline is reproducible, evaluate options GEX or AI filters as new experiments. Require licensed point-in-time chains, instrument mapping, expiry and contract specifications, open-interest publication lag and explicit sign assumptions. Compare each extension against the same baseline on new unseen dates. Skip any feature whose availability time cannot be established.
