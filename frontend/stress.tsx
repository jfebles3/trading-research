import { useState } from "react";
import { Metric, useData } from "./report";
import { Table } from "./shared";
import {
  Listing,
  Run,
  Scenario,
  assumptionGroups,
  declutter,
  fanGeometry,
  histogram,
  linePath,
  logPositions,
  niceTicks,
  percent,
  sampleNote,
  scaler,
  scenarioRows,
} from "./montecarlo";

const CLI = "python -m trading_research.backtest.montecarlo --synthetic";
const money = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 0 });
const ink = { fill: "var(--dim)", fontSize: 12 } as const;
const svgStyle = { display: "block", maxWidth: "none" } as const;
// One colour meaning per chart family: ice is simulated or base, amber is a tail or stress reading,
// and the foreground colour is the observed history, so observed never reads as a percentile.
const AMBER = "#d9a441";
const OBSERVED = "var(--fg)";

function Key({ kind, children }: { kind: "band" | "median" | "observed" | "base" | "stress"; children: string }) {
  const color = kind === "observed" ? OBSERVED : kind === "stress" ? AMBER : "var(--ice)";
  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <svg width="22" height="10" aria-hidden="true">
        {kind === "band" ? (
          <rect width="22" height="10" style={{ fill: color, fillOpacity: 0.2 }} />
        ) : kind === "base" || kind === "stress" ? (
          <rect y="2" width="22" height="6" style={{ fill: color, fillOpacity: 0.45 }} />
        ) : (
          <line x1="0" x2="22" y1="5" y2="5" strokeWidth="2" strokeDasharray={kind === "observed" ? "6 3" : undefined} style={{ stroke: color }} />
        )}
      </svg>
      {children}
    </div>
  );
}

const Banner = () => (
  <div className="wfSynthetic" role="status">
    <b>Synthetic data. Not market evidence.</b> These paths come from generated returns and only show that the machinery
    works.
  </div>
);

function FanChart({ run }: { run: Run }) {
  const box = { width: 760, height: 340, left: 70, right: 84, top: 14, bottom: 46 },
    g = fanGeometry(run.fan, run.observed, box),
    last = run.fan[run.fan.length - 1],
    seen = run.observed?.[run.observed.length - 1];
  const ends = [
    { key: "95th", v: last.p95, color: "var(--ice)" },
    { key: "median", v: last.p50, color: "var(--ice)" },
    { key: "5th", v: last.p5, color: "var(--ice)" },
    ...(seen ? [{ key: "observed", v: seen.equity, color: OBSERVED }] : []),
  ];
  const ys = declutter(ends.map((e) => g.sy(e.v) + 4), 14);
  return (
    <div className="scroll">
      <svg
        width={box.width}
        height={box.height}
        role="img"
        aria-label={`Equity over ${last.step} simulated sessions from ${money(run.starting_cash)}. At the end the median is ${money(last.p50)}, the 5th percentile ${money(last.p5)} and the 95th percentile ${money(last.p95)}.${seen ? ` The observed in-sample history ended at ${money(seen.equity)}.` : " No observed path was saved."}`}
        style={svgStyle}
      >
        <title>Equity fan: 5th to 95th percentile band and median over simulated sessions</title>
        {g.y.ticks.map((v) => (
          <g key={v}>
            <line x1={box.left} x2={box.width - box.right} y1={g.sy(v)} y2={g.sy(v)} style={{ stroke: "var(--line)" }} />
            <text x={box.left - 8} y={g.sy(v) + 4} textAnchor="end" style={ink}>
              {money(v)}
            </text>
          </g>
        ))}
        {g.xTicks.map((t) => (
          <text key={t} x={g.sx(t)} y={box.height - box.bottom + 18} textAnchor="middle" style={ink}>
            {t}
          </text>
        ))}
        <line
          x1={box.left}
          x2={box.width - box.right}
          y1={g.sy(run.starting_cash)}
          y2={g.sy(run.starting_cash)}
          strokeDasharray="2 4"
          style={{ stroke: "var(--dim)" }}
        >
          <title>{`Starting cash ${money(run.starting_cash)}`}</title>
        </line>
        <path d={g.band} style={{ fill: "var(--ice)", fillOpacity: 0.2 }}>
          <title>5th to 95th percentile of simulated equity</title>
        </path>
        <path d={g.median} fill="none" strokeWidth="2" style={{ stroke: "var(--ice)" }}>
          <title>Median simulated equity</title>
        </path>
        {g.observed && (
          <path d={g.observed} fill="none" strokeWidth="2" strokeDasharray="6 3" style={{ stroke: OBSERVED }}>
            <title>Observed in-sample history over the same number of sessions</title>
          </path>
        )}
        {ends.map((e, i) => (
          <text key={e.key} x={box.width - box.right + 8} y={ys[i]} style={{ fill: e.color, fontSize: 12 }}>
            {e.key}
          </text>
        ))}
        <text x={box.left + (box.width - box.left - box.right) / 2} y={box.height - 6} textAnchor="middle" style={ink}>
          Session step (simulated, not calendar time) →
        </text>
        <text x={14} y={box.top + (box.height - box.top - box.bottom) / 2} textAnchor="middle" style={ink} transform={`rotate(-90 14 ${box.top + (box.height - box.top - box.bottom) / 2})`}>
          Equity
        </text>
      </svg>
    </div>
  );
}

