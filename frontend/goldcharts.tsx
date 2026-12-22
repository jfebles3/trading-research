import { useEffect, useMemo, useRef, useState } from "react";
import {
  createChart,
  createSeriesMarkers,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  LineType,
  UTCTimestamp,
} from "lightweight-charts";
import { Download } from "lucide-react";
import { Metric, download, useData } from "./report";
import { Table } from "./shared";
import { Banner, DEMO_CLI, Listing, NoDatasets, NoRealData } from "./golddata";
import {
  H4Row,
  Json,
  Level,
  Marker,
  Row,
  SESSIONS,
  Trade,
  candlesCsv,
  h4Close,
  h4Csv,
  h4Open,
  h4RowsOf,
  levelMarkers,
  levelSteps,
  rowsOf,
  runCosts,
  seriesOf,
  sessionShading,
  tradeCosts,
  tradeMarkers,
  utcText,
  windowStart,
} from "./gold";

type Candles = {
  id: string; label: string; synthetic: boolean; m5: (number | null)[][]; h4: number[][]; levels: Level[];
  window: { start: number; end: number; total: number; returned: number; truncated: boolean };
  level_width: number; aggregation: string;
};
type ReportRow = {
  id: string; label: string; synthetic: boolean; candles_id: string | null; dataset_id: string | null;
  runs: number; trades: number; has_test: boolean; saved: number;
};
const WINDOWS: [string, number | null][] = [["All loaded", null], ["Last 14 days", 14], ["Last 3 days", 3]];
const axis = { borderColor: "#272c33" };
const theme = (height: number) => ({
  height,
  layout: {
    background: { type: ColorType.Solid, color: "#121519" },
    textColor: "#9099a8",
    fontFamily: "Plex Mono, Consolas, monospace",
    fontSize: 12,
    attributionLogo: false,
  },
  grid: { vertLines: { color: "#1d2228" }, horzLines: { color: "#232830" } },
  rightPriceScale: axis,
  timeScale: { ...axis, timeVisible: true, secondsVisible: false, lockVisibleTimeRangeOnResize: true },
  crosshair: { mode: CrosshairMode.Normal },
  localization: { timeFormatter: (t: number) => utcText(t) },
});
const candleStyle = {
  upColor: "#34d399", downColor: "#f87171", wickUpColor: "#34d399", wickDownColor: "#f87171", borderVisible: false,
};
const tidy = (items: Marker[]) =>
  [...items].sort((a, b) => a.time - b.time).map((m) => ({ ...m, time: m.time as UTCTimestamp }));
const px = (v: number) => v.toFixed(2);

