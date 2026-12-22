import { useState } from "react";
import { Plot, num, pct } from "./chart";
import { useData, Report, Data, Tabs, Pick, pickRule } from "./report";

const guides: Record<string, string> = {
  Volatility:
    "Annualized standard deviation of daily returns. Higher values mean larger swings.",
  Sharpe:
    "Average daily return divided by its standard deviation, annualized with a zero cash rate.",
  Beta: "Sensitivity to SPY. A value of 1 means equal sensitivity over the selected window.",
  Drawdown:
    "Percentage below the highest balance reached so far, including starting cash.",
};
const heat = (v: number, max: number) =>
  v == null
    ? {}
    : {
        backgroundColor:
          "rgba(" +
          (v >= 0 ? "52,211,153," : "248,113,113,") +
          (Math.min(1, Math.abs(v) / max) * 0.37 + 0.05) +
          ")",
      };
export function Lab({
  r,
  rule: chosen,
  select,
}: {
  r: Report;
  rule: string;
  select: (s: string) => void;
}) {
  const rule = pickRule(r, chosen);
  const [period, set] = useState("63"),
    [metric, choose] = useState("Volatility");
  const a = useData<Data>("analytics", {
    id: r.id,
    rule,
    window: Number(period),
  });
  if (!a) return <p>Calculating daily statistics…</p>;
  const names = Object.keys(a.correlation),
    max = Math.max(...a.counts);
  return (
    <>
      <div className="sub">
        <Pick
          label="Strategy"
          items={r.summary
            .filter((x) => x.completed != null)
            .map((x) => x.rule)}
          value={rule}
          on={select}
        />
        {r.meta.universe} · {r.meta.risk_profile} risk <i />
        {r.meta.start} — {r.meta.end}
      </div>
      <div className="lab">
        <section>
          <div className="bar">
            <Tabs items={Object.keys(guides)} value={metric} on={choose} />
            {metric !== "Drawdown" && (
              <label className="inline">
                <Pick
                  label="Rolling sessions"
                  value={period}
                  items={["21", "63", "126", "252"]}
                  on={set}
                />
                sessions
              </label>
            )}
          </div>
          <Plot
            rows={a.rolling}
            primary={metric}
            unit={["Volatility", "Drawdown"].includes(metric) ? "%" : ""}
          />
          <p>{guides[metric]} Gaps indicate unavailable values.</p>
        </section>
        <section>
          <div className="bar">
            <h3>Daily returns</h3>
            <small>Sessions</small>
          </div>
          <div className="counts">
            <span className="up">{a.positive} gains</span>
            {a.flat} flat<span className="down">{a.negative} losses</span>
          </div>
          <div className="hist">
            {a.counts.map((n: number, i: number) => (
              <div
                key={i}
                tabIndex={0}
                aria-label={n + " sessions"}
                data-label={
                  num(a.edges[i]) +
                  " to " +
                  num(a.edges[i + 1]) +
                  "% · " +
                  n +
                  " sessions"
                }
              >
                <b
                  style={{
                    height: (n / max) * 100 + "%",
                    background:
                      a.edges[i + 1] <= 0
                        ? "#f87171"
                        : a.edges[i] >= 0
                          ? "#34d399"
                          : "#9099a8",
                  }}
                />
              </div>
            ))}
          </div>
          <div className="counts">
            {pct(a.edges[0])}
            <span>Daily change</span>
            {pct(a.edges.at(-1))}
          </div>
          <p>
            Bar height counts sessions in each range. Days held entirely in cash
            can create a large spike near zero.
          </p>
        </section>
      </div>
      <section>
        <div className="bar">
          <h3>Monthly returns</h3>
          <small>Compounded · %</small>
        </div>
        <div className="scroll heat">
          <table>
            <thead>
              <tr>
                {[
                  "Year",
                  "Jan",
                  "Feb",
                  "Mar",
                  "Apr",
                  "May",
                  "Jun",
                  "Jul",
                  "Aug",
                  "Sep",
                  "Oct",
                  "Nov",
                  "Dec",
                  "Total",
                ].map((n) => (
                  <th key={n}>{n}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Object.keys(a.annual)
                .reverse()
                .map((y) => (
                  <tr key={y}>
                    <th>{y}</th>
                    {Array.from({ length: 13 }, (_, i) => {
                      const v =
                        i === 12
                          ? a.annual[y]
                          : a.monthly[y + "-" + String(i + 1).padStart(2, "0")];
                      return (
                        <td key={i} style={heat(v, i === 12 ? 25 : 6)}>
                          {num(v, 2)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        <p>
          First and last periods include only simulated sessions. A dash marks
          missing months.
        </p>
      </section>
      <section>
        <div className="bar">
          <h3>Return correlations</h3>
          <small>Daily · Pearson</small>
        </div>
        <div className="scroll heat">
          <table>
            <thead>
              <tr>
                <th>Series</th>
                {names.map((n) => (
                  <th key={n}>{n}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {names.map((n) => (
                <tr key={n}>
                  <th>{n}</th>
                  {names.map((k) => (
                    <td key={k} style={heat(a.correlation[n][k], 1)}>
                      {num(a.correlation[n][k])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          Near +1 means the series often move together. Constant returns have no
          defined correlation. Rolling figures use 252 sessions per year.
        </p>
      </section>
    </>
  );
}
