import { useState } from "react";
import { CheckCircle2, Clock3, XCircle } from "lucide-react";
import { Metric, useData } from "./report";
import { colorOf, num, pct } from "./chart";
import {
  Checkpoint,
  Listing,
  Status,
  Strategy,
  board,
  geometry,
  label,
  ratio,
  sessionsText,
  shortHash,
  statusInfo,
  tradesText,
  verdictNote,
} from "./checkpoints";

const icons = { passed: CheckCircle2, failed: XCircle, pending: Clock3 };

function Badge({ status }: { status: Status }) {
  const Icon = icons[status];
  return (
    <b className={"cpBadge " + status}>
      <Icon size={14} aria-hidden="true" /> {statusInfo[status].symbol} {statusInfo[status].word}
    </b>
  );
}

function Bar({ name, done, total, text }: { name: string; done: number; total: number; text: string }) {
  return (
    <div className="cpBar">
      <span>{name}</span>
      <progress max={total} value={Math.min(done, total)} aria-label={`${name}: ${text}`} />
      <small>
        {text} ({Math.round(100 * ratio(done, total))}%)
      </small>
    </div>
  );
}

// Hand-drawn SVG, not lightweight-charts: the shaded frozen window and its start and end rules need exact
// date positions that the Plot component does not expose.
function Curve({ c }: { c: Checkpoint }) {
  const g = geometry(c, 720, 260);
  if (!g)
    return (
      <p className="cpEmpty">
        No curve yet. The first evaluation saves one after a graded session.
      </p>
    );
  const win = g.x0 != null && g.x1 != null;
  return (
    <figure className="cpFigure">
      <svg
        viewBox="0 0 720 260"
        role="img"
        aria-label={`Cumulative return, ${g.first} to ${g.last}. Frozen window ${c.window.start ?? "unknown"} to ${c.window.end ?? "not yet dated"}.`}
      >
        {win && <rect className="cpWin" x={g.x0!} y={14} width={Math.max(0, g.x1! - g.x0!)} height={220} />}
        {g.ticks.map((t) => (
          <g key={t.label}>
            <line className="cpGrid" x1={52} x2={708} y1={t.y} y2={t.y} />
            <text x={48} y={t.y + 4} textAnchor="end">
              {t.label}
            </text>
          </g>
        ))}
        <line className="cpZero" x1={52} x2={708} y1={g.zeroY} y2={g.zeroY} />
        {g.x0 != null && (
          <g className="cpMark">
            <line x1={g.x0} x2={g.x0} y1={14} y2={234} />
            <text x={g.x0 + 4} y={26}>Window start {c.window.start}</text>
          </g>
        )}
        {g.x1 != null && (
          <g className="cpMark">
            <line x1={g.x1} x2={g.x1} y1={14} y2={234} />
            <text x={g.x1 - 4} y={40} textAnchor="end">Window end {c.window.end}</text>
          </g>
        )}
        {g.series.map((s, i) => (
          <polyline
            key={s.name}
            points={s.points}
            fill="none"
            stroke={colorOf(s.name)}
            strokeWidth={i === 0 ? 2.5 : 1.5}
            strokeDasharray={i === 0 ? undefined : "5 3"}
          />
        ))}
        <text x={52} y={254}>{g.first}</text>
        <text x={708} y={254} textAnchor="end">{g.last}</text>
      </svg>
      <figcaption>
        <ul className="cpLegend">
          {g.series.map((s, i) => (
            <li key={s.name}>
              <i style={{ background: colorOf(s.name) }} aria-hidden="true" />
              {s.name} {pct(s.last)} {i === 0 ? "(solid)" : "(dashed)"}
            </li>
          ))}
        </ul>
        {g.endBeyond && <small>The shaded frozen window runs past the saved data. The curve fills in as sessions are graded.</small>}
      </figcaption>
    </figure>
  );
}

function Detail({ c }: { c: Checkpoint }) {
  return (
    <section aria-label={label(c)}>
      <div className="bar">
        <h3>{label(c)}</h3>
        <Badge status={c.status} />
      </div>
      <div className="pad">
        <div className="grid">
          <Metric label="Sessions graded">{sessionsText(c)}</Metric>
          <Metric label="Window">
            {c.window.start ?? "?"} to {c.window.end ?? "after " + c.window.sessions + " sessions"}
          </Metric>
          <Metric label="Data through">{c.as_of ?? "none yet"}</Metric>
        </div>
        <p role="status">
          {verdictNote(c)} {c.reason}
        </p>
        {c.stale && (
          <p className="cpStale" role="status">
            Stale: the latest saved evaluation is {c.sessions_behind} session{c.sessions_behind === 1 ? "" : "s"} behind
            the price data. Run the trial update to catch up. This page never does.
          </p>
        )}
        {!c.frozen && (
          <p className="cpNote">
            The AI trial has no registration record. Its rules are read from config.toml, so the fingerprint below proves
            what was reported now, not what was frozen then.
          </p>
        )}
        <Bar name="Sessions" done={c.window.done} total={c.window.sessions} text={sessionsText(c)} />
        {c.strategies.map((s) => (
          <StrategyRow key={s.name} s={s} c={c} />
        ))}
        <h4>{c.kind === "AI forward trial" ? "AI trial" : "Trial"} versus benchmarks, with the frozen window marked</h4>
        <Curve c={c} />
        <p className="cpHash">
          Rule fingerprint <code>{shortHash(c.rule_hash)}</code>
          {c.engine && (
            <>
              {" "}
              · engine <code>{shortHash(c.engine)}</code>
            </>
          )}
          <br />
          <small>{c.criteria}</small>
        </p>
      </div>
    </section>
  );
}

