import { useEffect, useRef, useState } from "react";
import {
  createChart,
  CandlestickSeries,
  HistogramSeries,
  ColorType,
  CrosshairMode,
  UTCTimestamp,
  Time,
  TickMarkType,
} from "lightweight-charts";
import {
  Minus,
  Plus,
  ChevronsRight,
  Maximize2,
  Minimize2,
  RotateCcw,
  X,
} from "lucide-react";
import { api, Data, Pick, Tabs, useData } from "./report";
import { money } from "./chart";

type Lists = { symbols: string[]; limit: number };
type Bar = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};
type Minute = Bar & { day: string; start: number; pending?: boolean };
type Batch = { minutes: Minute[]; previous: string | null };
type Snapshot = {
  minutes: Minute[];
  day: string;
  regular: boolean;
  generation: number;
  status: string;
  quotes: Record<string, { time: number; price: number }>;
};
const frames: Record<string, number> = {
  "1m": 1,
  "5m": 5,
  "15m": 15,
  "1h": 60,
  "1D": 0,
};
const dateOf = (t: number) => new Date(t * 1000).toISOString().slice(0, 10);
const clock = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
});
const ny = (t: number) => clock.format(new Date(t * 1000));
const stamp = (t: number, daily: boolean) =>
  dateOf(t) + (daily ? "" : " " + ny(t) + " ET");
const count = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 2,
});
const epoch = (d: string) => Date.parse(d + "T00:00:00Z") / 1000;

export function groupMinutes(minutes: Minute[], interval: number): Bar[] {
  const result: Bar[] = [];
  for (const m of minutes) {
    const time = interval
      ? m.start +
        Math.floor((m.time - m.start) / (60 * interval)) * 60 * interval
      : epoch(m.day);
    const prior = result.at(-1);
    if (!prior || prior.time !== time) result.push({ ...m, time });
    else {
      prior.high = Math.max(prior.high, m.high);
      prior.low = Math.min(prior.low, m.low);
      prior.close = m.close;
      prior.volume += m.volume;
    }
  }
  return result;
}

