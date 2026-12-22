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

**Run synthetic research cycle** works right away with made-up prices. The big search needs price history from [Databento](https://databento.com), which is paid and not included here.

## Add real price history

Install [requirements-futures.txt](requirements-futures.txt) and put `DATABENTO_API_KEY` in a local `.env` file. Git ignores that file. Then run these with `python -m trading_research.futures.connections`:

| Command | What it does |
| --- | --- |
| `status` | Checks local setup without contacting anyone |
| `history-quote MNQ` | Gets the price of the 2016 to 2024 history for free. Use `MGC` for gold |
| `history-download MNQ --max-usd 11 --confirm-billable` | Buys it, up to the limit you set. Adding `--retry-pending` after an interruption may charge that year twice |
| `history-study MNQ --confirm-development` | Tests the starting rules and saves one report |

Then select **Start big search** in the app. It takes about an hour, saves progress and keeps running if you close the window.

The daily idea search is optional. `python -m trading_research.futures.loop` asks Claude for up to three ideas per market through a signed-in Claude Code subscription, and [schedule-futures.ps1](schedule-futures.ps1) runs it on weekdays at 18:00. It pauses once a big search has started, after 100 new ideas per market, or when an idea passes.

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
