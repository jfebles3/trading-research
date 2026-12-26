# Trading Research

A Windows desktop app that searches for futures trading rules and tries hard to prove each one wrong. It covers Nasdaq-100 (MNQ) and gold (MGC) futures. Claude can suggest rules. Plain Python tests them and decides.

**Status:** research only. No strategy has passed yet. The app cannot place an order, and real-money trading is not supported.

## How it works

1. **Suggest.** Rules come from a fixed list or from Claude, which only sees rough results of earlier ideas, never prices. A rule must fit a fixed format. Generated code is never run.
2. **Search.** The big search tests 2,880 rules per market on 2016 to 2021 one-minute prices, with fees, spread and slippage included.
3. **Check once.** At most five rules per market are tested one time on 2021 to 2024. The bar rises with the number of rules checked. A finished check cannot be repeated with a changed rule list.
4. **Final exam.** Prices from 2024-12-21 onward stay locked. The importer refuses those dates. The exam itself is not built yet.
5. **Pretend trading** on live prices comes last and is also not built yet.

Every rule tested is saved, including the failures, and later studies count all of them when judging luck using the [Deflated Sharpe Ratio](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf). Saved results cannot be edited or deleted through the database.

## Run it

Install Python 3.11 or later on Windows and double-click [start.bat](start.bat). To use a browser instead, run this and open http://127.0.0.1:8597:

```
python -m trading_research.futures.server 8597
```

The Live, Trades and Bots screens work right away on a made-up practice market. Ideas lists everything the big search tried, and Tests and Report show the newer test plan.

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

Then open **Older tools** at the bottom of the app and select **Start big search**. It takes about an hour, saves progress and keeps running if you close the window.

The daily idea search is optional. `python -m trading_research.futures.loop` asks Claude for up to three ideas per market through a signed-in Claude Code subscription, and [schedule-futures.ps1](schedule-futures.ps1) runs it on weekdays at 18:00. It pauses once a big search has started, after 100 new ideas per market, or when an idea passes.

## New setups

The **Tests** screen lists 29 ideas: 13 chart setups at two targets each, plus three Big Search finalists that never got a real check. Nothing runs until you approve the plan. The approval covers the exact list, rules and code, so any change needs a new one. Each idea faces ten tests, and a pass only earns paper trading because the 2017 to 2024 prices were used before.

**Review** shows real days with the outcome hidden, so you can check that each setup is spotted correctly.

## Prop firm simulator

The **Prop** screen plays a made-up MNQ record through Lucid Trading, Topstep or MyFundedFutures 50K rules as read on 2026-12-25: trailing loss limit, daily limit, consistency, resets, fees, contract limits and payouts. It simulates 500 years of 252 sessions and shows the same record with its average profit removed, since luck alone can earn payouts.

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
