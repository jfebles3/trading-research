import { useState } from "react";
import { Plot, money, num } from "./chart";
import { useData, Tabs } from "./report";

type Day = {
  date: string;
  equity: number;
  cash: number;
  fees: number;
  turnover: number;
  concentration: number;
  weights: number[];
};
type Run = {
  synthetic?: boolean;
  error?: string;
  seed: number;
  shock: string;
  assets: string[];
  policy: {
    cash: number;
    fee_bps: number;
    lot: number;
    cap_bps: number;
    lookback: number;
    interval: number;
  };
  risk: Day[];
  equal: Day[];
};
const palette = ["#80bfff", "#74d2b1", "#d3abd0", "#f5bf70", "#596477"];
const percent = (x: number) => num(100 * x) + "%";

function Weights({ days, assets }: { days: Day[]; assets: string[] }) {
  const names = [...assets, "Cash"];
  const points = days.map((d, i) => {
    let y = 200;
    const ys = [y];
    for (const w of d.weights) ys.push((y -= 200 * w));
    return { x: 48 + (738 * i) / Math.max(days.length - 1, 1), ys: [...ys, 0] };
  });
  return (
    <figure style={{ margin: 0 }}>
      <svg
        viewBox="0 0 800 232"
        role="img"
        aria-label="Stacked closing portfolio weights, including cash"
        style={{ width: "100%" }}
      >
        {names.map((n, i) => (
          <polygon
            key={n}
            fill={palette[i]}
            points={[
              ...points.map((p) => [p.x, p.ys[i]]),
              ...[...points].reverse().map((p) => [p.x, p.ys[i + 1]]),
            ]
              .map((p) => p.join(","))
              .join(" ")}
          >
            <title>{n}</title>
          </polygon>
        ))}
        {[25, 50, 75].map((k) => (
          <g key={k}>
            <text x={42} y={204 - 2 * k} fill="currentColor" textAnchor="end">
              {k}%
            </text>
            <line
              x1={48}
              x2={786}
              y1={200 - 2 * k}
              y2={200 - 2 * k}
              stroke="#121519"
              opacity={0.3}
            />
          </g>
        ))}
        <text x={48} y={222} fill="currentColor">
          {days[0].date}
        </text>
        <text x={786} y={222} fill="currentColor" textAnchor="end">
          {days.at(-1)!.date}
        </text>
      </svg>
      <figcaption style={{ display: "flex", flexWrap: "wrap", gap: 16 }}>
        {names.map((n, i) => (
          <span key={n}>
            <span style={{ color: palette[i] }}>■ </span>
            {n}{" "}
            {percent(
              days.at(-1)!.weights[i] ??
                days.at(-1)!.cash / days.at(-1)!.equity,
            )}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

function Turnover({ run }: { run: Run }) {
  const peak = Math.max(
    0,
    ...[...run.risk, ...run.equal].map((d) => d.turnover),
  );
  if (!peak) return <p>No trades filled during the saved window.</p>;
  const width = 720 / run.risk.length;
  return (
    <svg
      viewBox="0 0 800 212"
      role="img"
      aria-label="Daily gross turnover for both allocations"
      style={{ width: "100%" }}
    >
      <text x={0} y={17} fill="currentColor">
        {percent(peak)}
      </text>
      {[run.risk, run.equal].map((series, k) =>
        series.map((d, i) => {
          const h = (d.turnover / peak) * 156;
          return (
            <rect
              key={d.date}
              x={68 + (i + k / 2) * width}
              y={174 - h}
              width={width / 2}
              height={h}
              fill={palette[k]}
            >
              <title>{`${d.date} · ${k ? "Equal" : "Inverse volatility"} ${percent(d.turnover)}`}</title>
            </rect>
          );
        }),
      )}
      <line x1={68} x2={788} y1={175} y2={175} stroke="currentColor" />
      <text x={68} y={199} fill="currentColor">
        {run.risk[0].date}
      </text>
      <text x={788} y={199} fill="currentColor" textAnchor="end">
        {run.risk.at(-1)!.date}
      </text>
    </svg>
  );
}

const methods = ["Inverse volatility", "Equal budget"];
export function AllocationReport({ run }: { run: Run }) {
  const [method, select] = useState(methods[0]);
  if (run.error) return <p role="alert">{run.error}</p>;
  if (
    run.synthetic !== true ||
    !run.risk?.length ||
    run.risk.length !== run.equal?.length
  )
    return (
      <section className="pad">
        <h3>No allocation comparison saved</h3>
        <p>
          Generate the offline demo with{" "}
          <code>
            python -m trading_research.backtest.allocation --synthetic
          </code>
          .
        </p>
      </section>
    );
  const p = run.policy,
    days = method === methods[0] ? run.risk : run.equal;
  const rows = (value: (d: Day) => number) =>
    run.risk.map((d, i) => ({
      date: d.date,
      [methods[0]]: value(d),
      [methods[1]]: value(run.equal[i]),
    }));
  return (
    <>
      <div className="wfSynthetic" role="status">
        <b>Synthetic data. Not market evidence.</b> Simulation only · seed{" "}
        {run.seed} · shared negative shock on {run.shock}.
      </div>
      <section className="pad">
        <h3>Allocation versus equal budget</h3>
        <p>
          Each book starts with {money(p.cash / 100)}. Every {p.interval}{" "}
          sessions, inverse volatility uses {p.lookback} prior daily returns
          with a 1 bp volatility floor. Each target is capped at{" "}
          {p.cap_bps / 100}%. Equal budget targets {100 / run.assets.length}%
          per asset.
        </p>
        <p>
          Prior-close targets fill at the next open in lots of {p.lot}, sells
          first, then buys in listed order. Available shares and cash limit
          fills. Unfilled orders expire. Fees are {p.fee_bps} bp per fill,
          rounded up to the cent. No interest or additional slippage.
        </p>
        <Plot
          rows={rows((d) => d.equity / 100)}
          primary={methods[0]}
          defaults={[methods[1]]}
        />
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Method</th>
                <th>Final equity</th>
                <th>Residual cash</th>
                <th>Fees</th>
                <th>Gross turnover</th>
              </tr>
            </thead>
            <tbody>
              {[run.risk, run.equal].map((series, k) => (
                <tr key={k}>
                  <td>{methods[k]}</td>
                  <td>{money(series.at(-1)!.equity / 100)}</td>
                  <td>{money(series.at(-1)!.cash / 100)}</td>
                  <td>{money(series.reduce((a, d) => a + d.fees, 0) / 100)}</td>
                  <td>{percent(series.reduce((a, d) => a + d.turnover, 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="pad">
        <h3>Closing weights</h3>
        <Tabs items={methods} value={method} on={select} />
        <p>
          Realized weights can drift beyond the target cap as prices move or
          fills are limited. The legend shows the last close.
        </p>
        <Weights days={days} assets={run.assets} />
      </section>
      <section className="pad">
        <h3>Turnover</h3>
        <p>
          Gross buys plus sells divided by opening equity, including initial
          purchases.
        </p>
        <p>
          {methods.map((m, i) => (
            <span key={m} style={{ color: palette[i], marginRight: 20 }}>
              ■ {m}
            </span>
          ))}
        </p>
        <Turnover run={run} />
      </section>
      <section className="pad">
        <h3>Concentration</h3>
        <p>
          Sum of squared asset weights as a percentage of the fully concentrated
          maximum. Cash is excluded, so larger cash balances lower the index.
        </p>
        <Plot
          rows={rows((d) => d.concentration * 100)}
          primary={methods[0]}
          defaults={[methods[1]]}
          unit="%"
        />
      </section>
    </>
  );
}

export function Allocation() {
  const run = useData<Run>("allocation");
  return run ? (
    <AllocationReport run={run} />
  ) : (
    <p>Loading allocation comparison…</p>
  );
}
