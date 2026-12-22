import { useEffect, useState } from "react";
import { ArrowRight, Download, RefreshCw } from "lucide-react";
import { api, Data, download, Metric } from "./report";
import { Table, useAction } from "./shared";
import { money, num, pct } from "./chart";
import { go, Page } from "./routes";

function Review({
  p,
  decisions,
  saved,
}: {
  p: Data;
  decisions: string[];
  saved: (rows: Data[]) => void;
}) {
  const [note, edit] = useState("");
  const [decision, decide] = useState(p.reviews[0]?.decision ?? decisions[0]);
  const { busy, run, alert } = useAction();
  return (
    <section className="pad">
      <h3>Review journal · {p.reviews.length}</h3>
      <p>
        These decisions organize your reviews only. They leave trials, approvals
        and paper orders unchanged.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const rows = await api<Data[]>("strategy-review", {
              id: p.id,
              decision,
              note,
            });
            saved(rows);
            edit("");
          });
        }}
      >
        <textarea
          aria-label="Review note"
          placeholder="What did you learn? What would change your decision?"
          value={note}
          required
          maxLength={1200}
          rows={3}
          disabled={busy}
          onChange={(e) => edit(e.target.value)}
        />
        <div className="inline">
          <select
            aria-label="Review decision"
            value={decision}
            disabled={busy}
            onChange={(e) => decide(e.target.value)}
          >
            {decisions.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
          <button className="primary" disabled={busy || !note.trim()}>
            {busy ? "Saving…" : "Save review"}
          </button>
        </div>
      </form>
      {alert}
      {p.reviews.map((r: Data, i: number) => (
        <div className="reviewNote" key={i}>
          <b>{r.decision}</b> <small>{r.time} UTC</small>
          <p>{r.note}</p>
        </div>
      ))}
    </section>
  );
}

function Evidence({ p }: { p: Data }) {
  const destination: Page = p.admitted.length
    ? "Data & Health"
    : p.waiting
      ? "Shared memory"
      : p.trials.length || p.approved || (p.configured.length && p.runs.length)
        ? "Forward testing"
        : p.configured.length
          ? "Backtesting"
          : "Shared memory";
  return (
    <>
      <section className="pad">
        <div className="inline">
          <h2>{p.name}</h2>
          <span className="process">{p.status}</span>
          <i />
          <button
            className="outline"
            onClick={() =>
              download(
                "strategy-" + p.id.slice(0, 10) + ".json",
                JSON.stringify(p, null, 2),
              )
            }
          >
            <Download />
            Profile
          </button>
        </div>
        <small>
          {p.family} · {p.spec.type} · Signal {p.id.slice(0, 10)}
          {p.aliases.length
            ? " · Also recorded as " + p.aliases.join(", ")
            : ""}
        </small>
        <div className="managerNext">
          <p>{p.next}</p>
          <button className="link" onClick={() => go(destination)}>
            {destination}
            <ArrowRight />
          </button>
        </div>
        <div className="specs">
          <Metric label="Research">
            {p.research.find((e: Data) => !e.locked)?.verdict ?? "—"}
          </Metric>
          <Metric label="Backtests">{p.runs.length}</Metric>
          <Metric label="Locked check">
            {p.locked ?? (p.waiting ? "Pending" : "—")}
          </Metric>
          <Metric label="Forward trials">{p.trials.length}</Metric>
          <Metric label="Paper">
            {p.admitted.length ? "Admitted" : "Off"}
          </Metric>
        </div>
        <details>
          <summary>
            Rule settings · {p.configured.length ? "Configured" : "Historical"}
          </summary>
          <pre>{JSON.stringify(p.spec, null, 2)}</pre>
        </details>
      </section>
      {!!p.trials.length && (
        <section>
          <div className="bar">
            <h3>Forward testing</h3>
            <small>Frozen criteria per trial</small>
          </div>
          {p.trials.map((t: Data) => (
            <div className="pad managerTrial" key={t.id + t.name}>
              <div className="inline">
                <b>{t.universe}</b>
                <small>
                  {t.risk} · {t.id.slice(0, 8)}
                </small>
                <i />
                <strong>{t.result}</strong>
              </div>
              <progress
                aria-label={t.universe + " sessions"}
                value={t.sessions}
                max={t.target}
              />
              <div className="inline">
                <span>
                  {t.sessions} / {t.target} sessions
                </span>
                <i />
                <span>
                  {t.trades} / {t.required} separate trades
                </span>
              </div>
              <small>
                {t.start} — {t.end} ·{" "}
                {t.through
                  ? "Graded through " + t.through
                  : "Awaiting completed sessions"}
              </small>
              <p>
                Beat {[...t.benchmarks, t.control].filter(Boolean).join(", ")}{" "}
                without a drawdown pause.
              </p>
              {t.sessions > 0 && (
                <Table
                  data={[
                    {
                      Return: pct(t.return_pct),
                      Drawdown: pct(t.drawdown_pct),
                      Sharpe: num(t.sharpe),
                      "Lead (pp)": num(t.lead),
                      Paused: t.paused ? "Yes" : "No",
                    },
                  ]}
                />
              )}
            </div>
          ))}
        </section>
      )}
      {!!p.paper.length && (
        <section className="pad">
          <h3>Recorded paper sessions</h3>
          <p>
            Paper records match configured names only. Older sessions may use
            different settings.
            {p.portfolio_pause && " Portfolio pause recorded."}
          </p>
          <Table
            data={p.paper.map((r: Data) => ({
              Name: r.name,
              Sessions: r.sessions,
              Latest: r.date,
              Equity: money(r.equity),
              Paused: r.paused ? "Yes" : "No",
            }))}
          />
        </section>
      )}
      {!!p.exits.length && (
        <section className="pad">
          <h3>Queue history</h3>
          <Table
            data={p.exits.map((e: Data) => ({
              "Time (UTC)": e.time,
              Rule: e.name,
              Decision: e.action,
            }))}
          />
        </section>
      )}
      {!!p.research.length && (
        <section className="pad">
          <h3>Research history</h3>
          {p.research.map((e: Data, i: number) => (
            <details className="method" key={i} open={i === 0}>
              <summary>
                {e.time?.slice(0, 10)} · {e.group} ·{" "}
                {e.locked ? "Locked check" : "Research"} · {e.verdict}
              </summary>
              <p>{e.note}</p>
              <p>
                {e.name} · {e.origin} · {e.settings} settings in the original sweep
              </p>
              {e.checks
                .filter((c: Data) => !e.locked || c.check === "Locked years")
                .map((c: Data) => (
                  <div className="managerCheck" key={c.check}>
                    <span className={c.passed ? "up" : "down"}>
                      {c.passed ? "Pass" : "Fail"}
                    </span>
                    <b>{c.check}</b>
                    <span>{c.detail}</span>
                  </div>
                ))}
            </details>
          ))}
        </section>
      )}
      {!!p.runs.length && (
        <section className="pad">
          <h3>Active backtests</h3>
          <Table
            data={p.runs.map((r: Data) => ({
              Through: r.end,
              Universe: r.universe,
              Risk: r.risk,
              Source: r.source,
              Run: r.final ? "Final" : "Replay",
              Return: pct(r.return_pct),
              Drawdown: pct(r.drawdown_pct),
              Sharpe: num(r.sharpe),
              Trades: r.completed,
            }))}
          />
        </section>
      )}
    </>
  );
}

