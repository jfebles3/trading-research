import { useState } from "react";
import { Plot, pct } from "./chart";
import { Data, Metric, download } from "./report";
export function Table({ data }: { data: Data[] }) {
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
                <td
                  key={k}
                  data-field={k}
                  className={
                    k === "verdict" || k === "status"
                      ? /^(failed|blocked|rejected)$/i.test(row[k])
                        ? "down"
                        : /^(passed|filled)$/i.test(row[k])
                          ? "up"
                          : ""
                      : ""
                  }
                >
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
export function Morning({ result }: { result: Data }) {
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
export function useAction() {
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