function DrawdownChart({ run }: { run: Run }) {
  const d = run.drawdowns,
    h = histogram(d.bins, [["p50", d.p50], ["p95", d.p95]]),
    [W, H, left, top, bottom, right] = [640, 240, 52, 22, 44, 14],
    inner = W - left - right,
    plot = H - top - bottom,
    ticks = niceTicks(h.lo, h.hi, 5).ticks.filter((t) => t >= h.lo && t <= h.hi);
  return (
    <div className="scroll">
      <svg
        width={W}
        height={H}
        role="img"
        aria-label={`Maximum drawdown across ${h.total} paths. Median ${d.p50.toFixed(1)} percent, 95th percentile ${d.p95.toFixed(1)} percent, worst ${d.worst.toFixed(1)} percent.`}
        style={svgStyle}
      >
        <title>Distribution of each path's worst peak-to-trough fall</title>
        <line x1={left} x2={W - right} y1={top + plot} y2={top + plot} style={{ stroke: "var(--line)" }} />
        {h.bars.map((b) => (
          <rect
            key={b.lo}
            x={left + b.left * inner + 1}
            y={top + plot * (1 - b.height)}
            width={Math.max(b.width * inner - 2, 1)}
            height={plot * b.height}
            style={{ fill: "var(--dim)" }}
          >
            <title>{`Drawdown ${b.lo.toFixed(1)}% to ${b.hi.toFixed(1)}%: ${b.count} of ${h.total} paths`}</title>
          </rect>
        ))}
        {h.marks.map((m, i) => (
          <g key={m.label}>
            <line x1={left + m.pos * inner} x2={left + m.pos * inner} y1={top - 6} y2={top + plot} strokeWidth="2" style={{ stroke: i ? AMBER : "var(--ice)" }}>
              <title>{`${m.label}: ${m.value.toFixed(1)}%`}</title>
            </line>
            <text x={left + m.pos * inner + (m.pos > 0.9 ? -4 : 4)} y={top + 6 + i * 14} textAnchor={m.pos > 0.9 ? "end" : "start"} style={{ fill: i ? AMBER : "var(--ice)", fontSize: 12 }}>
              {m.label} {m.value.toFixed(1)}%
            </text>
          </g>
        ))}
        {ticks.map((t) => (
          <text key={t} x={left + ((t - h.lo) / (h.hi - h.lo || 1)) * inner} y={top + plot + 16} textAnchor="middle" style={ink}>
            {t}
          </text>
        ))}
        <text x={left + inner / 2} y={H - 6} textAnchor="middle" style={ink}>
          Worst drawdown of a path (%) →
        </text>
        <text x={left - 8} y={top + 4} textAnchor="end" style={ink}>
          {h.max}
        </text>
        <text x={left - 8} y={top + plot} textAnchor="end" style={ink}>
          0
        </text>
        <text x={12} y={top + plot / 2} textAnchor="middle" style={ink} transform={`rotate(-90 12 ${top + plot / 2})`}>
          Paths
        </text>
      </svg>
    </div>
  );
}

