import { useEffect, useRef, useState } from "react";
import {
  createChart,
  AreaSeries,
  ColorType,
  type AutoscaleInfo,
} from "lightweight-charts";
import { money, num, Plot } from "./chart";
import { Metric, useData } from "./report";
import { Table } from "./shared";

type Session = {
  date: string;
  equity_cents: number;
  unallocated_cents: number;
  fees_cents: number;
  stale: string[];
  books: Record<
    string,
    {
      equity_cents: number;
      reserved_cents: number;
      reserve_shortfall_cents?: number;
      free_cents: number;
    }
  >;
  exposure: {
    gross_cents: number;
    gross_limit_cents: number;
    symbol_limit_cents: number;
    top_symbol: string | null;
    top_symbol_cents: number;
  };
};
type Run = {
  id: string;
  label: string;
  synthetic: boolean;
  sessions: Session[];
  correlation: {
    names: string[];
    observations: number;
    matrix: (number | null)[][];
  };
  attribution: {
    strategies: { name: string; fees_cents: number; pnl_cents: number }[];
  };
  reconciliation: { status: string };
  summary: { partial: number; rejected: number; conflicts: number };
};
const colors = ["#4789bd", "#40978a", "#956caf", "#b58046", "#576477"];
export function series(rows: Session[], names: string[]) {
  return rows.map((s) => {
    let total = s.unallocated_cents,
      reserved = 0,
      free = 0;
    const stack = [total / 100];
    for (const name of names) {
      const b = s.books[name];
      total += b.equity_cents;
      reserved += b.reserved_cents;
      free += b.free_cents;
      stack.push(total / 100);
    }
    if (total !== s.equity_cents)
      throw new Error("Book totals disagree with account equity.");
    return { date: s.date, stack, Reserved: reserved / 100, Free: free / 100 };
  });
}
function Stack({
  rows,
  names,
}: {
  rows: ReturnType<typeof series>;
  names: string[];
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#121519" },
        textColor: "#acb7c6",
      },
      rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0 } },
    });
    // Paint the highest cumulative boundary first. Opaque lower bands expose each book's own equity.
    for (let i = names.length - 1; i >= 0; i--) {
      const color = colors[i % colors.length];
      const area = chart.addSeries(AreaSeries, {
        topColor: color,
        bottomColor: color,
        lineColor: color,
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
        autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
          const info = original();
          if (info?.priceRange) info.priceRange.minValue = 0;
          return info;
        },
      });
      area.setData(rows.map((r) => ({ time: r.date, value: r.stack[i] })));
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [rows, names]);
  return (
    <>
      <div className="bar">
        {names.map((n, i) => (
          <span key={i}>
            <span style={{ color: colors[i % colors.length] }}>■</span> {n}
          </span>
        ))}
      </div>
      <div
        ref={ref}
        style={{ height: 280 }}
        role="img"
        aria-label="Stacked equity by strategy, USD"
      />
    </>
  );
}
function Limit({
  name,
  value,
  limit,
}: {
  name: string;
  value: number;
  limit: number;
}) {
  return (
    <div>
      <b>{name}</b>
      <p className={value > limit ? "down" : ""}>
        {money(value / 100)} / {money(limit / 100)}{" "}
        {value > limit ? " · Above limit" : ""}
      </p>
      <progress
        style={{ width: "100%" }}
        aria-label={name}
        value={value}
        max={Math.max(1, limit, value)}
      />
    </div>
  );
}
export function BookReport({ run }: { run?: Run }) {
  if (!run?.sessions.length)
    return (
      <section className="pad">
        No saved simulation sessions. Generate a labeled demo with{" "}
        <code>python -m trading_research.backtest.books --synthetic</code>.
      </section>
    );
  const { names, matrix, observations } = run.correlation;
  const rows = series(run.sessions, names),
    last = run.sessions[run.sessions.length - 1],
    e = last.exposure;
  return (
    <>
      {run.synthetic && (
        <div className="wfSynthetic" role="status">
          Synthetic data. Not market evidence.
        </div>
      )}
      <section className="pad">
        <h3>{run.label}</h3>
        <p>
          {rows[0].date} to {last.date} · Simulation only · Reconciliation{" "}
          {run.reconciliation.status}
        </p>
        <div className="grid">
          <Metric label="Account equity">
            {money(last.equity_cents / 100)}
          </Metric>
          <Metric label="Fees">{money(last.fees_cents / 100)}</Metric>
          <Metric label="Partial fills">{run.summary.partial}</Metric>
          <Metric label="Rejected">{run.summary.rejected}</Metric>
        </div>
        <h3>Equity attribution · USD</h3>
        <Stack rows={rows} names={["Unallocated", ...names]} />
        <Table
          data={run.attribution.strategies.map((s) => ({
            strategy: s.name,
            net_change: money(s.pnl_cents / 100),
            fees: money(s.fees_cents / 100),
          }))}
        />
        <h3>Exposure at {last.date}</h3>
        {Object.entries(last.books).map(([key, b]) =>
          b.reserve_shortfall_cents ? (
            <p key={key} className="down">
              {key} reserve shortfall {money(b.reserve_shortfall_cents / 100)}
            </p>
          ) : null,
        )}
        {last.stale.length > 0 && (
          <p className="down">Stale marks · {last.stale.join(", ")}</p>
        )}
        <div className="grid">
          <Limit
            name="Gross"
            value={e.gross_cents}
            limit={e.gross_limit_cents}
          />
          <Limit
            name={e.top_symbol || "Largest position"}
            value={e.top_symbol_cents}
            limit={e.symbol_limit_cents}
          />
        </div>
      </section>
      <section className="pad">
        <h3>Reserved and free cash · USD</h3>
        <p>
          Across strategy books. Excludes unallocated cash of{" "}
          {money(last.unallocated_cents / 100)}.
        </p>
        <Plot
          rows={rows}
          primary="Reserved"
          defaults={["Free"]}
          options={["Free"]}
        />
      </section>
      <section className="pad">
        <h3>Strategy return correlation</h3>
        <p>
          {observations} observations · Missing prices retain their last mark. A
          dash means insufficient variation or history.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Strategy</th>
                {names.map((n) => (
                  <th key={n}>{n}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {names.map((n, i) => (
                <tr key={n}>
                  <th>{n}</th>
                  {matrix[i].map((v, j) => (
                    <td
                      key={j}
                      style={{
                        background:
                          v == null
                            ? "transparent"
                            : "rgba(" +
                              (v < 0 ? "232,134,100" : "67,170,166") +
                              "," +
                              Math.abs(v) * 0.45 +
                              ")",
                      }}
                    >
                      {num(v)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
export function Books() {
  const listing = useData<{
    runs: Pick<Run, "label" | "id" | "synthetic">[];
    corrupt: number;
  }>("books-runs");
  const [chosen, select] = useState("");
  const id = chosen || listing?.runs[0]?.id;
  const run = useData<Run>(id ? "books-run" : "", { id });
  if (!listing) return <p>Loading saved books…</p>;
  return (
    <>
      {listing.corrupt > 0 && (
        <p role="alert">
          {listing.corrupt} unreadable simulation files excluded.
        </p>
      )}
      {id && (
        <section className="pad">
          <label>
            Saved simulation{" "}
            <select value={id} onChange={(e) => select(e.target.value)}>
              {listing.runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.synthetic ? "Synthetic · " : ""}
                  {r.label} · {r.id}
                </option>
              ))}
            </select>
          </label>
        </section>
      )}
      {id && !run ? <p>Loading sessions…</p> : <BookReport run={run} />}
    </>
  );
}
