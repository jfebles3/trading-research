import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, createChart, LineSeries, LineStyle, UTCTimestamp } from "lightweight-charts";
import { Download } from "lucide-react";
import { Metric, download, useData } from "./report";
import { Table } from "./shared";
import { linePath, niceTicks, scaler } from "./montecarlo";
import {
  Classified,
  Costs,
  Json,
  Point,
  SYNTHETIC_TEXT,
  calendarWeeks,
  isoText,
  isoZ,
  pairedCloses,
  qualityJson,
  qualityModel,
  utcText,
} from "./gold";

export const FEED_CLI = "python -m trading_research.xauusd.feed synthetic";
export const DEMO_CLI = "python -m trading_research.xauusd --demo --out logs/gold-demo";
const ink = { fill: "var(--dim)", fontSize: 12 } as const;
const svgStyle = { display: "block", maxWidth: "none" } as const;
const AMBER = "#d9a441";
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export type DatasetRow = {
  id: string; kind: string; provider: string; version: string; current: boolean; synthetic: boolean;
  imported_at?: string; coverage?: { start: string; end: string; candles: number }; error?: string;
  quality?: Json; price_construction?: string; data_sha256?: string;
};
export type Listing = { datasets: DatasetRow[]; real: number; assumed: Costs };

export const Banner = ({ what }: { what: string }) => (
  <div className="wfSynthetic" role="status">
    <b>{SYNTHETIC_TEXT}</b> {what} Invented prices that only show the machinery works.
  </div>
);

export function NoRealData({ listing }: { listing: Listing }) {
  if (listing.real) return null;
  return (
    <div className="wfNote" role="status">
      <b>Genuine gold data is not yet qualified.</b> No real XAU/USD dataset has been imported. A real import needs
      provider files you hold a licence to store and use for research (the manifest keeps that licence marked
      UNVERIFIED until you confirm it) and, for provider downloads, credentials you keep outside this app. Nothing on
      this desk fetches data. Everything below that is marked synthetic is a mechanics check, not evidence.
    </div>
  );
}

export function NoDatasets() {
  return (
    <section className="pad">
      <h2>No gold datasets yet</h2>
      <p>
        Build the synthetic fixture with <code>{FEED_CLI}</code>. To see saved development results run the gold demo
        with <code>{DEMO_CLI}</code>. Both are offline and marked synthetic.
      </p>
    </section>
  );
}

function SpreadChart({ points, assumed }: { points: Point[]; assumed: number }) {
  const [W, H, left, right, top, bottom] = [760, 280, 56, 16, 14, 50],
    lo = points[0].time,
    hi = points[points.length - 1].time,
    y = niceTicks(0, Math.max(assumed, ...points.map((p) => p.max)), 5),
    sx = scaler(lo, hi, left, W - right),
    sy = scaler(y.lo, y.hi, H - bottom, top),
    steps = points.slice(1).map((p, i) => p.time - points[i].time).sort((a, b) => a - b),
    typical = steps[Math.floor(steps.length / 2)] ?? 3600,
    line = (key: "mean" | "max") =>
      linePath(
        points.flatMap((p, i) => {
          const pt: [number, number | null] = [sx(p.time), sy(p[key])];
          return i && p.time - points[i - 1].time > typical * 3 ? [[sx(p.time), null] as [number, null], pt] : [pt];
        }),
      ),
    xs = [0, 0.25, 0.5, 0.75, 1].map((f) => lo + f * (hi - lo));
  return (
    <div className="scroll">
      <svg
        width={W}
        height={H}
        role="img"
        aria-label={`Observed spread in USD per ounce over time, UTC. The mean runs from ${Math.min(...points.map((p) => p.mean)).toFixed(2)} to ${Math.max(...points.map((p) => p.mean)).toFixed(2)}. The engine assumes ${assumed.toFixed(2)}.`}
        style={svgStyle}
      >
        <title>Observed spread over time against the assumed spread</title>
        {y.ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={W - right} y1={sy(t)} y2={sy(t)} style={{ stroke: "var(--line)" }} />
            <text x={left - 8} y={sy(t) + 4} textAnchor="end" style={ink}>
              {t.toFixed(2)}
            </text>
          </g>
        ))}
        {xs.map((t) => (
          <text key={t} x={sx(t)} y={H - bottom + 18} textAnchor="middle" style={ink}>
            {isoZ(t).slice(5, 16).replace("T", " ")}
          </text>
        ))}
        <path d={line("max")} fill="none" strokeDasharray="2 3" style={{ stroke: "var(--dim)" }}>
          <title>Widest observed spread in each bucket</title>
        </path>
        <path d={line("mean")} fill="none" strokeWidth="2" style={{ stroke: "var(--ice)" }}>
          <title>Tick-weighted mean spread</title>
        </path>
        <line x1={left} x2={W - right} y1={sy(assumed)} y2={sy(assumed)} strokeWidth="2" strokeDasharray="6 3" style={{ stroke: AMBER }}>
          <title>{`Assumed full spread ${assumed.toFixed(2)} USD per ounce (engine default)`}</title>
        </line>
        <text x={W - right - 4} y={sy(assumed) - 5} textAnchor="end" style={{ fill: AMBER, fontSize: 12 }}>
          assumed {assumed.toFixed(2)}
        </text>
        <text x={left + (W - left - right) / 2} y={H - 6} textAnchor="middle" style={ink}>
          Hour start (UTC) →
        </text>
        <text x={14} y={top + (H - top - bottom) / 2} textAnchor="middle" style={ink} transform={`rotate(-90 14 ${top + (H - top - bottom) / 2})`}>
          USD per ounce
        </text>
      </svg>
    </div>
  );
}

