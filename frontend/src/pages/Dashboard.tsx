import { useCallback, useEffect, useMemo, useState } from "react";
import { client } from "../api/client";
import LiveWatchlist, { type LiveSeed } from "../components/LiveWatchlist";
import MarketTreemap from "../components/MarketTreemap";
import SentimentCard from "../components/SentimentCard";
import Sparkline from "../components/Sparkline";
import type { AlertRule, AlertTrigger, Candle, DashboardLayout, MarketBreadth, ScreenerRow, SentimentReport } from "../types";

// The screener already ranks by 24-hour return, so the dashboard only slices.
const TOP_MOVERS = 5;
const ALL_WIDGETS = ["stats", "latest_candle", "recent_trigger", "top_movers", "watchlist"] as const;
type WidgetKey = (typeof ALL_WIDGETS)[number];
const WIDGET_LABELS: Record<WidgetKey, string> = {
  stats: "Stats",
  latest_candle: "Latest candle",
  recent_trigger: "Recent trigger",
  top_movers: "Top movers",
  watchlist: "Watchlist",
};

function StatCard({
  label,
  value,
  color,
}: {
  label: string;
  value: string;
  color?: string;
}) {
  return (
    <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
      <p className="text-xs text-gray-500 uppercase tracking-wider">{label}</p>
      <p className={`text-2xl font-semibold mt-1 ${color || "text-gray-100"}`}>
        {value}
      </p>
    </div>
  );
}

