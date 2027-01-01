import { describe, expect, it } from "vitest";
import {
  buildItems,
  filterItems,
  fuzzyScore,
  groupItems,
  type PaletteData,
} from "./palette";

const DATA: PaletteData = {
  symbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
  watchlists: [{ id: "w1", name: "Momentum" }],
  rules: [{ id: "r1", symbol: "BTCUSDT", status: "active" }],
  portfolios: [{ id: "p1", name: "Long term" }],
  strategies: [{ id: "s1", name: "RSI reversal" }],
};

describe("fuzzyScore", () => {
  it("rewards prefix and substring matches", () => {
    expect(fuzzyScore("btc", "BTCUSDT")).not.toBeNull();
    expect(fuzzyScore("btc", "BTCUSDT")!).toBeGreaterThan(fuzzyScore("btc", "XBTC")!);
    expect(fuzzyScore("xyz", "BTCUSDT")).toBeNull();
    expect(fuzzyScore("", "anything")).toBe(0);
  });

  it("matches subsequences with consecutive-run bonuses", () => {
    const exact = fuzzyScore("market data", "Market Data")!;
    const scattered = fuzzyScore("mktd", "Market Data")!;
    expect(exact).toBeGreaterThan(scattered);
  });
});

describe("buildItems", () => {
  it("includes pages, actions, and tenant objects", () => {
    const items = buildItems(DATA, false);
    const groups = new Set(items.map((i) => i.group));
    expect(groups).toEqual(
      new Set(["Pages", "Actions", "Symbols", "Watchlists", "Alert rules", "Portfolios", "Strategies"]),
    );
    // Admin page hidden for non-admins.
    expect(items.some((i) => i.id === "page-admin")).toBe(false);
    const adminItems = buildItems(DATA, true);
    expect(adminItems.some((i) => i.id === "page-admin")).toBe(true);
    // Symbols are deduped and deep-linked.
    const btc = items.find((i) => i.id === "symbol-BTCUSDT");
    expect(btc?.to).toBe("/market-data?symbol=BTCUSDT");
    expect(btc?.symbol).toBe("BTCUSDT");
  });

  it("tolerates missing data", () => {
    const items = buildItems();
    expect(items.length).toBeGreaterThan(10);
    expect(items.every((i) => i.group === "Pages" || i.group === "Actions")).toBe(true);
  });
});

describe("filterItems", () => {
  const items = buildItems(DATA, true);

  it("shows only pages and actions for an empty query", () => {
    const visible = filterItems(items, "");
    expect(visible.every((i) => i.group === "Pages" || i.group === "Actions")).toBe(true);
    expect(visible.find((i) => i.title === "Dashboard")).toBeTruthy();
  });

  it("finds pages by keyword", () => {
    const visible = filterItems(items, "slack");
    expect(visible.some((i) => i.title === "Notifications")).toBe(true);
  });

  it("finds symbols and objects", () => {
    expect(filterItems(items, "eth").some((i) => i.id === "symbol-ETHUSDT")).toBe(true);
    expect(filterItems(items, "momentum").some((i) => i.group === "Watchlists")).toBe(true);
    expect(filterItems(items, "rsi reversal").some((i) => i.group === "Strategies")).toBe(true);
    expect(filterItems(items, "long term").some((i) => i.group === "Portfolios")).toBe(true);
  });

  it("ranks prefix symbol matches first and respects the limit", () => {
    const visible = filterItems(items, "btc", 5);
    expect(visible.length).toBeLessThanOrEqual(5);
    expect(visible[0].id).toBe("symbol-BTCUSDT");
  });
});

describe("groupItems", () => {
  it("groups in canonical order", () => {
    const groups = groupItems(filterItems(buildItems(DATA, true), ""));
    expect(groups[0].group).toBe("Pages");
    expect(groups[1].group).toBe("Actions");
    expect(groups.every((g) => g.items.length > 0)).toBe(true);
  });
});
