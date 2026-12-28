# Trading Research

A Windows desktop app that searches for futures trading rules and tries hard to prove each one wrong. It covers Nasdaq-100 (MNQ) and gold (MGC) futures. Claude can suggest rules. Plain Python tests them and decides.

**Status:** research only. No strategy has passed yet. The app cannot place an order, and real-money trading is not supported.

## How it works

1. **Suggest.** Rules come from a fixed list or from Claude, which only sees rough results of earlier ideas, never prices. A rule must fit a fixed format. Generated code is never run.
2. **Search.** The big search tests 2,880 rules per market on 2016 to 2021 one-minute prices, with fees, spread and slippage included.
3. **Check once.** At most five rules per market are tested one time on 2021 to 2024. The bar rises with the number of rules checked. A finished check cannot be repeated with a changed rule list.
4. **Final exam.** Prices from 2024-12-21 onward stay locked. The importer refuses those dates. The exam itself is not built yet.
5. **Pretend trading** on live prices comes last and is also not built yet.

Every rule tested is saved, including the failures, and later studies count all of them when judging luck using the [Deflated Sharpe Ratio](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf). The Lab compares each idea with the best score that many worthless ideas would reach by chance, which is a yearly Sharpe of about 1.85 with the margin for 2,942 tries. Scout's first screen uses a separate, simpler correction for the number of tries. Saved results cannot be edited or deleted through the database.

## Run it

Install Python 3.11 or later on Windows and double-click [start.bat](start.bat). To use a browser instead, run this and open http://127.0.0.1:8597:

```
python -m trading_research.futures.server 8597
```

The Practice drill replays past Nasdaq days with pretend money to check stops, sizes and account rules. It needs the price history below. **Past results**, linked from Overview and Tests, lists everything the big search tried. Tests and Report show the newer run.

Tests you approve keep running after you close the window, as long as the PC stays awake. The System screen shows whether it will.
 The searches need price history from [Databento](https://databento.com), which is paid and not included here.

## Add real price history

Install [requirements-futures.txt](requirements-futures.txt) and put `DATABENTO_API_KEY` in a local `.env` file. Git ignores that file. Then run these with `python -m trading_research.futures.connections`:

| Command | What it does |
| --- | --- |
| `status` | Checks local setup without contacting anyone |
| `history-quote MNQ` | Gets the price of the 2016 to 2024 history for free. Use `MGC` for gold |
| `history-download MNQ --max-usd 11 --confirm-billable` | Buys it, up to the limit you set. Adding `--retry-pending` after an interruption may charge that year twice |
| `history-study MNQ --confirm-development` | Tests the starting rules and saves one report |

Open **Past results** from Overview or Tests to inspect saved Big Search results. The desktop no longer starts the old search or its automation. Previous attempts and one-time checks remain recorded.

The daily idea search is optional. `python -m trading_research.futures.loop` asks Claude for up to three ideas per market through a signed-in Claude Code subscription, and [schedule-futures.ps1](schedule-futures.ps1) runs it on weekdays at 18:00. It pauses once a big search has started, after 100 new ideas per market, or when an idea passes.

## New setups

The **Tests** screen shows the last run: 13 setups at two targets each and three previous Big Search finalists. None passed, so they are retired and the next plan is empty until new ideas are added. Approval covers the exact plan and code. A development pass requires all ten checks. A separately approved final examination must pass before real-time paper validation.

**Insights** summarizes completed tests, failed checks and historical trade probabilities. **Replay** shows the underlying historical NQ bars with simulated MNQ fills. The practice drill uses the same already tested history, so its results are never evidence.

**Report → Research run** opens a saved snapshot with its original checks and engine fingerprint. The app captures a completed plan when it reads its finished status. Open the app after an unattended run and before changing the grading code. Older runs without a snapshot show unavailable grades. While a changed plan has no results, Insights, Review, Replay and Tests show the last finished run at the costs it was graded on.

### Scout overnight research

Scout starts paused. Click **Turn on Scout** at the top of the Scout page to give standing approval. **Overnight review** sets how many strategies it tests per night (1–10, default 10). Leave the app running and the computer awake from 20:00 to 06:00 local time. The worker resumes interrupted trials on restart within that window. Pausing prevents new tests after the active one finishes. A changed Scout implementation, lab plan or development archive requires renewed approval. The existing lab approval stays separate.

Scout searches GitHub, arXiv and YouTube hourly using free public endpoints, up to 350 results an hour. Topics and wording rotate, and the number of searches stays under each site's free limit. Reddit ended its public feeds in November 2026, so paste Reddit posts by hand. YouTube uses the official API, reads video titles and descriptions only, and needs a free `YOUTUBE_API_KEY` in `.env`. Providers can block requests or return no usable rules. GitHub documentation is read as text. **Add a public source** accepts pasted text with an HTTPS citation. Scout never runs code from a website. It accepts a narrow set of explicit MNQ or Nasdaq futures rules with a direction, timeframe, price or range condition, fixed stop and target. Missing or ambiguous rules can leave the queue empty. The parser can misinterpret prose, so check the cited source before advancing an idea.

Scout can test three entries at yesterday's range, the overnight range, or the first 5, 15, 30 or 60 minutes: a close beyond the level, a sweep that closes back, and a break and retest. A rule can trade one side or both, taking the first signal of the day. It can also test the first return to a three-candle fair value gap, filled at the near edge once price trades through it. It can also test a candle closing across an EMA or SMA, or one crossing another. Averages use regular-session candles and restart when the contract rolls. Stops can be a fixed distance, a multiple of the ATR when its length is stated, past the signal candle (a gap's first candle) or past the far side of the range or gap. Targets can be a fixed distance or a multiple of the risk. A retest enters after the retest candle closes, which can be later than a source that enters on touch. Gap entries that also need a time window, a sweep, a structure shift or a confirmation are refused. So are other indicators, volume, order flow, order blocks, trailing stops and partial exits. Order flow is only a search topic: the archive holds one-minute bars, which do not show who bought or sold.

