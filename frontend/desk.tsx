import { useState, useEffect, useMemo } from "react";
import {
  ArrowRight,
  ChartCandlestick,
  Inbox,
  Activity,
  ShieldCheck,
  ChartSpline,
  ListFilter,
  CheckCheck,
} from "lucide-react";
import { api, Data } from "./report";
import { money, Plot, pct, num, tone, colorOf } from "./chart";
import { go, Page } from "./routes";
import { compareCurves } from "./comparison";
import { useAction } from "./shared";

function useSnapshot(action: string, id?: string, interval = 60000) {
  const [result, set] = useState<{ data?: Data; error?: string }>({});
  useEffect(() => {
    let active = true,
      timer: number;
    async function load() {
      try {
        const data = await api(action, id ? { id } : {});
        if (active) set({ data });
      } catch (e) {
        if (active) set({ error: (e as Error).message });
      }
      if (active && interval) timer = window.setTimeout(load, interval);
    }
    set({});
    if (action) load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [action, id, interval]);
  return result;
}
function stamp(iso?: string) {
  return iso ? new Date(iso).toLocaleString() : "No record";
}
function massive(init: Data) {
  const m = init.update?.massive;
  return m?.total
    ? m.matched + "/" + m.total + " closes matched"
    : m?.state || "No check recorded";
}
function Link({ page, children }: { page: Page; children: React.ReactNode }) {
  return (
    <button className="link" onClick={() => go(page)}>
      {children}
      <ArrowRight />
    </button>
  );
}
export function Limits({ init }: { init: Data }) {
  const l = init.limits;
  return (
    <section className="pad">
      <h2>Configured limits</h2>
      <p>Simulation overrides apply only to new simulations in this window.</p>
      <div className="sub">
        <span>Position cap {l.max_position_pct * 100}%</span>
        <span>Daily loss limit {l.daily_loss_limit_pct * 100}%</span>
        <span>{l.max_orders_per_run} orders per run</span>
      </div>
      <p>Watchlist · {l.watchlist.join(", ")}</p>
      <h3>Drawdown thresholds</h3>
      {Object.entries(init.drawdown).map(([name, v]: [string, any]) => (
        <div className="deskRow" key={name}>
          <b>{name}</b>
          <span>
            Warn {v.warn * 100}% · Pause {v.pause * 100}%
          </span>
        </div>
      ))}
    </section>
  );
}
export function Health({ init }: { init: Data }) {
  const { data, error } = useSnapshot("desk-status");
  const [clock, setClock] = useState<Data>();
  const { busy, run, alert } = useAction();
  return (
    <section className="pad">
      <h2>Data & health</h2>
      <div className="deskRow">
        <b>Research</b>
        <span>
          {init.runs.length} active backtests ·{" "}
          {Object.keys(init.trials).length} forward trials
        </span>
      </div>
      <div className="deskRow">
        <b>Development</b>
        <span>{init.inventory.development} isolated CSV replays</span>
      </div>
      <div className="deskRow">
        <b>Archive</b>
        <span>
          {init.inventory.alpaca} Alpaca SIP ·{" "}
          {init.inventory.archived - init.inventory.alpaca} without a verified
          source
        </span>
      </div>
      <div className="deskRow">
        <b>Paper</b>
        <span>
          {data?.paper ? data.paper.length + " portfolio sessions" : "Unknown"}{" "}
          · {init.paper?.strategies?.length ?? 0} strategies admitted
        </span>
      </div>
      <div className="deskRow">
        <b>Live trading</b>
        <span>Disabled</span>
      </div>
      <p>
        Last price update · {stamp(init.update?.at)} ·{" "}
        {init.update?.state || "Unknown"}
      </p>
      {error ? (
        <p role="alert">{error}</p>
      ) : data ? (
        <>
          <p>Expected price date · {data.target}</p>
          <p>
            Local ledger · {data.unresolved ?? "Unknown"} unresolved · Last
            recorded sync · {stamp(data.synced)}
          </p>
        </>
      ) : (
        <p>Reading ledger…</p>
      )}
      <p>
        Expected local schedule · Prices at 00:20 and AI picks at 08:00 on
        weekdays. Task Scheduler status is unverified.
      </p>
      <div className="inline">
        <button
          className="outline"
          disabled={busy}
          onClick={() =>
            run(async () => {
              setClock(undefined);
              setClock(await api("broker-clock"));
            })
          }
        >
          {busy ? "Checking…" : "Check broker connection"}
        </button>
        {clock && (
          <span role="status">
            Alpaca paper connected · Market{" "}
            {clock.market_open ? "open" : "closed"} · {stamp(clock.at)}
          </span>
        )}
        <Link page="Paper trading">Review orders</Link>
      </div>
      {alert}
    </section>
  );
}
function Trace({ rows, name }: { rows: Data[]; name: string }) {
  const points = useMemo(() => {
    const values = rows.map((r) => r[name]).filter(Number.isFinite);
    if (values.length < 2) return "";
    const min = Math.min(...values),
      range = Math.max(...values) - min || 1;
    const stride = Math.max(1, Math.ceil(values.length / 110));
    return values
      .flatMap((v, i) =>
        i % stride === 0 || i === values.length - 1
          ? [
              ((i * 110) / (values.length - 1)).toFixed(1) +
                "," +
                (23 - (21 * (v - min)) / range).toFixed(1),
            ]
          : [],
      )
      .join(" ");
  }, [rows, name]);
  return (
    <svg aria-hidden="true" viewBox="0 0 110 25" className="trace">
      <polyline
        points={points}
        fill="none"
        stroke={colorOf(name)}
        strokeWidth="1.4"
      />
    </svg>
  );
}
function StrategyMatrix({
  run,
  active,
  choose,
}: {
  run: Data;
  active: string;
  choose: (name: string) => void;
}) {
  return (
    <section className="matrix">
      <div className="bar">
        <h2>
          <ListFilter />
          Strategy comparison
        </h2>
        <small>Latest backtest · Full period</small>
        <i />
        <Link page="Strategies">All metrics</Link>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                "Strategy",
                "Equity curve",
                "Net return",
                "Annualized",
                "Max drawdown",
                "Sharpe",
                "Win rate",
                "Closed",
              ].map((label) => (
                <th key={label}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {run.summary
              .filter((r: Data) => r.completed != null)
              .map((r: Data) => (
                <tr
                  key={r.rule}
                  className={r.rule === active ? "selected" : ""}
                >
                  <td>
                    <button
                      aria-pressed={r.rule === active}
                      onClick={() => choose(r.rule)}
                    >
                      <span style={{ background: colorOf(r.rule) }} />
                      {r.rule}
                    </button>
                  </td>
                  <td>
                    <Trace rows={run.equity} name={r.rule} />
                  </td>
                  <td className={tone(r.return_pct)}>{pct(r.return_pct)}</td>
                  <td>{pct(r.annual_pct)}</td>
                  <td className={tone(r.drawdown_pct)}>
                    {pct(r.drawdown_pct)}
                  </td>
                  <td>{num(r.sharpe)}</td>
                  <td>{r.win_pct == null ? "—" : num(r.win_pct, 1) + "%"}</td>
                  <td>{r.completed}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
function Performance({ id, trial }: { id?: string; trial?: Data }) {
  const { data: run, error } = useSnapshot(id ? "run" : "", id, 0);
  const rows = useMemo(
    () => compareCurves(run?.equity ?? [], trial?.grade?.equity ?? []),
    [run, trial],
  );
  const [chosen, choose] = useState("");
  const rule = run?.meta?.rules?.[0],
    eq = run?.equity ?? [];
  const main =
    chosen || (eq[0]?.["Equal portfolio"] != null ? "Equal portfolio" : rule);
  const summary = run?.summary.find((r: Data) => r.rule === main);
  const last = !chosen && rows.at(-1);
  return (
    <>
      <section className="equityPane">
        <div className="bar">
          <h2>
            <ChartSpline />
            {last ? "Shared performance" : "Backtest equity"}
          </h2>
          {run && !last && (
            <small>
              {run.meta.universe} · {run.meta.risk_profile} · {run.meta.start} —{" "}
              {run.meta.end}
            </small>
          )}
          {chosen && rows.length > 0 && (
            <button className="link" onClick={() => choose("")}>
              Shared performance
            </button>
          )}
          <i />
          <Link page={id ? "Overview" : "Backtesting"}>
            {id ? "Performance" : "New backtest"}
          </Link>
        </div>
        {error ? (
          <p className="pad" role="alert">
            {error}
          </p>
        ) : !id ? (
          <p className="pad">
            Insufficient data. Run a research backtest to see simulated returns.
          </p>
        ) : !run ? (
          <p className="pad">Loading returns…</p>
        ) : last ? (
          <>
            <div className="pad">
              <div className="sub">
                <span>Backtest {pct(last["Equal portfolio"])}</span>
                <span>AI forward trial {pct(last["AI trial"])}</span>
                <span>SPY {pct(last.SPY)}</span>
              </div>
              <p>
                {rows[0].date} – {last.date} · Returns from the first shared
                date. Backtest at close, AI and SPY at open.
              </p>
            </div>
            <Plot
              key="comparison"
              rows={rows}
              primary="Equal portfolio"
              defaults={["AI trial", "SPY"]}
              options={["AI trial", "SPY"]}
              unit="%"
            />
          </>
        ) : (
          <>
            {summary && eq.length > 0 && (
              <div className="readings">
                <div>
                  <small>{main} · USD</small>
                  <strong>{money(eq.at(-1)[main])}</strong>
                </div>
                <div>
                  <small>Net return</small>
                  <strong className={tone(summary.return_pct)}>
                    {pct(summary.return_pct)}
                  </strong>
                </div>
                <div>
                  <small>Max drawdown</small>
                  <strong className={tone(summary.drawdown_pct)}>
                    {pct(summary.drawdown_pct)}
                  </strong>
                </div>
                <div>
                  <small>Sharpe</small>
                  <strong>{num(summary.sharpe)}</strong>
                </div>
              </div>
            )}
            {main && eq.length > 0 ? (
              <Plot
                key={main}
                rows={eq}
                primary={main}
                defaults={["SPY"]}
                options={["SPY", "Cash"]}
              />
            ) : (
              <p className="pad">No strategy history available.</p>
            )}
          </>
        )}
        {run && !rows.length && (
          <div className="comparisonNote">
            AI comparison unavailable ·{" "}
            {eq[0]?.["Equal portfolio"] == null
              ? "This run has no Equal portfolio series."
              : "Two shared valuation dates required."}
          </div>
        )}
      </section>
      {run && (
        <StrategyMatrix run={run} active={last ? "" : main} choose={choose} />
      )}
    </>
  );
}
export function CommandDesk({ init }: { init: Data }) {
  const status = useSnapshot("desk-status", undefined, 30000),
    research = useSnapshot("research", undefined, 15000),
    trial = useSnapshot("ai-trial");
  const s = status.data,
    r = research.data,
    t = trial.data,
    paper = s?.paper?.at(-1);
  const candidates = Object.keys(r?.candidates ?? {}),
    admitted = init.paper?.strategies?.length;
  const picked = t?.picks?.some((p: Data) => p.session === s?.next_pick);
  const inbox: [string, Page, string][] = [];
  if (s && init.cache.end !== s.target)
    inbox.push([
      "Check daily prices through " + s.target,
      "Data & Health",
      "Review data",
    ]);
  if (s?.unresolved)
    inbox.push([
      s.unresolved + " unresolved orders",
      "Paper trading",
      "Inspect ledger",
    ]);
  if (candidates.length)
    inbox.push([
      candidates.length + " awaiting lockbox review",
      "Shared memory",
      "Review candidates",
    ]);
  if (s && t && !picked)
    inbox.push(["No pick for " + s.next_pick, "AI trial", "Open AI trial"]);
  if (admitted && s?.unresolved === 0 && s.paper && paper?.date !== s.session)
    inbox.push([
      "Check paper signals for " + s.session,
      "Paper trading",
      "Review orders",
    ]);
  const problems = [
    ["Desk", status.error],
    ["Research", research.error],
    ["AI trial", trial.error],
    ["Ledger", s?.unresolved === null ? "Unavailable" : ""],
    ["Paper history", s?.paper === null ? "Unavailable" : ""],
  ].filter((x) => x[1]);
  return (
    <>
      <div className="deskStatus">
        <strong className={s?.market_open ? "up" : ""}>
          NYSE · {s ? (s.market_open ? "Open" : "Closed") : "Unknown"}
        </strong>
        <span>Exchange calendar</span>
        <span className="mobileSip">
          SIP · {init.cache.end || "No history"}
        </span>
        <span>Massive · {massive(init)}</span>
        <i />
        <button className="outline" onClick={() => go("Market")}>
          <ChartCandlestick />
          Market
        </button>
      </div>
      <div className="deskGrid">
        <section className="pad inbox">
          <h2>
            <Inbox />
            Action inbox <i />
            <span>
              {s && r && t ? String(inbox.length).padStart(2, "0") : "—"}
            </span>
          </h2>
          {problems.map(([name, message]) => (
            <p key={name} role="alert">
              {name} · {message}
            </p>
          ))}
          {inbox.map(([text, page, label]) => (
            <div className="deskRow" key={page}>
              <span>{text}</span>
              <Link page={page}>{label}</Link>
            </div>
          ))}
          {!inbox.length && (
            <p className="inboxState">
              {s && r && t && !problems.length && <CheckCheck />}
              {problems.length
                ? "Some checks are unavailable."
                : s && r && t
                  ? "No pending reviews."
                  : "Checking activity…"}
            </p>
          )}
        </section>
        <div className="deskPerformance">
          <Performance key={init.runs[0]?.id} id={init.runs[0]?.id} trial={t} />
        </div>
        <section className="pad activity">
          <h2>
            <Activity />
            Daily activity
          </h2>
          <div className="deskRow">
            <b>Live trading</b>
            <span>Disabled</span>
          </div>
          <div className="deskRow">
            <b>Forward trials</b>
            <span>{Object.keys(init.trials).length} registered</span>
          </div>
          <div className="deskRow">
            <b>Experiments</b>
            <span>
              {r
                ? r.log.filter(
                    (e: Data) =>
                      !e.checks.some((c: Data) => c.check === "Locked years"),
                  ).length +
                  " tested · " +
                  Object.keys(r.added).length +
                  " approved"
                : "Checking…"}
            </span>
          </div>
          <div className="deskRow">
            <b>Prices</b>
            <span>
              {init.cache.end || "No cache"} · {init.update?.state || "Unknown"}
            </span>
          </div>
          <div className="deskRow">
            <b>AI pick</b>
            <span>
              {s && t
                ? (picked ? "Saved" : "Pending") + " · " + s.next_pick
                : "Unknown"}
            </span>
          </div>
          <div className="deskRow">
            <b>Research</b>
            <span>
              {r
                ? r.progress.running
                  ? "Running"
                  : candidates.length + " pending"
                : "Unknown"}
            </span>
          </div>
          <div className="deskRow">
            <b>Paper</b>
            <span>
              {admitted ? admitted + " admitted" : "No strategies admitted"}
            </span>
          </div>
          {paper && (
            <p>
              Last recorded paper equity · {money(paper.equity)} on {paper.date}
              {paper.paused ? " · Paused" : ""}
            </p>
          )}
          <Link page="Strategy Manager">Strategy manager</Link>
          <Link page="Data & Health">Data & health</Link>
        </section>
        <section className="pad limitsPanel">
          <h2>
            <ShieldCheck />
            Risk limits
          </h2>
          <div className="deskRow">
            <b>Position cap</b>
            <span>{init.cap * 100}%</span>
          </div>
          <div className="deskRow">
            <b>Daily loss limit</b>
            <span>{init.loss * 100}%</span>
          </div>
          <div className="deskRow">
            <b>Orders per run</b>
            <span>{init.orders}</span>
          </div>
          <Link page="Settings">Settings & limits</Link>
        </section>
      </div>
      {s && s.paper?.length > 1 && (
        <section>
          <div className="bar">
            <h2>Paper equity at submission</h2>
          </div>
          <Plot rows={s.paper} primary="equity" />
        </section>
      )}
    </>
  );
}
