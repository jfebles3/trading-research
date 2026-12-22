type Point = Record<string, any>;
export function compareCurves(run: Point[], trial: Point[]) {
  const byDay = new Map(
    trial.filter((t) => t.valued_at).map((t) => [t.valued_at.slice(0, 10), t]),
  );
  const common = run.flatMap((r) => {
    const date = r.date.slice(0, 10),
      t = byDay.get(date);
    if (!t || ![r["Equal portfolio"], t.AI, t.SPY].every(Number.isFinite))
      return [];
    return [
      {
        date,
        "Equal portfolio": r["Equal portfolio"],
        "AI trial": t.AI,
        SPY: t.SPY,
      },
    ];
  });
  const first = common[0];
  if (
    common.length < 2 ||
    ![first["Equal portfolio"], first["AI trial"], first.SPY].every(
      (n) => n > 0,
    )
  )
    return [];
  return common.map((r) => ({
    date: r.date,
    "Equal portfolio":
      100 * (r["Equal portfolio"] / first["Equal portfolio"] - 1),
    "AI trial": 100 * (r["AI trial"] / first["AI trial"] - 1),
    SPY: 100 * (r.SPY / first.SPY - 1),
  }));
}
