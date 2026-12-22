import { Data } from "./report";
import { Table } from "./shared";
import {
  STATUSES,
  families,
  limitText,
  mapGrid,
  meterText,
  shape,
} from "./library";

const CELL = 36,
  LEFT = 54,
  TOP = 12;

function TriedMap({ rows, label }: { rows: Data[]; label: string }) {
  if (!rows.length)
    return (
      <p className="libEmpty">
        No attempts recorded yet. Each setting a run sweeps will appear here.
      </p>
    );
  const g = mapGrid(rows as any),
    width = LEFT + g.xs.length * CELL + 8,
    height = TOP + g.ys.length * CELL + 30;
  return (
    <>
      <svg
        className="libMap"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${label}: ${rows.length} settings tried across ${g.xKey}${g.yKey ? " and " + g.yKey : ""}`}
        style={{ maxWidth: width * 1.6 }}
      >
        {g.xs.map((x, i) => (
          <text
            key={x}
            x={LEFT + i * CELL + CELL / 2}
            y={height - 10}
            textAnchor="middle"
          >
            {x}
          </text>
        ))}
        {g.ys.map((y, j) => (
          <text
            key={String(y)}
            x={LEFT - 8}
            y={TOP + j * CELL + CELL / 2 + 4}
            textAnchor="end"
          >
            {y ?? ""}
          </text>
        ))}
        <text x={LEFT} y={height - 0} className="libAxis">
          {g.xKey}
        </text>
        {g.yKey && (
          <text x={0} y={TOP + 8} className="libAxis">
            {g.yKey}
          </text>
        )}
        {g.cells.map((c) => {
          const cx = LEFT + g.xs.indexOf(c.x) * CELL + CELL / 2,
            cy = TOP + g.ys.indexOf(c.y) * CELL + CELL / 2;
          return (
            <g key={c.x + "|" + c.y} className={"libCell " + c.status}>
              <title>
                {`${g.xKey} ${c.x}${g.yKey ? `, ${g.yKey} ${c.y}` : ""}: ${c.status}${c.duplicates ? `, repeated ${c.duplicates}x` : ""} (${[...new Set(c.attempts)].join(", ")})`}
              </title>
              <rect
                x={cx - CELL / 2 + 2}
                y={cy - CELL / 2 + 2}
                width={CELL - 4}
                height={CELL - 4}
              />
              <path d={shape(c.status, cx, cy, 7)} />
              {c.duplicates > 0 && c.status !== "duplicate" && (
                <text
                  x={cx + CELL / 2 - 4}
                  y={cy - CELL / 2 + 12}
                  textAnchor="end"
                  className="libRepeat"
                >
                  ×{c.duplicates}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <ul className="libLegend">
        {STATUSES.map((s) => (
          <li key={s}>
            <svg
              width="18"
              height="18"
              viewBox="0 0 18 18"
              aria-hidden="true"
              className={"libCell " + s}
            >
              <path d={shape(s, 9, 9, 6)} />
            </svg>
            {s === "passed"
              ? "Passed (Robust attempt)"
              : s === "failed"
                ? "Failed, fragile or errored"
                : "Duplicate (repeat, not charged)"}
          </li>
        ))}
      </ul>
      <details>
        <summary>Tried settings as a table</summary>
        <Table
          data={rows.map((r) => ({
            ...r.params,
            status: r.status,
            attempt: r.attempt,
            result: r.verdict,
          }))}
        />
      </details>
    </>
  );
}

export function AlgorithmLibrary({ library }: { library: Data[] }) {
  return (
    <>
      {library.some(item => item.synthetic) && <div className="wfSynthetic" role="status">Synthetic settings. Not market evidence.</div>}
      <h3>Algorithm library v{library[0]?.version ?? 2}</h3>
      <p>
        Every entry is a fixed hypothesis over named inputs with period limits
        and a lifetime search budget. Each distinct setting backtested, passed
        or not, spends the budget. Repeats are shown and cost nothing.
        Each color shows the overall attempt verdict for the settings it swept.
        Individual settings receive no separate approval.
      </p>
      <div className="libCards">
        {families(library).map((f: Data) => (
          <article className="libCard" key={f.family}>
            <h4>{f.family}</h4>
            <small>{f.entries.join(" · ")}</small>
            <p>{f.hypothesis}</p>
            <dl>
              <dt>Inputs</dt>
              <dd>
                {f.inputs.map((i: string) => (
                  <code key={i}>{i}</code>
                ))}
                {f.missing.length > 0 && (
                  <strong className="Warning">
                    {" "}
                    Unavailable: missing {f.missing.join(", ")}
                  </strong>
                )}
              </dd>
              <dt>Available</dt>
              <dd>{f.availability}</dd>
              <dt>Limits</dt>
              <dd>{limitText(f.limits)}</dd>
              <dt>Control</dt>
              <dd>
                {f.control.kind}
                {f.control.seed !== null && `, seed ${f.control.seed}`}.{" "}
                {f.control.description} Performance comparison pending.
                <div>Buy <code>{f.control.buy}</code></div>
                <div>Sell <code>{f.control.sell}</code></div>
              </dd>
            </dl>
            <label>
              Search budget
              <progress
                aria-label={f.family + " search budget"}
                value={f.budget.used}
                max={f.budget.limit}
              />
            </label>
            <span>{meterText(f.budget)}</span>
            <TriedMap rows={f.tried} label={f.family} />
          </article>
        ))}
      </div>
    </>
  );
}
