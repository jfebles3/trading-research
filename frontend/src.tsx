import { CommandDesk, Health, Limits } from "./desk";
import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  CandlestickChart,
  FlaskConical,
  Plus,
  ShieldCheck,
  Database,
  ArrowRight,
  Clock3,
  Microscope,
  BriefcaseBusiness,
  Send,
  Coins,
} from "lucide-react";
import { api, Data } from "./report";
import { MarketChart } from "./market";

import { Page, workspaces, resolve, go, detail } from "./routes";
import { Setup, Options, descriptions } from "./setup";
import { Paper, Research, AiTrial } from "./trading";
import { StrategyManager } from "./manager";
import { Archived, Saved } from "./reports";
import { WalkForward } from "./validation";
import { Models } from "./models";
import { Allocation } from "./allocation";
import { Books } from "./books";
import { Checkpoints } from "./checkpointboard";
import { StressTests } from "./stress";
import { GoldData } from "./golddata";
import { GoldCharts } from "./goldcharts";
const icons = [
  LayoutDashboard,
  Microscope,
  FlaskConical,
  BriefcaseBusiness,
  Send,
  Coins,
];
class Boundary extends React.Component<
  { children: React.ReactNode },
  { error: string }
> {
  state = { error: "" };
  static getDerivedStateFromError(e: Error) {
    return { error: e.message };
  }
  render() {
    return this.state.error ? (
      <div role="alert" className="error">
        {this.state.error}{" "}
        <button onClick={() => location.reload()}>Reload</button>
      </div>
    ) : (
      this.props.children
    );
  }
}
const eastern = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
function ExchangeTime() {
  const [time, setTime] = useState(new Date());
  useEffect(() => {
    const timer = setInterval(() => setTime(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <time className="clock" dateTime={time.toISOString()}>
      <Clock3 />
      {eastern.format(time)} ET
    </time>
  );
}
function App() {
  const [init, set] = useState<Data>(),
    [prefs, save] = useState<Options>(),
    [route, navigate] = useState(() => resolve(location.hash)),
    [rule, select] = useState("Crossover"),
    [error, fail] = useState("");
  const { page, workspace, section, index } = route;
  const remembered = React.useRef<Record<string, Page>>({});
  useEffect(() => {
    const change = () => {
      navigate(resolve(location.hash));
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    remembered.current[workspace.path] = page;
    remembered.current[workspace.path + section[0]] = page;
    document.title = page + " · Trading Research";
  }, [route]);
  async function reload() {
    set(await api("init"));
  }
  useEffect(() => {
    reload().catch((e) => fail(e.message));
  }, []);
  useEffect(() => {
    const timer = setInterval(async () => {
      try {
        const result = await api("cache");
        if (result.cache.refreshed !== init?.cache.refreshed) await reload();
        else set((current) => current && { ...current, update: result.update });
      } catch {
        /* Keep the last successful snapshot during interruptions. */
      }
    }, 60000);
    return () => clearInterval(timer);
  }, [init?.cache.refreshed]);
  if (!init) return <p>{error || "Opening research workspace…"}</p>;
  const setup = page in descriptions || page === "Data & Health";
  const gold = workspace.path === "gold";
  return (
    <div className="shell">
      <div className="mast">
        <button className="brand" onClick={() => go("Command Desk")}>
          <CandlestickChart />
          <b>
            Trading <span>Research</span>
          </b>
        </button>
        <nav aria-label="Workspaces">
          {workspaces.map((w, i) => {
            const Icon = icons[i];
            return (
              <button
                key={w.path}
                title={w.title}
                aria-label={w.title}
                aria-current={index === i ? "page" : undefined}
                onClick={() =>
                  go(remembered.current[w.path] ?? w.sections[0][1])
                }
              >
                <Icon />
                <span>{w.title}</span>
              </button>
            );
          })}
        </nav>
        <div
          className="mode"
          title={
            init.paper?.strategies?.length
              ? "Paper orders on click"
              : "Order routing off"
          }
        >
          <ShieldCheck />
          Paper only
        </div>
        <ExchangeTime />
      </div>
      <main>
        <header>
          <h1>{workspace.title}</h1>
          <i />
          <small>
            <Database />
            {gold
              ? "Gold: saved files only"
              : init.cache.end
                ? "SIP through " + init.cache.end
                : "No SIP cache"}
            {!gold && init.update?.state && init.update.state !== "Updated" && (
              <span className="Warning">{init.update.state}</span>
            )}
          </small>
          <span className="routing">
            {init.paper?.strategies?.length
              ? "Manual paper orders"
              : "Routing off"}
          </span>
          {!gold && (
            <button
              className="primary"
              onClick={() =>
                go(page === "Backtesting" ? "Overview" : "Backtesting")
              }
            >
              {page === "Backtesting" ? <ArrowRight /> : <Plus />}
              {page === "Backtesting" ? "Overview" : "New backtest"}
            </button>
          )}
        </header>
        <article>
          {index !== 0 && (
            <div className="sections" role="group" aria-label="Sections">
              {workspace.sections.map((s) => (
                <button
                  key={s[0]}
                  aria-pressed={s === section}
                  onClick={() =>
                    go(remembered.current[workspace.path + s[0]] ?? s[1])
                  }
                >
                  {s[0]}
                </button>
              ))}
            </div>
          )}
          {section.length > 2 && (
            <div className="inline" role="group" aria-label="Views">
              {section.slice(1).map((v) => (
                <button
                  key={v}
                  aria-pressed={page === v}
                  onClick={() => go(v as Page)}
                >
                  {detail[v as Page] ?? v}
                </button>
              ))}
            </div>
          )}
          <Boundary key={page}>
            {page === "Command Desk" ? (
              <CommandDesk init={init} />
            ) : page === "Market" ? (
              <MarketChart init={init} />
            ) : page === "Paper trading" ? (
              <Paper init={init} />
            ) : page === "AI trial" ? (
              <AiTrial init={init} />
            ) : page === "AI research" ||
              page === "Quant research" ||
              page === "Shared memory" ? (
              <Research reload={reload} page={page} />
            ) : page === "Strategy Manager" ? (
              <StrategyManager />
            ) : page === "Models" ? (
              <Models />
            ) : page === "Simulation books" ? (
              <Books />
            ) : page === "Allocation" ? (
              <Allocation />
            ) : page === "Checkpoints" ? (
              <Checkpoints />
            ) : page === "Walk-forward" ? (
              <WalkForward />
            ) : page === "Stress tests" ? (
              <StressTests />
            ) : page === "Gold data" ? (
              <GoldData />
            ) : page === "Gold charts" ? (
              <GoldCharts />
            ) : setup ? (
              <>
                {page === "Data & Health" && <Health init={init} />}
                <Setup
                  page={page}
                  init={init}
                  settings={prefs || (init as Options)}
                  save={save}
                  reload={reload}
                  go={go}
                />
                {page === "Settings" && <Limits init={init} />}
              </>
            ) : page === "Archived study" && !init.archive ? (
              <section className="pad">
                <h2>No Alpaca archive yet</h2>
                <p>
                  Refresh Alpaca data under Backtesting, then run python -m
                  trading_research.backtest.audit_run in the project
                  environment.
                </p>
              </section>
            ) : page !== "Archived study" && !init.runs.length ? (
              <section className="pad">
                <h2>{page} needs daily returns</h2>
                <p>
                  Run a daily comparison to explore daily results and trading
                  activity.
                </p>
                <button className="primary" onClick={() => go("Backtesting")}>
                  Open backtesting
                </button>
              </section>
            ) : page === "Archived study" ? (
              <Archived rule={rule} select={select} />
            ) : (
              <Saved page={page} init={init} rule={rule} select={select} />
            )}
          </Boundary>
          <div className="credit">
            <a
              href="https://www.tradingview.com/"
              target="_blank"
              rel="noreferrer"
            >
              TradingView Lightweight Charts™
            </a>{" "}
            · Copyright © 2026 TradingView, Inc. ·{" "}
            <a href="/licenses.txt">Licenses</a>
          </div>
        </article>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
