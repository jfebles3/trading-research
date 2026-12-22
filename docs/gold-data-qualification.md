# Gold data qualification

Reviewed 2026-12-14. This is an offline import and inspection workflow. No provider was selected and no market sample was acquired.

| Gate | Evidence and status |
| --- | --- |
| A · Engineering | Local import, cache, dashboard and claim machinery implemented. Synthetic checks cover transformations and failures. See the latest development note for regression and review results. |
| B · Historical data | Blocked. No licensed sample, verified instrument or approved calendar. |
| C · Execution costs | Pending. Only invented quotes and explicit assumptions are available. |
| D · Strategy validation | Blocked by B and C, final-period lineage and unverified session behavior. Genuine final evaluation is disabled. |

## Provider decision

| Candidate | Usable inputs | Missing evidence |
| --- | --- | --- |
| Dukascopy | [Tick exports](https://wiki.dukascopy.com/en/development/data-export) offer a path to paired quotes and observed spreads. Compute midpoints before aggregation. | [Website terms](https://www.dukascopy.com/swiss/english/legal-pages/terms-of-use/) restrict database construction. Obtain specific rights for the delivery channel, retention and intended use. Verify the [gold quote](https://www.dukascopy.com/swiss/english/cfd/range-of-markets/gold/), ounce units, BI5 scale, hour or day base and historical coverage. |
| OANDA | [v20 candles](https://developer.oanda.com/rest-live-v20/instrument-df/) provide opening times, midpoint OHLC and a completion flag. Midpoint candles alone cannot give historical spreads. | [API access](https://developer.oanda.com/rest-live-v20/introduction/) requires an account. Verify entity, XAU_USD availability, permissions, underlying spot reference and historical calendar. |
 
Prefer synchronized paired ticks for cost research if rights and identity are established. An independent native midpoint feed can check aligned closes. Neither supplier has demonstrated coverage, reliability, revision policy, long-term cost or permission for this use. No proxy, price estimate or implied commercial license is accepted.

## Reproduce locally

Run from the repository root with the existing virtual environment. These commands use generated prices and disposable fixtures only.

~~~powershell
.\.venv\Scripts\python.exe -m trading_research.xauusd.feed synthetic
.\.venv\Scripts\python.exe -m unittest tests.test_gold_feed tests.test_gold_desk tests.test_gold_claim tests.test_xauusd
~~~

Gold Desk lists the synthetic cache and saved reports. For a new example choose an unused output directory under logs with a gold- prefix and run the gold module with --demo --out and that directory. Report-linked views use the saved pivot width and split. The demo includes illustrative variants. See the [engine guide](../trading_research/xauusd/README.md) for the frozen synthetic path.

### A future authorized import

First document rights for local storage, automation and research, instrument identity in USD per troy ounce, exact quote and timestamp conventions, independent coverage dates and permitted evaluation range. Supply only development data. Keep the evidence reference free of account information. The entitlement argument records a claim and cannot verify legal rights. These examples describe local files only. Substitute the actual retrieval time and evidence reference.

~~~powershell
.\.venv\Scripts\python.exe -m trading_research.xauusd.feed import --provider dukascopy-csv --retrieved-at $retrievedUtc --entitlement $rightsReference $ticksFile
.\.venv\Scripts\python.exe -m trading_research.xauusd.feed import --provider oanda-v20 --retrieved-at $retrievedUtc --entitlement $rightsReference $candlesFile
~~~

Tick CSV requires timestamp with explicit UTC offset, bid and ask. Include symbol XAUUSD. BI5 requires provider dukascopy-bi5, a verified --divisor, --span hour or day and each filename suffixed with @ and the UTC base time. OANDA JSON requires instrument XAU_USD, granularity M5 and complete midpoint candles with time, volume and mid.o/h/l/c. Confirm price=M and unsmoothed candles in source metadata. Reject unauthorized or ambiguous inputs before import.

Inspect the returned version and warnings. Under logs/gold, real and synthetic roots are separate. Each provider has a version directory under datasets/XAUUSD/M5. Inspect manifest.json, quality.json, candles.csv and their hashes before relying on CURRENT. Raw inputs are retained by content hash. An atomic pointer publishes a complete version. Conflicting overlapping bars are quarantined. Preserve earlier versions and inspect quarantine before accepting new coverage. If refresh fails, verify the prior pointer and hashes before retrying. Never delete claim stores to retry an evaluation.

Review UTC M5 opens, dropped incomplete candles, crossed or duplicate quotes, stale sequences, discontinuities and outages including both DST transitions, holidays, weekends and rollover. The provisional New York break assumptions differ by provider. Calendar labels do not establish verified trading hours. No missing prices are filled. H4 requires 48 consecutive observations starting on a four-hour UTC boundary. Breaks interrupt pivot windows. Check confirmed levels across closures against a verified schedule. A version-relative cutoff cannot protect the same dates across revised datasets.

Compare paired closes only at common UTC opens. Inspect both levels and differences. Never combine providers into a single source. Compare spread distributions by session and volatility with authorized bid/ask data. Independently obtain commissions, slippage, financing, rollover, lot size and increments, margin, gross limits and gap execution before any cost calibration. No synthetic result supports a performance conclusion.
