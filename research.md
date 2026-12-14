# Research log

Every strategy the skeptic checked, pass or fail. Newest at the bottom.

## 2026-12-14 · Breakout (breakout entry=55 exit=20) · Failed

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.21 vs SPY 0.69 · 188 trades, net 7.1% |
| Settings sweep | yes | 62% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.48 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.76 vs SPY 0.69 · Watchlist |
| 20bp costs | no | Sharpe 0.09 vs SPY 0.69 |
| Without best stock | no | Sharpe 0.09 vs SPY 0.69 · dropped XLE |
| One more day of delay | no | Sharpe -0.05 vs SPY 0.69 |
| Conservative drawdown | no | worst drop -10.5%, paused |

## 2026-12-14 · Connors RSI2 pullback (rsi_pullback rsi=2 trend=200 oversold=10 exit=5) · Failed

Buy when short-period RSI falls below `oversold` while the close is still above its `trend`-session average, and sell when the close rises above its `exit`-session average. Sector ETFs in long-term uptrends tend to bounce after sharp short-term dips, which gives a mean-reversion edge that the failed trend-following tests don't capture. Source: Connors & Alvarez, 'Short Term Trading Strategies That Work' (2008), RSI(2) strategy

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.22 vs SPY 0.64 · 387 trades, net 4.7% |
| Settings sweep | yes | 92% of 74 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.73 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.77 vs SPY 0.64 · Watchlist |
| 20bp costs | no | Sharpe -0.24 vs SPY 0.64 |
| Without best stock | no | Sharpe 0.12 vs SPY 0.64 · dropped XLY |
| One more day of delay | no | Sharpe 0.24 vs SPY 0.64 |
| Conservative drawdown | yes | worst drop -8.3% |

## 2026-12-14 · Time-series momentum 12-1 (ts_momentum lookback=252 skip=21) · Failed

Hold a stock or ETF while its return from 12 months ago to 1 month ago is positive. Sell when that return is zero or negative. Skipping the latest month avoids short-term reversal, and absolute momentum has historically cut drawdowns in trend-following. Source: Moskowitz, Ooi, Pedersen (2012), 'Time Series Momentum', Journal of Financial Economics; Jegadeesh & Titman (1993) for the skip-month

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.07 vs SPY 0.60 · 91 trades, net 1.2% |
| Settings sweep | yes | 71% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.67 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.63 vs SPY 0.60 · Watchlist |
| 20bp costs | no | Sharpe 0.03 vs SPY 0.60 |
| Without best stock | no | Sharpe -0.00 vs SPY 0.60 · dropped XLK |
| One more day of delay | no | Sharpe 0.12 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -11.1%, paused |

## 2026-12-14 · Sector relative momentum rank (rank_momentum lookback=126 top=3 hold=6) · Failed

Each day, rank all stocks and ETFs by their trailing 126-session return. Buy those ranked in the top 3 and sell once the rank drops below 6, so the wide gap between the two ranks cuts turnover. Industries that have recently outperformed tend to keep outperforming over the next 1 to 12 months, and the cross-sectional ranking holds a relative winner even when the market falls, which time-series momentum does not. Source: Moskowitz & Grinblatt (1999), 'Do Industries Explain Momentum?', Journal of Finance; Faber (2010), 'Relative Strength Strategies for Investing'

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.68 vs SPY 0.65 · 61 trades, net 38.0% |
| Settings sweep | yes | 70% of 44 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.83 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.90 vs SPY 0.65 · Watchlist |
| 20bp costs | no | Sharpe 0.65 vs SPY 0.65 |
| Without best stock | yes | Sharpe 0.68 vs SPY 0.65 · dropped XLK |
| One more day of delay | no | Sharpe 0.65 vs SPY 0.65 |
| Conservative drawdown | no | worst drop -13.2%, paused |

## 2026-12-14 · Turn-of-month effect (turn_of_month before=4 after=3) · Failed

Buy at the close `before` sessions before month-end, so the fill is the next open. Sell at the close of the `after`-th session of the new month. Month-turn inflows from pension, salary and fund flows have historically produced most of the equity premium in those few days. Source: Lakonishok & Smidt 1988, 'Are Seasonal Anomalies Real?'; McConnell & Xu 2008, 'Equity Returns at the Turn of the Month', Financial Analysts Journal

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.84 vs SPY 0.77 · 246 trades, net 24.1% |
| Settings sweep | yes | 88% of 8 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe -0.26 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe 0.77 vs SPY 0.77 · Watchlist |
| 20bp costs | no | Sharpe 0.52 vs SPY 0.77 |
| Without best stock | no | Sharpe 0.71 vs SPY 0.77 · dropped XLE |
| One more day of delay | yes | Sharpe 0.93 vs SPY 0.77 |
| Conservative drawdown | yes | worst drop -6.1% |

## 2026-12-14 · Industry 52-week high nearness (high_nearness_rank lookback=252 top=3 exit_rank=5) · Failed

Each day, rank the sector ETFs by close divided by their highest close over the last `lookback` sessions; buy those ranked in the top `top`, and sell only when they drop below rank `exit_rank`, so the buffer cuts turnover. George and Hwang (2004), and later industry-level work (Pacific-Basin Finance Journal 2015), find that how close a price sits to its 52-week high predicts returns better than past returns do, because investors anchor on the high and react slowly to good news. Source: George & Hwang (2004), 'The 52-Week High and Momentum Investing', Journal of Finance 59(5); industry version: https://ideas.repec.org/a/eee/pacfin/v32y2015icp111-130.html

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.66 vs SPY 0.60 · 192 trades, net 26.3% |
| Settings sweep | yes | 74% of 39 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.50 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.72 vs SPY 0.60 · Watchlist |
| 20bp costs | no | Sharpe 0.53 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.58 vs SPY 0.60 · dropped XLY |
| One more day of delay | yes | Sharpe 0.65 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -10.3%, paused |