function ScenarioChart({ scenarios }: { scenarios: Scenario[] }) {
  const { axis } = scenarioRows(scenarios),
    [W, row, left, right, top] = [700, 38, 140, 20, 10],
    H = top + scenarios.length * row + 44,
    sx = scaler(axis.lo, axis.hi, left, W - right);
  return (
    <div className="scroll">
      <svg
        width={W}
        height={H}
        role="img"
        aria-label={`Return range by scenario, 5th to 95th percentile with the median marked. ${scenarios.map((s) => `${s.name}: ${percent(s.p5_return)} to ${percent(s.p95_return)}, median ${percent(s.p50_return)}`).join(". ")}.`}
        style={svgStyle}
      >
        <title>Return range by scenario</title>
        {axis.ticks.map((t) => (
          <g key={t}>
            <line x1={sx(t)} x2={sx(t)} y1={top} y2={H - 34} style={{ stroke: t === 0 ? "var(--dim)" : "var(--line)" }} />
            <text x={sx(t)} y={H - 18} textAnchor="middle" style={ink}>
              {t}%
            </text>
          </g>
        ))}
        {scenarios.map((s, i) => {
          const y = top + i * row + row / 2,
            color = i ? AMBER : "var(--ice)";
          return (
            <g key={s.name}>
              <text x={left - 10} y={y + 4} textAnchor="end" style={{ fill: "var(--fg)", fontSize: 13 }}>
                {s.name}
              </text>
              <line x1={sx(s.p5_return)} x2={sx(s.p95_return)} y1={y} y2={y} strokeWidth="6" strokeLinecap="butt" style={{ stroke: color, strokeOpacity: 0.45 }}>
                <title>{`${s.name}: 5th ${percent(s.p5_return)} to 95th ${percent(s.p95_return)}`}</title>
              </line>
              <circle cx={sx(s.p50_return)} cy={y} r="5" style={{ fill: color }}>
                <title>{`${s.name} median ${percent(s.p50_return)}`}</title>
              </circle>
              <text x={sx(s.p5_return) - 6} y={y - 8} textAnchor="end" style={{ fill: "var(--dim)", fontSize: 11 }}>
                {s.p5_return.toFixed(1)}
              </text>
              <text x={sx(s.p95_return) + 6} y={y - 8} style={{ fill: "var(--dim)", fontSize: 11 }}>
                {s.p95_return.toFixed(1)}
              </text>
            </g>
          );
        })}
        <text x={left + (W - left - right) / 2} y={H - 2} textAnchor="middle" style={ink}>
          Return over the horizon →
        </text>
      </svg>
    </div>
  );
}

function SensitivityChart({ rows, chosen, se }: { rows: Run["block_sensitivity"]; chosen: number; se: number | null }) {
  const series = [
      { key: "95th", color: "var(--green)", dash: undefined, v: rows.map((r) => r.p95_return) },
      { key: "median", color: "var(--ice)", dash: undefined, v: rows.map((r) => r.p50_return) },
      { key: "5th", color: "var(--red)", dash: "6 3", v: rows.map((r) => r.p5_return) },
    ],
    [W, H, left, right, top, bottom] = [640, 280, 56, 70, 14, 46],
    at = Math.max(0, rows.findIndex((r) => r.block === chosen)),
    spread = se ?? 0,
    y = niceTicks(
      Math.min(...series.flatMap((s) => s.v), rows[at].p5_return - spread),
      Math.max(...series.flatMap((s) => s.v)),
      5,
    ),
    sy = scaler(y.lo, y.hi, H - bottom, top),
    xs = logPositions(rows.map((r) => r.block), left + 8, W - right),
    sx = (i: number) => xs[i],
    ends = declutter(series.map((s) => sy(s.v[s.v.length - 1]) + 4), 14);
  return (
    <div className="scroll">
      <svg
        width={W}
        height={H}
        role="img"
        aria-label={`Return percentiles by mean block length (${rows.map((r) => r.block).join(", ")} sessions). ${series.map((s) => `${s.key}: ${s.v.map((v) => percent(v)).join(", ")}`).join(". ")}.`}
        style={svgStyle}
      >
        <title>Return percentiles by mean block length</title>
        {y.ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={W - right} y1={sy(t)} y2={sy(t)} style={{ stroke: t === 0 ? "var(--dim)" : "var(--line)" }} />
            <text x={left - 8} y={sy(t) + 4} textAnchor="end" style={ink}>
              {t}%
            </text>
          </g>
        ))}
        {series.map((s, k) => (
          <g key={s.key}>
            <path d={linePath(s.v.map((v, i) => [sx(i), sy(v)]))} fill="none" strokeWidth="2" strokeDasharray={s.dash} style={{ stroke: s.color }}>
              <title>{`${s.key} percentile return`}</title>
            </path>
            {s.v.map((v, i) => (
              <circle key={i} cx={sx(i)} cy={sy(v)} r="3" style={{ fill: s.color }}>
                <title>{`${s.key}, block ${rows[i].block}: ${percent(v)}`}</title>
              </circle>
            ))}
            <text x={W - right + 8} y={ends[k]} style={{ fill: s.color, fontSize: 12 }}>
              {s.key}
            </text>
          </g>
        ))}
        {se != null && (
          <g>
            <line x1={sx(at)} x2={sx(at)} y1={sy(rows[at].p5_return - se)} y2={sy(rows[at].p5_return + se)} strokeWidth="2" style={{ stroke: "var(--red)" }}>
              <title>{`5th percentile at block ${chosen}: plus or minus ${se.toFixed(1)} points (standard error)`}</title>
            </line>
            {[-se, se].map((d) => (
              <line key={d} x1={sx(at) - 5} x2={sx(at) + 5} y1={sy(rows[at].p5_return + d)} y2={sy(rows[at].p5_return + d)} strokeWidth="2" style={{ stroke: "var(--red)" }} />
            ))}
          </g>
        )}
        {rows.map((r, i) => (
          <text key={r.block} x={sx(i)} y={H - bottom + 18} textAnchor="middle" style={{ ...ink, fontWeight: r.block === chosen ? 700 : 400 }}>
            {r.block}
          </text>
        ))}
        <text x={left + (W - left - right) / 2} y={H - 6} textAnchor="middle" style={ink}>
          Mean block length (sessions, log scale, bold = this run) →
        </text>
      </svg>
    </div>
  );
}

