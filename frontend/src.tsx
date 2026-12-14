import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  Radio,
  ChartNoAxesCombined,
  FlaskConical,
  History,
  Settings2,
  Archive,
  Clock3,
  Plus,
  Play,
  ShieldCheck,
  Database,
  ChartCandlestick,
  CalendarDays,
  Layers,
  ArrowRight,
  Activity,
  PanelLeft,
  Bot,
  Send,
} from "lucide-react";
import { Plot, money, pct } from "./chart";
import {
  api,
  Data,
  Report,
  Market,
  Metric,
  Pick,
  Summary,
  Tabs,
  useData,
  download,
} from "./report";
import { Lab } from "./lab";
import { Calendar } from "./calendar";
import { MarketChart } from "./market";

const pages = {
  Overview: LayoutDashboard,
  Market: Radio,
  "Quant Lab": ChartCandlestick,
  Calendar: CalendarDays,
  Strategies: Layers,
  Backtesting: FlaskConical,
  "Forward testing": Activity,
  "AI research": Bot,
  "AI trial": Bot,
  "Paper trading": Send,
  History: History,
  "Archived study": Archive,
  "Intraday CSV": Clock3,
  Settings: Settings2,
};
type Page = keyof typeof pages;
type Options = {
  cash: number;
  cap: number;
  bps: number;
  orders: number;
  loss: number;
};
const label = (run: Data) =>
  run.universe +
  " · " +
  run.risk_profile +
  " · " +
  run.id +
  (run.final_check ? " � final check" : "");
const descriptions: Record<string, string> = {
  Backtesting:
    "Replay the three daily rules against cash, SPY and an equal starting basket.",
  "Forward testing":
    "Freeze the rules and evaluation criteria before collecting new sessions.",
  Settings:
    "Changes apply to new simulations in this window. Frozen trials keep their original settings.",
  "Intraday CSV":
    "Explore a morning breakout using five-minute New York bars. Daily drawdown limits do not apply.",
};

