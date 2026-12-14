import { useEffect, useRef, useState } from "react";
import {
  createChart,
  LineSeries,
  AreaSeries,
  ColorType,
  CrosshairMode,
  LineStyle,
  Time,
} from "lightweight-charts";
import { Maximize2, Minimize2, RotateCcw, ChevronDown } from "lucide-react";

export type Row = { date: string; [key: string]: any };
export const money = (n: number) =>
  n.toLocaleString("en-US", { style: "currency", currency: "USD" });
export const num = (n: number | null, d = 2) =>
  n == null ? "—" : n.toFixed(d);
export const pct = (n: number | null) =>
  n == null ? "—" : (n > 0 ? "+" : "") + num(n) + "%";
export const tone = (n: number) => (n > 0 ? "up" : n < 0 ? "down" : "");
export const colors: Record<string, string> = {
  Crossover: "#5796ff",
  Breakout: "#e797ff",
  "Relative strength": "#39d3bc",
  SPY: "#ffb74d",
  "Equal basket": "#b29bff",
  Cash: "#b2bfd4",
  "SPY hold": "#ffb74d",
  "Equal initial basket": "#b29bff",
  equity: "#5796ff",
  spy: "#ffb74d",
  Drawdown: "#fa666c",
  Beta: "#ffb74d",
  Volatility: "#539bff",
  Sharpe: "#36c7ac",
};
// Strategies named in config.toml get a stable color from their name.
const palette = [
  "#5796ff",
  "#e797ff",
  "#39d3bc",
  "#ff8a65",
  "#d4e157",
  "#4dd0e1",
  "#f06292",
  "#9ccc65",
];
export const colorOf = (name: string) =>
  colors[name] ??
  palette[
    [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 0) %
      palette.length
  ];
const ranges: Record<string, number> = {
  "1M": 21,
  "3M": 63,
  "6M": 126,
  "1Y": 252,
  "3Y": 756,
  "5Y": 1260,
  All: Infinity,
};

export function Plot({
  rows,
  primary,
  options = [],
  defaults = [],
  unit = "$",
  monthly = false,
}: {
  rows: Row[];
  primary: string;
  options?: string[];
  defaults?: string[];
  unit?: string;
  monthly?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null),
    legend = useRef<HTMLDivElement>(null);
  const [refs, setRefs] = useState(defaults),
    [range, setRange] = useState("All"),
    [wide, setWide] = useState(false),
    [reset, refresh] = useState(0);
  const names = [primary, ...refs.filter((n) => n !== primary)];
  const hasData = rows.some((r) => r[primary] != null);
  useEffect(() => {
    if (!box.current || !hasData) return;
    const chart = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#131722" },
        textColor: "#aeb7cb",
        fontFamily: "Segoe UI, sans-serif",
        fontSize: 12,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: "#202533" },
        horzLines: { color: "#252b39" },
      },
      rightPriceScale: {
        borderColor: "#303747",
        scaleMargins: { top: 0.09, bottom: 0.12 },
      },
      timeScale: {
        borderColor: "#303747",
        minBarSpacing: 0.01,
        fixLeftEdge: true,
        fixRightEdge: true,
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#9aa7bd", style: LineStyle.Dashed },
        horzLine: { color: "#9aa7bd", style: LineStyle.Dashed },
      },
      localization: {
        priceFormatter: (v: number) =>
          unit === "$" ? money(v) : num(v) + unit,
      },
    });
    const byDate = new Map(rows.map((r) => [r.date.slice(0, 10), r]));
    names.forEach((name, i) => {
      const color = colorOf(name);
      const common = {
        priceLineVisible: i === 0,
        lastValueVisible: i === 0,
        priceLineColor: color,
        crosshairMarkerRadius: 4,
      };
      const line =
        i === 0
          ? chart.addSeries(AreaSeries, {
              ...common,
              lineColor: color,
              topColor: color + "43",
              bottomColor: color + "02",
              lineWidth: 2,
            })
          : chart.addSeries(LineSeries, {
              ...common,
              color,
              lineWidth: 2,
              lineStyle: name === "Cash" ? LineStyle.Dashed : LineStyle.Solid,
            });
      line.setData(
        rows.map((r) =>
          r[name] == null
            ? { time: r.date.slice(0, 10) as Time }
            : { time: r.date.slice(0, 10) as Time, value: r[name] as number },
        ),
      );
    });
    const show = (r: Row) => {
      const spans = legend.current?.querySelectorAll("b");
      if (!spans) return;
      spans[0].textContent = r.date.slice(0, monthly ? 7 : 10);
      names.forEach(
        (n, i) =>
          (spans[i + 1].textContent =
            r[n] == null ? "—" : unit === "$" ? money(r[n]) : num(r[n]) + unit),
      );
    };
    show(rows.at(-1)!);
    chart.subscribeCrosshairMove((p) => {
      const t = p.time;
      const date =
        typeof t === "object"
          ? [
              t.year,
              String(t.month).padStart(2, "0"),
              String(t.day).padStart(2, "0"),
            ].join("-")
          : String(t);
      show(byDate.get(date) || rows.at(-1)!);
    });
    const count = monthly ? Math.round(ranges[range] / 21) : ranges[range];
    if (count >= rows.length) chart.timeScale().fitContent();
    else
      chart.timeScale().setVisibleLogicalRange({
        from: rows.length - count - 0.5,
        to: rows.length - 0.5,
      });
    return () => chart.remove();
  }, [rows, primary, refs, range, wide, reset, unit, monthly, hasData]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setWide(false);
    };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);
  return (
    <div className={"plot " + (wide ? "expanded" : "")}>
      <div className="tools">
        {Object.keys(ranges)
          .filter((k) => !monthly || !["1M", "3M", "6M"].includes(k))
          .map((k) => (
            <button
              key={k}
              className={range === k ? "active" : ""}
              onClick={() => {
                setRange(k);
                refresh(reset + 1);
              }}
            >
              {k}
            </button>
          ))}
        <i />
        {options.length > 1 && (
          <details className="compare">
            <summary>
              Compare <ChevronDown size={14} />
            </summary>
            <div>
              {options
                .filter((n) => n !== primary)
                .map((n) => (
                  <label key={n}>
                    <input
                      type="checkbox"
                      checked={refs.includes(n)}
                      onChange={() =>
                        setRefs(
                          refs.includes(n)
                            ? refs.filter((x) => x !== n)
                            : [...refs, n],
                        )
                      }
                    />
                    {n}
                  </label>
                ))}
            </div>
          </details>
        )}
        <button
          title="Reset chart"
          onClick={() => {
            setRange("All");
            refresh(reset + 1);
          }}
        >
          <RotateCcw />
        </button>
        <button
          title={wide ? "Exit full screen" : "Expand chart"}
          onClick={() => setWide(!wide)}
        >
          {wide ? <Minimize2 /> : <Maximize2 />}
        </button>
      </div>
      {hasData ? (
        <>
          <div className="legend" ref={legend}>
            <b />
            {names.map((n) => (
              <span key={n}>
                <em style={{ background: colorOf(n) }} />
                {n} <b />
              </span>
            ))}
          </div>
          <div
            className="canvas"
            ref={box}
            role="img"
            aria-label={names.join(" versus ") + " over time"}
          />
        </>
      ) : (
        <p className="empty">
          No usable window yet. Choose a shorter period or a series with more
          variation.
        </p>
      )}
    </div>
  );
}
