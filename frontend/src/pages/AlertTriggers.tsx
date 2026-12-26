import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import AlertInsightsPanel from "../components/AlertInsightsPanel";
import type { AlertTrigger, TriggerStats, TriggerSummary } from "../types";

type Filter = "all" | "unacked";

function comparatorLabel(comparator: string): string {
  switch (comparator) {
    case "above":
      return "Above";
    case "below":
      return "Below";
    case "crosses_above":
      return "Crossed above";
    case "crosses_below":
      return "Crossed below";
    case "pct_change_above":
      return "Rallied";
    case "pct_change_below":
      return "Dropped";
    case "rsi_above":
      return "RSI above";
    case "rsi_below":
      return "RSI below";
    case "delta_divergence":
      return "Delta divergence";
    case "absorption":
      return "Absorption";
    default:
      return comparator;
  }
}

function valueSuffix(comparator: string): string {
  return comparator.startsWith("pct_change") ? "%" : "";
}

function formatWindow(seconds: number | null): string {
  if (seconds == null) return "";
  if (seconds >= 3600 && seconds % 3600 === 0) return `${seconds / 3600}h`;
  if (seconds >= 60 && seconds % 60 === 0) return `${seconds / 60}m`;
  return `${seconds}s`;
}

export default function AlertTriggers() {
  const [triggers, setTriggers] = useState<AlertTrigger[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<Filter>("all");
  const [ackingId, setAckingId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [clearMessage, setClearMessage] = useState<string | null>(null);
  const [pruneDays, setPruneDays] = useState('30');
  const [pruning, setPruning] = useState(false);
  const [summary, setSummary] = useState<TriggerSummary | null>(null);
  const [stats, setStats] = useState<TriggerStats | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTriggers(await client.listTriggers(undefined, 100));
    } catch {
      // silent
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    client.getTriggerSummary(7).then(setSummary).catch(() => {});
    client.getTriggerStats(7).then(setStats).catch(() => {});
  }, [load]);

  const clearHistory = async (acknowledgedOnly: boolean) => {
    if (!acknowledgedOnly && !window.confirm('Clear all trigger history?')) return;
    setClearing(true);
    setClearMessage(null);
    try {
      const result = await client.clearTriggers(acknowledgedOnly);
      setClearMessage(`${result.deleted} trigger${result.deleted === 1 ? '' : 's'} cleared`);
      await load();
    } catch {
      setClearMessage('Trigger history could not be cleared.');
    } finally {
      setClearing(false);
    }
  };

  const pruneHistory = async () => {
    const days = Number(pruneDays);
    if (!Number.isFinite(days) || days < 1) {
      setClearMessage('Enter a valid number of days.');
      return;
    }
    if (!window.confirm(`Delete triggers older than ${days} day${days === 1 ? '' : 's'}?`)) return;
    setPruning(true);
    setClearMessage(null);
    try {
      const result = await client.pruneTriggers(days);
      setClearMessage(`${result.deleted} trigger${result.deleted === 1 ? '' : 's'} pruned`);
      await load();
    } catch {
      setClearMessage('Trigger history could not be pruned.');
    } finally {
      setPruning(false);
    }
  };

  const ack = async (triggerId: string) => {
    setAckingId(triggerId);
    try {
      const updated = await client.ackTrigger(triggerId);
      setTriggers((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch {
      // silent — the row stays pending and the user can retry
    } finally {
      setAckingId(null);
    }
  };

  const ackAll = async () => {
    setAckingId('__all__');
    try {
      const res = await client.ackAllTriggers();
      setClearMessage(`${res.acknowledged} trigger${res.acknowledged === 1 ? '' : 's'} acknowledged`);
      await load();
    } catch {
      setClearMessage('Triggers could not be acknowledged.');
    } finally {
      setAckingId(null);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-gray-500">
        Loading...
      </div>
    );
  }

  const unackedCount = triggers.filter((t) => !t.acknowledged).length;
  const visible =
    filter === "unacked" ? triggers.filter((t) => !t.acknowledged) : triggers;
  const acknowledgedCount = triggers.filter((trigger) => trigger.acknowledged).length;

  return (
    <div className="space-y-6 max-w-5xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">Alert Triggers</h2>
          <p className="text-sm text-gray-500 mt-1">
            History of triggered alert events — acknowledge events once handled
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={ackingId === '__all__' || unackedCount === 0}
            className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500 disabled:opacity-50"
            onClick={() => void ackAll()}
          >
            {ackingId === '__all__' ? 'Acknowledging…' : 'Acknowledge all'}
          </button>
          <button type="button" className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportTriggers('csv').then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'alert-triggers.csv'; a.click(); URL.revokeObjectURL(url); });
          }}>Export CSV</button>
          <button type="button" className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportTriggers('json').then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'alert-triggers.json'; a.click(); URL.revokeObjectURL(url); });
          }}>Export JSON</button>
        </div>
      </div>

      <AlertInsightsPanel days={30} />

      {summary && (
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h2 className="text-sm font-semibold text-gray-900">Trigger summary (last {summary.days} days)</h2>
              <p className="text-xs text-gray-500">Total: {summary.total}</p>
            </div>
            <div className="flex gap-2">
              <button type="button" className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
                void client.exportTriggerSummary('csv', summary.days).then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'trigger-summary.csv'; a.click(); URL.revokeObjectURL(url); });
              }}>Export CSV</button>
              <button type="button" className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
                void client.exportTriggerSummary('json', summary.days).then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'trigger-summary.json'; a.click(); URL.revokeObjectURL(url); });
              }}>Export JSON</button>
            </div>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-3">
            {summary.by_day.slice(-7).map((d) => (
              <div key={d.day} className="rounded border border-gray-100 px-3 py-2">
                <div className="text-xs text-gray-500">{d.day}</div>
                <div className="text-sm font-semibold text-gray-900">{d.triggers}</div>
              </div>
            ))}
          </div>
          {summary.symbols.length > 0 && (
            <div className="text-xs text-gray-600">
              Top symbols: {summary.symbols.slice(0,5).map((s) => `${s.symbol} (${s.triggers})`).join(', ')}
            </div>
          )}
        </div>
      )}
      {stats && stats.rules.length > 0 && (
        <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-gray-300">Rule trigger stats ({stats.days}d)</h3>
            <div className="flex gap-2">
              <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
                void client.exportTriggerStats('csv', stats.days).then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'trigger-stats.csv'; a.click(); URL.revokeObjectURL(url); });
              }}>Export CSV</button>
              <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
                void client.exportTriggerStats('json', stats.days).then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'trigger-stats.json'; a.click(); URL.revokeObjectURL(url); });
              }}>Export JSON</button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-xs">
              <thead className="text-gray-500"><tr><th className="py-1 pr-4 font-medium">Rule</th><th className="py-1 pr-4 font-medium">Triggers</th><th className="py-1 pr-4 font-medium">Last triggered</th><th className="py-1 font-medium">Symbols</th></tr></thead>
              <tbody>
                {stats.rules.slice(0, 10).map((r) => (
                  <tr key={r.rule_id} className="border-t border-gray-800">
                    <td className="py-1 pr-4 font-mono text-gray-300">{r.rule_id.slice(0, 8)}</td>
                    <td className="py-1 pr-4 text-gray-200">{r.triggers}</td>
                    <td className="py-1 pr-4 text-gray-400">{r.last_triggered_at ? new Date(r.last_triggered_at).toLocaleString() : "—"}</td>
                    <td className="py-1 text-gray-400">{r.symbols.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {(
            [
              ["all", `All (${triggers.length})`],
              ["unacked", `Unacknowledged (${unackedCount})`],
            ] as [Filter, string][]
          ).map(([value, label]) => (
            <button
              key={value}
              onClick={() => setFilter(value)}
              aria-pressed={filter === value}
              className={`min-h-11 rounded-lg px-3 text-sm font-medium transition-colors ${
                filter === value
                  ? "bg-violet-600 text-white"
                  : "bg-gray-800 text-gray-300 hover:bg-gray-700"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs text-gray-400" htmlFor="prune-days">Older than (days)</label>
          <input id="prune-days" value={pruneDays} onChange={(e) => setPruneDays(e.target.value)} className="min-h-11 w-24 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100" inputMode="numeric" />
          <button type="button" disabled={pruning} onClick={() => void pruneHistory()} className="min-h-11 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50">{pruning ? 'Pruning…' : 'Prune old'}</button>
          {acknowledgedCount > 0 && <button type="button" disabled={clearing} onClick={() => void clearHistory(true)} className="min-h-11 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50">Clear acknowledged</button>}
          {triggers.length > 0 && <button type="button" disabled={clearing} onClick={() => void clearHistory(false)} className="min-h-11 rounded-lg border border-rose-900 px-3 text-sm font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50">Clear all</button>}
        </div>
      </div>
      {clearMessage && <p role="status" className="text-sm text-gray-300">{clearMessage}</p>}

      <div className="rounded-lg border border-gray-800 bg-gray-900">
        {visible.length === 0 ? (
          <p className="text-sm text-gray-500 text-center py-8">
            {filter === "unacked" && triggers.length > 0
              ? "All triggers are acknowledged."
              : "No triggers recorded yet."}
          </p>
        ) : (
          <div className="divide-y divide-gray-800">
            {visible.map((t) => (
              <div
                key={t.id}
                className="px-4 py-3 flex items-center justify-between gap-3"
              >
                <div className="flex flex-wrap items-center gap-3 min-w-0">
                  <span className="font-mono text-sm font-medium text-gray-200">
                    {t.symbol}
                  </span>
                  <span
                    className={`text-xs font-mono px-2 py-0.5 rounded ${
                      t.comparator.startsWith("pct_change")
                        ? "bg-violet-900/40 text-violet-300"
                        : t.comparator.startsWith("rsi")
                          ? "bg-blue-900/40 text-blue-300"
                          : t.comparator === "above" ||
                              t.comparator === "crosses_above"
                            ? "bg-green-900/40 text-green-400"
                            : "bg-red-900/40 text-red-400"
                    }`}
                  >
                    {comparatorLabel(t.comparator)} {t.current_value}
                    {valueSuffix(t.comparator)}
                    <span className="opacity-60">
                      {" "}
                      vs {t.threshold}
                      {valueSuffix(t.comparator)}
                    </span>
                  </span>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-gray-800 text-gray-400">
                    {t.interval}
                  </span>
                  {t.window_seconds != null && (
                    <span className="text-xs px-2 py-0.5 rounded-full bg-gray-800 text-gray-400">
                      {formatWindow(t.window_seconds)} window
                    </span>
                  )}
                  <span className="text-xs text-gray-500 whitespace-nowrap">
                    {new Date(t.triggered_at).toLocaleString()}
                  </span>
                </div>
                {t.acknowledged ? (
                  <span className="text-xs px-2 py-1 rounded-full bg-green-900/30 text-green-400 whitespace-nowrap">
                    Acknowledged
                  </span>
                ) : (
                  <button
                    onClick={() => ack(t.id)}
                    disabled={ackingId === t.id}
                    className="px-3 py-1 bg-violet-600 hover:bg-violet-500 disabled:opacity-50 rounded text-xs font-medium transition-colors whitespace-nowrap"
                  >
                    {ackingId === t.id ? "Acking..." : "Ack"}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
