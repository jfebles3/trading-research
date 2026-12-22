import { useState, useMemo, useEffect, ReactNode } from "react";
import {
  Download,
  AlertTriangle,
  ChevronDown,
  ArrowDown,
  ArrowUp,
} from "lucide-react";
import { Plot, Row, num, pct, money, tone, colorOf } from "./chart";

export type Data = Record<string, any>;
export type Report = {
  id?: string;
  meta: Data;
  summary: Data[];
  equity: Row[];
};
export async function api<T = Data>(
  action: string,
  payload: Data = {},
): Promise<T> {
  const res = await fetch("/api/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw Error(data.error || "Request failed");
  return data;
}
export function useData<T>(action: string, payload: Data = {}) {
  const key = action + JSON.stringify(payload);
  const [result, set] = useState<{ key: string; value?: T; error?: string }>();
  useEffect(() => {
    let live = true;
    if (action)
      api<T>(action, payload)
        .then((value) => live && set({ key, value }))
        .catch((e) => live && set({ key, error: e.message }));
    return () => {
      live = false;
    };
  }, [action, key]);
  if (result?.key === key && result.error) throw new Error(result.error);
  return result?.key === key ? result.value : undefined;
}
export function download(name: string, text: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([text], {
      type: name.endsWith("json") ? "application/json" : "text/csv",
    }),
  );
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
export function Tabs({
  items,
  value,
  on,
}: {
  items: string[];
  value: string;
  on: (s: string) => void;
}) {
  return (
    <div className="tabs">
      {items.map((k) => (
        <button
          type="button"
          aria-pressed={value === k}
          className={value === k ? "active" : ""}
          key={k}
          onClick={() => on(k)}
        >
          {k}
        </button>
      ))}
    </div>
  );
}
export function Pick({
  items,
  value,
  on,
  label,
}: {
  items: string[];
  value: string;
  on: (s: string) => void;
  label: string;
}) {
  return (
    <label className="pick">
      <select
        aria-label={label}
        value={value}
        onChange={(e) => on(e.target.value)}
      >
        {items.map((k) => (
          <option key={k}>{k}</option>
        ))}
      </select>
      <ChevronDown />
    </label>
  );
}
export function Metric({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <div className="metric" title={hint}>
      <span>{label}</span>
      <strong>{children}</strong>
    </div>
  );
}
export function status(r: Data) {
  return r.paused ? "Paused" : r.warned ? "Warning" : "Clear";
}
export function Summary({
  r,
  rule,
  select,
}: {
  r: Report;
  rule: string;
  select?: (s: string) => void;
}) {
  const [tab, setTab] = useState("Strategies"),
    [sort, setSort] = useState("sharpe"),
    [asc, setAsc] = useState(false);
  const columns: Record<string, string> = {
    rule: "Name",
    return_pct: "Net return",
    annual_pct: "Annualized",
    drawdown_pct: "Worst drop",
    sharpe: "Sharpe",
    win_pct: "Win rate",
    completed: "Closed",
    blocked: "Blocked",
  };
  const benchmark = tab === "Benchmarks";
  const rows = r.summary
    .filter((x) => (benchmark ? x.completed == null : x.completed != null))
    .sort((a, b) => {
      if (a[sort] == null || b[sort] == null)
        return Number(a[sort] == null) - Number(b[sort] == null);
      return (
        (asc ? 1 : -1) *
        (sort === "rule" ? a.rule.localeCompare(b.rule) : a[sort] - b[sort])
      );
    });
  const keys = Object.keys(columns).filter((k) =>
    rows.some((x) => x[k] != null),
  );
  return (
    <section>
      <div className="bar">
        <Tabs
          items={["Strategies", "Benchmarks"]}
          value={tab}
          on={(s) => {
            setTab(s);
            setSort("sharpe");
            setAsc(false);
          }}
        />
        <small>Full period · after costs</small>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {keys.map((k) => (
                <th key={k}>
                  <button
                    onClick={() => {
                      setAsc(k === sort ? !asc : false);
                      setSort(k);
                    }}
                  >
                    {columns[k]}
                    {sort === k && (asc ? <ArrowUp /> : <ArrowDown />)}
                  </button>
                </th>
              ))}
              {!benchmark && r.meta.plan.pause && <th>Risk</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((x) => (
              <tr key={x.rule} className={x.rule === rule ? "selected" : ""}>
                {keys.map((k) => (
                  <td
                    key={k}
                    className={
                      k === "return_pct" || k === "drawdown_pct"
                        ? tone(x[k])
                        : ""
                    }
                  >
                    {k === "rule" ? (
                      <button
                        disabled={!select || benchmark}
                        onClick={() => select?.(x.rule)}
                      >
                        <em style={{ background: colorOf(x.rule) }} />
                        {x.rule}
                      </button>
                    ) : x[k] == null ? (
                      "—"
                    ) : k === "sharpe" ? (
                      num(x[k], 3)
                    ) : k === "win_pct" ? (
                      num(x[k], 1) + "%"
                    ) : k.endsWith("_pct") ? (
                      pct(x[k])
                    ) : (
                      x[k]
                    )}
                  </td>
                ))}
                {!benchmark && r.meta.plan.pause && (
                  <td>
                    <span className={status(x)}>{status(x)}</span>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
// Strategy names come from config.toml, so fall back to the run's first strategy.
export function pickRule(r: Report, rule: string) {
  const names = r.summary.filter((x) => x.completed != null).map((x) => x.rule);
  return names.includes(rule) ? rule : names[0];
}
export function Market({
  r,
  rule: chosen,
  select,
  strategies = false,
}: {
  r: Report;
  rule: string;
  select: (s: string) => void;
  strategies?: boolean;
}) {
  const [mode, setMode] = useState("Equity");
  const rule = pickRule(r, chosen);
  const { meta: m, equity, summary } = r,
    p = m.plan;
  const row = summary.find((x) => x.rule === rule)!,
    spy = summary.find((x) => x.rule.startsWith("SPY"));
  const value = equity.at(-1)![rule],
    profit = value - p.starting_cash;
  const names = Object.keys(equity[0]).filter((k) => k !== "date");
  const dd = useMemo(() => {
    let peak = p.starting_cash;
    return equity.map((x) => {
      peak = Math.max(peak, x[rule]);
      return { date: x.date, Drawdown: 100 * (x[rule] / peak - 1) };
    });
  }, [equity, rule, p]);
  // Settings per strategy, from config.toml. Older saved runs have none.
  const explanation: Record<string, string> = Object.fromEntries(
    Object.entries(p.strategies ?? {}).map(([k, s]: [string, any]) => [
      k,
      s.type +
        " · " +
        Object.entries(s)
          .filter(([x]) => !["type", "control", "min_trades"].includes(x))
          .map(([x, v]) => x + " " + v)
          .join(", ") +
        ".",
    ]),
  );
  return (
    <>
      <div className="sub">
        <Pick
          label="Strategy"
          items={summary.filter((x) => x.completed != null).map((x) => x.rule)}
          value={rule}
          on={select}
        />
        <span>{m.universe}</span>
        {m.price_source && (
          <span>
            {m.price_source}
            {m.csv_origin && " · " + m.csv_origin + " (user supplied)"}
          </span>
        )}
        {m.cache?.massive_sessions?.length > 0 && (
          <span className="Warning">
            Massive fallback · {m.cache.massive_sessions.join(", ")}
          </span>
        )}
        <span>{m.risk_profile} risk</span>
        <span>
          {m.start} — {m.end}
        </span>
        <i />
        {r.id && (
          <button
            className="outline"
            onClick={async () => {
              try {
                download(
                  "orders.csv",
                  await api<string>("orders", { id: r.id }),
                );
              } catch (e) {
                alert(e);
              }
            }}
          >
            <Download /> Order log
          </button>
        )}
      </div>
      {strategies ? (
        <>
          <Summary r={r} rule={rule} select={select} />
          <div className="grid">
            {Object.entries(explanation).map(([k, v]) => (
              <section key={k} className="pad">
                <h3>
                  <em style={{ background: colorOf(k) }} />
                  {k}
                </h3>
                <p>{v}</p>
                <button className="link" onClick={() => select(k)}>
                  View {k}
                </button>
              </section>
            ))}
          </div>
        </>
      ) : null}
      <div className="workspace">
        <section className="mainchart">
          <div className="bar">
            <Tabs items={["Equity", "Drawdown"]} value={mode} on={setMode} />
            <small>
              {equity.length.toLocaleString()}{" "}
              {m.example ? "months" : "sessions"} ·{" "}
              {mode === "Equity" ? "USD" : "% from peak"}
            </small>
          </div>
          {mode === "Equity" ? (
            <Plot
              key="balance"
              rows={equity}
              primary={rule}
              monthly={m.example}
              options={names}
              defaults={names.filter((n) => /SPY|Equal/.test(n))}
            />
          ) : (
            <Plot
              key="drawdown"
              monthly={m.example}
              rows={dd}
              primary="Drawdown"
              unit="%"
            />
          )}
        </section>
        <section className="performance">
          <div className="bar">
            <h3>Performance</h3>
            <small>Full period</small>
          </div>
          <div className="balance">
            <small>Ending balance</small>
            <strong>{money(value)}</strong>
            <b className={tone(profit)}>
              {profit > 0 ? "+" : ""}
              {money(profit)} &nbsp; ({pct(row.return_pct)})
            </b>
          </div>
          <div className="stats">
            <Metric
              label="Sharpe ratio"
              hint="Annualized return relative to volatility"
            >
              {num(row.sharpe, 3)}
            </Metric>
            <Metric label="Worst drop">
              <span className="down">{pct(row.drawdown_pct)}</span>
            </Metric>
            <Metric label="Annual return">{pct(row.annual_pct)}</Metric>
            <Metric label="Win rate">
              {row.win_pct == null ? "—" : num(row.win_pct, 1) + "%"}
            </Metric>
          </div>
          <div className="list">
            <Metric label="Starting cash">{money(p.starting_cash)}</Metric>
            <Metric label="Net vs SPY" hint="Difference in percentage points">
              {num(row.return_pct - spy?.return_pct)} pp
            </Metric>
            <Metric label="Closed trades">{row.completed}</Metric>
            <Metric label="Trading costs">{money(row.cost)}</Metric>
            <Metric label="Avg. invested">{num(row.exposure_pct, 1)}%</Metric>
          </div>
          {p.pause && (
            <div className={"notice " + status(row)}>
              {status(row) !== "Clear" && <AlertTriangle />}
              {row.paused
                ? "Drawdown pause · exits only"
                : row.warned
                  ? "Drawdown warning reached"
                  : "Within drawdown limits"}
            </div>
          )}
        </section>
      </div>
      {!strategies && <Summary r={r} rule={rule} select={select} />}
      <details className="info">
        <summary>Strategy rules, risk limits and run details</summary>
        <p>
          {explanation[rule]} Each rule starts with separate cash. Sharpe
          compares returns to volatility. A pause blocks new buys and allows
          exits. Blocked orders did not fill.
        </p>
        <pre>{JSON.stringify(m, null, 2)}</pre>
      </details>
    </>
  );
}
