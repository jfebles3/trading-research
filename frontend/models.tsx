import { useState } from "react";
import { Plot, money, num } from "./chart";
import { Metric, useData } from "./report";

type Bin = { bin: number; predicted: number; actual: number; count: number };
type Point = { observed: string; available: string; value: number };
type Forecast = {
  date: string;
  decision: string;
  entry: string;
  exit: string;
  released: string;
  sources: Record<string, Point>;
  trained_through: string;
  latest_label: string;
  probability: number;
  baseline: number;
  actual: number;
  Model: number;
  Baseline: number;
};
type Result = {
  synthetic: boolean;
  model: string;
  control: string;
  rows: Forecast[];
  calibration: Bin[];
  brier: { probability: number; baseline: number };
  fee_bps: number;
  window: number;
  seed: number;
  version: string;
  sha256: string;
};
const percent = (n: number) => num(n * 100, 1) + "%";
const clock = (s: string) => s.slice(5, 16).replace("T", " ");

function Calibration({ bins }: { bins: Bin[] }) {
  return (
    <section>
      <h3>Probability calibration</h3>
      <p>
        Each circle groups forecasts within ten percentage points. The diagonal
        shows perfect agreement. Empty groups are omitted.
      </p>
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 20,
          alignItems: "center",
        }}
      >
        <svg
          viewBox="0 0 340 294"
          role="img"
          aria-label="Predicted probability versus observed up frequency"
          style={{ width: "min(100%, 420px)", color: "#acb5c2", fontSize: 11 }}
        >
          {[0, 25, 50, 75, 100].map((t) => (
            <g key={t} fill="currentColor">
              <path
                d={`M60 ${246 - 2.3 * t}h230 M${60 + 2.3 * t} 16v230`}
                stroke="#303944"
              />
              <text x={60 + 2.3 * t} y={264} textAnchor="middle">
                {t}%
              </text>
              <text x={52} y={250 - 2.3 * t} textAnchor="end">
                {t}%
              </text>
            </g>
          ))}
          <path d="M60 246L290 16" stroke="#cbcfd6" strokeDasharray="5 4" />
          {bins.map((b) => (
            <circle
              key={b.bin}
              cx={60 + 230 * b.predicted}
              cy={246 - 230 * b.actual}
              r={4 + Math.sqrt(b.count) * 0.55}
              fill="#74d2d6"
              opacity=".9"
            >
              <title>{`${percent(b.predicted)} predicted · ${percent(b.actual)} observed · ${b.count} sessions`}</title>
            </circle>
          ))}
          <text x="175" y="286" fill="currentColor" textAnchor="middle">
            Predicted
          </text>
          <text
            transform="translate(12 131) rotate(-90)"
            fill="currentColor"
            textAnchor="middle"
          >
            Observed
          </text>
        </svg>
        <div className="scroll" style={{ flex: "1 1 250px" }}>
          <table>
            <thead>
              <tr>
                <th>Predicted</th>
                <th>Observed</th>
                <th>Count</th>
              </tr>
            </thead>
            <tbody>
              {bins.map((b) => (
                <tr key={b.bin}>
                  <td>{percent(b.predicted)}</td>
                  <td>{percent(b.actual)}</td>
                  <td>{b.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function Timeline({ rows }: { rows: Forecast[] }) {
  const [index, setIndex] = useState(rows.length - 1);
  const row = rows[index];
  const points = Object.entries(row.sources);
  const start = Math.min(
    ...points.map(([, p]) => Date.parse(p.observed)),
    Date.parse(row.latest_label),
  );
  const position = (time: string) =>
    (100 * (Date.parse(time) - start)) / (Date.parse(row.entry) - start);
  return (
    <section>
      <div className="bar">
        <h3>Input availability · UTC</h3>
        <select
          aria-label="Forecast date"
          value={index}
          onChange={(e) => setIndex(Number(e.target.value))}
        >
          {rows.map((r, i) => (
            <option key={r.date} value={i}>
              {r.date}
            </option>
          ))}
        </select>
      </div>
      <p>
        Forecast {percent(row.probability)} · baseline {percent(row.baseline)} ·
        outcome {row.actual ? "up" : "flat or down"}. The dashed line marks the{" "}
        {clock(row.decision)} decision. Each bar ends when the observation
        became available.
      </p>
      <div className="scroll">
        <table style={{ minWidth: 550 }}>
          <thead>
            <tr>
              <th>Input</th>
              <th>Value</th>
              <th>Observed</th>
              <th>Delay to release</th>
              <th>Available</th>
            </tr>
          </thead>
          <tbody>
            {points.map(([name, p]) => (
              <tr key={name}>
                <td>{name}</td>
                <td>{num(p.value, 3)}</td>
                <td>{clock(p.observed)}</td>
                <td style={{ width: "35%" }}>
                  <div
                    style={{
                      position: "relative",
                      height: 20,
                      background: "#232830",
                    }}
                  >
                    <div
                      style={{
                        position: "absolute",
                        top: 6,
                        height: 8,
                        left: position(p.observed) + "%",
                        width:
                          position(p.available) - position(p.observed) + "%",
                        background: "#74d2d6",
                      }}
                    />
                    <div
                      style={{
                        position: "absolute",
                        height: "100%",
                        left: position(row.decision) + "%",
                        borderLeft: "2px dashed #ded2ab",
                      }}
                    />
                  </div>
                </td>
                <td>{clock(p.available)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Last training decision {clock(row.trained_through)} · latest training
        label {clock(row.latest_label)}. Entry {clock(row.entry)} · exit{" "}
        {clock(row.exit)} · outcome released {clock(row.released)}.
      </p>
    </section>
  );
}

export function ModelReport({ result: r }: { result: Partial<Result> }) {
  if (!r.rows?.length)
    return (
      <section className="pad">
        <h3>No saved model forecasts</h3>
        <p>
          Generate a labelled example with{" "}
          <code>python -m trading_research.backtest.models --synthetic</code>.
        </p>
      </section>
    );
  if (r.synthetic !== true || !r.calibration?.length || !r.brier)
    return <p role="alert">Incomplete or unverified model report.</p>;
  const last = r.rows[r.rows.length - 1];
  return (
    <>
      <div className="wfSynthetic" role="status">
        <b>Synthetic data. Not market evidence.</b> Generated daily sessions
        include weekends. The related signal reverses direction halfway through
        the input series.
      </div>
      <section>
        <h3>Up probability · {r.rows.length} forecasts</h3>
        <p>
          {r.model} versus {r.control?.toLowerCase()}. Both use the last{" "}
          {r.window} released outcomes. Lower Brier scores mean smaller squared
          probability errors.
        </p>
        <div className="grid pad">
          <Metric label="Model Brier">{num(r.brier.probability, 4)}</Metric>
          <Metric label="Baseline Brier">{num(r.brier.baseline, 4)}</Metric>
          <Metric label="Model ending equity">{money(last.Model)}</Metric>
          <Metric label="Baseline ending equity">{money(last.Baseline)}</Metric>
        </div>
        <p>
          Each starts at $10,000 and holds one generated asset from 16:00 to
          20:00 UTC when its forecast exceeds 50%. Otherwise it holds cash.
          Assumed fee {r.fee_bps} bp per side.
        </p>
        <Plot rows={r.rows} primary="Model" defaults={["Baseline"]} />
      </section>
      <Calibration bins={r.calibration} />
      <Timeline rows={r.rows} />
      <p style={{ overflowWrap: "anywhere" }}>
        {r.version} · seed {r.seed} · input SHA-256 {r.sha256}
      </p>
    </>
  );
}

export function Models() {
  const result = useData<Partial<Result>>("models");
  return result ? (
    <ModelReport result={result} />
  ) : (
    <p>Loading saved forecasts…</p>
  );
}