## 2026-12-14 · Low beta sector rank (low_beta_rank window=252 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, buy the `top` holdings with the lowest rolling beta to SPY over `window` sessions, and sell any holding whose beta rank rises above `exit_rank`. Leverage-constrained investors bid up high-beta assets, so low-beta assets have historically earned better risk-adjusted returns (betting against beta). Rebalancing on a schedule with a wider exit band keeps turnover and cost drag low. Source: Frazzini & Pedersen (2014), 'Betting Against Beta', Journal of Financial Economics 111(1):1-25; Baker, Bradley & Wurgler (2011), 'Benchmarks as Limits to Arbitrage', Financial Analysts Journal

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.61 vs SPY 0.60 · 1 trades, net 21.0% |
| Settings sweep | yes | 99% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.77 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe 0.47 vs SPY 0.60 · Watchlist |
| 20bp costs | yes | Sharpe 0.60 vs SPY 0.60 |
| Without best stock | yes | Sharpe 0.61 vs SPY 0.60 · dropped XLE |
| One more day of delay | yes | Sharpe 0.61 vs SPY 0.60 |
| Conservative drawdown | yes | worst drop -9.8% |

## 2026-12-14 · Volatility-managed sector hold (vol_managed vol=21 base=252 exit_pct=125) · Failed

Buy an ETF when its 21-day realized volatility falls below its own 252-day median, and sell when it rises above 125% of that median. Moreira and Muir found that volatility rises quickly while expected returns do not rise with it, so being invested only in calmer periods should improve risk-adjusted returns and avoid the crash-prone high-volatility stretches. Source: Moreira, A. and Muir, T. (2017), Volatility-Managed Portfolios, Journal of Finance 72(4), 1611-1644

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.78 vs SPY 0.60 · 97 trades, net 37.5% |
| Settings sweep | yes | 94% of 99 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.93 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.91 vs SPY 0.60 · Watchlist |
| 20bp costs | yes | Sharpe 0.74 vs SPY 0.60 |
| Without best stock | yes | Sharpe 0.80 vs SPY 0.60 · dropped XLE |
| One more day of delay | yes | Sharpe 0.77 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -12.1%, paused |

## 2026-12-14 · Faber 10-month SMA monthly timing (monthly_sma_timing sma=210) · Failed

On the last trading day of each month, buy each sector ETF whose close is above its 210-session simple moving average (about 10 months) and sell any that close below it; between month-ends, nothing changes. Faber found that checking the trend once a month cut drawdowns sharply while keeping most of the return, and it trades far less often than daily trend rules, so it should hold up better against costs and one extra day of delay. Source: Faber, M. (2007), A Quantitative Approach to Tactical Asset Allocation, Journal of Wealth Management; SSRN 962461

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.77 vs SPY 0.64 · 52 trades, net 44.4% |
| Settings sweep | yes | 100% of 4 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.58 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.91 vs SPY 0.64 · Watchlist |
| 20bp costs | yes | Sharpe 0.73 vs SPY 0.64 |
| Without best stock | yes | Sharpe 0.70 vs SPY 0.64 · dropped XLE |
| One more day of delay | yes | Sharpe 0.83 vs SPY 0.64 |
| Conservative drawdown | yes | worst drop -9.2% |

## 2026-12-14 · Same-month seasonality sector rank (seasonality_rank years=5 top=3) · Failed

At each month end, rank the sector ETFs by their average return in the coming calendar month over the past `years` years, then hold the top `top` for that month and sell the rest. Heston and Sadka, and Keloharju, Linnainmaa and Nyberg, found that an asset's past returns in the same calendar month predict its return in that month again. The effect also shows up in industry portfolios and is not explained by momentum, low beta or calendar timing, so it is new to this research log. Source: Keloharju, Linnainmaa & Nyberg (2016), 'Return Seasonalities', Journal of Finance 71(4); Heston & Sadka (2008), 'Seasonality in the cross-section of stock returns', JFE 87(2)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 1.10 vs SPY -0.54 · 14 trades, net 4.5% |
| Settings sweep | no | 0% of 8 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.67 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe -0.48 vs SPY -0.54 · Watchlist |
| 20bp costs | yes | Sharpe 1.01 vs SPY -0.54 |
| Without best stock | yes | Sharpe 0.40 vs SPY -0.54 · dropped XLF |
| One more day of delay | yes | Sharpe 0.97 vs SPY -0.54 |
| Conservative drawdown | yes | worst drop -2.8% |

## 2026-12-14 · Sector residual momentum 12-1 (residual_momentum_rank window=252 lookback=231 skip=21 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, rank sectors by their 12-1 month return after removing SPY exposure, using a rolling 252-day beta. The sum of the leftover daily returns is divided by their volatility. Buy the top 3 and sell any holding that falls below rank 5. Blitz, Huij and Martens found that momentum built from returns with market beta removed is about twice as strong as total-return momentum and has much smaller crash risk. A plain sector momentum rank failed partly because it loaded on market beta and broke down in held-out years. Source: Blitz, Huij & Martens (2011), 'Residual Momentum', Journal of Empirical Finance 18(3):506-521

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.71 vs SPY 0.53 · 18 trades, net 26.2% |
| Settings sweep | yes | 85% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.76 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe 0.52 vs SPY 0.53 · Watchlist |
| 20bp costs | yes | Sharpe 0.70 vs SPY 0.53 |
| Without best stock | no | Sharpe 0.52 vs SPY 0.53 · dropped XLK |
| One more day of delay | yes | Sharpe 0.71 vs SPY 0.53 |
| Conservative drawdown | yes | worst drop -9.9% |

## 2026-12-14 · Sector MAX lottery avoidance (max_effect_rank window=21 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, rank the sector ETFs by their largest single-day return over the past `window` sessions. Buy the `top` with the smallest maximum return and sell any holding that falls below rank `exit_rank`. Bali, Cakici and Whitelaw found that investors overpay for lottery-like assets with extreme daily gains, so assets with low recent MAX earn higher future returns. Source: Bali, Cakici & Whitelaw (2011), 'Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns', Journal of Financial Economics 99(2):427-446

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.76 vs SPY 0.76 · 75 trades, net 27.5% |
| Settings sweep | yes | 76% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.54 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe 0.71 vs SPY 0.76 · Watchlist |
| 20bp costs | no | Sharpe 0.71 vs SPY 0.76 |
| Without best stock | no | Sharpe 0.69 vs SPY 0.76 · dropped XLY |
| One more day of delay | yes | Sharpe 0.83 vs SPY 0.76 |
| Conservative drawdown | yes | worst drop -7.6% |

