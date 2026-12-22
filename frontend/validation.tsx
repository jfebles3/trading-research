import { CSSProperties, useId, useState } from "react";
import { Data, Metric, Pick, useData } from "./report";
import { Table } from "./shared";
import { num } from "./chart";
import {
  Fold,
  Listing,
  Run,
  Settings,
  SweepPoint,
  barSpan,
  efficiencyText,
  heatColor,
  heatGrid,
  heatInk,
  maxAbs,
  plateau,
  plateauEdges,
  scored,
  sharpeRange,
  sweepSharpe,
  timeline,
} from "./walkforward";

const foldName = (f: Fold) => "Fold " + (f.index + 1);
const settingsText = (s: Settings) =>
  Object.entries(s)
    .map(([k, v]) => k + " " + v)
    .join(", ");
const Empty = ({ title, children }: { title: string; children: string }) => (
  <section className="pad">
    <h3>{title}</h3>
    <p>{children}</p>
  </section>
);
// Visually hidden but readable by screen readers (no class for this exists, and app.css is not edited here).
const hidden: CSSProperties = {
  position: "absolute",
  width: 1,
  height: 1,
  overflow: "hidden",
  clip: "rect(0 0 0 0)",
  whiteSpace: "nowrap",
};
const Banner = () => (
  <div className="wfSynthetic" role="status">
    <b>Synthetic data. Not market evidence.</b> The numbers below come from
    generated prices and only show that the machinery works.
  </div>
);