function Heatmap({ cells }: { cells: ReturnType<typeof qualityModel>["heatmap"] }) {
  const [cw, ch, left, top] = [28, 24, 44, 20],
    most = Math.max(1, ...cells.map((c) => c.present));
  return (
    <div className="scroll">
      <svg
        width={left + 24 * cw + 8}
        height={top + 7 * ch + 28}
        role="img"
        aria-label="Candle count for each weekday and UTC hour. Brighter cells hold more candles. Amber outlines mark candles inside an expected closure."
        style={svgStyle}
      >
        <title>Candles by UTC hour and weekday</title>
        {Array.from({ length: 24 }, (_, h) => (
          <text key={h} x={left + h * cw + cw / 2} y={top - 6} textAnchor="middle" style={{ ...ink, fontSize: 10 }}>
            {h}
          </text>
        ))}
        {DAYS.map((d, i) => (
          <text key={d} x={left - 8} y={top + i * ch + ch / 2 + 4} textAnchor="end" style={ink}>
            {d}
          </text>
        ))}
        {cells.map((c) => (
          <g key={c.weekday * 24 + c.hour}>
            <rect
              x={left + c.hour * cw + 1}
              y={top + c.weekday * ch + 1}
              width={cw - 2}
              height={ch - 2}
              style={{
                fill: c.present ? "var(--ice)" : "var(--ground)",
                fillOpacity: c.present ? 0.12 + 0.8 * (c.present / most) : 1,
                stroke: c.unexpected ? AMBER : c.expected ? "none" : "var(--line)",
                strokeWidth: c.unexpected ? 2 : 1,
              }}
            >
              <title>{`${DAYS[c.weekday]} ${String(c.hour).padStart(2, "0")}:00 UTC: ${c.present} candles, ${c.expected} expected${c.unexpected ? " (inside an expected closure)" : c.expected ? "" : " (closed)"}`}</title>
            </rect>
            {c.present > 0 && (
              <text x={left + c.hour * cw + cw / 2} y={top + c.weekday * ch + ch / 2 + 4} textAnchor="middle" style={{ fill: "var(--fg)", fontSize: 10, pointerEvents: "none" }}>
                {c.present}
              </text>
            )}
          </g>
        ))}
        <text x={left + (24 * cw) / 2} y={top + 7 * ch + 20} textAnchor="middle" style={ink}>
          UTC hour of candle open →
        </text>
      </svg>
    </div>
  );
}