## 2026-12-14 · Sector frog-in-the-pan momentum (fip_momentum_rank lookback=252 skip=21 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, look only at sectors with a positive 12-1 month return. Rank them by information discreteness, ID = sign(return) x (% of down days - % of up days), and buy the top `top` with the lowest ID, which are the smoothest, most continuous winners. Sell a sector when it falls below rank `exit_rank` or its 12-1 return turns non-positive. Da, Gurun and Warachka show that momentum built from many small, steady moves gets less attention from investors, so it lasts longer and reverses less than momentum from a few large jumps. Source: Da, Gurun & Warachka (2014), 'Frog in the Pan: Continuous Information and Momentum', Review of Financial Studies 27(7):2171-2218

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.70 vs SPY 0.60 · 24 trades, net 31.6% |
| Settings sweep | no | 44% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.81 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.83 vs SPY 0.60 · Watchlist |
| 20bp costs | yes | Sharpe 0.68 vs SPY 0.60 |
| Without best stock | yes | Sharpe 0.60 vs SPY 0.60 · dropped XLK |
| One more day of delay | yes | Sharpe 0.69 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -12.8%, paused |

## 2026-12-14 · Halloween Sell in May sector hold (halloween_season start=11 end=4) · Failed

Each ETF is bought at the close of the last session before the `start` month (November) and sold at the close of the last session of the `end` month (April). It holds only from November to April and stays in cash from May to October. Bouman and Jacobsen found that November-to-April returns beat May-to-October returns in 36 of 37 markets, and Jacobsen and Visaltanachoti found the gap is largest in cyclical sectors, so this calendar rule should cut drawdown and has no price parameters to overfit. Source: Bouman & Jacobsen (2002), 'The Halloween Indicator, Sell in May and Go Away: Another Puzzle', American Economic Review 92(5); Jacobsen & Visaltanachoti (2009), 'The Halloween Effect in US Sectors', Financial Review 44(3)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.38 vs SPY 0.71 · 18 trades, net 11.9% |
| Settings sweep | no | 45% of 11 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.53 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe 0.39 vs SPY 0.71 · Watchlist |
| 20bp costs | no | Sharpe 0.38 vs SPY 0.70 |
| Without best stock | no | Sharpe 0.49 vs SPY 0.71 · dropped XLF |
| One more day of delay | no | Sharpe 0.43 vs SPY 0.71 |
| Conservative drawdown | no | worst drop -13.8%, paused |

## 2026-12-14 · Sector moving average distance rank (mad_rank fast=21 slow=200 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, rank the sector ETFs by moving average distance: the 21-day average close divided by the 200-day average close. Buy the top 3 and sell any holding that falls below rank 5. Avramov, Kaplanski and Subrahmanyam find that this ratio predicts returns beyond standard momentum, because investors anchor on long-run price levels and react slowly to news, and the signal is reported to hold up out of sample and with fewer crash episodes. Source: Avramov, Kaplanski & Subrahmanyam (2021), 'Moving Average Distance as a Predictor of Equity Returns', Review of Financial Economics / SSRN 3111334

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.83 vs SPY 0.64 · 34 trades, net 36.9% |
| Settings sweep | no | 53% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.64 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.90 vs SPY 0.64 · Watchlist |
| 20bp costs | yes | Sharpe 0.81 vs SPY 0.64 |
| Without best stock | no | Sharpe 0.56 vs SPY 0.64 · dropped XLK |
| One more day of delay | yes | Sharpe 0.79 vs SPY 0.64 |
| Conservative drawdown | yes | worst drop -8.8% |

## 2026-12-14 · Momentum turning points dual horizon (turning_point_momentum fast=21 slow=252) · Failed

Buy an ETF when its fast (21-day) and slow (252-day) returns are both positive, which marks a confirmed bull state. Sell only when both are negative, a confirmed bear state, and keep the current position while the two disagree. Goulding, Harvey and Mazzoleni found that trend-following loses most of its money at turning points, where fast and slow momentum disagree. Waiting for both horizons to agree should avoid whipsaws that a single 12-1 signal suffers. Source: Goulding, Harvey & Mazzoleni (2023), 'Momentum Turning Points', Journal of Financial Economics; SSRN 3489539

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.03 vs SPY 0.60 · 54 trades, net 0.1% |
| Settings sweep | yes | 88% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.70 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.73 vs SPY 0.60 · Watchlist |
| 20bp costs | no | Sharpe -0.01 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.40 vs SPY 0.60 · dropped XLK |
| One more day of delay | no | Sharpe -0.06 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -10.4%, paused |

## 2026-12-14 · Connors Double Seven (double_seven trend=200 window=7) · Failed

Buy when the close is above its 200-day simple moving average and is the lowest close of the last 7 sessions. Sell when the close is the highest of the last 7 sessions. Short pullbacks inside an uptrend tend to snap back, and Connors and Alvarez report this pattern working on broad index ETFs. The exit is a price-channel high rather than an oscillator threshold, so it holds trades longer than the RSI2 rule that already failed. Source: Larry Connors and Cesar Alvarez, Short Term Trading Strategies That Work (2009), chapter on the Double 7s strategy

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.30 vs SPY 0.64 · 477 trades, net 10.9% |
| Settings sweep | no | 29% of 14 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.78 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.83 vs SPY 0.64 · Watchlist |
| 20bp costs | no | Sharpe -0.33 vs SPY 0.64 |
| Without best stock | no | Sharpe 0.22 vs SPY 0.64 · dropped XLE |
| One more day of delay | no | Sharpe 0.20 vs SPY 0.64 |
| Conservative drawdown | no | worst drop -13.3%, paused |

## 2026-12-14 · Industry 1-month momentum rank (short_industry_momentum lookback=21 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, rank the sector ETFs by their return over the past 21 sessions. Buy the top 3 and sell any holding that falls below rank 5. Moskowitz and Grinblatt found that industry momentum is strongest at the 1-month horizon, where it continues rather than reverses as single stocks do, because industry returns drift slowly as news spreads across related firms. Source: Moskowitz, T. and Grinblatt, M. (1999), 'Do Industries Explain Momentum?', Journal of Finance 54(4), 1249-1290

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.25 vs SPY 0.76 · 109 trades, net 8.9% |
| Settings sweep | yes | 86% of 109 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 1.00 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.88 vs SPY 0.76 · Watchlist |
| 20bp costs | no | Sharpe 0.18 vs SPY 0.76 |
| Without best stock | no | Sharpe 0.30 vs SPY 0.76 · dropped XLK |
| One more day of delay | no | Sharpe 0.20 vs SPY 0.76 |
| Conservative drawdown | no | worst drop -11.3%, paused |