function Heatmap({
  sweep,
  axes,
  chosen,
}: {
  sweep: SweepPoint[];
  axes: string[];
  chosen: Settings;
}) {
  const [pickX, setX] = useState(axes[0]),
    [pickY, setY] = useState(axes[1]),
    id = useId().replace(/:/g, "");
  if (!sweep.length || !axes.length)
    return <p className="pad">No sweep scores were saved for this view.</p>;
  const x = axes.includes(pickX) ? pickX : axes[0],
    y = axes.length > 1 && axes.includes(pickY) && pickY !== x ? pickY : axes.find((a) => a !== x);
  const g = heatGrid(sweep, axes, x, y, chosen),
    limit = maxAbs(sweep),
    ref = sweepSharpe(sweep, chosen),
    flat = plateau(g.cells, g.cx, g.cy, ref),
    tested = g.cells.flat().filter((v) => v != null).length;
  const [cw, ch, left, top] = [64, 38, y ? 62 : 8, 26],
    width = left + g.xs.length * cw + 8,
    height = top + g.ys.length * ch + 40;
  const px = (cx: number, cy: number) => [left + cx * cw, top + cy * ch];
  const plateauNote =
    ref == null
      ? "The chosen point has no Sharpe score, so there is no plateau."
      : ref <= 0
        ? `No plateau: the chosen Sharpe is ${num(ref)}, not above zero.`
        : g.cx < 0 || g.cy < 0
          ? "The chosen point is not in this sweep."
          : `Connected slice plateau (chart only; the skeptic's Settings sweep check counts all neighbours): ${flat.size} of ${tested} tested cells connect to the chosen point at 80% or more of its Sharpe (${num(ref)}).`;
  return (
    <div className="pad">
      <div className="tools">
        <small>Horizontal axis</small>
        <Pick
          label="Horizontal axis"
          items={axes}
          value={x}
          on={(a) => {
            setX(a);
            if (a === y) setY(x);
          }}
        />
        {y && (
          <>
            <small>Vertical axis</small>
            <Pick
              label="Vertical axis"
              items={axes}
              value={y}
              on={(a) => {
                setY(a);
                if (a === x) setX(y);
              }}
            />
          </>
        )}
      </div>
      {g.held.length > 0 && (
        <p>
          Slice: the other {g.held.length === 1 ? "axis is" : "axes are"} held
          at the chosen {g.held.length === 1 ? "value" : "values"} (
          {g.held.map(([k, v]) => k + " " + v).join(", ")}). Other values
          are not shown.
        </p>
      )}
      <div className="scroll">
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={`Sharpe by ${x}${y ? " and " + y : ""}. Chosen point ${settingsText(chosen)}. ${plateauNote}`}
          style={{ display: "block", maxWidth: "none" }}
        >
          <title>{`Sharpe by ${x}${y ? " and " + y : ""}`}</title>
          <defs>
            <pattern
              id={id + "h"}
              width="7"
              height="7"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect width="7" height="7" style={{ fill: "var(--base)" }} />
              <line x1="0" y1="0" x2="0" y2="7" strokeWidth="2" style={{ stroke: "var(--line)" }} />
            </pattern>
          </defs>
          {y && (
            <text x={4} y={14} style={{ fill: "var(--dim)", fontSize: 12 }}>
              {y} ↓
            </text>
          )}
          {g.ys.map((yv, r) =>
            g.xs.map((xv, c) => {
              const v = g.cells[r][c],
                [cx, cy] = px(c, r);
              return (
                <g key={r + "," + c}>
                  <title>{`${x} ${xv}${y ? ", " + y + " " + yv : ""}: ${v == null ? "not tested" : "Sharpe " + num(v)}`}</title>
                  <rect
                    x={cx + 1}
                    y={cy + 1}
                    width={cw - 2}
                    height={ch - 2}
                    fill={v == null ? `url(#${id}h)` : heatColor(v, limit)}
                  />
                  {v != null && (
                    <text
                      x={cx + cw / 2}
                      y={cy + ch / 2 + 4}
                      textAnchor="middle"
                      style={{ fill: heatInk(v, limit), fontSize: 12 }}
                    >
                      {num(v)}
                    </text>
                  )}
                </g>
              );
            }),
          )}
          {plateauEdges(flat).map(([x1, y1, x2, y2], i) => (
            <line
              key={i}
              x1={left + x1 * cw}
              y1={top + y1 * ch}
              x2={left + x2 * cw}
              y2={top + y2 * ch}
              strokeWidth="3"
              strokeLinecap="square"
              style={{ stroke: "var(--ice)" }}
            />
          ))}
          {g.cx >= 0 && g.cy >= 0 && (
            <rect
              x={px(g.cx, g.cy)[0] + 3}
              y={px(g.cx, g.cy)[1] + 3}
              width={cw - 6}
              height={ch - 6}
              fill="none"
              strokeWidth="2"
              style={{ stroke: "var(--fg)" }}
            >
              <title>Chosen point</title>
            </rect>
          )}
          {g.xs.map((xv, c) => (
            <text
              key={c}
              x={left + c * cw + cw / 2}
              y={top + g.ys.length * ch + 16}
              textAnchor="middle"
              style={{ fill: "var(--dim)", fontSize: 12 }}
            >
              {String(xv)}
            </text>
          ))}
          {y &&
            g.ys.map((yv, r) => (
              <text
                key={r}
                x={left - 8}
                y={top + r * ch + ch / 2 + 4}
                textAnchor="end"
                style={{ fill: "var(--dim)", fontSize: 12 }}
              >
                {String(yv)}
              </text>
            ))}
          <text
            x={left + (g.xs.length * cw) / 2}
            y={height - 6}
            textAnchor="middle"
            style={{ fill: "var(--dim)", fontSize: 12 }}
          >
            {x} →
          </text>
        </svg>
      </div>
      <p>{plateauNote}</p>
      <table style={hidden}>
        <caption>{`Sharpe by ${x}${y ? " and " + y : ""}`}</caption>
        <thead>
          <tr>
            <th scope="col">{y ? `${y} by ${x}` : x}</th>
            {g.xs.map((xv) => (
              <th scope="col" key={String(xv)}>
                {String(xv)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {g.ys.map((yv, r) => (
            <tr key={String(yv) + r}>
              <th scope="row">{y ? String(yv) : "Sharpe"}</th>
              {g.xs.map((xv, c) => (
                <td key={String(xv)}>
                  {g.cells[r][c] == null ? "not tested" : num(g.cells[r][c]!)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="wfLegend">
        <span>Sharpe</span>
        <small>{num(-limit)}</small>
        <i
          aria-hidden="true"
          style={{
            background: `linear-gradient(90deg, ${heatColor(-limit, limit)}, ${heatColor(0, limit)}, ${heatColor(limit, limit)})`,
          }}
        />
        <small>0</small>
        <small>{num(limit)}</small>
        <span className="wfChosen">Chosen point</span>
        <span className="wfPlateau">Connected slice plateau</span>
        <span className="wfHatch">Not tested</span>
      </div>
    </div>
  );
}

function Timeline({ folds }: { folds: Fold[] }) {
  const t = timeline(folds)!;
  return (
    <div className="scroll">
      <div className="wfTime" role="group" aria-label="Fold timeline">
        <div className="wfRow">
          <span />
          <div className="wfTrack wfAxis" aria-hidden="true">
            {t.ticks.map((k) => (
              <small key={k.label} style={{ left: k.pos + "%" }}>
                {k.label}
              </small>
            ))}
          </div>
        </div>
        {folds.map((f, i) => (
          <div
            className="wfRow"
            key={f.index}
            role="img"
            aria-label={`${foldName(f)}: train ${f.train_start} to ${f.train_end}, ${f.purge_start ? `purge ${f.purge_start} to ${f.purge_end}` : "no purge"}, test ${f.test_start} to ${f.test_end}`}
          >
            <span>{foldName(f)}</span>
            <div className="wfTrack">
              {t.rows[i].spans.map((s) => (
                <b
                  key={s.kind}
                  className={"wf" + s.kind}
                  title={`${s.kind} ${s.start} to ${s.end}`}
                  style={{ left: s.left + "%", width: s.width + "%" }}
                />
              ))}
            </div>
          </div>
        ))}
      </div>
      <div className="wfLegend">
        <span className="wftrainKey">Train</span>
        <span className="wfpurgeKey">Purge</span>
        <span className="wftestKey">Test</span>
        <small>
          {t.min} to {t.max}
        </small>
      </div>
    </div>
  );
}

function Pairs({ folds }: { folds: Fold[] }) {
  const { lo, hi } = sharpeRange(folds.flatMap((f) => [f.is_sharpe, f.oos_sharpe])),
    [group, bar, top, bottom, left] = [46, 16, 12, 30, 40],
    H = 170,
    width = left + folds.length * group + 8,
    yOf = (frac: number) => top + H * (1 - frac),
    at = (v: number) => yOf((v - lo) / (hi - lo));
  const Bar = ({ v, i, k, tone }: { v: number | null; i: number; k: number; tone: string }) => {
    const bx = left + i * group + 5 + k * (bar + 2);
    if (v == null)
      return (
        <text x={bx + bar / 2} y={yOf(barSpan(0, lo, hi).start) - 4} textAnchor="middle" style={{ fill: "var(--dim)", fontSize: 10 }}>
          n/a
        </text>
      );
    const s = barSpan(v, lo, hi);
    return (
      <rect x={bx} y={yOf(s.start + s.size)} width={bar} height={Math.max(H * s.size, 1)} style={{ fill: tone }}>
        <title>{`${foldName(folds[i])} ${k ? "out-of-sample" : "in-sample"} Sharpe ${num(v)}`}</title>
      </rect>
    );
  };
  return (
    <div className="scroll">
      <svg
        width={width}
        height={top + H + bottom}
        role="img"
        aria-label={`In-sample and out-of-sample Sharpe for ${folds.length} folds`}
        style={{ display: "block", maxWidth: "none" }}
      >
        <title>In-sample versus out-of-sample Sharpe by fold</title>
        {[...new Set([lo, 0, hi])].map((v) => (
          <g key={v}>
            <line x1={left - 4} x2={width} y1={at(v)} y2={at(v)} style={{ stroke: "var(--line)" }} />
            <text x={left - 8} y={at(v) + 4} textAnchor="end" style={{ fill: "var(--dim)", fontSize: 11 }}>
              {num(v)}
            </text>
          </g>
        ))}
        {folds.map((f, i) => (
          <g key={f.index}>
            <Bar v={f.is_sharpe} i={i} k={0} tone="var(--dim)" />
            <Bar v={f.oos_sharpe} i={i} k={1} tone="var(--ice)" />
            <text x={left + i * group + group / 2} y={top + H + 18} textAnchor="middle" style={{ fill: "var(--dim)", fontSize: 11 }}>
              {f.index + 1}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}

function Regimes({ run }: { run: Run }) {
  const { lo, hi } = sharpeRange(run.regimes.map((r) => r.oos_sharpe_mean));
  if (!run.regimes.length) return <p className="pad">No regime labels were saved.</p>;
  return (
    <div className="pad scroll">
      <div className="wfRegimes">
        {run.regimes.map((r) => {
          const s = r.oos_sharpe_mean == null ? null : barSpan(r.oos_sharpe_mean, lo, hi);
          return (
            <div
              className="wfRegime"
              key={r.regime}
              role="img"
              aria-label={`${r.regime}: mean out-of-sample Sharpe ${r.oos_sharpe_mean == null ? "not available" : num(r.oos_sharpe_mean)} over ${r.folds} folds`}
            >
              <span>{r.regime}</span>
              <div className="wfTrack">
                {s && <b className="wftest" style={{ left: s.start * 100 + "%", width: Math.max(s.size * 100, 0.5) + "%" }} />}
                <u style={{ left: barSpan(0, lo, hi).start * 100 + "%" }} />
              </div>
              <small>
                {r.oos_sharpe_mean == null ? "n/a" : num(r.oos_sharpe_mean)} · {r.folds} fold{r.folds === 1 ? "" : "s"} · {r.sessions} sessions
              </small>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function RunView({ id }: { id: string }) {
  const run = useData<Run>("walkforward-run", { id }),
    [pick, setPick] = useState(0);
  if (!run) return <section className="pad">Loading saved run…</section>;
  const folds = run.folds,
    cur = folds[Math.min(pick, folds.length - 1)];
  const names = folds.map((f) => `${foldName(f)} · tests ${f.test_start} to ${f.test_end}`);
  const rows: Data[] = folds.map((f) => ({
    fold: f.index + 1,
    test: f.test_start + " to " + f.test_end,
    regime: f.regime,
    ...f.chosen,
    "IS Sharpe": f.is_sharpe,
    "OOS Sharpe": f.oos_sharpe,
    "OOS benchmark": f.oos_benchmark_sharpe,
    trades: f.trades,
  }));
  return (
    <>
      {run.synthetic && <Banner />}
      <section>
        <div className="bar">
          <h3>{run.label || run.strategy}</h3>
          <small>{run.created_utc.slice(0, 16).replace("T", " ")} UTC</small>
        </div>
        <div className="grid pad">
          <Metric label="Strategy">{run.strategy}</Metric>
          <Metric label="Universe">{run.group}</Metric>
          <Metric label="Folds">{folds.length}</Metric>
          <Metric label="Scheme" hint="Rolling windows slide; expanding windows grow.">
            {run.scheme}
          </Metric>
          <Metric label="Windows (sessions)">
            {Object.entries(run.window).map(([k, v]) => k + " " + v).join(" · ")}
          </Metric>
          <Metric label="Costs">{Object.entries(run.costs).map(([k, v]) => k + " " + v).join(" · ")}</Metric>
        </div>
        <p className="pad">Protected data starts {run.protected_from}. Folds never touch it.</p>
      </section>
      {!folds.length ? (
        <Empty title="No folds">
          This run saved no folds. The history was probably too short for the window sizes above.
        </Empty>
      ) : (
        <>
          {folds.length === 1 && (
            <div className="wfNote" role="status">
              Only one fold. Efficiency and regime results rest on a single test window and say little about stability.
            </div>
          )}
          <section>
            <div className="bar">
              <h3>Fold timeline</h3>
            </div>
            <Timeline folds={folds} />
          </section>
          <section>
            <div className="bar">
              <h3>In-sample versus out-of-sample Sharpe</h3>
              <Metric label="Walk-forward efficiency">{run.efficiency == null ? "n/a" : num(run.efficiency)}</Metric>
            </div>
            <p className="pad">{efficiencyText(run.efficiency, folds.length, run.efficiency_folds)}</p>
            {scored(folds) ? (
              <>
                <Pairs folds={folds} />
                <div className="wfLegend">
                  <span className="wfinKey">In-sample</span>
                  <span className="wftestKey">Out-of-sample</span>
                </div>
              </>
            ) : (
              <p className="pad">
                No fold produced a Sharpe ratio. The returns were too short or flat to score, so there is nothing to compare.
              </p>
            )}
          </section>
          <section>
            <div className="bar">
              <h3>Parameter sensitivity</h3>
              <Pick label="Fold" items={names} value={names[Math.min(pick, names.length - 1)]} on={(s) => setPick(names.indexOf(s))} />
            </div>
            <p className="pad">
              In-sample Sharpe of each tried setting in this fold ({cur.regime}). The chosen setting is the one that won training.
            </p>
            <Heatmap key={run.id + pick} sweep={cur.sweep ?? []} axes={run.axes} chosen={cur.chosen} />
          </section>
          <section>
            <div className="bar">
              <h3>Chosen parameters per fold</h3>
            </div>
            <Table data={rows} />
          </section>
          <section>
            <div className="bar">
              <h3>Results by market regime</h3>
              <small>Mean out-of-sample Sharpe</small>
            </div>
            <Regimes run={run} />
          </section>
        </>
      )}
    </>
  );
}

function SweepView({ item }: { item: Listing["sweeps"][number] }) {
  const sweep = item.sweep ?? [],
    chosen = sweep[0]?.settings ?? {},
    axes = item.axes?.length ? item.axes : Object.keys(chosen);
  return (
    <section>
      <div className="bar">
        <h3>
          {item.name} · skeptic sweep
        </h3>
        <small>
          {item.time} · {item.verdict}
        </small>
      </div>
      <div className="grid pad">
        <Metric label="Chosen Sharpe" hint="Training-window Sharpe of the chosen settings.">
          {item.chosen_sharpe == null ? "n/a" : num(item.chosen_sharpe)}
        </Metric>
        <Metric label="Settings tried">{sweep.length}</Metric>
        <Metric label="Chosen">{settingsText(chosen) || "n/a"}</Metric>
      </div>
      <Heatmap key={item.time + item.name} sweep={sweep} axes={axes} chosen={chosen} />
    </section>
  );
}

export function WalkForward() {
  const list = useData<Listing>("walkforward-runs"),
    [sel, pick] = useState("");
  if (!list) return <section className="pad">Loading saved runs…</section>;
  const runs = list.runs ?? [],
    sweeps = list.sweeps ?? [],
    keys = [...runs.map((r) => "run:" + r.id), ...sweeps.map((_, i) => "sweep:" + i)],
    cur = keys.includes(sel) ? sel : keys[0],
    button = (key: string, title: string, note: string, synthetic = false) => (
      <button key={key} type="button" aria-pressed={cur === key} onClick={() => pick(key)}>
        <span>{title}</span>
        <small>{note}</small>
        {synthetic && <b className="wfTag">Synthetic</b>}
      </button>
    );
  return (
    <>
      <section>
        <div className="bar">
          <h3>Walk-forward validation</h3>
          <small>Saved results only. Nothing here runs a test.</small>
        </div>
        {!keys.length ? (
          <div className="pad">
            <p>
              No saved walk-forward runs or skeptic sweeps yet. Run <code>python -m trading_research.backtest.walkforward --synthetic</code> to
              save a synthetic demo run. Synthetic results are marked and are not market evidence.
            </p>
          </div>
        ) : (
          <div className="wfPicker scroll" role="group" aria-label="Saved runs">
            {runs.map((r) =>
              button(
                "run:" + r.id,
                r.label || r.strategy,
                `${r.strategy} · ${r.scheme} · ${r.folds} fold${r.folds === 1 ? "" : "s"} · efficiency ${r.efficiency == null ? "n/a" : num(r.efficiency)} · ${r.created_utc.slice(0, 10)}`,
                r.synthetic,
              ),
            )}
            {sweeps.map((s, i) =>
              button("sweep:" + i, s.name + " skeptic sweep", `${s.time.slice(0, 10)} · ${s.verdict} · ${s.sweep?.length ?? 0} settings`),
            )}
          </div>
        )}
        {(list.corrupt ?? 0) > 0 && (
          <p className="pad" role="status">
            {list.corrupt} saved walk-forward file{list.corrupt === 1 ? " was" : "s were"} unreadable and skipped.
          </p>
        )}
        {list.missing_sweeps > 0 && (
          <p className="pad">
            {list.missing_sweeps} older skeptic check{list.missing_sweeps === 1 ? " has" : "s have"} no saved sweep scores
            and cannot be drawn. New checks save them. Rerunning an old check reuses its held-out years, so do not
            rerun one only to draw this chart.
          </p>
        )}
        {keys.length > 0 && !runs.length && (
          <p className="pad">
            No walk-forward runs yet. Run <code>python -m trading_research.backtest.walkforward --synthetic</code> to save a synthetic demo.
          </p>
        )}
      </section>
      {cur?.startsWith("run:") && <RunView key={cur} id={cur.slice(4)} />}
      {cur?.startsWith("sweep:") && <SweepView key={cur} item={sweeps[+cur.slice(6)]} />}
    </>
  );
}