An optional local AI reads rules the parser misses. Put `Qwen3.5-9B-Q4_K_M.gguf` and the llama.cpp `llama-b13718` Windows Vulkan build in `logs/futures/models`. Every number it reports must appear in an exact quote, or the rule is dropped. Long or mixed pages are read one passage at a time, unless the page makes a condition Scout cannot test, such as rising volume, part of the rule. It can also propose one bounded stop variation per four sourced trials, and it never grades or approves. `python -m tests.scout_reading_cases` checks its reading on labelled examples. Scout makes no purchases or paid API calls.

The worker builds temporary scripts from validated rule fields in a separate Python process. It models one MNQ contract, at most one entry per session on the next bar, stop-first ties and adverse gaps. Screening uses the existing NQ development archive, a 504-session warmup, one-session purge and successive 63-session blocks. It checks costs, extra slippage, trade count, an approximate multiple-testing adjustment, resampled drawdowns and simulated Lucid payouts after fees. The stressed prop estimate ranks candidates by mean net over 500 simulated years. The first 504 sessions are excluded from scoring. No model is fitted to those sessions.

**Promising** means eligible for further research. Development data has already been studied. Review overlap with older lab hypotheses, include Scout attempts in any future study and require independent validation before promotion. Existing manual cards and frozen briefs remain available. The new journal is stored locally in `logs/futures/history/scout_nights.sqlite3`. Scout cannot approve a lab plan, access the protected period or route orders.

**System → Overnight queue** shows the current lab plan and its completion summary. For an approved unfinished plan you can opt into recovery on app restart. Recovery requires a stale heartbeat, no active worker, no manual stop and no recorded worker error. Otherwise use **Tests → Carry on** after reviewing the interruption. The read-only command `python -m trading_research.futures.overnight summary` shows the same counts. No Windows jobs are installed.

Back up the local history directory separately. The lab journal, archived reports and Scout proposals are excluded from Git.

**Review** shows real days with the outcome hidden, so you can check that each setup is spotted correctly.

## Prop firm simulator

The **Prop** screen plays a made-up MNQ record through Lucid Trading, Topstep or MyFundedFutures 50K rules. Lucid's prices and $0.50 MNQ commission were read on 2026-12-27, the rest on 2026-12-25. The other two firms use an assumed $1.00 commission. It models the trailing loss limit, daily limit, consistency, resets, fees, contract limits and payouts. It simulates 500 years of 252 sessions and shows the same record with its average profit removed, since luck alone can earn payouts.

`python -m trading_research.futures.prop KEY` does the same for a saved MNQ rule on the development history. That history has already been used for research, so the result is not new evidence. Rules live in `PRESETS` in [prop.py](trading_research/futures/prop.py). Check them against the firm's site before relying on a number.

## Code layout

| Path | Contents |
| --- | --- |
| [trading_research/futures](trading_research/futures/) | Rules, costs, risk limits, search, validation and the local server |
| [frontend/futures](frontend/futures/) | Desktop interface in plain HTML, CSS and JavaScript |
| [tests](tests/) | Offline tests with generated prices and fake brokers |
| Everything else | The [previous stock and spot gold app](docs/archive/stock-app.md), kept for reference |

## Tests

```
python -m unittest discover -s tests -p "test_futures*.py"
npm --prefix frontend ci
node --test "frontend/*.test.mjs"
```

The full Python suite, `python -m unittest -q`, also covers the previous app and needs [requirements.txt](requirements.txt).

## Limits

Slippage is an assumption. Past prices cannot show that a rule will keep working, and testing thousands of rules means some look good by luck. The checks reduce that risk but cannot remove it.