## 2026-12-14 · Sector breadth thrust hold (breadth_thrust window=10 low=40 high=62 hold=126) · Failed

Adapting Zweig's breadth thrust to the nine sectors: when the 10-day EMA of the share of sectors closing up jumps from below 40% to above 62% within 10 sessions, buy every sector, then sell once 126 sessions pass with no new thrust. Zweig found these rare, broad surges of buying near the end of a selloff usually started strong multi-month advances, which gives a regime-entry signal that differs from the per-stock trend, momentum and seasonal rules already tested. Source: Martin Zweig, Winning on Wall Street (1986), Breadth Thrust indicator

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.81 vs SPY 0.72 · 12 trades, net 80.7% |
| Settings sweep | no | 35% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.96 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.78 vs SPY 0.72 · Watchlist |
| 20bp costs | yes | Sharpe 0.80 vs SPY 0.72 |
| Without best stock | no | Sharpe 0.72 vs SPY 0.72 · dropped XLK |
| One more day of delay | yes | Sharpe 0.80 vs SPY 0.72 |
| Conservative drawdown | no | worst drop -14.9%, paused |

## 2026-12-14 · Sector weekly short-term reversal (reversal_rank lookback=5 top=2 exit_rank=4 step=5) · Failed

Every `step` sessions, rank the sector ETFs by their `lookback`-session return and buy the `top` weakest ones. Sell a holding on a later rebalance day once it is no longer among the `exit_rank` weakest. Lehmann (1990) and Jegadeesh (1990) found that weekly and monthly losers outperform winners over the following week. Their explanation is short-lived overreaction and liquidity pressure that reverses, which should also affect whole sectors rotated through ETFs. Source: Lehmann (1990), 'Fads, Martingales, and Market Efficiency', Quarterly Journal of Economics 105(1); Jegadeesh (1990), 'Evidence of Predictable Behavior of Security Returns', Journal of Finance 45(3)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.68 vs SPY 0.74 · 425 trades, net 23.3% |
| Settings sweep | no | 46% of 26 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.71 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.77 vs SPY 0.74 · Watchlist |
| 20bp costs | no | Sharpe 0.33 vs SPY 0.74 |
| Without best stock | no | Sharpe 0.58 vs SPY 0.74 · dropped XLK |
| One more day of delay | no | Sharpe 0.68 vs SPY 0.74 |
| Conservative drawdown | no | worst drop -11.5%, paused |

## 2026-12-14 · Market-state sector momentum (market_state_momentum lookback=126 state=252 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, buy the sectors ranked in the top 3 by 126-session return, but only when SPY's 252-session return is positive. Sell holdings that fall below rank 5, and sell everything at a rebalance where SPY's 252-session return is negative. Cooper, Gutierrez and Hameed found that momentum profits appear only after the market has been rising and turn negative after down markets, so this filter should skip the momentum crashes that hurt the plain sector rank test on held-out years and drawdown. Source: Cooper, Gutierrez & Hameed (2004), 'Market States and Momentum', Journal of Finance 59(3):1345-1365

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.45 vs SPY 0.61 · 44 trades, net 15.2% |
| Settings sweep | yes | 77% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.56 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.74 vs SPY 0.61 · Watchlist |
| 20bp costs | no | Sharpe 0.42 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.45 vs SPY 0.61 · dropped XLK |
| One more day of delay | no | Sharpe 0.43 vs SPY 0.61 |
| Conservative drawdown | no | worst drop -11.9%, paused |

## 2026-12-14 · Sector long-term reversal 3y (long_term_reversal_rank lookback=756 skip=21 top=3 exit_rank=5 step=21) · Fragile

Every 21 sessions, rank the sectors by their return from 756 to 21 sessions ago. Buy the 3 weakest, and sell a holding once it leaves the weakest 5. Investors overreact to multi-year bad news, so long-run losers tend to beat long-run winners over the next few years. Source: De Bondt & Thaler (1985), 'Does the Stock Market Overreact?', Journal of Finance 40(3); Moskowitz & Grinblatt (1999), 'Do Industries Explain Momentum?', Journal of Finance 54(4)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.80 vs SPY 0.50 · 5 trades, net 21.9% |
| Settings sweep | yes | 75% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | yes | Sharpe 1.17 vs SPY 1.16 · from 2023-01-03 |
| Other group | no | Sharpe -0.05 vs SPY 0.50 · Watchlist |
| 20bp costs | yes | Sharpe 0.79 vs SPY 0.50 |
| Without best stock | yes | Sharpe 0.73 vs SPY 0.50 · dropped XLF |
| One more day of delay | yes | Sharpe 0.79 vs SPY 0.50 |
| Conservative drawdown | no | worst drop -11.4%, paused |

## 2026-12-14 · Sector Sharpe-ratio momentum rank (sharpe_momentum_rank lookback=126 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, rank sectors by their `lookback`-session return divided by the standard deviation of their daily returns over the same window; buy the top `top` and sell any holding that falls below rank `exit_rank`. Ranking on risk-adjusted return instead of raw return favors steady trends over volatile spikes, which reportedly cuts momentum crashes and turnover, and should help where raw sector momentum failed on held-out years and costs. Source: Rachev, Jasic, Stoyanov & Fabozzi (2007), Momentum strategies based on reward-risk stock selection criteria, Journal of Banking & Finance 31(8):2325-2346

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.62 vs SPY 0.65 · 40 trades, net 28.9% |
| Settings sweep | yes | 90% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.72 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 1.06 vs SPY 0.65 · Watchlist |
| 20bp costs | no | Sharpe 0.59 vs SPY 0.65 |
| Without best stock | no | Sharpe 0.19 vs SPY 0.65 · dropped XLK |
| One more day of delay | no | Sharpe 0.64 vs SPY 0.65 |
| Conservative drawdown | no | worst drop -12.1%, paused |

