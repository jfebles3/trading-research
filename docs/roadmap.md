# Research plan

Which strategies hold up after costs on a realistic $5,000 balance? Track return, drawdown and consistency separately. Default to risk-adjusted performance while keeping raw profit and drawdown rankings visible.

## Current foundation

Daily local replay compares three fixed rules on separate watchlist and sector ETF universes. The archived study and exploratory intraday replay remain available. Configurable drawdown profiles apply to individual daily simulations. The combined profile is reserved for the portfolio engine.

Daily forward trials now support prospective registration, fixed exchange sessions, non-overlapping trade counts, benchmark comparisons and an experiment log. See the [trial workflow](../README.md#forward-testing). Actual forward evidence still needs to accumulate.

## Milestones

1. **Forward validation.** Collect daily trial results and review sample adequacy. Define separate criteria for other trading frequencies before admitting them to forward testing.
2. **Portfolio accounting.** Compare equal, risk-weighted and performance-weighted allocations. Each combined method shares one $5,000 budget. Hold untradeable allocations in cash and record why. Preserve separate feasible simulations. Add configurable portfolio-wide limits, automatic exits and review after a drawdown pause.
3. **Paper execution.** Verify partial fills, restarts, duplicate prevention and account reconciliation against a simulator. Require a dedicated clean paper account and explicit admission of each qualified strategy. Only the approved equal-allocation portfolio may send Alpaca paper orders. Preserve existing journals. Keep real-money access out of scope.
4. **Monitoring and uptime.** Add a daily overview, approval queue, independent outage monitoring, urgent emails and one daily digest. Verify account state on restart and skip missed orders. Start locally, then evaluate a no-cost server for rules and simulation. Test overnight recovery with crypto.
5. **AI experiments.** Keep subscription logins on the local PC. Target at least 75% of each subscription for personal use. Verify usage and unattended permissions before enabling automation. No paid fallback. Isolate generated code from credentials and risk controls. Require fresh forward evidence for AI decisions, record missed opportunities and report both actual and matched performance.
6. **Market coverage.** Expand trading frequencies, international sessions and asset classes only with suitable data permissions, broker support and realistic cost, margin and contract models. Track leverage separately.

All milestones after the current foundation are planned work. Keep experiments independent of new spending, and keep data access and accounts private to each installation.
