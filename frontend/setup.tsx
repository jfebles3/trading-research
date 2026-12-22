import React, { useState } from "react";
import { Play } from "lucide-react";
import { money } from "./chart";
import {
  api,
  Data,
  Market,
  Metric,
  Pick,
  Tabs,
  useData,
  download,
} from "./report";
import { Table, Morning } from "./shared";
import { Page } from "./routes";
export type Options = {
  cash: number;
  cap: number;
  bps: number;
  orders: number;
  loss: number;
};
export const descriptions: Record<string, string> = {
  Backtesting:
    "Replay the three daily rules against cash, SPY and an equal starting basket.",
  "Forward testing":
    "Freeze the rules and evaluation criteria before collecting new sessions.",
  Settings:
    "Changes apply to new simulations in this window. Frozen trials keep their original settings.",
  "Intraday CSV":
    "Explore a morning breakout using five-minute New York bars. Daily drawdown limits do not apply.",
};

function Csv({
  local,
  on,
  mode,
}: {
  local: boolean;
  on: (f?: File) => void;
  mode: "trial" | "daily" | "morning";
}) {
  const [upload, set] = useState(!local);
  const [origin, setOrigin] = useState("");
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
            onChange={(e) => {
              setOrigin("");
              on(e.target.files?.[0]);
            }}
          />
          <p>Columns · date, symbol, open, high, low, close, volume</p>
          {mode !== "morning" && (
            <label>
              Market data provider
              <input
                name="origin"
                required={mode === "trial"}
                maxLength={120}
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
                placeholder={
                  mode === "trial"
                    ? "Required for trial updates"
                    : "Leave blank for development"
                }
              />
              <small>
                {mode === "trial"
                  ? "Use only observed prices from a source you verified."
                  : "Leave blank for test data. Naming a provider saves this CSV as research. The app cannot verify your source."}
              </small>
            </label>
          )}
        </>
      )}
    </>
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
              const csv_origin = new FormData(e.currentTarget).get("origin");
              run(async () => {
                await api("update", {
                  id,
                  csv: await file?.text(),
                  csv_origin,
                });
                await refresh();
              });
            }}
          >
            <p>
              Include every session from {s.dates[0]} through at least{" "}
              {s.dates[s.dates.length - s.sessions + done]}. Use dates before
              today in New York.
            </p>
            <Csv mode="trial" local={data.local} on={set} />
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
export function Setup({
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
    const form = new FormData(e.currentTarget);
    const values = Object.fromEntries(
      [...form]
        .filter(([k]) => k && k !== "origin")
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
        csv_origin: form.get("origin"),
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
      setResult(undefined);
      const comparison = await api<string | Data>("compare", {
        ...payload,
        final,
      });
      await reload();
      if (typeof comparison !== "string") {
        setResult(comparison);
        message("Development replay saved separately. See the summary below.");
        return;
      }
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
  const controls = (
    <>
      {!prefs && (
        <section className="bar">
          <span>
            Alpaca SIP ·{" "}
            {init.cache.end
              ? "Cached through " + init.cache.end
              : "No cached sessions"}
            {init.cache.massive_sessions?.length > 0 && (
              <span className="Warning">
                {" "}
                · Massive filled {init.cache.massive_sessions.join(", ")} until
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
            {busy ? "Working…" : "Refresh Alpaca data"}
          </button>
        </section>
      )}
      {check &&
        (prefs || page === "Backtesting" || page === "Data & Health") && (
          <section>
            <div className="bar">
              <span>
                Massive · Daily closes {check.session} ·{" "}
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
                Missing from Massive · {check.missing.join(", ")}
              </p>
            )}
            {check.differences?.map((d: Data) => (
              <p className="Warning" key={d.symbol}>
                {d.symbol} · Alpaca SIP ${d.alpaca} · Massive ${d.massive}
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
    </>
  );
  if (page === "Data & Health") return controls;
  return (
    <>
      {controls}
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
              Alpaca backtests stop before {init.holdout}. Later years are
              reserved for the Final check · {init.tried} strategy settings
              tried so far · {init.final_checks} final check
              {init.final_checks === 1 ? "" : "s"} used (including skeptic
              checks).
            </p>
          )}
          {page === "Backtesting" && init.rechecked.length > 0 && (
            <p className="Warning">
              Previous runs covered held-out dates with these settings:{" "}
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
                  mode={morning ? "morning" : "daily"}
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
              {page === "Backtesting" && !file && (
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
      {result?.development ? (
        <section className="pad">
          <h3>Development replay · {result.id}</h3>
          <p>
            Excluded from research history, forward trials and paper results.
          </p>
          <Table data={result.summary} />
        </section>
      ) : (
        result && <Morning result={result} />
      )}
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
