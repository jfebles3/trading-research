export type Order = {
  session: string;
  rule: string;
  symbol: string;
  side: string;
  status: string;
  open: number;
  qty: number;
  cost: number;
  pnl: number | null;
};
export type Day = {
  date: string;
  before: number;
  balance: number;
  cents: number;
  change: number;
  orders: Order[];
  fills: number;
};

// Round endpoints, not each raw difference, so the displayed amounts reconcile.
export function sessions(
  equity: { date: string; [key: string]: unknown }[],
  cash: number,
  orders: Order[],
  rule: string,
): Day[] {
  const journal = new Map<string, Order[]>();
  for (const order of orders) {
    if (order.rule !== rule) continue;
    if (!journal.has(order.session)) journal.set(order.session, []);
    journal.get(order.session)!.push(order);
  }
  return equity.map((row, i) => {
    const date = row.date.slice(0, 10);
    const before = i ? Number(equity[i - 1][rule]) : cash;
    const balance = Number(row[rule]);
    const orders = journal.get(date) ?? [];
    return {
      date,
      before,
      balance,
      cents: Math.round(balance * 100) - Math.round(before * 100),
      change: 100 * (balance / before - 1),
      orders,
      fills: orders.filter((x) => x.status === "filled").length,
    };
  });
}

export function period(days: Day[]) {
  let wins = 0,
    losses = 0,
    win = 0,
    loss = 0,
    longWin = 0,
    longLoss = 0,
    fills = 0,
    cents = 0;
  let best = days[0],
    worst = days[0];
  for (const d of days) {
    fills += d.fills;
    cents += d.cents;
    if (d.cents > best.cents) best = d;
    if (d.cents < worst.cents) worst = d;
    if (d.cents > 0) wins++;
    if (d.cents < 0) losses++;
    win = d.cents > 0 ? win + 1 : 0;
    loss = d.cents < 0 ? loss + 1 : 0;
    longWin = Math.max(longWin, win);
    longLoss = Math.max(longLoss, loss);
  }
  const balance = days.at(-1)?.balance;
  const change = days.length ? 100 * (balance! / days[0].before - 1) : 0;
  return {
    wins,
    losses,
    flat: days.length - wins - losses,
    longWin,
    longLoss,
    fills,
    cents,
    best,
    worst,
    balance,
    change,
  };
}

export function weeks(month: string) {
  const [y, m] = month.split("-").map(Number);
  const count = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const offset = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7;
  const rows: string[][] = [];
  for (let monday = 1 - offset; monday <= count; monday += 7) {
    const dates = Array.from({ length: 5 }, (_, i) => {
      const n = monday + i;
      return n > 0 && n <= count
        ? month + "-" + String(n).padStart(2, "0")
        : "";
    });
    if (dates.some(Boolean)) rows.push(dates);
  }
  return rows;
}