function Linked({
  m5, h4, levels, sessions, showLevels, trades,
}: {
  m5: Row[]; h4: H4Row[]; levels: Level[]; sessions: boolean; showLevels: boolean; trades: Marker[];
}) {
  const top = useRef<HTMLDivElement>(null),
    bottom = useRef<HTMLDivElement>(null),
    [hover, setHover] = useState("Move over a chart to link the crosshair.");
  useEffect(() => {
    if (!top.current || !bottom.current || !m5.length || !h4.length) return;
    const a = createChart(top.current, { ...theme(380), autoSize: true }),
      b = createChart(bottom.current, { ...theme(260), autoSize: true });
    if (sessions) {
      // One full-height bar per candle, drawn first so the candles sit on top of it.
      const shade = a.addSeries(HistogramSeries, { priceScaleId: "sessions", priceLineVisible: false, lastValueVisible: false });
      a.priceScale("sessions").applyOptions({ scaleMargins: { top: 0, bottom: 0 }, visible: false });
      shade.setData(sessionShading(m5.map((r) => r.time)).map((s) => ({ ...s, time: s.time as UTCTimestamp })));
    }
    const priceOf = { priceFormat: { type: "price" as const, precision: 2, minMove: 0.01 } };
    const c5 = a.addSeries(CandlestickSeries, { ...candleStyle, ...priceOf }),
      c4 = b.addSeries(CandlestickSeries, { ...candleStyle, ...priceOf }),
      asTime = <T extends { time: number }>(rows: T[]) => rows.map((r) => ({ ...r, time: r.time as UTCTimestamp }));
    c5.setData(asTime(seriesOf(m5)));
    c4.setData(asTime(seriesOf(h4)));
    const times5 = m5.map((r) => r.time),
      times4 = h4.map((r) => r.time),
      by5 = new Map(m5.map((r) => [r.time, r])),
      by4 = new Map(h4.map((r) => [r.time, r]));
    const marks5: Marker[] = [...trades];
    const marks4: Marker[] = [];
    if (showLevels) {
      for (const [chart, end, times] of [[a, m5[m5.length - 1].time, times5], [b, h4[h4.length - 1].time, times4]] as const)
        for (const type of ["high", "low"] as const) {
          const steps = levelSteps(levels, type, end).filter((s) => s.time >= times[0]);
          if (!steps.length) continue;
          const line = chart.addSeries(LineSeries, {
            color: type === "high" ? "#d9a441" : "#80bfff", lineWidth: 1, lineType: LineType.WithSteps,
            lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
            title: "H4 " + type,
          });
          line.setData(asTime(steps));
        }
      marks5.push(...levelMarkers(levels, times5, "confirmed", false));
      marks4.push(...levelMarkers(levels, times4, "pivot", true));
    }
    createSeriesMarkers(c5, tidy(marks5));
    createSeriesMarkers(c4, tidy(marks4));
    // The chart under the pointer leads. Echoes from the follower are ignored, so ranges cannot ping-pong.
    let lead: "a" | "b" = "a";
    const off = new AbortController();
    top.current.addEventListener("pointerenter", () => (lead = "a"), { signal: off.signal });
    bottom.current.addEventListener("pointerenter", () => (lead = "b"), { signal: off.signal });
    const follow = (to: typeof a) => (r: { from: unknown; to: unknown } | null) => {
      if (r) try { to.timeScale().setVisibleRange(r as never); } catch { /* range outside the follower's data */ }
    };
    a.timeScale().subscribeVisibleTimeRangeChange((r) => lead === "a" && follow(b)(r));
    b.timeScale().subscribeVisibleTimeRangeChange((r) => lead === "b" && follow(a)(r));
    const note = (t: number) => {
      const r = by5.get(t), open = h4Open(t), f = by4.get(open);
      setHover(
        `${utcText(t)}` +
          (r ? ` · M5 O ${px(r.open)} H ${px(r.high)} L ${px(r.low)} C ${px(r.close)}` : "") +
          (f ? ` · inside the H4 bar ${utcText(open)} to ${utcText(h4Close(open))}, which is not known until it closes` : " · no H4 bar here"),
      );
    };
    a.subscribeCrosshairMove((p) => {
      if (lead !== "a") return;
      if (p.time == null) return b.clearCrosshairPosition();
      const t = Number(p.time), f = by4.get(h4Open(t));
      if (f) b.setCrosshairPosition(f.close, f.time as UTCTimestamp, c4);
      else b.clearCrosshairPosition();
      note(t);
    });
    b.subscribeCrosshairMove((p) => {
      if (lead !== "b") return;
      if (p.time == null) return a.clearCrosshairPosition();
      const t = Number(p.time), r = by5.get(t);
      if (r) a.setCrosshairPosition(r.close, r.time as UTCTimestamp, c5);
      else a.clearCrosshairPosition();
      note(t);
    });
    a.timeScale().fitContent();
    return () => {
      off.abort();
      a.remove();
      b.remove();
    };
  }, [m5, h4, levels, sessions, showLevels, trades]);
  return (
    <div className="goldPane">
      <p className="goldHover" aria-live="off">{hover}</p>
      <div className="goldChart" ref={top} role="img" aria-label="Five-minute gold candles in UTC with optional session shading, H4 levels and trades" />
      <div className="goldChart" ref={bottom} role="img" aria-label="Four-hour gold candles in UTC, linked to the five-minute chart" />
    </div>
  );
}

function Sessions() {
  return (
    <details className="goldSessions">
      <summary>Session shading: conventions, not exchange rules</summary>
      <p>
        Weekdays only, from each centre's local clock, so the UTC hours move with daylight saving. Asia is 09:00 to
        17:00 Tokyo, which is 00:00 to 08:00 UTC all year. London is 08:00 to 17:00 London, which is 07:00 to 16:00 UTC
        in summer time and 08:00 to 17:00 UTC in winter. New York is 08:00 to 17:00 New York, which is 12:00 to 21:00
        UTC in summer time and 13:00 to 22:00 UTC in winter. Overlaps are purple. The H4 chart is not shaded because each
        bar spans several sessions.
      </p>
      <div className="wfLegend">
        {SESSIONS.map((s) => (
          <span key={s.name} style={{ ["--swatch" as string]: s.color }} className="goldSwatch">
            {s.name} ({s.zone})
          </span>
        ))}
      </div>
    </details>
  );
}