export default function Dashboard() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [triggers, setTriggers] = useState<AlertTrigger[]>([]);
  const [btcCandle, setBtcCandle] = useState<Candle | null>(null);
  const [screenerRows, setScreenerRows] = useState<ScreenerRow[]>([]);
  const [breadth, setBreadth] = useState<MarketBreadth | null>(null);
  const [sentiment, setSentiment] = useState<SentimentReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [layouts, setLayouts] = useState<DashboardLayout[]>([]);
  const [leaderboard, setLeaderboard] = useState<import('../types').LeaderboardRow[]>([]);
  const [tickerRows, setTickerRows] = useState<import('../types').TickerRow[]>([]);
  const [volumeLeaders, setVolumeLeaders] = useState<import('../types').VolumeLeaderRow[]>([]);
  const [layoutName, setLayoutName] = useState("");
  const [selectedLayoutId, setSelectedLayoutId] = useState("");
  const [visibleWidgets, setVisibleWidgets] = useState<Set<WidgetKey>>(
    () => new Set(ALL_WIDGETS),
  );
  const [layoutMessage, setLayoutMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, r, t, screener, savedLayouts] = await Promise.all([
        client.listSymbols(),
        client.listAlertRules(),
        client.listTriggers(),
        client.getScreener("1h", 7, 2),
        client.listDashboardLayouts().catch(() => [] as DashboardLayout[]),
      ]);
      setSymbols(s.symbols);
      setRules(r);
      setTriggers(t);
      setScreenerRows(screener.rows);
      setLayouts(savedLayouts);
      try {
        const tick = await client.getTicker("1h", 24, 12, s.symbols.slice(0, 12));
        setTickerRows(tick.rows);
      } catch {
        setTickerRows([]);
      }
      try {
        const vl = await client.getVolumeLeaders("1h", 1, 10, s.symbols.slice(0, 30));
        setVolumeLeaders(vl.rows);
      } catch {
        setVolumeLeaders([]);
      }
      try {
        const lb = await client.getLeaderboard("1h", 1, "both", 10, s.symbols.slice(0, 30));
        setLeaderboard(lb.rows);
      } catch {
        setLeaderboard([]);
      }
      try {
        const b = await client.getMarketBreadth("1h", 1, s.symbols.slice(0, 30));
        setBreadth(b);
      } catch {
        setBreadth(null);
      }
      try {
        const sent = await client.getSentiment("1h", 7, 24, s.symbols.slice(0, 30));
        setSentiment(sent);
      } catch {
        setSentiment(null);
      }

      if (s.symbols.length > 0) {
        const sym = s.symbols[0];
        const cc = await client.getCandles(sym, "1h", undefined, undefined);
        if (cc.candles.length > 0) {
          setBtcCandle(cc.candles[cc.candles.length - 1]);
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const loadLayouts = useCallback(async () => {
    try {
      setLayouts(await client.listDashboardLayouts());
    } catch {
      // Keep the previous layouts on a transient failure.
    }
  }, []);

  const applyLayout = (layout: DashboardLayout) => {
    const next = new Set(
      layout.widgets.filter((w): w is WidgetKey => (ALL_WIDGETS as readonly string[]).includes(w)),
    );
    setVisibleWidgets(next.size > 0 ? next : new Set(ALL_WIDGETS));
    setSelectedLayoutId(layout.id);
    setLayoutName(layout.name);
    setLayoutMessage(`Applied layout "${layout.name}"`);
  };

  const saveLayout = async () => {
    const name = layoutName.trim();
    if (!name) return;
    try {
      await client.createDashboardLayout({
        name,
        symbol: symbols[0] ?? "BTCUSDT",
        interval: "1h",
        widgets: [...visibleWidgets],
      });
      setLayoutMessage(`Saved layout "${name}"`);
      await loadLayouts();
    } catch (e) {
      setLayoutMessage(e instanceof Error ? e.message : "failed to save layout");
    }
  };

  const deleteLayout = async () => {
    if (!selectedLayoutId) return;
    try {
      await client.deleteDashboardLayout(selectedLayoutId);
      setLayoutMessage("Layout deleted");
      setSelectedLayoutId("");
      await loadLayouts();
    } catch (e) {
      setLayoutMessage(e instanceof Error ? e.message : "failed to delete layout");
    }
  };

  const duplicateLayout = async () => {
    if (!selectedLayoutId) return;
    try {
      const { id } = await client.duplicateDashboardLayout(selectedLayoutId);
      setLayoutMessage("Layout duplicated");
      await loadLayouts();
      setSelectedLayoutId(id);
    } catch (e) {
      setLayoutMessage(e instanceof Error ? e.message : "failed to duplicate layout");
    }
  };

  const renameLayout = async () => {
    const layout = layouts.find((l) => l.id === selectedLayoutId);
    if (!layout) return;
    const next = window.prompt('Rename layout', layout.name);
    if (next === null) return;
    const name = next.trim();
    if (!name || name === layout.name) return;
    try {
      await client.renameDashboardLayout(layout.id, name);
      await loadLayouts();
      setSelectedLayoutId(layout.id);
      setLayoutName(name);
      setLayoutMessage(`Renamed layout to "${name}"`);
    } catch (e) {
      setLayoutMessage(e instanceof Error ? e.message : 'failed to rename layout');
    }
  };

  // The screener's 1h closes seed each watchlist row, so the grid shows a trend
  // immediately and the stream only has to extend it.
  const liveSeed = useMemo(() => {
    const seed: Record<string, LiveSeed> = {};
    for (const row of screenerRows) {
      seed[row.symbol] = { closes: row.sparkline };
    }
    return seed;
  }, [screenerRows]);

  const movers = screenerRows.slice(0, TOP_MOVERS);
  const activeRules = rules.filter((r) => r.status === "active").length;
  const unacked = triggers.filter((t) => !t.acknowledged).length;
  const lastTrigger = triggers.length > 0 ? triggers[0] : null;

  if (error) {
    return (
      <div className="flex items-center justify-center h-64 text-red-400">
        {error}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold">Dashboard</h2>
        <p className="text-sm text-gray-500 mt-1">
          Platform overview at a glance
        </p>
      </div>

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <label htmlFor="dashboard-layout-name" className="mb-1 block text-xs text-gray-400">Layout name</label>
            <input
              id="dashboard-layout-name"
              value={layoutName}
              onChange={(e) => setLayoutName(e.target.value)}
              placeholder="Morning view"
              className="min-h-9 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100"
            />
          </div>
          <button type="button" onClick={() => void saveLayout()} disabled={!layoutName.trim()} className="min-h-9 rounded-lg bg-violet-600 px-3 text-sm font-medium text-white disabled:opacity-50">Save layout</button>
          <div>
            <label htmlFor="dashboard-layout-select" className="mb-1 block text-xs text-gray-400">Saved layouts</label>
            <select
              id="dashboard-layout-select"
              value={selectedLayoutId}
              onChange={(e) => {
                const id = e.target.value;
                setSelectedLayoutId(id);
                const layout = layouts.find((l) => l.id === id);
                if (layout) applyLayout(layout);
              }}
              className="min-h-9 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100"
            >
              <option value="">Select layout</option>
              {layouts.map((layout) => (
                <option key={layout.id} value={layout.id}>{layout.name}</option>
              ))}
            </select>
          </div>
          <button type="button" onClick={() => void duplicateLayout()} disabled={!selectedLayoutId} className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 disabled:opacity-50">Duplicate layout</button>
          <button type="button" onClick={() => void renameLayout()} disabled={!selectedLayoutId} className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 disabled:opacity-50">Rename layout</button>
          <button type="button" onClick={() => void deleteLayout()} disabled={!selectedLayoutId} className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 disabled:opacity-50">Delete layout</button>
        </div>
        <div className="flex flex-wrap gap-3">
          {ALL_WIDGETS.map((widget) => (
            <label key={widget} className="flex items-center gap-2 text-xs text-gray-300">
              <input
                type="checkbox"
                aria-label={`Show ${WIDGET_LABELS[widget]}`}
                checked={visibleWidgets.has(widget)}
                onChange={() =>
                  setVisibleWidgets((prev) => {
                    const next = new Set(prev);
                    if (next.has(widget)) next.delete(widget); else next.add(widget);
                    return next.size > 0 ? next : prev;
                  })
                }
                className="accent-violet-500"
              />
              {WIDGET_LABELS[widget]}
            </label>
          ))}
        </div>
        {layoutMessage && <p role="status" className="text-xs text-gray-400">{layoutMessage}</p>}
      </div>

      {visibleWidgets.has("stats") && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard label="Tracked Symbols" value={String(symbols.length)} color="text-violet-400" />
          <StatCard label="Alert Rules" value={String(rules.length)} color="text-amber-400" />
          <StatCard label="Active Rules" value={String(activeRules)} color="text-green-400" />
          <StatCard
            label="Unacknowledged Triggers"
            value={String(unacked)}
            color={unacked > 0 ? "text-red-400" : "text-gray-400"}
          />
        </div>
      )}

      {breadth && (
        <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-gray-300">Market pulse ({breadth.interval}, {breadth.lookback_days}d)</h3>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={async () => {
                  const blob = await client.exportMarketBreadth(breadth.interval, breadth.lookback_days, 'csv', symbols.slice(0, 30));
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url; a.download = `market-breadth-${breadth.interval}-${breadth.lookback_days}d.csv`; a.click();
                  URL.revokeObjectURL(url);
                }}
                className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800"
              >
                Export CSV
              </button>
              <button
                type="button"
                onClick={async () => {
                  const blob = await client.exportMarketBreadth(breadth.interval, breadth.lookback_days, 'json', symbols.slice(0, 30));
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url; a.download = `market-breadth-${breadth.interval}-${breadth.lookback_days}d.json`; a.click();
                  URL.revokeObjectURL(url);
                }}
                className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800"
              >
                Export JSON
              </button>
            </div>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-sm">
            <div><span className="text-gray-500">Advancers</span><p className="font-mono text-green-400">{breadth.advancers}</p></div>
            <div><span className="text-gray-500">Decliners</span><p className="font-mono text-red-400">{breadth.decliners}</p></div>
            <div><span className="text-gray-500">Unchanged</span><p className="font-mono text-gray-300">{breadth.unchanged}</p></div>
            <div><span className="text-gray-500">Avg return</span><p className={`font-mono ${(breadth.avg_return_pct ?? 0) >= 0 ? "text-green-400" : "text-red-400"}`}>{breadth.avg_return_pct == null ? "—" : `${breadth.avg_return_pct.toFixed(2)}%`}</p></div>
            <div><span className="text-gray-500">Volume</span><p className="font-mono text-gray-200">{breadth.total_volume.toFixed(0)}</p></div>
          </div>
          <div className="mt-2 text-xs text-gray-400 flex gap-4 flex-wrap">
            <span>Top gainer: <span className="text-green-400">{breadth.top_gainer ? `${breadth.top_gainer.symbol} (${breadth.top_gainer.return_pct.toFixed(2)}%)` : "—"}</span></span>
            <span>Top loser: <span className="text-red-400">{breadth.top_loser ? `${breadth.top_loser.symbol} (${breadth.top_loser.return_pct.toFixed(2)}%)` : "—"}</span></span>
            <span>Evaluated: {breadth.symbols_evaluated}</span>
          </div>
        </div>
      )}

      {sentiment && <SentimentCard report={sentiment} />}

      <MarketTreemap />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {visibleWidgets.has("latest_candle") && btcCandle && (
          <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
            <h3 className="text-sm font-medium text-gray-300 mb-3">
              Latest Candle — {symbols[0]}
            </h3>
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div>
                <span className="text-gray-500">Open</span>
                <p className="font-mono">{btcCandle.open.toFixed(2)}</p>
              </div>
              <div>
                <span className="text-gray-500">High</span>
                <p className="font-mono text-green-400">{btcCandle.high.toFixed(2)}</p>
              </div>
              <div>
                <span className="text-gray-500">Low</span>
                <p className="font-mono text-red-400">{btcCandle.low.toFixed(2)}</p>
              </div>
              <div>
                <span className="text-gray-500">Close</span>
                <p className="font-mono">{btcCandle.close.toFixed(2)}</p>
              </div>
              <div>
                <span className="text-gray-500">Volume</span>
                <p className="font-mono">{btcCandle.volume.toFixed(2)}</p>
              </div>
              <div>
                <span className="text-gray-500">Change</span>
                <p
                  className={`font-mono ${
                    btcCandle.close >= btcCandle.open
                      ? "text-green-400"
                      : "text-red-400"
                  }`}
                >
                  {((btcCandle.close - btcCandle.open) / btcCandle.open * 100).toFixed(2)}%
                </p>
              </div>
            </div>
          </div>
        )}

        {visibleWidgets.has("recent_trigger") && lastTrigger && (
          <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
            <h3 className="text-sm font-medium text-gray-300 mb-3">
              Most Recent Trigger
            </h3>
            <div className="text-sm space-y-1">
              <p>
                <span className="text-gray-500">Symbol:</span>{" "}
                <span className="font-mono">{lastTrigger.symbol}</span>
              </p>
              <p>
                <span className="text-gray-500">Rule:</span>{" "}
                <span className="font-mono">{lastTrigger.rule_id.slice(0, 8)}</span>
              </p>
              <p>
                <span className="text-gray-500">Trigger:</span>{" "}
                <span className="font-mono">
                  {lastTrigger.comparator} {lastTrigger.threshold}
                </span>
              </p>
              <p>
                <span className="text-gray-500">Value:</span>{" "}
                <span className="font-mono">{lastTrigger.current_value.toFixed(2)}</span>
              </p>
              <p>
                <span className="text-gray-500">At:</span>{" "}
                <span className="font-mono text-xs">
                  {new Date(lastTrigger.triggered_at).toLocaleString()}
                </span>
              </p>
            </div>
          </div>
        )}
      </div>

      {tickerRows.length > 0 && (
      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Ticker</h3>
          <span className="text-xs text-gray-500">24h snapshot</span>
        </div>
        <ul className="divide-y divide-gray-800/60">
          {tickerRows.map((row) => (
            <li key={row.symbol} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <span className="font-mono text-sm text-gray-200">{row.symbol}</span>
              <div className="flex items-center gap-3 text-xs">
                <span className="font-mono text-gray-400">{row.last.toFixed(2)}</span>
                <span className={`font-mono ${(row.change_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {row.change_pct == null ? '—' : `${row.change_pct >= 0 ? '+' : ''}${row.change_pct.toFixed(2)}%`}
                </span>
                <span className="font-mono text-gray-500">V {row.volume.toFixed(0)}</span>
              </div>
            </li>
          ))}
        </ul>
      </div>
      )}

      {volumeLeaders.length > 0 && (
      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Volume leaders</h3>
          <span className="text-xs text-gray-500">24h volume</span>
        </div>
        <ul className="divide-y divide-gray-800/60">
          {volumeLeaders.map((row) => (
            <li key={row.symbol} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <span className="font-mono text-sm text-gray-200">{row.symbol}</span>
              <div className="flex items-center gap-3 text-xs">
                <span className="font-mono text-gray-400">{row.volume.toFixed(0)}</span>
                <span className={`font-mono ${(row.change_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {row.change_pct == null ? '—' : `${row.change_pct >= 0 ? '+' : ''}${row.change_pct.toFixed(2)}%`}
                </span>
              </div>
            </li>
          ))}
        </ul>
      </div>
      )}

      {visibleWidgets.has("top_movers") && leaderboard.length > 0 && (
      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Market movers</h3>
          <span className="text-xs text-gray-500">1h window</span>
        </div>
        <ul className="divide-y divide-gray-800/60">
          {leaderboard.map((row) => (
            <li key={row.symbol} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <span className="font-mono text-sm text-gray-200">{row.symbol}</span>
              <div className="flex items-center gap-3 text-xs">
                <span className="font-mono text-gray-400">{row.close.toFixed(2)}</span>
                <span className={`font-mono ${(row.return_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {row.return_pct == null ? '—' : `${row.return_pct >= 0 ? '+' : ''}${row.return_pct.toFixed(2)}%`}
                </span>
              </div>
            </li>
          ))}
        </ul>
      </div>
      )}

      {visibleWidgets.has("top_movers") && (
      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Top Movers</h3>
          <span className="text-xs text-gray-500">24h return</span>
        </div>
        {movers.length === 0 ? (
          <p className="text-sm text-gray-500">
            No symbols have enough history in the 7-day window yet.
          </p>
        ) : (
          <ul className="divide-y divide-gray-800/60">
            {movers.map((row) => (
              <li
                key={row.symbol}
                className="flex items-center gap-3 py-2 first:pt-0 last:pb-0"
              >
                <span className="w-24 shrink-0 font-mono text-sm text-gray-200">
                  {row.symbol}
                </span>
                <Sparkline
                  values={row.sparkline}
                  positive={
                    row.return_24h_pct === null
                      ? null
                      : row.return_24h_pct >= 0
                  }
                />
                <span
                  className={`ml-auto font-mono text-sm ${
                    row.return_24h_pct === null
                      ? "text-gray-500"
                      : row.return_24h_pct >= 0
                        ? "text-green-400"
                        : "text-red-400"
                  }`}
                >
                  {row.return_24h_pct === null
                    ? "—"
                    : `${row.return_24h_pct >= 0 ? "+" : ""}${row.return_24h_pct.toFixed(2)}%`}
                </span>
                {row.anomalies.length > 0 && (
                  <span
                    title={`Beyond 2σ of this symbol's own recent distribution: ${row.anomalies.join(", ")}`}
                    className="rounded-full bg-amber-900/40 px-2 py-0.5 text-xs text-amber-300"
                  >
                    σ
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      )}

      {visibleWidgets.has("watchlist") && (
        <LiveWatchlist symbols={symbols} seed={liveSeed} interval="1h" />
      )}
    </div>
  );
}