## 2026-12-14 · Sector momentum acceleration rank (acceleration_rank half=63 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, score each sector by acceleration: its return over the last `half` sessions minus its return over the `half` sessions before that. Buy the `top` highest scores and sell any holding that drops below rank `exit_rank`. Ardila, Forro and Sornette report that a rising trend (convexity in recent prices) predicts returns better than plain momentum, because a speeding-up trend captures investors' slow reaction to news that keeps getting better. Source: Ardila-Alvarez, Forro & Sornette (2021), 'The acceleration effect and Gamma factor in asset pricing', Physica A 569; SSRN 2730962

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.62 vs SPY 0.65 · 82 trades, net 24.3% |
| Settings sweep | yes | 63% of 109 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.78 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.72 vs SPY 0.65 · Watchlist |
| 20bp costs | no | Sharpe 0.54 vs SPY 0.65 |
| Without best stock | yes | Sharpe 0.76 vs SPY 0.65 · dropped XLE |
| One more day of delay | no | Sharpe 0.58 vs SPY 0.65 |
| Conservative drawdown | yes | worst drop -8.3% |

## 2026-12-14 · Antonacci dual momentum sectors (dual_momentum_rank lookback=252 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, buy the 3 sectors with the highest 252-day return, but only if that return is positive. Sell a holding when it drops out of the top 5 or its 252-day return turns negative. Relative momentum picks the leading sectors, and the absolute-momentum check moves to cash in broad bear markets. Antonacci reports this combination cut drawdowns sharply compared with relative momentum alone. Source: Gary Antonacci, Dual Momentum Investing (McGraw-Hill, 2014); Antonacci, 'Risk Premia Harvesting Through Dual Momentum', SSRN 2042750 (2012)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.33 vs SPY 0.60 · 19 trades, net 11.4% |
| Settings sweep | yes | 94% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.71 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.68 vs SPY 0.60 · Watchlist |
| 20bp costs | no | Sharpe 0.31 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.49 vs SPY 0.60 · dropped XLK |
| One more day of delay | no | Sharpe 0.35 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -15.3%, paused |

## 2026-12-14 · Sector low idiosyncratic volatility (idio_vol_rank window=63 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, measure each sector ETF's residual volatility against SPY over `window` days of daily returns. Buy the `top` sectors with the lowest residual volatility and sell any that fall below rank `exit_rank`. Ang, Hodrick, Xing and Zhang found that assets with high idiosyncratic volatility earn low future returns, because investors overpay for lottery-like risk. That would make the quietest sectors the better holdings. Source: Ang, Hodrick, Xing, Zhang (2006), 'The Cross-Section of Volatility and Expected Returns', Journal of Finance 61(1)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.60 vs SPY 0.67 · 13 trades, net 33.8% |
| Settings sweep | yes | 94% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 1.02 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.79 vs SPY 0.67 · Watchlist |
| 20bp costs | no | Sharpe 0.59 vs SPY 0.67 |
| Without best stock | no | Sharpe 0.55 vs SPY 0.67 · dropped XLY |
| One more day of delay | no | Sharpe 0.62 vs SPY 0.67 |
| Conservative drawdown | no | worst drop -18.2%, paused |

## 2026-12-14 · Sector intermediate momentum 12-7 (intermediate_momentum_rank lookback=252 skip=126 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, rank the sector ETFs by their return from 12 months ago to 6 months ago. The most recent six months are left out. Buy the top 3 and sell any held sector that falls below rank 5. Novy-Marx found that momentum comes mostly from these older returns, not recent ones, and the recent months hold the short-term reversal noise that hurt earlier 12-1 and 6-month momentum tests. Source: Novy-Marx, R. (2012), 'Is momentum really momentum?', Journal of Financial Economics 103(3), 429-453

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | yes | Sharpe 0.80 vs SPY 0.60 · 38 trades, net 35.6% |
| Settings sweep | no | 52% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 1.12 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.69 vs SPY 0.60 · Watchlist |
| 20bp costs | yes | Sharpe 0.77 vs SPY 0.60 |
| Without best stock | yes | Sharpe 0.79 vs SPY 0.60 · dropped XLK |
| One more day of delay | yes | Sharpe 0.78 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -12.0%, paused |

## 2026-12-14 · Sector betting against correlation (low_correlation_rank window=252 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, rank sectors by the correlation of their daily returns with SPY over the past `window` sessions. Buy the `top` sectors with the lowest correlation and sell any holding that drops below rank `exit_rank`. Asness, Frazzini, Gormsen and Pedersen find that the low-risk premium comes mostly from low correlation rather than low volatility. Constrained, leverage-averse investors overpay for assets that move closely with the market, so low-correlation assets tend to earn higher risk-adjusted returns. Source: Asness, Frazzini, Gormsen & Pedersen (2020), 'Betting Against Correlation: Testing Theories of the Low-Risk Effect', Journal of Financial Economics 135(3)

Group: Sector ETFs

| Check | Passed | Detail |
|---|---|---|
| Training years | no | Sharpe 0.52 vs SPY 0.60 · 2 trades, net 17.1% |
| Settings sweep | yes | 98% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.81 vs SPY 1.16 · from 2023-01-03 |
| Other group | yes | Sharpe 0.62 vs SPY 0.60 · Watchlist |
| 20bp costs | no | Sharpe 0.51 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.47 vs SPY 0.60 · dropped XLF |
| One more day of delay | no | Sharpe 0.53 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -10.8%, paused |

## 2026-12-14 · Cross-asset low skewness rank (skewness_rank window=252 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, rank the ETFs by the skewness of their daily returns over the past 252 sessions. Buy the 3 with the lowest skew and sell any holding that falls out of the lowest 5. Investors overpay for lottery-like, positively skewed assets, so low-skew assets earn a premium. Baltas and Salinas found this effect in equity, bond and commodity futures, with low correlation to momentum. Source: Baltas, N. and Salinas, G. (2019), 'Cross-Asset Skew', SSRN 3505422; summary at https://www.cxoadvisory.com/volatility-effects/skewness-a-pervasive-return-predictor

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.8 years from 2017-03-21 after warmup (need 3) |
| Training years | no | Sharpe 0.60 vs SPY 0.60 · 17 trades, net 26.0% |
| Settings sweep | yes | 81% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 1.01 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | yes | Sharpe 0.67 vs SPY 0.60 · Global assets |
| 20bp costs | no | Sharpe 0.59 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.52 vs SPY 0.60 · dropped IWM |
| One more day of delay | no | Sharpe 0.56 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -12.8%, paused |

