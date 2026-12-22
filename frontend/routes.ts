export const workspaces = [
  {
    title: "Command Desk",
    path: "desk",
    sections: [["Command Desk", "Command Desk"]],
  },
  {
    title: "Research Lab",
    path: "research",
    sections: [
      ["Quant Research", "Quant research"],
      ["Models", "Models"],
      ["AI Research", "AI research"],
      ["Shared Memory", "Shared memory"],
      ["AI Forward Trial", "AI trial"],
    ],
  },
  {
    title: "Validation Lab",
    path: "validation",
    sections: [
      ["Performance", "Overview", "Strategies"],
      ["Calendar", "Calendar"],
      ["Quant Lab", "Quant Lab"],
      ["Backtesting", "Backtesting", "Intraday CSV"],
      ["Walk-forward", "Walk-forward"],
      ["Stress tests", "Stress tests"],
      ["Forward Testing", "Forward testing"],
      ["Checkpoints", "Checkpoints"],
      ["History", "History", "Archived study"],
    ],
  },
  {
    title: "Portfolio Desk",
    path: "portfolio",
    sections: [
      ["Strategy Manager", "Strategy Manager"],
      ["Simulation books", "Simulation books"],
      ["Allocation", "Allocation"],
    ],
  },
  {
    title: "Trading & Operations",
    path: "ops",
    sections: [
      ["Paper Execution", "Paper trading"],
      ["Market", "Market"],
      ["Data & Health", "Data & Health"],
      ["Settings & Limits", "Settings"],
    ],
  },
  {
    title: "Gold Desk",
    path: "gold",
    sections: [
      ["Gold data", "Gold data"],
      ["Gold charts", "Gold charts"],
    ],
  },
] as const;
type Leaves<T> = T extends readonly [string, ...infer P] ? P[number] : never;
export type Page = Leaves<(typeof workspaces)[number]["sections"][number]>;
export const detail: Partial<Record<Page, string>> = {
  Backtesting: "Daily Backtest",
  History: "Saved Runs",
  "Archived study": "Archived Study",
};
export const routes = workspaces.flatMap((workspace, index) =>
  workspace.sections.flatMap((section) =>
    section.slice(1).map((value) => {
      const page = value as Page;
      const slug = page
        .toLowerCase()
        .replaceAll(" & ", "-")
        .replaceAll(" ", "-");
      return {
        index,
        workspace,
        section,
        page,
        hash: "#/" + workspace.path + (index ? "/" + slug : ""),
      };
    }),
  ),
);
export function resolve(hash: string) {
  if (hash === "#/ai/strategy-manager") hash = "#/portfolio/strategy-manager";
  else hash = hash.replace(/^#\/ai\//, "#/research/");
  return routes.find((r) => r.hash === hash) ?? routes[0];
}
export function go(page: Page) {
  location.hash = routes.find((r) => r.page === page)!.hash;
}