function Candles({
  symbol,
  frame,
  cache,
  onFeed,
}: {
  symbol: string;
  frame: string;
  cache: string;
  onFeed: (s: Snapshot) => void;
}) {
  const box = useRef<HTMLDivElement>(null),
    controls = useRef<(action: string) => void>(() => {});
  const [point, setPoint] = useState<Bar>(),
    [state, status] = useState("Loading candles…"),
    [live, setLive] = useState(false);
  const [retry, reset] = useState(0);
  const daily = frame === "1D";
  useEffect(() => {
    let active = true,
      fetching = false,
      older: string | null = null,
      ready = false;
    let latest: Bar[] = [];
    let history: Bar[] = [];
    let generation = -1,
      day = "",
      timer = 0,
      hover = 0;
    const minutes = new Map<number, Minute>();
    const chart = createChart(box.current!, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#121519" },
        textColor: "#9099a8",
        fontFamily: "Plex Mono, Consolas, monospace",
        fontSize: 12,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: "#1d2228" },
        horzLines: { color: "#232830" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: {
        borderColor: "#272c33",
        scaleMargins: { top: 0.07, bottom: 0.25 },
      },
      timeScale: {
        timeVisible: !daily,
        secondsVisible: false,
        rightOffset: 6,
        barSpacing: 8,
        minBarSpacing: 0.3,
        borderColor: "#272c33",
        shiftVisibleRangeOnNewBar: true,
        tickMarkFormatter: (t: Time, type: TickMarkType) =>
          type === TickMarkType.Time && typeof t === "number" ? ny(t) : null,
      },
      localization: {
        timeFormatter: (t: Time) => stamp(Number(t), daily),
        priceFormatter: (v: number) => money(v),
      },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: "#34d399",
      downColor: "#f87171",
      wickUpColor: "#34d399",
      wickDownColor: "#f87171",
      borderVisible: false,
    });
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      priceLineVisible: false,
      lastValueVisible: false,
    });
    volume
      .priceScale()
      .applyOptions({ scaleMargins: { top: 0.81, bottom: 0 } });
    const priceBar = (b: Bar) => ({ ...b, time: b.time as UTCTimestamp });
    const volBar = (b: Bar) => ({
      time: b.time as UTCTimestamp,
      value: b.volume,
      color: b.close >= b.open ? "#34d39988" : "#f8717188",
    });
    function draw(replace = false) {
      if (!active) return;
      const recent = groupMinutes(
        [...minutes.values()]
          .filter((m) => !daily || m.day > cache)
          .sort((a, b) => a.time - b.time),
        frames[frame],
      );
      const rows = daily ? [...history, ...recent] : recent;
      if (!rows.length) return;
      const range = chart.timeScale().getVisibleLogicalRange();
      const adding = rows.length - latest.length;
      const previous = latest.at(-1);
      if (
        replace ||
        !previous ||
        adding < 0 ||
        adding > 1 ||
        (adding === 1 && rows.at(-1)?.time === previous.time)
      ) {
        candles.setData(rows.map(priceBar));
        volume.setData(rows.map(volBar));
        if (range && previous) {
          const offset = rows.findIndex((b) => b.time === latest[0].time);
          if (offset >= 0)
            chart.timeScale().setVisibleLogicalRange({
              from: range.from + offset,
              to: range.to + offset,
            });
        }
      } else {
        for (let i = Math.max(0, rows.length - 4); i < rows.length; i++) {
          const b = rows[i],
            old = latest[i];
          if (
            old &&
            old.time === b.time &&
            old.close === b.close &&
            old.volume === b.volume &&
            old.high === b.high &&
            old.low === b.low &&
            old.open === b.open
          )
            continue;
          candles.update(priceBar(b), b.time < previous.time);
          volume.update(volBar(b), b.time < previous.time);
        }
      }
      latest = rows;
      setLive(daily && recent.length > 0);
      if (!hover) setPoint(rows.at(-1));
    }
    async function back() {
      if (!active || !older || fetching || daily) return;
      fetching = true;
      status("Loading earlier sessions…");
      try {
        const page = await api<Batch>("minutes", { symbol, before: older });
        if (!active) return;
        older = page.previous;
        page.minutes.forEach((b) => minutes.set(b.time, b));
        draw(true);
        status("");
      } catch {
        if (active) status("Earlier sessions unavailable. Pan to retry.");
      } finally {
        fetching = false;
      }
    }
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (!range || !ready) return;

      if (range.from < 20) void back();
    });
    chart.subscribeCrosshairMove((p) => {
      hover = Number(p.time) || 0;
      const bar = p.seriesData.get(candles),
        vol = p.seriesData.get(volume);
      if (bar && "open" in bar && vol && "value" in vol)
        setPoint({ ...bar, time: hover, volume: vol.value });
      else {
        hover = 0;
        setPoint(latest.at(-1));
      }
    });
    controls.current = (action) => {
      const scale = chart.timeScale();
      if (action === "latest") {
        scale.scrollToRealTime();
        return;
      }
      if (action === "reset") {
        scale.resetTimeScale();
        return;
      }
      const range = scale.getVisibleLogicalRange();
      if (range)
        scale.setVisibleLogicalRange({
          from:
            range.to - (range.to - range.from) * (action === "+" ? 0.7 : 1.4),
          to: range.to,
        });
    };
    let lastBatch = "",
      syncAt = 0,
      retryAt = 0;
    async function tick() {
      if (!active) return;
      try {
        const feed = await api<Snapshot>("stream", { symbol });
        if (!active) return;
        onFeed(feed);
        if (
          Date.now() >= retryAt &&
          (day !== feed.day ||
            generation !== feed.generation ||
            Date.now() > syncAt)
        ) {
          const page = await api<Batch>("minutes", { symbol });
          if (!active) return;
          if (!ready) older = page.previous;
          page.minutes.forEach((b) => minutes.set(b.time, b));
          day = feed.day;
          generation = feed.generation;
          syncAt = Date.now() + 300000;
          lastBatch = "";
          draw(true);
          ready = true;
          status(!latest.length ? "No candles returned for this symbol." : "");
        }
        const hash = JSON.stringify(feed.minutes);
        if (hash !== lastBatch) {
          lastBatch = hash;
          feed.minutes.forEach((b) => minutes.set(b.time, b));
          draw();
        }
      } catch {
        if (active) {
          status("Live update unavailable. Retrying…");
          retryAt = Date.now() + 15000;
        }
      } finally {
        if (active) timer = window.setTimeout(tick, 1000);
      }
    }
    async function start() {
      if (daily) {
        try {
          const bars = await api<(Omit<Bar, "time"> & { time: string })[]>(
            "candles",
            { symbol },
          );
          if (!active) return;
          history = bars.map((b) => ({ ...b, time: epoch(b.time) }));
          draw(true);
          if (history.length) status("");
        } catch {
          if (active) status("Daily history unavailable. Refresh Alpaca data.");
        }
      }
      void tick();
    }
    void start();
    return () => {
      active = false;
      window.clearTimeout(timer);
      chart.remove();
    };
  }, [symbol, frame, cache, retry]);
  return (
    <>
      <div className="candle-readout">
        {point && (
          <>
            <span>{stamp(point.time, daily)}</span>
            {(["open", "high", "low", "close"] as const).map((k) => (
              <span key={k}>
                {k[0].toUpperCase()}{" "}
                <b className={point.close >= point.open ? "up" : "down"}>
                  {money(point[k])}
                </b>
              </span>
            ))}
            <span>
              Vol <b>{count.format(point.volume)}</b>
            </span>
          </>
        )}
      </div>
      <div
        className="canvas"
        ref={box}
        role="img"
        aria-label={symbol + " candlestick and volume chart"}
      />
      <div className="tools">
        <button aria-label="Zoom out" onClick={() => controls.current("-")}>
          <Minus />
        </button>
        <button aria-label="Zoom in" onClick={() => controls.current("+")}>
          <Plus />
        </button>
        <button title="Reset zoom" onClick={() => controls.current("reset")}>
          <RotateCcw />
        </button>
        <button className="active" onClick={() => controls.current("latest")}>
          <ChevronsRight />
          Latest
        </button>
        <i />
        {state ? (
          <button onClick={() => reset(retry + 1)}>{state}</button>
        ) : (
          <small>
            {daily
              ? "SIP daily history" + (live ? " · provisional IEX tail" : "")
              : "IEX regular session · ET"}{" "}
            · Drag to pan · Wheel to zoom
          </small>
        )}
      </div>
    </>
  );
}