## 2026-12-14 · Han-Yang-Zhou 10-day MA timing (crossover fast=1 slow=10) · Failed

Buy when the close crosses above its 10-day simple moving average, and sell when it crosses back below. Han, Yang and Zhou found that short moving-average timing pays off most in volatile, hard-to-value assets such as EEM, IWM, DBC and VNQ, where information spreads slowly, and its quick exits cut losses on reversals that 50/200 and 10-month rules react to too late. Source: Han, Yang & Zhou (2013), A New Anomaly: The Cross-Sectional Profitability of Technical Analysis, Journal of Financial and Quantitative Analysis 48(5), 1433-1461

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.9 years from 2016-01-25 after warmup (need 3) |
| Training years | no | Sharpe 0.10 vs SPY 0.73 · 1199 trades, net 2.4% |
| Settings sweep | yes | 75% of 4 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.80 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.45 vs SPY 0.73 · Global assets |
| 20bp costs | no | Sharpe -0.63 vs SPY 0.73 |
| Without best stock | no | Sharpe -0.14 vs SPY 0.73 · dropped DBC |
| One more day of delay | no | Sharpe 0.06 vs SPY 0.73 |
| Conservative drawdown | no | worst drop -10.0%, paused |

## 2026-12-14 · Keller 13612W absolute momentum (momentum_13612w month=21) · Failed

Every `month` sessions, compute Keller's 13612W score: 12x the 1-month return, plus 4x the 3-month, 2x the 6-month and 1x the 12-month return. Hold the asset while the score is positive and sell when it turns negative. Weighting recent months more heavily should catch trend reversals sooner than 12-1 momentum or the 10-month SMA, and checking only once a month should cut the whipsaw that sank the daily trend rules. Source: Keller & Keuning (2017), 'Breadth Momentum and Vigilant Asset Allocation (VAA)', SSRN 3002624

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.9 years from 2017-02-10 after warmup (need 3) |
| Training years | no | Sharpe 0.31 vs SPY 0.62 · 75 trades, net 8.3% |
| Settings sweep | yes | 100% of 4 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe -0.00 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.26 vs SPY 0.62 · Global assets |
| 20bp costs | no | Sharpe 0.25 vs SPY 0.62 |
| Without best stock | no | Sharpe 0.12 vs SPY 0.62 · dropped DBC |
| One more day of delay | no | Sharpe 0.43 vs SPY 0.62 |
| Conservative drawdown | yes | worst drop -9.2% |

## 2026-12-14 · Kaufman efficiency ratio trend (efficiency_ratio_trend window=20 threshold=30) · Failed

Buy when the 20-session net price change is positive and Kaufman's efficiency ratio is above 0.30. The ratio is the absolute net change divided by the sum of absolute daily changes. Sell when the 20-session net change turns negative. A high ratio marks a smooth, low-noise trend, so the filter should avoid the choppy markets where whipsaw losses hurt plain moving-average and breakout systems. Source: Perry J. Kaufman, Smarter Trading (McGraw-Hill, 1995) and Trading Systems and Methods, 5th ed. (Wiley, 2013), efficiency ratio chapter

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.9 years from 2016-02-11 after warmup (need 3) |
| Training years | no | Sharpe 0.38 vs SPY 0.77 · 236 trades, net 10.4% |
| Settings sweep | yes | 96% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.56 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.38 vs SPY 0.77 · Global assets |
| 20bp costs | no | Sharpe 0.14 vs SPY 0.77 |
| Without best stock | no | Sharpe 0.21 vs SPY 0.77 · dropped DBC |
| One more day of delay | no | Sharpe 0.36 vs SPY 0.77 |
| Conservative drawdown | yes | worst drop -5.6% |

## 2026-12-14 · Connors RSI2 pullback in uptrend (rsi2_pullback trend=200 window=2 low=10 exit_ma=5) · Failed

Buy when the close is above its 200-day SMA and the 2-day Wilder RSI falls below 10, then sell when the close moves back above its 5-day SMA. Short pullbacks within a long uptrend tend to revert, and the trend filter avoids buying a dip inside a sustained decline, so it should keep the mean-reversion edge while cutting crash exposure. Source: Larry Connors and Cesar Alvarez, Short Term Trading Strategies That Work (TradingMarkets, 2008), ch. 9 RSI 2

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.0 years from 2016-12-16 after warmup (need 3) |
| Training years | no | Sharpe 0.25 vs SPY 0.64 · 306 trades, net 3.2% |
| Settings sweep | no | 32% of 74 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.35 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.21 vs SPY 0.64 · Global assets |
| 20bp costs | no | Sharpe -0.40 vs SPY 0.64 |
| Without best stock | no | Sharpe 0.17 vs SPY 0.64 · dropped EEM |
| One more day of delay | no | Sharpe 0.38 vs SPY 0.64 |
| Conservative drawdown | yes | worst drop -5.0% |

## 2026-12-14 · Kaminski-Lo stop-loss re-entry (stop_loss_reentry window=63 loss=8 regain=1) · Failed

Hold each asset by default, sell when its trailing `window`-session return drops below -`loss` percent, and buy back once that trailing return rises above +`regain` percent. Kaminski and Lo show that this kind of stop-loss adds value when returns are serially correlated, as in trending markets and drawdowns. The gap between the two thresholds stops the rule from trading back and forth. Source: Kaminski, K. and Lo, A. (2014), 'When do stop-loss rules stop losses?', Journal of Financial Markets 18, 234-254

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.7 years from 2016-04-27 after warmup (need 3) |
| Training years | no | Sharpe 0.61 vs SPY 0.67 · 51 trades, net 29.5% |
| Settings sweep | yes | 100% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.49 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.58 vs SPY 0.67 · Global assets |
| 20bp costs | no | Sharpe 0.57 vs SPY 0.67 |
| Without best stock | no | Sharpe 0.49 vs SPY 0.67 · dropped DBC |
| One more day of delay | no | Sharpe 0.58 vs SPY 0.67 |
| Conservative drawdown | no | worst drop -12.3%, paused |