function Table({ data }: { data: Data[] }) {
  if (!data.length) return <p>No entries yet.</p>;
  const keys = Object.keys(data[0]);
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {keys.map((k) => (
              <th key={k}>{k.replaceAll("_", " ")}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((row, i) => (
            <tr key={i}>
              {keys.map((k) => (
                <td key={k}>
                  {typeof row[k] === "number" && !Number.isInteger(row[k])
                    ? row[k].toFixed(3)
                    : String(row[k] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Csv({ local, on }: { local: boolean; on: (f?: File) => void }) {
  const [upload, set] = useState(!local);
  return (
    <>
      <h3>Price data</h3>
      {local && (
        <Tabs
          items={["Alpaca SIP", "Upload CSV"]}
          value={upload ? "Upload CSV" : "Alpaca SIP"}
          on={(s) => {
            set(s === "Upload CSV");
            on();
          }}
        />
      )}
      {(upload || !local) && (
        <>
          <input
            required
            aria-label="Upload prices"
            type="file"
            accept=".csv"
            onChange={(e) => on(e.target.files?.[0])}
          />
          <p>Columns · date, symbol, open, high, low, close, volume</p>
        </>
      )}
    </>
  );
}
function Morning({ result }: { result: Data }) {
  const x = result.summary;
  return (
    <section>
      <div className="bar">
        <h3>Opening range · {result.minutes} min</h3>
        {result.orders && (
          <button onClick={() => download("orders.csv", result.orders)}>
            Download orders
          </button>
        )}
      </div>
      <div className="grid pad">
        <Metric label="Net return">{pct(x.return_pct)}</Metric>
        <Metric label="Worst drop">{pct(x.drawdown_pct)}</Metric>
        <Metric label="Closed trades">{x.completed}</Metric>
      </div>
      <Plot rows={result.equity} primary="equity" defaults={["spy"]} />
      <p>
        SPY morning return {pct(x.spy_pct)} · {x.zero_bars} zero-volume bars
      </p>
    </section>
  );
}
function Frozen({
  id,
  refresh,
  busy,
  run,
}: {
  id: string;
  refresh: () => Promise<void>;
  busy: boolean;
  run: (fn: () => Promise<void>) => void;
}) {
  const [file, set] = useState<File>(),
    [rule, select] = useState("Crossover");
  const data = useData<Data>("trial", { id });
  if (!data) return <p>Loading trial…</p>;
  const { spec: s, result: x } = data,
    done = x?.sessions || 0;
  return (
    <>
      <section className="pad">
        <h3>
          {s.universe} · {s.risk} · {done} / {s.sessions} sessions
        </h3>
        <progress max={s.sessions} value={done} />
        <p>
          {s.dates.at(-s.sessions)} — {s.dates.at(-1)} · {s.symbols.join(", ")}
        </p>
        {done < s.sessions && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api("update", { id, csv: await file?.text() });
                await refresh();
              });
            }}
          >
            <p>
              Include every session from {s.dates[0]} through at least{" "}
              {s.dates[s.dates.length - s.sessions + done]}. Use dates before
              today in New York.
            </p>
            <Csv local={data.local} on={set} />
            <button className="primary" disabled={busy}>
              Update trial
            </button>
          </form>
        )}
        <details>
          <summary>Frozen settings</summary>
          <pre>{JSON.stringify(s, null, 2)}</pre>
        </details>
      </section>
      {x && (
        <>
          <section>
            <div className="bar">
              <h3>Through {x.end}</h3>
              <button onClick={() => download("trial-results.csv", x.summary)}>
                Results CSV
              </button>
              <button onClick={() => download("trial-orders.csv", x.orders)}>
                Orders CSV
              </button>
            </div>
            <Table data={x.verdicts} />
          </section>
          <Market r={x.report} rule={rule} select={select} />
        </>
      )}
    </>
  );
}
function useAction() {
  const [error, fail] = useState(""),
    [busy, setBusy] = useState(false);
  async function run(fn: () => Promise<void>) {
    fail("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      fail(String(e));
    } finally {
      setBusy(false);
    }
  }
  const alert = error && (
    <div role="alert" className="error">
      {error}
    </div>
  );
  return { busy, run, alert };
}
function Paper({ init }: { init: Data }) {
  const [plan, set] = useState<Data>(),
    [sent, setSent] = useState("");
  const { busy, run, alert } = useAction();
  const load = () => run(async () => set(await api("paper")));
  useEffect(() => {
    load();
  }, []);
  const orders = (plan?.strategies || []).flatMap((s: Data) =>
    s.orders.map((o: Data) => ({
      strategy: s.name,
      side: o.side,
      symbol: o.symbol,
      qty: o.qty,
      status: o.result?.status ?? "planned",
      why: o.result?.why ?? "",
    })),
  );
  const admitted: string[] = init.paper?.strategies || [];
  return (
    <>
      {alert}
      {sent && (
        <div role="status" className="success">
          {sent}
        </div>
      )}
      <section className="pad">
        <h2>Paper portfolio</h2>
        <p>
          {admitted.length
            ? admitted.join(", ") +
              " split " +
              money(init.paper.budget) +
              " equally. Orders use the last completed close and go out only when you click Send, once per session, during market hours. Guardrails still check every order."
            : "No strategies admitted. List names under [paper] strategies in config.toml to let them send Alpaca paper orders."}
        </p>
        {plan && plan.strategies?.length > 0 && (
          <div className="grid pad">
            <Metric label="Signals from">{plan.signal_date}</Metric>
            <Metric label="Portfolio value">{money(plan.equity)}</Metric>
            <Metric label="Portfolio pause">
              {plan.paused ? "Paused" : "Off"}
            </Metric>
          </div>
        )}
        {plan?.waiting?.map((w: string) => (
          <p className="Warning" key={w}>
            {w}
          </p>
        ))}
        <div className="inline">
          <button disabled={busy} onClick={load}>
            Refresh preview
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              !admitted.length ||
              !plan ||
              !!plan.waiting?.length ||
              !!sent
            }
            onClick={() =>
              confirm(
                `Send ${orders.length} paper order(s) to Alpaca for today?`,
              ) &&
              run(async () => {
                const result = await api("paper-send");
                set(result);
                setSent("Sent for " + result.session + ".");
              })
            }
          >
            <Play />
            Send today's paper orders
          </button>
        </div>
      </section>
      {plan && plan.strategies?.length > 0 && (
        <section>
          <h3>Strategies</h3>
          <Table
            data={plan.strategies.map((s: Data) => ({
              strategy: s.name,
              value: money(s.equity),
              paused: s.paused ? "yes" : "no",
              holdings:
                Object.entries(s.holdings)
                  .map(([k, v]) => k + " " + v)
                  .join(", ") || "cash",
            }))}
          />
          <h3>Orders</h3>
          <Table data={orders} />
        </section>
      )}
      <section className="pad">
        <p>
          Every saved backtest includes an Equal portfolio row: these strategies
          (or all of them, before any is admitted) splitting one budget, with
          the portfolio-wide pause.
        </p>
      </section>
    </>
  );
}
function AiTrial({ init }: { init: Data }) {
  const [trial, set] = useState<Data>();
  const { busy, run, alert } = useAction();
  const load = () => run(async () => set(await api("ai-trial")));
  useEffect(() => {
    load();
  }, []);
  const g = trial?.grade;
  return (
    <>
      {alert}
      <section className="pad">
        <h2>AI forward trial</h2>
        <p>
          Before each session opens, claude -p on your Claude subscription picks
          up to {init.ai?.max_picks} of the {init.ai?.group} group from the
          cached daily data. Each pick is saved with a timestamp and can never
          be redone. Picks are held from that open to the next open. A session
          without a saved pick counts as cash.
        </p>
        <button
          className="primary"
          disabled={busy}
          onClick={() =>
            run(async () => {
              await api("ai-pick");
              set(await api("ai-trial"));
            })
          }
        >
          <Play />
          {busy ? "Asking Claude…" : "Get next session's pick"}
        </button>
      </section>
      {g && (
        <section>
          <div className="grid pad">
            <Metric label="Result">{g.result}</Metric>
            <Metric label="Sessions">
              {g.sessions} / {g.required}
            </Metric>
            <Metric label="Picked · missed">
              {g.picks} · {g.missed}
            </Metric>
            <Metric label="Separate trades">
              {g.trades} / {g.min_trades}
            </Metric>
            <Metric label="AI net">{pct(g.ai_pct)}</Metric>
            {Object.entries(g.benchmarks).map(([k, v]) => (
              <Metric key={k} label={k}>
                {pct(v as number)}
              </Metric>
            ))}
          </div>
          {Object.keys(g.matched).length > 0 && (
            <p>
              Picked sessions only · AI {pct(g.matched.AI)} · SPY{" "}
              {pct(g.matched.SPY)} · Equal basket{" "}
              {pct(g.matched["Equal basket"])}
            </p>
          )}
          <Plot
            rows={g.equity}
            primary="AI"
            options={["SPY", "Equal basket"]}
            defaults={["SPY"]}
          />
        </section>
      )}
      {trial && (
        <section>
          <h3>Saved picks</h3>
          <Table
            data={trial.picks.map((p: Data) => ({
              session: p.session,
              picks: p.picks.join(", ") || "cash",
              reason: p.reason,
              saved: p.created.slice(0, 19).replace("T", " ") + " UTC",
            }))}
          />
        </section>
      )}
    </>
  );
}
function Research({ reload }: { reload: () => Promise<void> }) {
  const [state, set] = useState<Data>(),
    [done, setDone] = useState("");
  const { busy, run, alert } = useAction();
  const load = async () => set(await api("research"));
  const running = state?.progress.running;
  useEffect(() => {
    run(load);
  }, []);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => load().catch(() => {}), 5000);
    return () => clearInterval(timer);
  }, [running]);
  function act(
    action: string,
    payload: Data,
    message: string | ((result: any) => string),
  ) {
    run(async () => {
      setDone("");
      const result = await api(action, payload);
      await load();
      await reload();
      setDone(typeof message === "string" ? message : message(result));
    });
  }
  const p = state?.progress;
  const checks = (e: Data) =>
    e.checks.map((c: Data) => ({
      check: c.check,
      passed: c.passed ? "yes" : "no",
      detail: c.detail,
    }));
  return (
    <>
      {alert}
      {done && (
        <div role="status" className="success">
          {done}
        </div>
      )}
      <section className="pad">
        <h2>AI research team</h2>
        <p>
          A run repeats research passes until {state?.want} strategies survive
          every check, or {state?.passes} passes are used. Each pass, claude -p
          on your Claude subscription searches research published before{" "}
          {state?.lockbox} for one new daily strategy idea for the{" "}
          {state?.group} group, and the skeptic tries to break it: at least 3
          training years, nearby settings, held-out years up to {state?.lockbox}
          , another group, higher costs, without the best stock, an extra day of
          delay and a tighter drawdown limit. New rules use a limited formula
          language with current and past prices. Training, held-out and locked
          periods each require at least 10 separate trades for AI proposals.
          Survivors wait below for your approval. Nothing here sends orders.
          Each pass takes about a minute and uses your plan's usage.
        </p>
        <p>
          Years from {state?.lockbox} on are locked. Approving opens them once
          for that strategy: it joins the list only if it also beats SPY there.
          The AI never sees how the locked years went, but it may still remember
          those years from its training, so real forward trials stay the final
          test. The adjusted p-value estimates how unusual the held-out Sharpe
          advantage is after accounting for all settings tested. Smaller values
          indicate stronger evidence. This estimate is advisory and does not
          determine approval.
        </p>
        <div className="inline">
          <button
            className="primary"
            disabled={busy || running}
            onClick={() => act("research-run", {}, "Research run started.")}
          >
            <Play />
            {running ? "Researching…" : "Start research run"}
          </button>
          {running && (
            <button
              disabled={busy}
              onClick={() =>
                act("research-stop", {}, "Stopping after the current pass.")
              }
            >
              Stop
            </button>
          )}
        </div>
        {p?.step && <p>{p.step}</p>}
        {p?.error && <p className="Warning">Run ended: {p.error}</p>}
        {p?.results?.length > 0 && (
          <Table
            data={p.results.map((r: Data) => ({
              idea: r.name || "unusable reply",
              result: r.verdict || r.error,
            }))}
          />
        )}
      </section>
      {state &&
        Object.entries(state.candidates).map(([name, e]: [string, any]) => (
          <section key={name} className="pad">
            <h3>
              Ready for approval: {name} ({e.spec.type})
            </h3>
            <p>{e.note}</p>
            <Table data={checks(e)} />
            <p>{e.confidence}</p>
            <pre>{JSON.stringify(e.spec, null, 2)}</pre>
            <div className="inline">
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  confirm(
                    `Open the locked years for ${name}? This happens once: a miss dismisses it for good.`,
                  ) &&
                  act("research-approve", { name }, (r) =>
                    r.passed
                      ? `${name} passed the locked years (${r.detail}) and joined the strategy list.`
                      : `${name} missed the locked years (${r.detail}) and was dismissed.`,
                  )
                }
              >
                Approve
              </button>
              <button
                disabled={busy}
                onClick={() =>
                  act("research-dismiss", { name }, name + " dismissed.")
                }
              >
                Dismiss
              </button>
            </div>
          </section>
        ))}
      {state && Object.keys(state.added).length > 0 && (
        <section>
          <h3>Approved AI strategies</h3>
          {Object.entries(state.added).map(([name, spec]: [string, any]) => (
            <div className="bar" key={name}>
              <span>
                <b>{name}</b> · <code>{JSON.stringify(spec)}</code>
              </span>
              <button
                disabled={busy}
                onClick={() =>
                  confirm(`Remove ${name} from the strategy list?`) &&
                  act("research-remove", { name }, name + " removed.")
                }
              >
                Remove
              </button>
            </div>
          ))}
        </section>
      )}
      {state && (
        <section>
          <h3>Research log</h3>
          <Table
            data={state.log.map((e: Data) => ({
              date: e.time.slice(0, 10),
              strategy: e.name,
              settings: Object.entries(e.spec)
                .filter(([k]) => !["type", "min_trades", "control"].includes(k))
                .map(([k, v]) => k + " " + JSON.stringify(v))
                .join(", "),
              type: e.spec.type,
              verdict: e.verdict,
              evidence: e.confidence || "Unavailable",
              failed:
                e.checks
                  .filter((c: Data) => !c.passed)
                  .map((c: Data) => c.check)
                  .join(", ") || "none",
              idea: e.note,
            }))}
          />
        </section>
      )}
    </>
  );
}
function Setup({
  page,
  init,
  settings,
  save,
  reload,
  go,
}: {
  page: Page;
  init: Data;
  settings: Options;
  save: (s: Options) => void;
  reload: () => Promise<void>;
  go: (p: Page) => void;
}) {
  const [group, setGroup] = useState<string>(init.default_group),
    [risk, setRisk] = useState<string>(init.risk),
    [file, setFile] = useState<File>();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [msg, message] = useState("");
  const [trial, setTrial] = useState(Object.keys(init.trials)[0] || ""),
    [result, setResult] = useState<Data>(),
    [version, inc] = useState(0);
  const forward = page === "Forward testing",
    morning = page === "Intraday CSV",
    prefs = page === "Settings";
  const profile = init.profiles[risk],
    symbols = init.groups[group];
  const check = init.update?.massive;
  async function run(fn: () => Promise<void>) {
    setError("");
    message("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(String(e));
      await reload();
    } finally {
      setBusy(false);
    }
  }
  const options = (s: Options) => ({
    cash: s.cash,
    bps: s.bps,
    cap: s.cap,
    orders: s.orders,
    loss: s.loss,
  });
  function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const final =
      (e.nativeEvent as SubmitEvent).submitter?.getAttribute("name") ===
      "final";
    if (
      final &&
      !confirm(
        "Run the held-out years from " +
          init.holdout +
          "? This is logged. Once you have seen these years, tuning the same strategies again makes them a weaker test.",
      )
    )
      return;
    const values = Object.fromEntries(
      [...new FormData(e.currentTarget)]
        .filter(([k]) => k)
        .map(([k, v]) => [k, Number(v)]),
    );
    run(async () => {
      if (prefs) {
        save({
          cash: values.cash,
          bps: values.bps,
          cap: values.cap / 100,
          loss: values.loss / 100,
          orders: values.orders,
        });
        message("Settings applied to this session.");
        return;
      }
      const payload = {
        group,
        risk,
        settings: options(settings),
        ...values,
        csv: await file?.text(),
      };
      if (morning) {
        setResult(await api("intraday", payload));
        return;
      }
      if (forward) {
        const id = await api<string>("register", payload);
        await reload();
        setTrial(id);
        message("Trial registered.");
        return;
      }
      await api("compare", { ...payload, final });
      await reload();
      go("Overview");
    });
  }
  function field(
    k: string,
    title: string,
    v: number,
    max = 1000000,
    min = 1,
    step = 1,
  ) {
    return (
      <label key={k}>
        {title}
        <input
          type="number"
          required
          name={k}
          min={min}
          max={max}
          step={step}
          defaultValue={v}
        />
      </label>
    );
  }
  return (
    <>
      {!prefs && (
        <section className="bar">
          <span>
            Alpaca SIP �{" "}
            {init.cache.end
              ? "Cached through " + init.cache.end
              : "No cached sessions"}
            {init.cache.massive_sessions?.length > 0 && (
              <span className="Warning">
                {" "}
                � Massive filled {init.cache.massive_sessions.join(", ")} until
                Alpaca recovers
              </span>
            )}
          </span>
          <button
            className="outline"
            disabled={busy}
            onClick={() =>
              run(async () => {
                const cache = await api("refresh");
                await reload();
                setFile(undefined);
                inc(version + 1);
                message(
                  (cache.massive_sessions?.length
                    ? "Alpaca unavailable. Massive filled through "
                    : "Alpaca SIP updated through ") +
                    cache.end +
                    ". Saved results remain unchanged.",
                );
              })
            }
          >
            {busy ? "Working�" : "Refresh Alpaca data"}
          </button>
        </section>
      )}
      {check && (prefs || page === "Backtesting") && (
        <section>
          <div className="bar">
            <span>
              Massive � Daily closes {check.session} �{" "}
              {check.total
                ? `${check.matched}/${check.total} within $0.01 of SIP`
                : check.state}
            </span>
            <button
              className="outline"
              disabled={busy || !init.cache.end}
              onClick={() =>
                run(async () => {
                  await api("check-closes");
                  await reload();
                })
              }
            >
              Check closes
            </button>
          </div>
          {check.state === "API key needed" && (
            <p>
              Set MASSIVE_API_KEY in .env to enable independent price checks.
            </p>
          )}
          {check.missing?.length > 0 && (
            <p className="Warning">
              Missing from Massive � {check.missing.join(", ")}
            </p>
          )}
          {check.differences?.map((d: Data) => (
            <p className="Warning" key={d.symbol}>
              {d.symbol} � Alpaca SIP ${d.alpaca} � Massive ${d.massive}
            </p>
          ))}
        </section>
      )}
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      {msg && (
        <div role="status" className="success">
          {msg}
        </div>
      )}
      {forward && trial && (
        <>
          <label className="inline">
            Registered trial
            <select value={trial} onChange={(e) => setTrial(e.target.value)}>
              {Object.entries(init.trials).map(([id, s]: [string, any]) => (
                <option key={id} value={id}>
                  {s.registered.slice(0, 10)} · {s.universe} · {s.risk} ·{" "}
                  {id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
          <Frozen
            key={trial + version}
            id={trial}
            busy={busy}
            run={run}
            refresh={async () => {
              await reload();
              inc(version + 1);
            }}
          />
        </>
      )}
      <div className="setup">
        <section className="pad">
          <h2>
            {prefs
              ? "Simulation defaults"
              : morning
                ? "Opening range breakout"
                : forward
                  ? "Register a daily trial"
                  : "Daily comparison"}
          </h2>
          <p>{descriptions[page]}</p>
          {page === "Backtesting" && (
            <p>
              Backtests stop before {init.holdout}. Later years are held out for
              the Final check · {init.tried} strategy settings tried so far ·{" "}
              {init.final_checks} final check
              {init.final_checks === 1 ? "" : "s"} used (including skeptic
              checks).
            </p>
          )}
          {page === "Backtesting" && init.rechecked.length > 0 && (
            <p className="Warning">
              Already final-checked with these settings:{" "}
              {init.rechecked.join(", ")}. Another final check on them is no
              longer a clean test.
            </p>
          )}
          <form key={version} onSubmit={submit}>
            {prefs ? (
              <div className="fields">
                {field(
                  "cash",
                  "Starting cash ($)",
                  settings.cash,
                  1e10,
                  1,
                  0.01,
                )}
                {field("bps", "Cost per fill (bp)", settings.bps, 500, 0, 0.01)}
                {field(
                  "cap",
                  "Position limit (%)",
                  settings.cap * 100,
                  100,
                  0.01,
                  0.01,
                )}
                {field(
                  "loss",
                  "Daily loss limit (%)",
                  settings.loss * 100,
                  100,
                  0.01,
                  0.01,
                )}
                {field("orders", "Daily fill limit", settings.orders)}
              </div>
            ) : morning ? (
              <label>
                Signal interval
                <select name="minutes">
                  <option value="5">5 minutes</option>
                  <option value="15">15 minutes</option>
                </select>
              </label>
            ) : (
              <>
                <div className="fields">
                  <label>
                    Universe
                    <Pick
                      label="Universe"
                      items={Object.keys(init.groups)}
                      value={group}
                      on={(v) => {
                        setGroup(v);
                        setFile(undefined);
                      }}
                    />
                  </label>
                  <label>
                    Risk profile
                    <Pick
                      label="Risk profile"
                      items={Object.keys(init.profiles)}
                      value={risk}
                      on={setRisk}
                    />
                  </label>
                </div>
                <div className="symbols">
                  {symbols.map((s: string) => (
                    <code key={s}>{s}</code>
                  ))}
                </div>
                <small>SPY is a benchmark only.</small>
                {init.hindsight.includes(group) && (
                  <p className="Warning">
                    Picked with hindsight: these are today's winners, so past
                    results look better than a real trader would have seen.
                  </p>
                )}
              </>
            )}
            {forward ? (
              <div className="fields">
                {field(
                  "sessions",
                  "Trial sessions",
                  init.trial_defaults.sessions,
                  1260,
                )}
              </div>
            ) : (
              !prefs && (
                <Csv
                  key={group}
                  local={morning ? init.morning : init.local[group]}
                  on={setFile}
                />
              )
            )}
            <div className="inline">
              <button className="primary" disabled={busy}>
                <Play />
                {busy
                  ? "Processing…"
                  : prefs
                    ? "Apply settings"
                    : forward
                      ? "Freeze and register"
                      : morning
                        ? "Run simulation"
                        : "Compare strategies"}
              </button>
              {page === "Backtesting" && (
                <button name="final" disabled={busy}>
                  Final check
                </button>
              )}
              {prefs && (
                <button
                  type="button"
                  onClick={() => {
                    save(options(init as Options));
                    inc(version + 1);
                    message("Defaults restored.");
                  }}
                >
                  Restore defaults
                </button>
              )}
            </div>
          </form>
        </section>
        <section className="pad">
          <h3>{prefs ? "Drawdown profiles" : "Simulation parameters"}</h3>
          {prefs ? (
            Object.entries(init.profiles).map(([k, p]: [string, any]) => (
              <Metric key={k} label={k + " · warning / pause"}>
                {p.warn * 100}% / {p.pause * 100}%
              </Metric>
            ))
          ) : (
            <>
              <Metric label="Starting cash">{money(settings.cash)}</Metric>
              <Metric label="Cost per fill">{settings.bps} bp</Metric>
              <Metric label="Position limit">{settings.cap * 100}%</Metric>
              {!morning && (
                <>
                  <Metric label="Drawdown warning">
                    {profile.warn * 100}%
                  </Metric>
                  <Metric label="Pause threshold">
                    {profile.pause * 100}%
                  </Metric>
                </>
              )}
            </>
          )}
          <p>
            {morning
              ? "Include SPY and at least one other symbol, 09:30 through 11:00 inclusive. Enter local times without an offset."
              : forward
                ? "The trial starts next exchange session. Each strategy must beat " +
                  init.trial_defaults.benchmarks.join(", ") +
                  " and its control without pausing. " +
                  Object.entries(init.strategies)
                    .map(
                      ([k, s]: [string, any]) =>
                        k +
                        ": " +
                        s.min_trades +
                        " trades" +
                        (s.control ? ", control " + s.control : ""),
                    )
                    .join(". ") +
                  ". Only non-overlapping closed trades count. Edit controls and minimum trades in config.toml."
                : "A warning flags a loss from peak equity. A pause stops new entries but permits exits. Each strategy has its own starting cash."}
          </p>
        </section>
      </div>
      {result && <Morning result={result} />}
      {forward && (
        <section>
          <div className="bar">
            <h3>Experiment log</h3>
          </div>
          <Table data={init.events} />
        </section>
      )}
    </>
  );
}
function Archived({
  rule,
  select,
}: {
  rule: string;
  select: (s: string) => void;
}) {
  const a = useData<Data>("archive"),
    [period, set] = useState("Later");
  if (!a) return <p>Loading archive…</p>;
  const equity = Object.entries(a.curves[period]).map(
    ([date, v]: [string, any]) => ({
      ...v,
      date: date.length === 7 ? date + "-01" : date,
    }),
  );
  const intraday = ["5", "15"].includes(period);
  return (
    <>
      <div className="bar">
        <h3>Alpaca SIP study through {a.provider.end}</h3>
        <Tabs
          items={["Early", "Later", "5 min", "15 min"]}
          value={intraday ? period + " min" : period}
          on={(s) => set(s.split(" ")[0])}
        />
        <button onClick={() => download("evidence.json", JSON.stringify(a))}>
          Export study
        </button>
      </div>
      {intraday ? (
        <>
          <Morning
            result={{
              summary: a.intraday.find((x: Data) => x.bars === Number(period)),
              equity,
              minutes: period,
            }}
          />
          <Table
            data={a.intraday.filter((x: Data) => x.bars === Number(period))}
          />
        </>
      ) : (
        <>
          <Market
            r={{
              meta: {
                example: true,
                plan: a.plan,
                universe: "Alpaca SIP archive",
                risk_profile: "original",
                start: equity[0].date.slice(0, 7),
                end: equity.at(-1).date.slice(0, 7),
              },
              summary: a.daily.filter((x: Data) => x.period === period),
              equity,
            }}
            rule={rule}
            select={select}
          />
          <p>
            Month-end values indexed by month. This historical watchlist was
            chosen with hindsight.
          </p>
          {period === "Later" && (
            <>
              <h3>Cost and parameter stress</h3>
              <Table data={a.stress.filter((x: Data) => x.rule === rule)} />
              <h3>Sector results</h3>
              <Table data={a.sectors} />
            </>
          )}
          <h3>Calendar years</h3>
          <Table
            data={a.years.filter(
              (x: Data) => Number(x.year) >= 2022 === (period === "Later"),
            )}
          />
        </>
      )}
    </>
  );
}
function Saved({
  init,
  page,
  rule,
  select,
}: {
  init: Data;
  page: Page;
  rule: string;
  select: (s: string) => void;
}) {
  const [id, set] = useState<string>(init.runs[0].id),
    [other, compare] = useState("");
  const r = useData<Report>("run", { id }),
    second = useData<Report>(other ? "run" : "", { id: other });
  if (!r) return <p>Loading comparison…</p>;
  if (page === "Quant Lab") return <Lab r={r} rule={rule} select={select} />;
  if (page === "Calendar")
    return (
      <Calendar
        key={id}
        r={r}
        rule={rule}
        select={select}
        runs={init.runs}
        changeRun={set}
      />
    );
  return (
    <>
      {page === "History" && (
        <>
          <div className="fields">
            <label>
              Saved comparison
              <select
                value={id}
                onChange={(e) => {
                  set(e.target.value);
                  compare("");
                }}
              >
                {init.runs.map((x: Data) => (
                  <option key={x.id} value={x.id}>
                    {label(x)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Compare with
              <select value={other} onChange={(e) => compare(e.target.value)}>
                <option value="">Single run</option>
                {init.runs
                  .filter((x: Data) => x.id !== id)
                  .map((x: Data) => (
                    <option key={x.id} value={x.id}>
                      {label(x)}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          {second && (
            <div className="fields">
              {[r, second].map((x) => (
                <section key={x.id} className="pad">
                  <h3>
                    {x.meta.universe} · {x.meta.risk_profile}
                  </h3>
                  <p>
                    {x.meta.start} — {x.meta.end} ·{" "}
                    {money(x.meta.plan.starting_cash)}
                  </p>
                  <Table
                    data={x.summary.map((y) => ({
                      rule: y.rule,
                      net: pct(y.return_pct),
                      drop: pct(y.drawdown_pct),
                      Sharpe: y.sharpe,
                    }))}
                  />
                </section>
              ))}
            </div>
          )}
        </>
      )}
      <Market
        r={r}
        rule={rule}
        select={select}
        strategies={page === "Strategies"}
      />
    </>
  );
}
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
function App() {
  const [init, set] = useState<Data>(),
    [prefs, save] = useState<Options>(),
    [page, go] = useState<Page>("Overview"),
    [rule, select] = useState("Crossover"),
    [collapsed, toggle] = useState(false),
    [error, fail] = useState("");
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
  const setup = page in descriptions;
  return (
    <div className={collapsed ? "shell narrow" : "shell"}>
      <aside>
        <div className="brand">
          <div>
            <ChartNoAxesCombined />
          </div>
          <b>Trading Research</b>
        </div>
        <nav>
          {Object.entries(pages).map(([k, Icon], i) => (
            <React.Fragment key={k}>
              {[0, 5, 10].includes(i) && (
                <small>
                  {i === 0 ? "Analysis" : i === 5 ? "Research" : "Tools"}
                </small>
              )}
              <button
                title={k}
                aria-current={page === k ? "page" : undefined}
                onClick={() => {
                  go(k as Page);
                  window.scrollTo(0, 0);
                  if (window.innerWidth <= 1230) toggle(false);
                }}
              >
                <Icon />
                <span>{k}</span>
              </button>
            </React.Fragment>
          ))}
        </nav>
        <footer>
          <ShieldCheck />
          <span>
            Local simulation
            <br />
            <small>
              {init.paper?.strategies?.length
                ? "Paper orders on click"
                : "Order routing off"}
            </small>
          </span>
        </footer>
      </aside>
      <main>
        <header>
          <button
            aria-label="Toggle navigation"
            onClick={() => toggle(!collapsed)}
          >
            <PanelLeft />
          </button>
          <h1>{page}</h1>
          <i />
          <small>
            <Database />
            {init.cache.end ? "SIP through " + init.cache.end : "No SIP cache"}
            {init.update?.state && init.update.state !== "Updated" && (
              <span className="Warning">{init.update.state}</span>
            )}
          </small>
          <span className="sim">Simulation only</span>
          <button
            className="primary"
            onClick={() =>
              go(page === "Backtesting" ? "Overview" : "Backtesting")
            }
          >
            {page === "Backtesting" ? <ArrowRight /> : <Plus />}
            {page === "Backtesting" ? "Overview" : "New backtest"}
          </button>
        </header>
        <article>
          <Boundary key={page}>
            {page === "Market" ? (
              <MarketChart init={init} />
            ) : page === "Paper trading" ? (
              <Paper init={init} />
            ) : page === "AI research" ? (
              <Research reload={reload} />
            ) : page === "AI trial" ? (
              <AiTrial init={init} />
            ) : setup ? (
              <Setup
                page={page}
                init={init}
                settings={prefs || (init as Options)}
                save={save}
                reload={reload}
                go={go}
              />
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
