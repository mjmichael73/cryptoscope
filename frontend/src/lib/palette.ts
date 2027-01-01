/**
 * Command palette data model, fuzzy matching, and grouping.
 *
 * The palette is a pure layer: React components collect the data and navigate,
 * while every scoring/filtering decision lives here so it can be unit-tested.
 */

export type PaletteGroup =
  | "Pages"
  | "Actions"
  | "Symbols"
  | "Watchlists"
  | "Alert rules"
  | "Portfolios"
  | "Strategies";

export const GROUP_ORDER: PaletteGroup[] = [
  "Pages",
  "Actions",
  "Symbols",
  "Watchlists",
  "Alert rules",
  "Portfolios",
  "Strategies",
];

export interface PaletteItem {
  id: string;
  title: string;
  group: PaletteGroup;
  subtitle?: string;
  keywords?: string;
  /** SPA route to navigate to when chosen. */
  to?: string;
  /** Symbol deep-link: Market Data also receives a set-symbol event. */
  symbol?: string;
  adminOnly?: boolean;
}

export interface PaletteData {
  symbols?: string[];
  watchlists?: { id: string; name: string }[];
  rules?: { id: string; symbol?: string; status?: string }[];
  portfolios?: { id: string; name: string }[];
  strategies?: { id: string; name: string }[];
}

const PAGE_ITEMS: PaletteItem[] = [
  { id: "page-dashboard", group: "Pages", title: "Dashboard", subtitle: "Overview, movers, sentiment", keywords: "home overview market pulse fear greed", to: "/" },
  { id: "page-market-data", group: "Pages", title: "Market Data", subtitle: "Charts, indicators, order flow", keywords: "chart candles indicators depth liquidations footprint", to: "/market-data" },
  { id: "page-screener", group: "Pages", title: "Screener", subtitle: "Rankings, correlation, funding", keywords: "screener filter rank correlation heatmap", to: "/screener" },
  { id: "page-radar", group: "Pages", title: "Radar", subtitle: "Live anomaly feed", keywords: "anomalies radar live alerts", to: "/radar" },
  { id: "page-replay", group: "Pages", title: "Replay", subtitle: "Historical playback practice", keywords: "replay backtest practice playback", to: "/replay" },
  { id: "page-strategy-lab", group: "Pages", title: "Strategy Lab", subtitle: "Strategies, backtests, paper trading", keywords: "strategy lab backtest paper portfolio optimizer", to: "/strategy-lab" },
  { id: "page-copilot", group: "Pages", title: "Copilot", subtitle: "AI market assistant", keywords: "copilot ai assistant chat llm usage cost", to: "/copilot" },
  { id: "page-watchlists", group: "Pages", title: "Watchlists", subtitle: "Your symbol lists", keywords: "watchlist symbols list", to: "/watchlists" },
  { id: "page-portfolio", group: "Pages", title: "Portfolio", subtitle: "Holdings, risk, DCA simulator", keywords: "portfolio holdings valuation risk rebalance dca", to: "/portfolio" },
  { id: "page-alert-rules", group: "Pages", title: "Alert Rules", subtitle: "Conditions and automation", keywords: "alert rules conditions notifications comparator", to: "/alert-rules" },
  { id: "page-notifications", group: "Pages", title: "Notifications", subtitle: "Channels, digests, quiet hours", keywords: "notifications channels slack telegram email discord webhook digest", to: "/notifications" },
  { id: "page-triggers", group: "Pages", title: "Alert Triggers", subtitle: "Fired alert history", keywords: "triggers history fired acknowledge", to: "/triggers" },
  { id: "page-admin", group: "Pages", title: "Admin", subtitle: "Market catalog and backfill", keywords: "admin market symbols catalog backfill", to: "/admin", adminOnly: true },
  { id: "page-health", group: "Pages", title: "System Health", subtitle: "Service status", keywords: "health status healthz", to: "/health" },
];

const ACTION_ITEMS: PaletteItem[] = [
  { id: "action-new-alert", group: "Actions", title: "Create alert rule", subtitle: "Open Alert Rules", keywords: "new create alert rule condition", to: "/alert-rules" },
  { id: "action-new-paper", group: "Actions", title: "New paper portfolio", subtitle: "Open Strategy Lab", keywords: "paper trading new portfolio strategy", to: "/strategy-lab" },
  { id: "action-dca", group: "Actions", title: "DCA vs lump-sum simulator", subtitle: "Open Portfolio", keywords: "dca dollar cost averaging lump sum calculator", to: "/portfolio" },
  { id: "action-sentiment", group: "Actions", title: "Market sentiment index", subtitle: "Dashboard card", keywords: "fear greed sentiment index gauge", to: "/" },
  { id: "action-market-map", group: "Actions", title: "Market map treemap", subtitle: "Dashboard card", keywords: "treemap market map heatmap tiles", to: "/" },
  { id: "action-usage", group: "Actions", title: "Copilot usage & cost", subtitle: "Open Copilot, then Usage", keywords: "llm tokens cost budget usage", to: "/copilot" },
];