function StrategyRow({ s, c }: { s: Strategy; c: Checkpoint }) {
  return (
    <div className="cpStrategy">
      <div className="cpHead">
        <b>{s.name}</b>
        <Badge status={s.status} />
        <span>
          {s.return_pct == null ? "no return yet" : pct(s.return_pct)}
          {s.paused && " · drawdown pause hit"}
        </span>
      </div>
      <Bar name={s.name + " trades"} done={s.trades} total={s.minimum} text={tradesText(s)} />
      <Bar name={s.name + " window"} done={c.window.done} total={c.window.sessions} text={sessionsText(c)} />
      {s.comparisons.length > 0 && (
        <div className="scroll">
          <table>
            <caption>{s.name} against every frozen benchmark and its control</caption>
            <thead>
              <tr>
                <th>Versus</th>
                <th>Kind</th>
                <th>Their return</th>
                <th>Lead (pp)</th>
                <th>Ahead</th>
              </tr>
            </thead>
            <tbody>
              {s.comparisons.map((x) => (
                <tr key={x.name}>
                  <td>{x.name}</td>
                  <td>{x.kind}</td>
                  <td>{pct(x.return_pct)}</td>
                  <td>{num(x.lead_pp)}</td>
                  <td>{x.ahead ? "✓ Ahead" : "✕ Behind"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {s.warnings.map((w) => (
        <p key={w} className="cpWarn">
          Watch: {w} Not a verdict.
        </p>
      ))}
    </div>
  );
}

function Board({ items, pick, cur }: { items: Checkpoint[]; pick: (id: string) => void; cur: string }) {
  const n = board(items);
  return (
    <section>
      <div className="bar">
        <h3>Status board</h3>
        <small>
          {n.passed} passed · {n.failed} failed · {n.pending} pending
        </small>
      </div>
      <div className="scroll">
        <table className="cpBoard">
          <thead>
            <tr>
              <th>Trial</th>
              <th>Status</th>
              <th>Sessions</th>
              <th>Trades against minimum</th>
              <th>Data through</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr key={c.id} aria-selected={c.id === cur}>
                <td>
                  <button type="button" className="link" onClick={() => pick(c.id)} aria-pressed={c.id === cur}>
                    {label(c)}
                  </button>
                  <br />
                  <small>{c.kind}</small>
                </td>
                <td>
                  <Badge status={c.status} />
                </td>
                <td>{sessionsText(c)}</td>
                <td>{c.strategies.map((s) => `${s.name} ${s.trades}/${s.minimum}`).join(" · ")}</td>
                <td>
                  {c.as_of ?? "none"}
                  {c.stale && " (stale)"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function Checkpoints() {
  const list = useData<Listing>("checkpoints"),
    [mode, setMode] = useState<"real" | "synthetic">("real"),
    [sel, pick] = useState("");
  if (!list) return <section className="pad">Loading saved checkpoints…</section>;
  const demo = list.synthetic.flatMap((r) => r.items),
    items = mode === "real" ? list.real : demo,
    cur = items.find((i) => i.id === sel) ?? items[0];
  return (
    <>
      <section>
        <div className="bar">
          <h3>Independent checkpoints</h3>
          <small>Progress only. Reads saved records and never grades, registers or updates a trial.</small>
        </div>
        <div className="pad">
          <div role="group" aria-label="Data shown" className="cpMode">
            <button type="button" aria-pressed={mode === "real"} onClick={() => setMode("real")}>
              Real trials ({list.real.length})
            </button>
            <button type="button" aria-pressed={mode === "synthetic"} onClick={() => setMode("synthetic")}>
              Synthetic demo ({demo.length})
            </button>
          </div>
        </div>
      </section>
      {mode === "synthetic" && (
        <div className="wfSynthetic" role="status">
          <b>Synthetic data. Not market evidence.</b> Hand-built fixtures that show how incomplete, failed and passing
          trials look. They are not your registered trials.
        </div>
      )}
      {!items.length ? (
        <section className="pad">
          <h3>{mode === "real" ? "No registered trials" : "No synthetic demo saved"}</h3>
          <p>
            {mode === "real" ? (
              "Register a forward trial under Forward Testing. It shows here as pending until sessions are graded."
            ) : (
              <>
                Run <code>python -m trading_research.backtest.checkpoints --synthetic</code> to save labelled fixtures.
              </>
            )}
          </p>
        </section>
      ) : (
        <>
          <Board items={items} pick={pick} cur={cur.id} />
          <Detail key={mode + cur.id} c={cur} />
        </>
      )}
    </>
  );
}