export function MarketChart({ init }: { init: Data }) {
  const [lists, setLists] = useState<Lists>(),
    [draft, write] = useState(""),
    [note, warn] = useState(""),
    symbols = lists?.symbols ?? [];
  // The list is part of the key so an added ticker fetches its close.
  const closes = useData<Record<string, number>>("closing-prices", {
    end: init.cache.refreshed,
    symbols,
  });
  const [symbol, select] = useState(""),
    [frame, change] = useState("1D"),
    [feed, onFeed] = useState<Snapshot>(),
    [wide, expand] = useState(false);
  useEffect(() => {
    api<Lists>("chart-symbols").then(
      (l) => {
        setLists(l);
        select(l.symbols[0]);
      },
      (e) => warn(e.message),
    );
  }, []);
  const edit = async (action: string, s: string) => {
    warn("");
    try {
      const next = await api<Lists>(action, { symbol: s });
      setLists(next);
      if (action === "add-symbol") {
        write("");
        select(next.symbols[next.symbols.length - 1]);
      } else if (s === symbol) select(next.symbols[0]);
    } catch (e) {
      warn((e as Error).message);
    }
  };
  useEffect(() => {
    const exit = (e: KeyboardEvent) => {
      if (e.key === "Escape") expand(false);
    };
    window.addEventListener("keydown", exit);
    return () => window.removeEventListener("keydown", exit);
  }, []);
  return (
    <>
      <div className="sub">
        <Pick
          label="Market symbol"
          items={symbols}
          value={symbol}
          on={select}
        />
        <span>US equities · USD</span>
        <span>
          {feed
            ? feed.regular
              ? "Regular session"
              : "Outside regular hours"
            : "Checking hours"}
        </span>
        <i />
        <span className={feed?.status === "Connected" ? "up" : "Warning"}>
          IEX · {feed?.status || "Connecting"}
        </span>
      </div>
      <div className="workspace market">
        <section className={"mainchart " + (wide ? "expanded" : "")}>
          <div className="bar">
            <h3>{symbol} · Candles</h3>
            <Tabs items={Object.keys(frames)} value={frame} on={change} />
            <button
              title={wide ? "Exit full screen" : "Expand chart"}
              onClick={() => expand(!wide)}
            >
              {wide ? <Minimize2 /> : <Maximize2 />}
            </button>
          </div>
          {symbol ? (
            <Candles
              key={symbol + frame + init.cache.end}
              symbol={symbol}
              frame={frame}
              cache={init.cache.end || ""}
              onFeed={onFeed}
            />
          ) : (
            <p>{note || "Loading chart list"}</p>
          )}
        </section>
        <section>
          <div className="bar">
            <h3>Watchlist</h3>
            <small>
              {symbols.length}/{lists?.limit ?? "–"}
            </small>
          </div>
          <form
            className="add-symbol"
            onSubmit={(e) => {
              e.preventDefault();
              if (draft.trim()) edit("add-symbol", draft);
            }}
          >
            <input
              aria-label="Add a ticker to the chart list"
              placeholder="Add ticker, e.g. AMD"
              value={draft}
              maxLength={15}
              onChange={(e) => write(e.target.value)}
            />
            <button disabled={!lists || symbols.length >= lists.limit}>
              Add
            </button>
          </form>
          {note && <small className="Warning add-note">{note}</small>}
          {symbols.map((s) => {
            const q = feed?.quotes[s],
              close = closes?.[s];
            return (
              <div className="ticker-row" key={s}>
                <button
                  className={"ticker " + (symbol === s ? "chosen" : "")}
                  onClick={() => select(s)}
                >
                  <strong>{s}</strong>
                  <i />
                  {q ? (
                    <>
                      <small title={stamp(q.time, false)}>{ny(q.time)}</small>
                      {money(q.price)}
                    </>
                  ) : close != null ? (
                    <>
                      <small>Close</small>
                      {money(close)}
                    </>
                  ) : (
                    "—"
                  )}
                </button>
                <button
                  className="remove"
                  title={"Remove " + s}
                  aria-label={"Remove " + s}
                  onClick={() => edit("remove-symbol", s)}
                >
                  <X />
                </button>
              </div>
            );
          })}
        </section>
      </div>
      <p>
        Live trades come from IEX only. Candles use regular hours and may change
        before confirmation. Close is the last cached SIP close. Time-stamped
        watchlist prices are IEX trades. Daily research uses completed SIP
        sessions only. Edit this list freely: it never changes research groups
        or order limits. Tickers outside the research cache load SIP daily
        history for the chart only.
      </p>
    </>
  );
}