/** Build the full item index from static pages/actions plus tenant objects. */
export function buildItems(data: PaletteData = {}, isAdmin = false): PaletteItem[] {
  const items: PaletteItem[] = PAGE_ITEMS.filter((item) => !item.adminOnly || isAdmin);
  items.push(...ACTION_ITEMS);

  const symbols = Array.from(new Set((data.symbols ?? []).map((s) => s.trim().toUpperCase()).filter(Boolean)));
  for (const symbol of symbols) {
    items.push({
      id: `symbol-${symbol}`,
      group: "Symbols",
      title: symbol,
      subtitle: "Open chart",
      keywords: `${symbol} chart price market`,
      to: `/market-data?symbol=${encodeURIComponent(symbol)}`,
      symbol,
    });
  }
  for (const watchlist of data.watchlists ?? []) {
    items.push({
      id: `watchlist-${watchlist.id}`,
      group: "Watchlists",
      title: watchlist.name,
      subtitle: "Watchlist",
      keywords: "watchlist symbols",
      to: "/watchlists",
    });
  }
  for (const rule of data.rules ?? []) {
    items.push({
      id: `rule-${rule.id}`,
      group: "Alert rules",
      title: rule.symbol ? `Alert · ${rule.symbol}` : "Alert rule",
      subtitle: rule.status ? `Status: ${rule.status}` : "Alert rule",
      keywords: `alert rule ${rule.symbol ?? ""} ${rule.status ?? ""}`,
      to: "/alert-rules",
    });
  }
  for (const portfolio of data.portfolios ?? []) {
    items.push({
      id: `portfolio-${portfolio.id}`,
      group: "Portfolios",
      title: portfolio.name,
      subtitle: "Manual portfolio",
      keywords: "portfolio holdings",
      to: "/portfolio",
    });
  }
  for (const strategy of data.strategies ?? []) {
    items.push({
      id: `strategy-${strategy.id}`,
      group: "Strategies",
      title: strategy.name,
      subtitle: "Saved strategy",
      keywords: "strategy backtest entry exit",
      to: "/strategy-lab",
    });
  }
  return items;
}

/**
 * Fuzzy subsequence score with bonuses for prefixes, consecutive runs, and
 * exact substring matches. Returns null when the query is not a subsequence.
 */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const t = text.toLowerCase();
  if (!t) return null;

  const direct = t.indexOf(q);
  if (direct !== -1) {
    return 1000 - direct * 5 - Math.max(0, t.length - q.length) * 0.5;
  }

  let qi = 0;
  let score = 0;
  let lastIndex = -2;
  let run = 0;
  for (let ti = 0; ti < t.length && qi < q.length; ti += 1) {
    if (t[ti] === q[qi]) {
      if (lastIndex === ti - 1) {
        run += 1;
        score += 8 + run * 2;
      } else {
        run = 0;
        score += 6;
      }
      if (ti === 0) score += 20;
      lastIndex = ti;
      qi += 1;
    }
  }
  if (qi < q.length) return null;
  return score - t.length * 0.05;
}

function scoreItem(query: string, item: PaletteItem): number | null {
  if (!query.trim()) return 0;
  const candidates: number[] = [];
  const title = fuzzyScore(query, item.title);
  if (title !== null) candidates.push(title * 3);
  const keywords = item.keywords ? fuzzyScore(query, item.keywords) : null;
  if (keywords !== null) candidates.push(keywords);
  const subtitle = item.subtitle ? fuzzyScore(query, item.subtitle) : null;
  if (subtitle !== null) candidates.push(subtitle * 0.5);
  return candidates.length > 0 ? Math.max(...candidates) : null;
}

/** Filter and rank items. An empty query shows just pages and actions. */
export function filterItems(items: PaletteItem[], query: string, limit = 40): PaletteItem[] {
  const q = query.trim();
  if (!q) {
    return items.filter((item) => item.group === "Pages" || item.group === "Actions");
  }
  const scored = items
    .map((item) => ({ item, score: scoreItem(q, item) }))
    .filter((entry): entry is { item: PaletteItem; score: number } => entry.score !== null);
  scored.sort(
    (a, b) =>
      b.score - a.score ||
      GROUP_ORDER.indexOf(a.item.group) - GROUP_ORDER.indexOf(b.item.group) ||
      a.item.title.localeCompare(b.item.title),
  );
  return scored.slice(0, limit).map((entry) => entry.item);
}

/** Group visible items in canonical group order for rendering. */
export function groupItems(items: PaletteItem[]): { group: PaletteGroup; items: PaletteItem[] }[] {
  const byGroup = new Map<PaletteGroup, PaletteItem[]>();
  for (const item of items) {
    const list = byGroup.get(item.group) ?? [];
    list.push(item);
    byGroup.set(item.group, list);
  }
  return GROUP_ORDER.filter((group) => byGroup.has(group)).map((group) => ({
    group,
    items: byGroup.get(group) ?? [],
  }));
}