function Trades({ report, run, setRun }: { report: Json; run: string; setRun: (r: string) => void }) {
  const runs: string[] = useMemo(() => [...new Set<string>((report.trades as Trade[]).map((t) => t.run))], [report]),
    costs = runCosts(report.config, run),
    mine = (report.trades as Trade[]).filter((t) => t.run === run);
  return (
    <section>
      <div className="bar">
        <h3>Trades</h3>
        <small>Saved report, not re-run</small>
      </div>
      <div className="pad">
        <label className="goldPick">
          Run
          <select aria-label="Report run" value={run} onChange={(e) => setRun(e.target.value)}>
            {runs.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>
        <p>
          Cost columns are the {costs && costs.spread + costs.slip + costs.fee === 0 ? "zero-cost" : "illustrative"} assumptions saved in
          this report's config.json for this variant. They are not observed fills. Exit spread sits inside the executable
          stop and target levels. Timestamps are bar opens in UTC.
        </p>
      </div>
      {mine.length ? (
        <Table
          data={mine.map((t) => {
            const c = costs && tradeCosts(t, costs);
            return {
              side: t.side > 0 ? "Long" : "Short",
              "entry (UTC)": utcText(t.entry_bar),
              entry: px(t.entry),
              stop: px(t.stop),
              target: px(t.target),
              "exit (UTC)": utcText(t.exit_bar),
              exit: px(t.exit),
              reason: t.reason + (t.ambiguous ? " (both touched)" : ""),
              ounces: t.ounces.toFixed(2),
              "fee (assumed)": px(t.commission),
              "entry spread+slip (assumed)": c ? px(c.entrySpread + c.entrySlip) : "—",
              "exit slip (assumed)": c ? px(c.exitSlip) : "—",
              "net USD": px(t.net),
              R: t.r.toFixed(2),
            };
          })}
        />
      ) : (
        <p className="pad">This run opened no trades.</p>
      )}
    </section>
  );
}

function Levels({ levels }: { levels: Level[] }) {
  if (!levels.length) return <p className="pad">No confirmed H4 levels in this window.</p>;
  return (
    <Table
      data={levels.map((l) => ({
        level: "H4 " + l.type,
        price: px(l.price),
        "pivot bar opens (UTC)": utcText(l.pivot),
        "known from (UTC)": utcText(l.confirmed),
        "wait after pivot (h)": (l.confirmed - l.pivot) / 3600,
      }))}
    />
  );
}

export function GoldCharts() {
  const list = useData<Listing>("gold-datasets"),
    reports = useData<{ reports: ReportRow[] }>("gold-reports"),
    [src, setSrc] = useState(""),
    [rep, setRep] = useState(""),
    [run, setRun] = useState(""),
    [days, setDays] = useState(0),
    [sessions, setSessions] = useState(true),
    [showLevels, setShowLevels] = useState(true),
    [showTrades, setShowTrades] = useState(true);
  const sources = useMemo(() => {
    if (!list || !reports) return [];
    const own = list.datasets.filter((d) => !d.error).map((d) => ({ id: d.id, label: `${d.provider} ${d.version}`, synthetic: d.synthetic, end: d.synthetic && d.coverage ? Date.parse(d.coverage.end) / 1000 : 0 }));
    const saved = reports.reports.filter((r) => r.candles_id?.startsWith("report:")).map((r) => ({ id: r.candles_id!, label: `Report ${r.id} candles`, synthetic: r.synthetic, end: 0 }));
    return [...own, ...saved].sort((a, b) => Number(a.synthetic) - Number(b.synthetic) || a.id.localeCompare(b.id));
  }, [list, reports]);
  const cur = sources.find((s) => s.id === src) ?? sources[0],
    matches = reports?.reports.filter((r) => r.candles_id === cur?.id) ?? [],
    curRep = matches.find((r) => r.id === rep) ?? matches[0],
    span = WINDOWS[days][1],
    start = cur && cur.end ? windowStart(cur.end, span) : undefined,
    candles = useData<Candles>(cur ? "gold-candles" : "", { id: cur?.id, ...(start ? { start } : {}) }),
    report = useData<Json>(curRep ? "gold-report" : "", { id: curRep?.id });
  const m5 = useMemo(() => (candles ? rowsOf(candles.m5) : []), [candles]),
    h4 = useMemo(() => (candles ? h4RowsOf(candles.h4) : []), [candles]),
    runs = useMemo<string[]>(() => (report ? [...new Set<string>((report.trades as Trade[]).map((t) => t.run))] : []), [report]),
    chosen = runs.includes(run) ? run : runs[0] ?? "",
    marks = useMemo(
      () =>
        showTrades && report && candles && report.trades
          ? tradeMarkers((report.trades as Trade[]).filter((t) => t.run === chosen), runCosts(report.config, chosen), m5.map((r) => r.time))
          : [],
      [showTrades, report, candles, chosen, m5],
    );
  if (!list || !reports) return <section className="pad">Loading gold data…</section>;
  if (!sources.length)
    return (
      <>
        <NoRealData listing={list} />
        <NoDatasets />
      </>
    );
  const synthetic = (candles?.synthetic ?? cur.synthetic) || !!curRep?.synthetic;
  return (
    <>
      <NoRealData listing={list} />
      {synthetic && <Banner what="The candles or the report on this page are generated." />}
      <section>
        <div className="bar">
          <h3>Gold charts</h3>
          <small>Saved candles only · all times UTC</small>
        </div>
        <div className="pad goldControls">
          <label className="goldPick">
            Candles
            <select aria-label="Candle source" value={cur.id} onChange={(e) => setSrc(e.target.value)}>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                  {s.synthetic ? " (synthetic)" : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="goldPick">
            Window
            <select aria-label="Window" value={days} onChange={(e) => setDays(Number(e.target.value))} disabled={!cur.end}>
              {WINDOWS.map(([name], i) => (
                <option key={name} value={i}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="goldPick">
            Development report
            <select aria-label="Development report" value={curRep?.id ?? ""} onChange={(e) => setRep(e.target.value)} disabled={!matches.length}>
              {!matches.length && <option value="">None for these candles</option>}
              {matches.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id}
                  {r.synthetic ? " (synthetic)" : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input type="checkbox" checked={sessions} onChange={(e) => setSessions(e.target.checked)} /> Sessions
          </label>
          <label>
            <input type="checkbox" checked={showLevels} onChange={(e) => setShowLevels(e.target.checked)} /> H4 levels
          </label>
          <label>
            <input type="checkbox" checked={showTrades} onChange={(e) => setShowTrades(e.target.checked)} disabled={!report} /> Trades
          </label>
        </div>
        {!synthetic && <p className="pad">The last 20% of this version is reserved and excluded from candle charts.</p>}
        {!matches.length && reports.reports.some(r => r.dataset_id === cur.id) ? (
          <p className="pad">Select the matching report under Candles to see its saved window, pivot settings and trades.</p>
        ) : !matches.length && (
          <p className="pad">
            No saved development report matches these candles, so no trades are drawn. Run <code>{DEMO_CLI}</code> for a synthetic example.
          </p>
        )}
        {candles ? (
          <>
            <div className="grid pad">
              <Metric label="Candles shown">{candles.window.returned}</Metric>
              <Metric label="From (UTC)">{utcText(candles.window.start)}</Metric>
              <Metric label="To (UTC, exclusive)">{utcText(candles.window.end)}</Metric>
            </div>
            {candles.window.truncated && (
              <p className="pad">Showing the newest {candles.window.returned} of {candles.window.total} candles. Choose a shorter window for older data.</p>
            )}
            <Sessions />
            <Linked m5={m5} h4={h4} levels={candles.levels} sessions={sessions} showLevels={showLevels} trades={marks} />
            <p className="pad">
              {candles.aggregation} Levels use pivot width {candles.level_width}. Squares on the five-minute chart mark
              when a level became known, not the pivot bar. Squares on the H4 chart mark the pivot bar.
            </p>
            <div className="pad goldControls">
              <button type="button" onClick={() => download(`gold-m5-${cur.id.replaceAll("/", "-")}-${candles.window.start}.csv`, candlesCsv(m5))}>
                <Download /> Download M5 candles ({m5.length})
              </button>
              <button type="button" onClick={() => download(`gold-h4-${cur.id.replaceAll("/", "-")}-${candles.window.start}.csv`, h4Csv(h4))}>
                <Download /> Download H4 candles ({h4.length})
              </button>
              <small>The files hold exactly the candles drawn above.</small>
            </div>
          </>
        ) : (
          <p className="pad">Loading candles…</p>
        )}
      </section>
      {candles && (
        <section>
          <div className="bar">
            <h3>H4 level confirmation times</h3>
            <small>A level is usable only from its known time</small>
          </div>
          <Levels levels={candles.levels} />
        </section>
      )}
      {curRep && (
        <section>
          <div className="bar">
            <h3>Saved development report</h3>
            <small>{curRep.id}</small>
          </div>
          <div className="grid pad">
            <Metric label="Source label">{curRep.label}</Metric>
            <Metric label="Runs">{curRep.runs}</Metric>
            <Metric label="Trades in all runs">{curRep.trades}</Metric>
          </div>
          {curRep.has_test && (
            <p className="pad">This report includes Test-split runs, so its window has already been looked at.</p>
          )}
        </section>
      )}
      {report && report.trades && <Trades report={report} run={chosen} setRun={setRun} />}
    </>
  );
}
