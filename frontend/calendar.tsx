import { useState, useMemo } from "react";
import {
  ChevronLeft,
  ChevronRight,
  CalendarDays,
  ArrowDownLeft,
  ArrowUpRight,
} from "lucide-react";
import { money, pct, tone } from "./chart";
import { Data, Report, Pick, Tabs, useData } from "./report";
import { Day, Order, sessions, period, weeks } from "./sessions";

const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri"];
const months = Array.from({ length: 12 }, (_, i) =>
  String(i + 1).padStart(2, "0"),
);
const label = (
  date: string,
  opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" },
) =>
  new Date(date + "T00:00:00Z").toLocaleDateString("en-US", {
    ...opts,
    timeZone: "UTC",
  });
const monthName = (month: string) => label(month + "-01", { month: "long" });
const dollars = (cents: number) => (cents > 0 ? "+" : "") + money(cents / 100);
const ordersText = (n: number) => n + " fill" + (n === 1 ? "" : "s");
const summary = (d: Day) =>
  label(d.date, { dateStyle: "full" }) +
  " · " +
  dollars(d.cents) +
  " · " +
  pct(d.change) +
  " · Balance " +
  money(d.balance) +
  " · " +
  ordersText(d.fills);
function shade(d: Day, peak: number) {
  if (!d.cents) return "#232830";
  const strength = Math.min(1, Math.abs(d.change) / peak);
  return (
    "rgba(" +
    (d.cents > 0 ? "52,211,153," : "248,113,113,") +
    (0.09 + 0.30 * Math.sqrt(strength)) +
    ")"
  );
}
function Details({ day }: { day: Day }) {
  return (
    <section className="day-info">
      <div className="bar">
        <h3>
          <CalendarDays />
          {label(day.date, {
            weekday: "short",
            month: "short",
            day: "numeric",
            year: "numeric",
          })}
        </h3>
      </div>
      <div className="balance">
        <small>Daily P&L</small>
        <strong className={tone(day.cents)}>{dollars(day.cents)}</strong>
        <b className={tone(day.cents)}>{pct(day.change)}</b>
      </div>
      <dl>
        {[
          ["Prior balance", money(day.before)],
          ["Closing balance", money(day.balance)],
          ["Trading costs", money(day.orders.reduce((n, x) => n + x.cost, 0))],
        ].map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <div className="bar">
        <h3>Order activity</h3>
        <small>{ordersText(day.fills)}</small>
      </div>
      {!day.orders.length && (
        <p>
          No orders this session. Open positions can still change the balance.
        </p>
      )}
      {day.orders.map((o, i) => (
        <div key={i} className="transaction">
          <div>
            {o.side === "buy" ? <ArrowDownLeft /> : <ArrowUpRight />}
            <strong>{o.symbol}</strong> {o.side}
            <i />
            {o.status === "filled" ? (
              <b>
                {o.qty} × {money(o.open)}
              </b>
            ) : (
              <span className="Warning">{o.status}</span>
            )}
          </div>
          {o.status === "filled" && (
            <div>
              <small>Fee {money(o.cost)}</small>
              <i />
              {o.pnl != null && (
                <span className={tone(o.pnl)}>
                  Realized {dollars(Math.round(o.pnl * 100))}
                </span>
              )}
            </div>
          )}
        </div>
      ))}
      <p>
        Realized P&L covers the full trade from entry to exit. Daily P&L
        includes changes in open positions.
      </p>
    </section>
  );
}

type Props = {
  r: Report;
  rule: string;
  select: (s: string) => void;
  runs: Data[];
  changeRun: (s: string) => void;
};
export function Calendar({ r, rule, select, runs, changeRun }: Props) {
  const orders = useData<Order[]>("journal", { id: r.id });
  const days = useMemo(
    () => sessions(r.equity, r.meta.plan.starting_cash, orders ?? [], rule),
    [r, orders, rule],
  );
  const byDate = useMemo(() => new Map(days.map((d) => [d.date, d])), [days]);
  const last = days.at(-1)!.date;
  const [focus, setFocus] = useState(last),
    [view, setView] = useState("Month"),
    [mode, setMode] = useState("P&L");
  const annual = view === "Year",
    month = focus.slice(0, 7),
    year = focus.slice(0, 4);
  const years = [...new Set(days.map((d) => d.date.slice(0, 4)))];
  const periods = annual
    ? years
    : [...new Set(days.map((d) => d.date.slice(0, 7)))];
  const key = annual ? year : month,
    index = periods.indexOf(key);
  const visible = days.filter((d) => d.date.startsWith(key)),
    stats = period(visible);
  const peak = Math.max(0.01, ...visible.map((d) => Math.abs(d.change)));
  const selected = byDate.get(focus)!;
  function jump(prefix: string) {
    const next = days.filter((d) => d.date.startsWith(prefix)).at(-1);
    if (next) setFocus(next.date);
  }
  function inspect(date: string) {
    setFocus(date);
    setView("Month");
  }
  function value(s: PickValue) {
    return mode === "P&L"
      ? dollars(s.cents)
      : mode === "Return"
        ? pct(s.change)
        : money(s.balance!);
  }
  function tile(date: string, idx: number) {
    const d = byDate.get(date);
    if (!d)
      return (
        <div key={idx} className="blank">
          {date && Number(date.slice(-2))}
        </div>
      );
    return (
      <button
        key={date}
        className="session"
        data-date={date}
        title={summary(d)}
        aria-label={summary(d)}
        aria-pressed={focus === date}
        onClick={() => inspect(date)}
        style={{ backgroundColor: shade(d, peak) }}
      >
        <span>
          {Number(date.slice(-2))}
          {!annual && d.fills > 0 && <small>{ordersText(d.fills)}</small>}
        </span>
        {!annual && (
          <>
            <strong>{value(d)}</strong>
            <small>
              {mode === "Balance" ? dollars(d.cents) : money(d.balance)}
            </small>
          </>
        )}
        {annual && <small>{d.cents > 0 ? "+" : d.cents < 0 ? "−" : "·"}</small>}
      </button>
    );
  }
  function grid(m: string) {
    const list = visible.filter((x) => x.date.startsWith(m));
    if (!list.length) return null;
    const sum = period(list);
    return (
      <div className="month-grid" key={m}>
        {annual && (
          <button
            className="month-link"
            onClick={() => inspect(list.at(-1)!.date)}
          >
            <strong>{monthName(m)}</strong>
            <i />
            <span className={tone(sum.cents)}>{dollars(sum.cents)}</span>
          </button>
        )}
        <div className="cal-week">
          {weekdays.map((w) => (
            <small key={w}>{w}</small>
          ))}
          {!annual && (
            <small>
              Weekly{" "}
              {mode === "P&L" ? "P&L" : mode === "Return" ? "return" : "close"}
            </small>
          )}
        </div>
        {weeks(m).map((week, i) => {
          const sessions = week
            .map((x) => byDate.get(x))
            .filter((x): x is Day => !!x);
          const s = period(sessions);
          return (
            <div className="cal-week" key={i}>
              {week.map(tile)}
              {!annual && (
                <div className="week-total">
                  {sessions.length ? (
                    <>
                      <strong
                        className={mode === "Balance" ? "" : tone(s.cents)}
                      >
                        {value(s)}
                      </strong>
                      <small>{ordersText(s.fills)}</small>
                    </>
                  ) : (
                    "—"
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  }
  if (!orders) return <p>Loading order history…</p>;
  const lastActive = days.filter((d) => d.fills > 0).at(-1);
  return (
    <>
      <div className="sub calendar-sub">
        <Pick
          label="Strategy"
          value={rule}
          on={select}
          items={r.summary
            .filter((x) => x.completed != null)
            .map((x) => x.rule)}
        />
        <select
          aria-label="Saved comparison"
          value={r.id}
          onChange={(e) => changeRun(e.target.value)}
        >
          {runs.map((x) => (
            <option key={x.id} value={x.id}>
              {x.universe} · {x.risk_profile} · {x.id}
            </option>
          ))}
        </select>
        <i />
        <small>
          {days[0].date} — {last}
        </small>
        <button className="outline" onClick={() => setFocus(last)}>
          Latest session
        </button>
      </div>
      {stats.flat === visible.length && !stats.fills && (
        <div className="sub">
          No fills or balance changes this {annual ? "year" : "month"}.
          {lastActive && (
            <button
              className="outline"
              onClick={() => inspect(lastActive.date)}
            >
              View last fill · {lastActive.date}
            </button>
          )}
        </div>
      )}
      <section className="cal-toolbar">
        <div className="inline">
          <button
            aria-label="Previous period"
            disabled={!index}
            onClick={() => jump(periods[index - 1])}
          >
            <ChevronLeft />
          </button>
          {!annual && (
            <select
              aria-label="Month"
              value={month}
              onChange={(e) => jump(e.target.value)}
            >
              {periods
                .filter((m) => m.startsWith(year))
                .map((m) => (
                  <option key={m} value={m}>
                    {monthName(m)}
                  </option>
                ))}
            </select>
          )}
          <select
            aria-label="Year"
            value={year}
            onChange={(e) => {
              const target = e.target.value + month.slice(4);
              jump(
                !annual && periods.includes(target) ? target : e.target.value,
              );
            }}
          >
            {years.map((y) => (
              <option key={y}>{y}</option>
            ))}
          </select>
          <button
            aria-label="Next period"
            disabled={index === periods.length - 1}
            onClick={() => jump(periods[index + 1])}
          >
            <ChevronRight />
          </button>
        </div>
        <i />
        {!annual && (
          <Tabs
            items={["P&L", "Return", "Balance"]}
            value={mode}
            on={setMode}
          />
        )}
        <Tabs items={["Month", "Year"]} value={view} on={setView} />
      </section>
      <section className="cal-summary">
        <div>
          <small>{annual ? "Year" : "Month"} P&L</small>
          <strong className={tone(stats.cents)}>{dollars(stats.cents)}</strong>
          <small>
            {pct(stats.change)} · {ordersText(stats.fills)}
          </small>
        </div>
        <div>
          <small>Winning days</small>
          <strong>{((100 * stats.wins) / visible.length).toFixed(1)}%</strong>
          <small>
            {stats.wins} up · {stats.losses} down · {stats.flat} flat
          </small>
        </div>
        {[stats.best, stats.worst].map((d, i) => (
          <button key={i} onClick={() => inspect(d.date)}>
            <small>{i ? "Worst" : "Best"} day</small>
            <strong className={tone(d.cents)}>{dollars(d.cents)}</strong>
            <small>{label(d.date)}</small>
          </button>
        ))}
        <div>
          <small>Longest streaks</small>
          <strong>
            <span className="up">{stats.longWin}W</span> /{" "}
            <span className="down">{stats.longLoss}L</span>
          </strong>
          <small>{visible.length} sessions</small>
        </div>
      </section>
      <div className={annual ? "year-layout" : "month-layout"}>
        <section className="calendar-body">
          <div className="bar">
            <h3>
              {annual
                ? "Daily returns · " + year
                : mode === "Balance"
                  ? "Closing balance"
                  : mode === "Return"
                    ? "Daily return"
                    : "Daily profit and loss"}
            </h3>
            <div className="heat-key">
              Loss <span /> Flat <span /> Gain
            </div>
          </div>
          <div className={annual ? "year-grid" : "month-wrap"}>
            {annual ? months.map((m) => grid(year + "-" + m)) : grid(month)}
          </div>
          <p>
            {annual
              ? "Select any session to open its month. "
              : "Select a day for order details. "}
            Color intensity follows absolute daily return within this{" "}
            {annual ? "year" : "month"}. Unshaded dates have no session.
          </p>
        </section>
        {!annual && <Details day={selected} />}
      </div>
      <details className="info">
        <summary>How results are calculated</summary>
        <p>
          Daily P&L is the difference between consecutive closing account values
          rounded to cents. The first session starts with the simulated cash
          allocation. Balances include holdings and cash. Fees are already
          included. Returns use unrounded equity. Weekly figures cover only the
          days in this month.
        </p>
        <p>
          Winning days include all sessions in the denominator. Flat days break
          streaks. Weekends and holidays do not. Streaks start at the beginning
          of the displayed period.
        </p>
      </details>
    </>
  );
}
type PickValue = { cents: number; balance?: number; change: number };