function RunView({ id }: { id: string }) {
  const run = useData<Run>("montecarlo-run", { id });
  if (!run) return <section className="pad">Loading saved run…</section>;
  const { observed, assumed } = assumptionGroups(run.assumptions),
    { rows } = scenarioRows(run.scenarios),
    steps = [0, 0.25, 0.5, 0.75, 1].map((f) => run.fan[Math.round(f * (run.fan.length - 1))]),
    seen = (step: number) => run.observed?.find((p) => p.step === step)?.equity;
  return (
    <>
      {run.synthetic && <Banner />}
      <section>
        <div className="bar">
          <h3>{run.label}</h3>
          <small>{run.created_utc.slice(0, 16).replace("T", " ")} UTC</small>
        </div>
        <div className="grid pad">
          <Metric label="Source">{run.source.kind === "run" ? "Saved backtest" : "Generated"}</Metric>
          <Metric label="Paths">{run.paths}</Metric>
          <Metric label="Mean block" hint="Average length of the history blocks that are stitched together.">
            {run.block} sessions
          </Metric>
          <Metric label="Horizon">{run.horizon} sessions</Metric>
          <Metric label="Starting cash">{money(run.starting_cash)}</Metric>
          <Metric label="Seed">{run.seed}</Metric>
        </div>
        <p className="pad">{sampleNote(run)}</p>
      </section>
      <section>
        <div className="bar">
          <h3>Equity fan</h3>
          <small>Simulated, not a forecast</small>
        </div>
        <FanChart run={run} />
        <div className="wfLegend">
          <Key kind="band">5th to 95th percentile band</Key>
          <Key kind="median">Median</Key>
          <Key kind="observed">Observed history (in-sample)</Key>
        </div>
        <p className="pad">
          Band and median are percentiles taken separately at each step, not whole paths: a single path can leave the band
          and return. {run.observed_note ?? "The observed path is never part of the percentiles."}
        </p>
        <Table
          data={steps.map((p) => ({
            step: p.step,
            "5th": money(p.p5),
            median: money(p.p50),
            "95th": money(p.p95),
            "observed (in-sample)": seen(p.step) == null ? "n/a" : money(seen(p.step)!),
          }))}
        />
        {!run.observed && (
          <p className="pad">No observed path: the history is shorter than the {run.horizon}-session horizon.</p>
        )}
      </section>
      <section>
        <div className="bar">
          <h3>Drawdown distribution</h3>
          <small>Worst peak-to-trough fall on each path</small>
        </div>
        <div className="grid pad">
          <Metric label="Median">{run.drawdowns.p50.toFixed(1)}%</Metric>
          <Metric label="95th percentile">{run.drawdowns.p95.toFixed(1)}%</Metric>
          <Metric label="Worst path">{run.drawdowns.worst.toFixed(1)}%</Metric>
        </div>
        <DrawdownChart run={run} />
        <p className="pad">
          One path in twenty fell at least {run.drawdowns.p95.toFixed(1)}% from a peak before the horizon ended.
        </p>
      </section>
      <section>
        <div className="bar">
          <h3>Stress scenarios</h3>
          <small>Same paths, extra cost per scenario</small>
        </div>
        <ScenarioChart scenarios={run.scenarios} />
        <div className="wfLegend">
          <Key kind="base">Base</Key>
          <Key kind="stress">Stress scenario</Key>
          <small>Bar spans 5th to 95th percentile. Dot is the median.</small>
        </div>
        <Table
          data={rows.map((s) => ({
            scenario: s.name,
            "5th return": percent(s.p5_return),
            "median return": percent(s.p50_return),
            "95th return": percent(s.p95_return),
            "95th drawdown": s.p95_drawdown.toFixed(1) + "%",
            "median vs base": s.name === "Base" ? "—" : percent(s.median_vs_base),
          }))}
        />
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>scenario</th>
                <th>what it does</th>
                <th>numeric assumptions</th>
              </tr>
            </thead>
            <tbody>
              {run.scenarios.map((s) => (
                <tr key={s.name}>
                  <td>{s.name}</td>
                  <td style={{ whiteSpace: "normal", textAlign: "left", minWidth: 240 }}>{s.description}</td>
                  <td style={{ whiteSpace: "normal", textAlign: "left", minWidth: 240 }}>
                    {Object.entries(s.assumptions).map(([k, v]) => k.replaceAll("_", " ") + " " + v).join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <div className="bar">
          <h3>Block-length sensitivity</h3>
          <small>Base scenario</small>
        </div>
        <p className="pad">
          Longer blocks keep more of history's streaks. If the range moves a lot between lengths, the result depends on
          that choice. The bar on this run's 5th percentile point is its standard error
          {run.uncertainty.p5_return_se == null ? " (not saved)" : ": ±" + run.uncertainty.p5_return_se.toFixed(1) + " pts"}.
          Differences between lengths smaller than that bar are not meaningful.
        </p>
        <SensitivityChart rows={run.block_sensitivity} chosen={run.block} se={run.uncertainty.p5_return_se} />
        <Table
          data={run.block_sensitivity.map((r) => ({
            "mean block": r.block,
            "5th return": percent(r.p5_return),
            "median return": percent(r.p50_return),
            "95th return": percent(r.p95_return),
            "95th drawdown": r.p95_drawdown.toFixed(1) + "%",
          }))}
        />
      </section>
      <section>
        <div className="bar">
          <h3>Assumptions and uncertainty</h3>
        </div>
        <div className="grid pad">
          <Metric label="Sample size">{run.source.observations} sessions</Metric>
          <Metric label="Std. error of 5th percentile" hint={run.uncertainty.note}>
            {run.uncertainty.p5_return_se == null ? "n/a" : "±" + run.uncertainty.p5_return_se.toFixed(1) + " pts"}
          </Metric>
        </div>
        <p className="pad">{run.uncertainty.note}</p>
        <div className="pad">
          <h4>Observed in the data</h4>
        </div>
        <Table data={observed.map((a) => ({ item: a.name, value: a.value }))} />
        <div className="pad">
          <h4>Assumed by this test</h4>
        </div>
        <Table data={assumed.map((a) => ({ item: a.name, value: a.value }))} />
      </section>
    </>
  );
}

export function StressTests() {
  const list = useData<Listing>("montecarlo-runs"),
    [sel, pick] = useState("");
  if (!list) return <section className="pad">Loading saved runs…</section>;
  const runs = list.runs,
    cur = runs.some((r) => r.id === sel) ? sel : runs[0]?.id;
  return (
    <>
      <section>
        <div className="bar">
          <h3>Monte Carlo and stress tests</h3>
          <small>Saved results only. Nothing here runs a test.</small>
        </div>
        {!runs.length ? (
          <div className="pad">
            <p>
              No saved stress tests yet. Run <code>{CLI}</code> to save a synthetic demo. Synthetic results are marked and are
              not market evidence.
            </p>
          </div>
        ) : (
          <div className="wfPicker scroll" role="group" aria-label="Saved runs">
            {runs.map((r) => (
              <button key={r.id} type="button" aria-pressed={cur === r.id} onClick={() => pick(r.id)}>
                <span>{r.label}</span>
                <small>
                  {r.paths} paths · block {r.block} · {r.horizon} sessions · {r.created_utc.slice(0, 10)}
                </small>
                {r.synthetic && <b className="wfTag">Synthetic</b>}
              </button>
            ))}
          </div>
        )}
        {!!list.corrupt && (
          <p className="pad" role="status">
            {list.corrupt} saved file{list.corrupt > 1 ? "s" : ""} could not be read and {list.corrupt > 1 ? "are" : "is"} skipped.
          </p>
        )}
        {runs.length > 0 && !runs.some((r) => !r.synthetic) && (
          <p className="pad">
            Only synthetic runs are saved. A real run needs a saved backtest folder. Run <code>python -m trading_research.backtest.montecarlo FOLDER</code>
          </p>
        )}
      </section>
      {cur && <RunView key={cur} id={cur} />}
    </>
  );
}