export function StrategyManager() {
  const [data, set] = useState<Data>();
  const [query, search] = useState(""),
    [status, filter] = useState(""),
    [review, show] = useState(""),
    [id, select] = useState("");
  const { busy, run, alert } = useAction();
  const refresh = () => run(async () => set(await api("strategy-manager")));
  useEffect(() => {
    refresh();
  }, []);
  const profiles: Data[] = data?.profiles ?? [];
  const visible = profiles.filter(
    (p) =>
      (!status || status === p.status) &&
      (!review || review === (p.reviews[0]?.decision ?? "Unreviewed")) &&
      [
        p.name,
        ...p.aliases,
        p.family,
        p.spec.type,
        p.id,
        ...p.trials.map((t: Data) => t.universe),
        ...p.runs.map((r: Data) => r.universe),
        ...p.research.map((e: Data) => e.group),
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const active = visible.find((p) => p.id === id) ?? visible[0];
  return (
    <>
      {alert}
      <section className="pad">
        <div className="inline">
          <h2>Strategy Manager</h2>
          <small>
            {data
              ? visible.length + " of " + profiles.length + " signals"
              : "Loading profiles…"}
          </small>
          <i />
          <button className="outline" onClick={refresh} disabled={busy}>
            <RefreshCw />
            Refresh
          </button>
        </div>
        <div className="inline">
          <input
            className="managerSearch"
            aria-label="Search strategies"
            placeholder="Search name, family, universe or ID"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
          <select
            aria-label="Filter by status"
            value={status}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">All statuses</option>
            {[...new Set(profiles.map((p) => p.status))].sort().map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select
            aria-label="Filter by review decision"
            value={review}
            onChange={(e) => show(e.target.value)}
          >
            <option value="">All reviews</option>
            {["Unreviewed", ...(data?.decisions ?? [])].map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
          <button
            className="link"
            onClick={() => {
              search("");
              filter("");
              show("");
            }}
          >
            Clear
          </button>
        </div>
        <small>
          Matching signals share a profile. Each trial keeps its own verdict.
          Archived and development runs are excluded.
        </small>
      </section>
      {data && !active && (
        <section className="pad">No matching strategies.</section>
      )}
      {active && (
        <div className="managerLayout">
          <section className="managerList" aria-label="Strategies">
            {visible.map((p) => (
              <button
                key={p.id}
                aria-pressed={active.id === p.id}
                onClick={() => select(p.id)}
              >
                <b>{p.name}</b>
                <small>
                  {p.family} · {p.id.slice(0, 7)}
                </small>
                <span>
                  {p.status}
                  {p.reviews.length ? " · " + p.reviews[0].decision : ""}
                </span>
              </button>
            ))}
          </section>
          <div className="managerProfile" key={active.id}>
            <Evidence p={active} />
            <Review
              p={active}
              decisions={data!.decisions}
              saved={(reviews) => {
                set(
                  (old) =>
                    old && {
                      ...old,
                      profiles: old.profiles.map((p: Data) =>
                        p.id === active.id ? { ...p, reviews } : p,
                      ),
                    },
                );
                show("");
                select(active.id);
              }}
            />
          </div>
        </div>
      )}
    </>
  );
}
