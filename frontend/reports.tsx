import { useState } from "react";

import { money, pct } from "./chart";
import { Data, Report, Market, Tabs, useData, download } from "./report";
import { Lab } from "./lab";
import { Calendar } from "./calendar";
import { Table, Morning } from "./shared";
import { Page } from "./routes";
const label = (run: Data) =>
  run.universe +
  " · " +
  run.risk_profile +
  " · " +
  run.id +
  (run.final_check ? " · final check" : "");
export function Archived({
  rule,
  select,
}: {
  rule: string;
  select: (s: string) => void;
}) {
  const a = useData<Data>("archive"),
    [period, set] = useState("Later");
  if (!a) return <p>Loading archive…</p>;
  const equity = Object.entries(a.curves[period]).map(
    ([date, v]: [string, any]) => ({
      ...v,
      date: date.length === 7 ? date + "-01" : date,
    }),
  );
  const intraday = ["5", "15"].includes(period);
  return (
    <>
      <div className="bar">
        <h3>Alpaca SIP study through {a.provider.end}</h3>
        <Tabs
          items={["Early", "Later", "5 min", "15 min"]}
          value={intraday ? period + " min" : period}
          on={(s) => set(s.split(" ")[0])}
        />
        <button onClick={() => download("evidence.json", JSON.stringify(a))}>
          Export study
        </button>
      </div>
      {intraday ? (
        <>
          <Morning
            result={{
              summary: a.intraday.find((x: Data) => x.bars === Number(period)),
              equity,
              minutes: period,
            }}
          />
          <Table
            data={a.intraday.filter((x: Data) => x.bars === Number(period))}
          />
        </>
      ) : (
        <>
          <Market
            r={{
              meta: {
                example: true,
                plan: a.plan,
                universe: "Alpaca SIP archive",
                risk_profile: "original",
                start: equity[0].date.slice(0, 7),
                end: equity.at(-1).date.slice(0, 7),
              },
              summary: a.daily.filter((x: Data) => x.period === period),
              equity,
            }}
            rule={rule}
            select={select}
          />
          <p>
            Month-end values indexed by month. This historical watchlist was
            chosen with hindsight.
          </p>
          {period === "Later" && (
            <>
              <h3>Cost and parameter stress</h3>
              <Table data={a.stress.filter((x: Data) => x.rule === rule)} />
              <h3>Sector results</h3>
              <Table data={a.sectors} />
            </>
          )}
          <h3>Calendar years</h3>
          <Table
            data={a.years.filter(
              (x: Data) => Number(x.year) >= 2022 === (period === "Later"),
            )}
          />
        </>
      )}
    </>
  );
}
export function Saved({
  init,
  page,
  rule,
  select,
}: {
  init: Data;
  page: Page;
  rule: string;
  select: (s: string) => void;
}) {
  const [id, set] = useState<string>(init.runs[0].id),
    [other, compare] = useState("");
  const r = useData<Report>("run", { id }),
    second = useData<Report>(other ? "run" : "", { id: other });
  if (!r) return <p>Loading comparison…</p>;
  if (page === "Quant Lab") return <Lab r={r} rule={rule} select={select} />;
  if (page === "Calendar")
    return (
      <Calendar
        key={id}
        r={r}
        rule={rule}
        select={select}
        runs={init.runs}
        changeRun={set}
      />
    );
  return (
    <>
      {page === "History" && (
        <>
          <div className="fields">
            <label>
              Saved comparison
              <select
                value={id}
                onChange={(e) => {
                  set(e.target.value);
                  compare("");
                }}
              >
                {init.runs.map((x: Data) => (
                  <option key={x.id} value={x.id}>
                    {label(x)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Compare with
              <select value={other} onChange={(e) => compare(e.target.value)}>
                <option value="">Single run</option>
                {init.runs
                  .filter((x: Data) => x.id !== id)
                  .map((x: Data) => (
                    <option key={x.id} value={x.id}>
                      {label(x)}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          {second && (
            <div className="fields">
              {[r, second].map((x) => (
                <section key={x.id} className="pad">
                  <h3>
                    {x.meta.universe} · {x.meta.risk_profile}
                  </h3>
                  <p>
                    {x.meta.start} — {x.meta.end} ·{" "}
                    {money(x.meta.plan.starting_cash)}
                  </p>
                  <Table
                    data={x.summary.map((y) => ({
                      rule: y.rule,
                      net: pct(y.return_pct),
                      drop: pct(y.drawdown_pct),
                      Sharpe: y.sharpe,
                    }))}
                  />
                </section>
              ))}
            </div>
          )}
        </>
      )}
      <Market
        r={r}
        rule={rule}
        select={select}
        strategies={page === "Strategies"}
      />
    </>
  );
}