## 2026-12-14 · Zakamulin SMA slope trend filter (sma_slope_trend sma=200 slope=21) · Failed

Buy when the 200-day simple moving average is higher than it was 21 sessions ago and the close is above it. Sell when either condition fails. Zakamulin's study of moving-average rules found that requiring a rising average filters out many of the false entries that plain price-above-SMA rules take in sideways markets, while still catching long trends in equities, bonds and commodities. Source: Zakamulin, V. (2017) Market Timing with Moving Averages: The Anatomy and Performance of Trading Rules, Palgrave Macmillan (chapter on momentum of moving average rules)

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.9 years from 2017-01-25 after warmup (need 3) |
| Training years | yes | Sharpe 0.89 vs SPY 0.63 · 124 trades, net 29.9% |
| Settings sweep | yes | 100% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.58 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | yes | Sharpe 0.73 vs SPY 0.63 · Global assets |
| 20bp costs | yes | Sharpe 0.80 vs SPY 0.63 |
| Without best stock | yes | Sharpe 0.77 vs SPY 0.63 · dropped QQQ |
| One more day of delay | yes | Sharpe 0.90 vs SPY 0.63 |
| Conservative drawdown | yes | worst drop -5.5% |

## 2026-12-14 · Turn-of-the-month hold (turn_of_month before=2 after=3) · Failed

Buy at the close two sessions before month end, so the order fills at the open of the last trading day, then sell at the close of the third trading day of the new month. McConnell and Xu found that almost all US equity excess returns, across many countries and asset classes, came in this four-day window, which they linked to month-end cash flows such as pay and pension contributions being invested. Source: McConnell, J. and Xu, W. (2008), Equity Returns at the Turn of the Month, Financial Analysts Journal 64(2); Lakonishok, J. and Smidt, S. (1988), Are Seasonal Anomalies Real? A Ninety-Year Perspective, Review of Financial Studies 1(4)

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.9 years from 2016-02-11 after warmup (need 3) |
| Training years | no | Sharpe 0.57 vs SPY 0.77 · 246 trades, net 7.8% |
| Settings sweep | no | 50% of 2 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe -0.60 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.54 vs SPY 0.77 · Global assets |
| 20bp costs | no | Sharpe -0.07 vs SPY 0.77 |
| Without best stock | no | Sharpe 0.65 vs SPY 0.77 · dropped EEM |
| One more day of delay | no | Sharpe 0.35 vs SPY 0.77 |
| Conservative drawdown | yes | worst drop -4.6% |

## 2026-12-14 · 52-week high anchor timing (high_anchor_timing window=252 near=5 drop=12) · Failed

Buy when the close is within `near` percent of its highest close over the last `window` sessions. Sell when the close falls more than `drop` percent below that high. Investors anchor on the 52-week high and react slowly to news that pushes prices near it, so assets close to their high tend to keep rising, while a deep fall from the high shows the anchor no longer holds. Source: George and Hwang (2004), The 52-Week High and Momentum Investing, Journal of Finance 59(5); Li and Yu (2012), Investor Attention, Psychological Anchors, and Stock Return Predictability, Journal of Financial Economics 104(2)

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.8 years from 2017-03-20 after warmup (need 3) |
| Training years | yes | Sharpe 0.65 vs SPY 0.60 · 34 trades, net 19.8% |
| Settings sweep | yes | 100% of 74 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.48 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.58 vs SPY 0.60 · Global assets |
| 20bp costs | yes | Sharpe 0.62 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.53 vs SPY 0.60 · dropped DBC |
| One more day of delay | yes | Sharpe 0.77 vs SPY 0.60 |
| Conservative drawdown | yes | worst drop -7.7% |

## 2026-12-14 · Bollinger band trend breakout (bollinger_trend window=20 width=20) · Failed

Buy when the close crosses above the upper Bollinger band (the `window`-day mean plus width/10 standard deviations), and sell when the close falls below the middle band. The rule scales its entry threshold to each asset's own volatility, so it catches real breakouts in calm and volatile markets alike, while the mean exit cuts losers sooner than a channel low. Source: Lento, Gradojevic & Wright (2007), 'Investment information content in Bollinger Bands?', Applied Financial Economics Letters 3(4); Bollinger, 'Bollinger on Bollinger Bands' (2001)

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.9 years from 2016-02-11 after warmup (need 3) |
| Training years | no | Sharpe 0.30 vs SPY 0.77 · 260 trades, net 6.7% |
| Settings sweep | no | 33% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.06 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.18 vs SPY 0.77 · Global assets |
| 20bp costs | no | Sharpe 0.01 vs SPY 0.77 |
| Without best stock | no | Sharpe 0.20 vs SPY 0.77 · dropped DBC |
| One more day of delay | no | Sharpe 0.23 vs SPY 0.77 |
| Conservative drawdown | yes | worst drop -5.5% |

## 2026-12-14 · Moreira-Muir low volatility regime (vol_regime_timing fast=21 slow=252 band=20) · Failed

Hold an ETF while its 21-day realized volatility is below its 252-day realized volatility. Sell when short-term volatility rises more than 20% above the long-run level. Volatility clusters and does not bring higher returns with it, so cutting exposure in high-volatility stretches can raise risk-adjusted returns and avoid crash periods. Source: Moreira, A. and Muir, T. (2017), Volatility-Managed Portfolios, Journal of Finance 72(4), 1611-1644

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.8 years from 2017-03-21 after warmup (need 3) |
| Training years | yes | Sharpe 0.85 vs SPY 0.60 · 93 trades, net 34.9% |
| Settings sweep | yes | 100% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.57 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | yes | Sharpe 1.08 vs SPY 0.60 · Global assets |
| 20bp costs | yes | Sharpe 0.80 vs SPY 0.60 |
| Without best stock | yes | Sharpe 0.78 vs SPY 0.60 · dropped QQQ |
| One more day of delay | yes | Sharpe 0.80 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -13.1%, paused |

## 2026-12-14 · Faber monthly 10-month SMA timing (periodic_sma_timing sma=210 step=21) · Failed

