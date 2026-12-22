import { useState, useEffect } from "react";
import { Play } from "lucide-react";
import { Plot, money, pct } from "./chart";
import { api, Data, Metric, Tabs, download } from "./report";
import { Table, useAction } from "./shared";
import { go } from "./routes";
import { AlgorithmLibrary } from "./algorithms";
import { blockReason } from "./library";
export function Paper({ init }: { init: Data }) {
  const [plan, set] = useState<Data>(),
    [sent, setSent] = useState("");
  const { busy, run, alert } = useAction();
  const load = () =>
    run(async () => {
      set(undefined);
      set(await api("paper"));
    });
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
        <div className="specs">
          <Metric label="Account">Alpaca paper</Metric>
          <Metric label="Budget">
            {init.paper?.budget ? money(init.paper.budget) : "—"}
          </Metric>
          <Metric label="Admitted">{admitted.length}</Metric>
          <Metric label="Preview orders">{plan ? orders.length : "—"}</Metric>
          <Metric label="Execution">Manual</Metric>
        </div>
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
                `The preview shows ${orders.length} paper order(s). Recalculate and send today's orders to Alpaca? This uses today's session even if no orders are placed.`,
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
          New backtests include an Equal portfolio row with these strategies (or
          all of them, before any is admitted) splitting one budget, with the
          portfolio-wide pause.
        </p>
      </section>
    </>
  );
}
export function AiTrial({ init }: { init: Data }) {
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
        <div className="specs">
          <Metric label="Universe">{init.ai?.group}</Metric>
          <Metric label="Max picks">{init.ai?.max_picks}</Metric>
          <Metric label="Holding period">Open to open</Metric>
          <Metric label="Missed session">Cash</Metric>
          <Metric label="Saved picks">{trial?.picks.length ?? "—"}</Metric>
        </div>
        <p>
          Before the open, Claude uses your subscription and cached daily prices
          to choose positions. Each pick is timestamped and cannot be redone.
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
function ResearchMemory({ memory }: { memory: Data }) {
  const [scope, choose] = useState(memory.group);
  const pooled = scope === "All groups";
  const summary = pooled ? memory.all : memory.current;
  const [expanded, expand] = useState(false);
  return (
    <section className="pad memory">
      <div className="inline">
        <h2>Research memory</h2>
        <i />
        <Tabs items={[memory.group, "All groups"]} value={scope} on={choose} />
        <button
          className="outline"
          onClick={() =>
            download("research-memory.json", JSON.stringify(memory, null, 2))
          }
        >
          Export JSON
        </button>
      </div>
      <p>
        {summary.attempts} attempts before approval · Local analysis · No Claude
        usage
      </p>
      {!summary.attempts ? (
        <p>No experiments in this group yet.</p>
      ) : (
        <div className="memoryColumns">
          <div>
            <h3>Failed checks</h3>
            {summary.checks
              .slice(0, expanded ? undefined : 4)
              .map((c: Data) => (
                <div className="memoryRate" key={c.check}>
                  <span>{c.check}</span>
                  <meter
                    aria-label={c.check + " failures"}
                    value={c.failed}
                    max={c.tested}
                  />
                  <span>
                    {c.failed} / {c.tested}
                  </span>
                </div>
              ))}
            {summary.checks.length > 4 && (
              <button
                className="link"
                aria-expanded={expanded}
                onClick={() => expand(!expanded)}
              >
                {expanded ? "Show fewer" : "Show all checks"}
              </button>
            )}
          </div>
          <div>
            <h3>Questions for the next run</h3>
            {!summary.questions.length && (
              <p>No recurring weakness identified.</p>
            )}
            {summary.questions.map((q: Data) => (
              <p key={q.check}>
                <b>{q.check}</b> · {q.question}
              </p>
            ))}
          </div>
        </div>
      )}
      <details className="method">
        <summary>Strategy families · {summary.families.length}</summary>
        <p>
          Grouped by rule type or formula functions. Counts include only checks
          actually run. Small samples and repeated variants can distort
          comparisons.
        </p>
        <Table
          data={summary.families.map((f: Data) => ({
            Family: f.family,
            Attempts: f.attempts,
            "Held-out passes": f.held_tests
              ? f.held_passes + " / " + f.held_tests
              : "—",
            Fragile: f.fragile,
            Robust: f.robust,
          }))}
        />
      </details>
      <details className="method">
        <summary>
          Market conditions · {memory.group} before {memory.before}
        </summary>
        {memory.market.length ? (
          <>
            <p>
              Each session uses the previous close relative to SPY’s 200-day
              average. High volatility starts at 20% annualized over 21
              sessions. Correlation averages daily return correlations between
              asset pairs, excluding SPY. Groups need 21 sessions.
            </p>
            <Table
              data={memory.market.map((r: Data) => ({
                "SPY vs average": r.spy_vs_200d,
                Volatility: r.volatility,
                Sessions: r.sessions,
                "Mean correlation": r.mean_correlation,
              }))}
            />
          </>
        ) : (
          <p>Insufficient cached training prices.</p>
        )}
      </details>
    </section>
  );
}

function Catalog({
  state,
  busy,
  launch,
}: {
  state: Data;
  busy: boolean;
  launch: (ids: string[]) => void;
}) {
  const [ids, choose] = useState<string[]>([]);
  const selected = state.library.filter(
    (item: Data) => ids.includes(item.id) && !blockReason(item),
  );
  const total = selected.reduce(
    (sum: number, item: Data) => sum + item.settings,
    0,
  );
  return (
    <>
      <p>
        Choose up to {state.batch_limit} daily equity experiments. Each runs on
        cached prices with the same validation checks as AI proposals. No model,
        network access or orders.
      </p>
      <div className="formulaCatalog">
        {state.library.map((item: Data) => {
          const blocked = blockReason(item),
            checked = ids.includes(item.id) && !blocked;
          return (
            <div className="formulaChoice" key={item.id}>
              <label>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={
                    busy ||
                    !!blocked ||
                    (!checked &&
                      (selected.length >= state.batch_limit ||
                        total + item.settings > state.settings_limit))
                  }
                  onChange={() =>
                    choose(
                      checked
                        ? ids.filter((id) => id !== item.id)
                        : [...ids, item.id],
                    )
                  }
                />
                <b>{item.name}</b>
                <small>
                  {blocked || item.settings + " settings"}
                </small>
              </label>
              <p>{item.hypothesis}</p>
              <details>
                <summary>Signal rules</summary>
                <pre>{JSON.stringify(item.spec, null, 2)}</pre>
              </details>
            </div>
          );
        })}
      </div>
      <div className="inline">
        <button
          className="primary"
          disabled={busy || !selected.length}
          onClick={() => {
            launch(selected.map((item: Data) => item.id));
            choose([]);
          }}
        >
          <Play /> Run selected locally
        </button>
        <small>
          {selected.length} selected · {total} / {state.settings_limit} sweep
          settings
        </small>
      </div>
      <p>
        Each experiment records a held-out check. Repeated comparisons weaken
        that evidence. Locked years stay closed until manual approval.
      </p>
    </>
  );
}

export function Research({
  reload,
  page,
}: {
  reload: () => Promise<void>;
  page: "AI research" | "Quant research" | "Shared memory";
}) {
  const local = page === "Quant research",
    shared = page === "Shared memory";
  const [state, set] = useState<Data>(),
    [done, setDone] = useState("");
  const { busy, run, alert } = useAction();
  const load = async () => set(await api("research", { catalog: local }));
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
        <div className="inline">
          <h2>
            {local
              ? "Local formula research"
              : shared
                ? "Shared equity research"
                : "AI proposals · Claude"}
          </h2>
          <i />
          <span className="process">
            {!state
              ? "Loading"
              : running
                ? p?.source + " running"
                : p?.error
                  ? "Stopped"
                  : "Idle"}
          </span>
        </div>
        <div className="specs">
          <Metric label="Universe">{state?.group ?? "—"}</Metric>
          <Metric
            label={
              local ? "Available formulas" : shared ? "Attempts" : "Target"
            }
          >
            {!state
              ? "—"
              : local
                ? state.library.filter((i: Data) => !i.tested).length
                : shared
                  ? state.memory.all.attempts
                  : state.want + " strategies"}
          </Metric>
          <Metric
            label={page === "AI research" ? "Pass limit" : "Settings tested"}
          >
            {(page === "AI research" ? state?.passes : state?.settings_count) ??
              "—"}
          </Metric>
          <Metric label="Locked from">{state?.lockbox ?? "—"}</Metric>
          <Metric label="Awaiting review">
            {state ? Object.keys(state.candidates).length : "—"}
          </Metric>
        </div>
        {local && state && (
          <Catalog
            state={state}
            busy={busy || !!running}
            launch={(ids) =>
              act("quant-run", { ids }, "Local experiments started.")
            }
          />
        )}
        {local && state && <AlgorithmLibrary library={state.library} />}
        {page === "AI research" && (
          <p>
            Each pass uses your Claude subscription to test one idea and takes
            about a minute. Research stops at the target or pass limit. No
            orders are sent.
          </p>
        )}
        {shared && (
          <p className="lockNote">
            Approval opens the locked years once per strategy. Only strategies
            that beat SPY there join the list.
          </p>
        )}
        <details className="method">
          <summary>Validation criteria and statistical evidence</summary>
          <p>
            Claude searches work published before {state?.lockbox}. New formulas
            can use only current and past prices. Each proposal needs at least
            10 separate trades in each of the training, held-out and locked
            periods.
          </p>
          <p>
            Checks cover at least three training years, nearby settings,
            held-out years before {state?.lockbox}, another group, higher costs,
            removing the best stock, an extra day of delay and a tighter
            drawdown limit.
          </p>
          <p>
            The adjusted p-value estimates how unusual the held-out Sharpe
            advantage is across all settings tested. Smaller values indicate
            stronger evidence. The value is advisory. Claude does not see locked
            results but may remember those years from training. Forward trials
            remain the final test.
          </p>
        </details>
        <div className="inline">
          {page === "AI research" && (
            <button
              className="primary"
              disabled={!state || busy || running}
              onClick={() => act("research-run", {}, "Research run started.")}
            >
              <Play />
              Start Claude research
            </button>
          )}
          {!shared && (
            <button className="outline" onClick={() => go("Shared memory")}>
              Review queue and history
            </button>
          )}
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
        {p?.step && (
          <p>
            {p.source} · {p.step}
          </p>
        )}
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
      {shared && state?.memory && (
        <ResearchMemory key={state.memory.group} memory={state.memory} />
      )}
      {shared &&
        state &&
        Object.entries(state.candidates).map(([name, e]: [string, any]) => (
          <section key={name} className="pad">
            <h3>
              Ready for approval · {name} ({e.origin})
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
      {shared && state && Object.keys(state.added).length > 0 && (
        <section>
          <h3>Approved research strategies</h3>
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
      {shared && state && (
        <section>
          <h3>Research log</h3>
          {!state.log.length && <p>No entries yet.</p>}
          {state.log.map((e: Data, index: number) => (
            <details key={e.time + e.name + index} className="researchEntry">
              <summary>
                <time>{e.time.slice(0, 10)}</time>
                <b>{e.name}</b>
                <span>
                  {e.origin} · {e.spec.type}
                </span>
                <span>
                  {e.checks.filter((c: Data) => c.passed).length} /{" "}
                  {e.checks.length} checks
                </span>
                <strong
                  className={
                    e.verdict === "Failed"
                      ? "down"
                      : e.verdict === "Passed"
                        ? "up"
                        : ""
                  }
                >
                  {e.verdict}
                </strong>
              </summary>
              <div className="pad">
                <p>{e.note}</p>
                <p>Statistical evidence · {e.confidence || "Unavailable"}</p>
                <pre>{JSON.stringify(e.spec, null, 2)}</pre>
                <Table data={checks(e)} />
              </div>
            </details>
          ))}
        </section>
      )}
    </>
  );
}