function Calendar({ days }: { days: Classified[] }) {
  const weeks = useMemo(() => calendarWeeks(days), [days]),
    mark = { complete: "", closed: "closed", unexplained: "gap", "closure-bars": "bars" } as const;
  return (
    <>
      <div className="scroll goldCalBox">
        <table className="goldCal">
          <caption className="sr">Daily candle coverage by UTC date. Gaps without a closure are marked.</caption>
          <thead>
            <tr>
              {DAYS.map((d) => (
                <th key={d} scope="col">
                  {d}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {weeks.map((w, i) => (
              <tr key={i}>
                {w.map((d, j) => (
                  <td key={j} className={d ? "goldDay " + d.kind : "goldDay none"} title={d?.label} aria-label={d?.label}>
                    {d && (
                      <>
                        <b>{d.date.slice(5)}</b>
                        <small>{mark[d.kind] || `${d.present}`}</small>
                      </>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="wfLegend">
        <span className="goldKeyComplete">Candles present for every expected slot</span>
        <span className="goldKeyClosed">Closed day (weekend or holiday)</span>
        <span className="goldKeyUnexplained">Missing candles outside any closure</span>
        <span className="goldKeyClosure">Candles inside an expected closure</span>
      </div>
    </>
  );
}

function ProviderOverlay({ item }: { item: Json }) {
  const host = useRef<HTMLDivElement>(null);
  const lines = useMemo(() => pairedCloses(item.closes), [item.closes]);
  const a = item.a.provider, b = item.b.provider;
  useEffect(() => {
    if (!host.current || !lines.length) return;
    const chart = createChart(host.current, {
      height: 270, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#121519" }, textColor: "#a8b3c5" },
      timeScale: { timeVisible: true, secondsVisible: false },
      localization: { timeFormatter: (t: number) => utcText(t) },
    });
    lines.forEach((line, i) => {
      const series = chart.addSeries(LineSeries, {
        title: i ? b : a, color: i ? AMBER : "#80bfff", lineWidth: 2,
        lineStyle: i ? LineStyle.Dashed : LineStyle.Solid, priceLineVisible: false,
        pointMarkersVisible: line.length === 1,
        priceFormat: { type: "price", precision: 3, minMove: .001 },
      });
      series.setData(line.map(({time, value}) => ({time: time as UTCTimestamp, value})));
    });
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [lines, a, b]);
  if (!lines.length) return <p className="pad">No paired closes saved for this overlay. The difference chart is still available.</p>;
  return <div className="pad">
    <h4>Aligned midpoint closes · USD per ounce · UTC</h4>
    <small><span style={{ color: "#80bfff" }}>{a} · solid</span> / <span style={{ color: AMBER }}>{b} · dashed</span></small>
    <div ref={host} style={{ height: 270 }} role="img" aria-label={`Aligned closes for ${a} and ${b}, ${lines[0].length} shared observations`} />
  </div>;
}

function Comparison({ items }: { items: Json[] }) {
  if (!items.length)
    return (
      <div className="pad">
        <p>
          No comparison is saved for this version. With overlapping imports from two permitted providers,
          run <code>python -m trading_research.xauusd.feed compare PROVIDER</code> to save a comparison.
        </p>
      </div>
    );
  return (
    <>
      {items.map((c) => {
        if (!c.series?.length) return <p key={c.a.provider + c.b.provider} className="pad">No aligned observations.</p>;
        const [W, H, left, right, top, bottom] = [760, 220, 56, 16, 14, 40],
          s = c.series as [number, number][],
          ext = Math.max(c.max_abs ?? 0, 0.01),
          y = niceTicks(-ext, ext, 4),
          sx = scaler(s[0][0], s[s.length - 1][0], left, W - right),
          sy = scaler(y.lo, y.hi, H - bottom, top),
          name = `${c.a.provider} ${c.a.dataset_version} and ${c.b.provider} ${c.b.dataset_version}`;
        return (
          <div key={name}>
            <div className="grid pad">
              <Metric label="Aligned candles">{c.aligned}</Metric>
              <Metric label="Mean difference (b minus a)">{c.mean?.toFixed(3)}</Metric>
              <Metric label="Largest absolute">{c.max_abs?.toFixed(3)}</Metric>
            </div>
            <p className="pad">
              a is {c.a.provider} ({c.a.price_construction}). b is {c.b.provider} ({c.b.price_construction}). Close of b
              minus close of a, USD per ounce. {c.series_total > s.length && `Thinned from ${c.series_total} to ${s.length} points, keeping the largest differences.`}
            </p>
            <ProviderOverlay item={c} />
            <div className="scroll">
              <svg width={W} height={H} role="img" aria-label={`Close difference between ${name}. Mean ${c.mean?.toFixed(3)}, largest ${c.max_abs?.toFixed(3)} USD per ounce.`} style={svgStyle}>
                <title>Close difference between two providers</title>
                {y.ticks.map((t) => (
                  <g key={t}>
                    <line x1={left} x2={W - right} y1={sy(t)} y2={sy(t)} style={{ stroke: t === 0 ? "var(--dim)" : "var(--line)" }} />
                    <text x={left - 8} y={sy(t) + 4} textAnchor="end" style={ink}>
                      {t.toFixed(2)}
                    </text>
                  </g>
                ))}
                <path d={linePath(s.map(([t, d]) => [sx(t), sy(d)]))} fill="none" strokeWidth="1.5" style={{ stroke: "var(--ice)" }} />
                <text x={left + (W - left - right) / 2} y={H - 8} textAnchor="middle" style={ink}>
                  {utcText(s[0][0])} to {utcText(s[s.length - 1][0])}
                </text>
              </svg>
            </div>
          </div>
        );
      })}
    </>
  );
}

function CostPanel({ cost, assumed }: { cost: ReturnType<typeof qualityModel>["cost"]; assumed: Costs }) {
  const f = (v: number | null | undefined, d = 3) => (v == null ? "—" : v.toFixed(d));
  return (
    <>
      <div className="goldCost">
        <div>
          <h4>Observed in the data (tick-derived spread)</h4>
          {cost.observed ? (
            <Table
              data={[
                { measure: "Hours with ticks", value: cost.hours },
                { measure: "Ticks", value: cost.ticks },
                { measure: "Mean spread (tick weighted)", value: f(cost.mean) },
                { measure: "Median hour", value: f(cost.p50) },
                { measure: "95th percentile hour", value: f(cost.p95) },
                { measure: "Widest tick", value: f(cost.max) },
                { measure: "Hours above the assumed spread", value: `${cost.hours_above_assumed} of ${cost.hours} (${(100 * cost.share_above_assumed).toFixed(0)}%)` },
              ]}
            />
          ) : (
            <p>No spread observed. This provider supplies midpoint candles only, so every cost below is an assumption.</p>
          )}
        </div>
        <div>
          <h4>Assumed by the engine (illustrative, not broker quotes)</h4>
          <Table
            data={[
              { assumption: "Full spread", value: f(assumed.spread, 2) + " USD/oz" },
              { assumption: "Slippage per market fill", value: f(assumed.slip, 2) + " USD/oz" },
              { assumption: "Fee per side", value: f(assumed.fee, 2) + " USD/oz" },
            ]}
          />
          <h4>Not observed anywhere</h4>
          <p>
            Slippage, commission, financing, latency and partial fills. No order or fill data exists for this dataset,
            so these stay assumptions until a venue records real fills.
          </p>
        </div>
      </div>
      {cost.observed && (
        <div className="scroll">
          <table>
            <caption className="sr">Observed mean spread by UTC hour, USD per ounce</caption>
            <thead>
              <tr>
                <th>UTC hour</th>
                {cost.by_utc_hour.map((h) => (
                  <th key={h.hour}>{h.hour}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>mean spread</td>
                {cost.by_utc_hour.map((h) => (
                  <td key={h.hour} className={h.mean != null && h.mean > assumed.spread ? "down" : ""}>
                    {f(h.mean, 2)}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function DatasetView({ id, assumed }: { id: string; assumed: Costs }) {
  const detail = useData<Json>("gold-dataset", { id }),
    model = useMemo(() => (detail ? qualityModel(detail) : undefined), [detail]);
  if (!detail || !model) return <section className="pad">Loading dataset…</section>;
  const m = detail.manifest as Json;
  return (
    <>
      {detail.synthetic && <Banner what="This dataset was generated by the feed module." />}
      <section>
        <div className="bar">
          <h3>Provenance</h3>
          <button type="button" onClick={() => download(`gold-quality-${id.replaceAll("/", "-")}.json`, qualityJson(model))}>
            <Download /> Download quality data
          </button>
        </div>
        <div className="grid pad">
          <Metric label="Provider">{m.provider}</Metric>
          <Metric label="Version">{m.dataset_version}</Metric>
          <Metric label="Candles">{m.coverage.candles}</Metric>
          <Metric label="First candle open">{isoText(m.coverage.start)}</Metric>
          <Metric label="Last candle open">{isoText(m.coverage.end)}</Metric>
          <Metric label="Imported">{isoText(m.imported_at)}</Metric>
        </div>
        <p className="pad">
          All times are UTC and label the candle open. Prices are {m.units}, {m.quote_convention}. The download holds
          exactly the panels on this page.
        </p>
        <div className="scroll goldKv" tabIndex={0} role="region" aria-label="Every manifest field">
          <table>
            <thead>
              <tr>
                <th>field</th>
                <th>value</th>
              </tr>
            </thead>
            <tbody>
              {model.provenance.map(([k, v]) => (
                <tr key={k}>
                  <td>{k}</td>
                  <td>{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <div className="bar">
          <h3>Quality flags</h3>
          <small>Flagged, never repaired</small>
        </div>
        <ul className="goldFlags">
          {model.flags.map((f, i) => (
            <li key={i} className={f.level}>
              <b>{f.level === "warn" ? "Warning" : "Note"}</b> {f.text}
            </li>
          ))}
        </ul>
      </section>
      <section>
        <div className="bar">
          <h3>Coverage calendar</h3>
          <small>Expected closures against unexplained gaps · UTC dates</small>
        </div>
        <Calendar days={model.days} />
        {model.unexplained_gaps.length > 0 && (
          <Table
            data={model.unexplained_gaps.map((g) => ({ "gap starts (UTC)": isoText(g.start), "gap ends (UTC)": isoText(g.end), "missing M5 slots": g.slots }))}
          />
        )}
      </section>
      <section>
        <div className="bar">
          <h3>Spread over time</h3>
          <small>Observed from ticks against the assumed spread</small>
        </div>
        {model.spread.length ? (
          <SpreadChart points={model.spread} assumed={assumed.spread} />
        ) : (
          <p className="pad">No spread data: this provider's candles are midpoint only.</p>
        )}
      </section>
      <section>
        <div className="bar">
          <h3>Candles by UTC hour and weekday</h3>
          <small>Weekday of the UTC open</small>
        </div>
        <Heatmap cells={model.heatmap} />
      </section>
      <section>
        <div className="bar">
          <h3>Provider comparison</h3>
        </div>
        <Comparison items={detail.comparisons} />
      </section>
      <section>
        <div className="bar">
          <h3>Execution cost evidence</h3>
          <small>Observed and assumed are kept apart</small>
        </div>
        <CostPanel cost={model.cost} assumed={assumed} />
      </section>
    </>
  );
}

export function GoldData() {
  const list = useData<Listing>("gold-datasets"),
    [sel, pick] = useState("");
  if (!list) return <section className="pad">Loading gold datasets…</section>;
  const sets = [...list.datasets].sort((a, b) => Number(a.synthetic) - Number(b.synthetic) || a.id.localeCompare(b.id)),
    ok = sets.filter((d) => !d.error),
    cur = ok.some((d) => d.id === sel) ? sel : (ok.find((d) => d.current) ?? ok[0])?.id;
  return (
    <>
      <NoRealData listing={list} />
      {!sets.length ? (
        <NoDatasets />
      ) : (
        <section>
          <div className="bar">
            <h3>Gold datasets</h3>
            <small>Saved imports only. Nothing here fetches or imports data.</small>
          </div>
          <div className="wfPicker scroll" role="group" aria-label="Gold datasets">
            {sets.map((d) => (
              <button key={d.id} type="button" disabled={!!d.error} aria-pressed={cur === d.id} onClick={() => pick(d.id)}>
                <span>
                  {d.provider} · {d.version}
                </span>
                <small>
                  {d.error
                    ? "Unreadable: " + d.error
                    : `${d.coverage!.candles} candles · ${isoText(d.coverage!.start)} to ${isoText(d.coverage!.end)}${d.quality?.unexplained_runs ? ` · ${d.quality.unexplained_runs} unexplained gap(s)` : ""}`}
                </small>
                <span>
                  {d.synthetic && <b className="wfTag">Synthetic</b>} {d.current && <b className="wfTag">Current</b>}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}
      {cur && <DatasetView key={cur} id={cur} assumed={list.assumed} />}
    </>
  );
}