Every 21 sessions, about once a month, buy an asset whose close is above its 210-session (10-month) simple moving average and sell it when the close is below. The rule is checked only on these monthly dates, as in Faber's tactical asset allocation, so the daily whipsaw trades that sank the 10-day MA test are skipped, while the signal still steps aside during long bear markets across stocks, bonds, commodities and REITs. Source: Faber, M. (2007), A Quantitative Approach to Tactical Asset Allocation, Journal of Wealth Management; SSRN 962461

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.9 years from 2017-02-10 after warmup (need 3) |
| Training years | yes | Sharpe 0.75 vs SPY 0.62 · 48 trades, net 29.2% |
| Settings sweep | yes | 75% of 24 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.46 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | yes | Sharpe 0.67 vs SPY 0.62 · Global assets |
| 20bp costs | yes | Sharpe 0.73 vs SPY 0.62 |
| Without best stock | yes | Sharpe 0.63 vs SPY 0.62 · dropped DBC |
| One more day of delay | yes | Sharpe 0.71 vs SPY 0.62 |
| Conservative drawdown | no | worst drop -10.6%, paused |

## 2026-12-14 · Cross-asset same-month seasonality (seasonality_rank years=5 top=3 exit_rank=5 step=21) · Failed

Every `step` sessions, score each ETF by its average return over the next 21 sessions in each of the past `years` years. Buy the `top` highest-scoring ETFs and sell any that drop below rank `exit_rank`. Keloharju, Linnainmaa and Nyberg show that an asset's return in a given calendar month tends to repeat in the same month of later years. They find this across stocks, commodities and country indexes, likely from recurring flows and risk-premium timing. Source: Keloharju, Linnainmaa & Nyberg (2016), 'Return Seasonalities', Journal of Finance 71(4); Heston & Sadka (2008), 'Seasonality in the cross-section of stock returns', JFE

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | no | 1.0 years from 2022-01-07 after warmup (need 3) |
| Training years | yes | Sharpe 0.05 vs SPY -0.67 · 14 trades, net 0.1% |
| Settings sweep | no | 17% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.47 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | yes | Sharpe 0.02 vs SPY -0.67 · Global assets |
| 20bp costs | yes | Sharpe -0.05 vs SPY -0.68 |
| Without best stock | yes | Sharpe 0.04 vs SPY -0.67 · dropped TLT |
| One more day of delay | yes | Sharpe 0.22 vs SPY -0.67 |
| Conservative drawdown | yes | worst drop -4.9% |

## 2026-12-14 · 52-week high proximity rank (high_proximity_rank window=252 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, rank the ETFs by how close each one's close is to its highest close of the past 252 sessions. Buy the top 3 and sell any holding that falls below rank 5. This might work because George and Hwang found that investors anchor on the 52-week high and are slow to react to news, so assets trading near that high tend to keep outperforming, and the effect was stronger than plain past-return momentum. Source: George, T. and Hwang, C.-Y. (2004), The 52-Week High and Momentum Investing, Journal of Finance 59(5), 2145-2176

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.8 years from 2017-03-20 after warmup (need 3) |
| Training years | yes | Sharpe 0.65 vs SPY 0.60 · 30 trades, net 19.5% |
| Settings sweep | yes | 70% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.53 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.35 vs SPY 0.60 · Global assets |
| 20bp costs | yes | Sharpe 0.62 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.43 vs SPY 0.60 · dropped QQQ |
| One more day of delay | yes | Sharpe 0.67 vs SPY 0.60 |
| Conservative drawdown | no | worst drop -10.3%, paused |

## 2026-12-14 · Clenow exp regression momentum (clenow_regression_rank window=90 trend=100 top=3 exit_rank=5 step=5) · Failed

Every `step` sessions, score each ETF by the annualized slope of a least-squares fit to log price over `window` sessions, multiplied by that fit's R-squared. Buy the `top` ranked ETFs with a positive score that close above their `trend`-day average, and sell any that fall below rank `exit_rank` or close under that average. Multiplying by R-squared favors steady trends over jumpy ones, which may make momentum more persistent and drawdowns smaller than raw-return ranking. Source: Andreas Clenow, Stocks on the Move: Beating the Market with Hedge Fund Momentum Strategies (2015), ch. 9-10

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 6.5 years from 2016-06-29 after warmup (need 3) |
| Training years | no | Sharpe 0.67 vs SPY 0.70 · 66 trades, net 19.1% |
| Settings sweep | yes | 90% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe -0.07 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.58 vs SPY 0.70 · Global assets |
| 20bp costs | no | Sharpe 0.60 vs SPY 0.70 |
| Without best stock | no | Sharpe 0.60 vs SPY 0.70 · dropped QQQ |
| One more day of delay | no | Sharpe 0.69 vs SPY 0.70 |
| Conservative drawdown | yes | worst drop -7.5% |

## 2026-12-14 · Frog-in-the-pan smooth momentum (frog_in_pan_rank lookback=252 skip=21 top=3 exit_rank=5 step=21) · Failed

Every 21 sessions, keep only assets with a positive 12-1 month return and rank them by information discreteness: the share of up days minus the share of down days over that window. Buy the top 3 and sell any that fall below rank 5 or lose positive momentum. Da, Gurun and Warachka show that momentum built from many small steady moves persists longer than momentum from a few big jumps, because investors underreact to gradual information. Source: Da, Gurun & Warachka (2014), Frog in the Pan: Continuous Information and Momentum, Review of Financial Studies 27(7)

Group: Asset classes

| Check | Passed | Detail |
|---|---|---|
| Training length | yes | 5.8 years from 2017-03-21 after warmup (need 3) |
| Training years | no | Sharpe 0.45 vs SPY 0.60 · 24 trades, net 13.3% |
| Settings sweep | yes | 73% of 124 nearby settings keep 80% of the Sharpe (need 60%) |
| Held-out years | no | Sharpe 0.97 vs SPY 1.82 · 2023-01-03 to 2024-12-31 |
| Other group | no | Sharpe 0.43 vs SPY 0.60 · Global assets |
| 20bp costs | no | Sharpe 0.43 vs SPY 0.60 |
| Without best stock | no | Sharpe 0.34 vs SPY 0.60 · dropped QQQ |
| One more day of delay | no | Sharpe 0.46 vs SPY 0.60 |
| Conservative drawdown | yes | worst drop -9.8% |
