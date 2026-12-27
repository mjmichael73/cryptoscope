import { type FormEvent, useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import OptimizationPanel from "../components/OptimizationPanel";
import type {
  AlertPreview,
  AlertRule,
  AlertTemplate,
  BacktestRun,
  Candle,
  Comparator,
  NotificationChannel,
  PaperPortfolio,
  RuleExpression,
} from "../types";
import RuleExpressionBuilder, {
  COMPARATORS,
  firstCondition,
  newGroup,
  summarizeExpression,
  validateExpression,
} from "../components/RuleExpressionBuilder";

const INTERVALS = ["1m", "5m", "1h"];

// A run can cover 90 days of 1m bars, which is unreadable and heavy to render,
// so the chart shows the most recent slice of the replayed window.
const CHART_BARS = 300;
const INTERVAL_MS: Record<string, number> = {
  "1m": 60_000,
  "5m": 300_000,
  "1h": 3_600_000,
};

function comparatorLabel(value: string): string {
  return COMPARATORS.find((c) => c.value === value)?.label ?? value;
}

function isPctChange(value: string): boolean {
  return value.startsWith("pct_change");
}

function isPercentThreshold(value: string): boolean {
  return value.startsWith("pct_change") || value.startsWith("drawdown_pct_");
}

// Percent-change, liquidation, large-print, drawdown, and volume-spike rules read a rolling time window.
function needsWindow(value: string): boolean {
  return (
    isPctChange(value) ||
    value.startsWith("liquidation_") ||
    value.startsWith("large_print_") ||
    value.startsWith("drawdown_pct_") ||
    value.startsWith("volume_spike_")
  );
}

function isSpread(value: string): boolean {
  return value.startsWith("spread_");
}

function formatPct(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function formatQuiet(seconds: number | null): string {
  if (seconds == null) return "—";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export default function AlertRules() {
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [templates, setTemplates] = useState<AlertTemplate[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [symbol, setSymbol] = useState("");
  const [symbolB, setSymbolB] = useState("");
  const [comparator, setComparator] = useState<Comparator>("above");
  const [threshold, setThreshold] = useState("");
  const [interval_, setInterval_] = useState("1m");
  const [windowSeconds, setWindowSeconds] = useState("3600");
  const [symbolList, setSymbolList] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);
  const [preview, setPreview] = useState<AlertPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [snoozingId, setSnoozingId] = useState<string | null>(null);
  const [duplicatingId, setDuplicatingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [backtestDays, setBacktestDays] = useState("7");
  const [backtest, setBacktest] = useState<BacktestRun | null>(null);
  const [backtestingId, setBacktestingId] = useState<string | null>(null);
  const [backtestError, setBacktestError] = useState<string | null>(null);
  const [runActionBusy, setRunActionBusy] = useState(false);
  const [chartCandles, setChartCandles] = useState<Candle[]>([]);
  const [chartLoading, setChartLoading] = useState(false);
  const [chartError, setChartError] = useState<string | null>(null);
  const [composite, setComposite] = useState(false);
  const [expression, setExpression] = useState<RuleExpression>(() => newGroup([]));
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [routingRule, setRoutingRule] = useState<AlertRule | null>(null);
  const [routingSelection, setRoutingSelection] = useState<string[]>([]);
  const [routingBusy, setRoutingBusy] = useState(false);
  const [routingError, setRoutingError] = useState<string | null>(null);
  const [optimizingRule, setOptimizingRule] = useState<AlertRule | null>(null);
  const [paperPortfolios, setPaperPortfolios] = useState<PaperPortfolio[]>([]);
  const [paperAction, setPaperAction] = useState("");
  const [paperPortfolioId, setPaperPortfolioId] = useState("");

  const chartStep = backtest
    ? (INTERVAL_MS[backtest.interval] ?? 60_000)
    : 60_000;
  const chartFrom = backtest
    ? Math.max(backtest.from_ms, backtest.to_ms - chartStep * CHART_BARS)
    : 0;
  const visibleTriggers = backtest?.result
    ? backtest.result.triggers.filter((t) => t.open_time_ms >= chartFrom)
    : [];

  useEffect(() => {
    client.listSymbols().then((r) => {
      setSymbolList(r.symbols);
      if (r.symbols.length > 0) setSymbol(r.symbols[0]);
    });
    client
      .listAlertTemplates()
      .then(setTemplates)
      .catch(() => {
        // templates are optional; the form still works without them
      });
    client
      .listNotificationChannels()
      .then(setChannels)
      .catch(() => {
        // routing is optional; rules without routes use the env channels
      });
    client
      .listPaperPortfolios()
      .then(setPaperPortfolios)
      .catch(() => {
        // paper actions are optional; the form still works without them
      });
  }, []);

  const openRouting = async (rule: AlertRule) => {
    setRoutingRule(rule);
    setRoutingError(null);
    try {
      const routing = await client.getRuleChannels(rule.id);
      setRoutingSelection(routing.channel_ids);
    } catch (reason) {
      setRoutingSelection([]);
      setRoutingError(
        reason instanceof Error ? reason.message : 'Rule routing could not be loaded',
      );
    }
  };

  const saveRouting = async () => {
    if (!routingRule) return;
    setRoutingBusy(true);
    setRoutingError(null);
    try {
      const saved = await client.setRuleChannels(routingRule.id, routingSelection);
      setRoutingSelection(saved.channel_ids);
      setSuccess(`Notification routing saved for ${routingRule.symbol}`);
      setRoutingRule(null);
    } catch (reason) {
      setRoutingError(
        reason instanceof Error ? reason.message : 'Rule routing could not be saved',
      );
    } finally {
      setRoutingBusy(false);
    }
  };


  const load = useCallback(async () => {
    try {
      setRules(await client.listAlertRules());
    } catch {
      // silent
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // A backtest is queued by the API and replayed by the alert-service worker,
  // so poll until the run reaches a terminal state.
  useEffect(() => {
    if (
      !backtest ||
      (backtest.status !== "pending" && backtest.status !== "running")
    ) {
      return;
    }
    const runId = backtest.id;
    const timer = window.setInterval(() => {
      client
        .getBacktestRun(runId)
        .then(setBacktest)
        .catch((reason: unknown) => {
          setBacktestError(
            reason instanceof Error ? reason.message : 'Backtest status could not be loaded',
          );
        });
    }, 1500);
    return () => window.clearInterval(timer);
  }, [backtest]);

  // Load the candles the run was replayed over so each trigger can be drawn on
  // the bar that produced it. Only the tail of the window is requested.
  useEffect(() => {
    if (!backtest || backtest.status !== "succeeded" || !backtest.result) {
      setChartCandles((previous) => (previous.length === 0 ? previous : []));
      setChartError(null);
      setChartLoading(false);
      return;
    }
    let cancelled = false;
    setChartLoading(true);
    setChartError(null);
    client
      .getCandles(backtest.symbol, backtest.interval, chartFrom, backtest.to_ms)
      .then((r) => {
        if (!cancelled) setChartCandles(r.candles);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;
        setChartCandles([]);
        setChartError(
          reason instanceof Error
            ? reason.message
            : 'Candles for this backtest could not be loaded',
        );
      })
      .finally(() => {
        if (!cancelled) setChartLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [backtest, chartFrom]);

  const downloadBlob = (blob: Blob, name: string) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportRules = async (format: 'csv' | 'json') => {
    try {
      downloadBlob(await client.exportAlertRules(format), `alert-rules.${format}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Export failed');
    }
  };

  const importRules = async () => {
    const raw = window.prompt('Paste alert rules JSON (array or {"rules":[...]})');
    if (!raw) return;
    setError(null);
    try {
      const parsed = JSON.parse(raw) as unknown;
      const rulesPayload = Array.isArray(parsed)
        ? parsed
        : (parsed && typeof parsed === 'object' && Array.isArray((parsed as { rules?: unknown }).rules))
          ? (parsed as { rules: unknown[] }).rules
          : null;
      if (!rulesPayload) {
        setError('Import JSON must be an array of rules or {"rules":[...]}');
        return;
      }
      const result = await client.importAlertRules(rulesPayload);
      setSuccess(`Imported ${result.created} rule${result.created === 1 ? '' : 's'} (${result.skipped} skipped)`);
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Import failed');
    }
  };

  const runBacktest = async (rule: AlertRule) => {
    setBacktestError(null);
    setSuccess(null);
    setBacktestingId(rule.id);
    try {
      const run = await client.createBacktestRun(rule.id, Number(backtestDays));
      setBacktest(run);
    } catch (reason) {
      setBacktestError(
        reason instanceof Error ? reason.message : 'Backtest could not be queued',
      );
    } finally {
      setBacktestingId(null);
    }
  };

  const cancelBacktest = async () => {
    if (!backtest) return;
    setBacktestError(null);
    setRunActionBusy(true);
    try {
      setBacktest(await client.cancelBacktestRun(backtest.id));
    } catch (reason) {
      setBacktestError(
        reason instanceof Error ? reason.message : 'Backtest could not be cancelled',
      );
    } finally {
      setRunActionBusy(false);
    }
  };

  const retryBacktest = async () => {
    if (!backtest) return;
    setBacktestError(null);
    setRunActionBusy(true);
    try {
      setBacktest(await client.retryBacktestRun(backtest.id));
    } catch (reason) {
      setBacktestError(
        reason instanceof Error ? reason.message : 'Backtest could not be retried',
      );
    } finally {
      setRunActionBusy(false);
    }
  };

  const exportBacktest = async (format: 'csv' | 'json') => {
    if (!backtest) return;
    setBacktestError(null);
    try {
      const blob = await client.exportBacktestRun(backtest.id, format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `backtest-${backtest.id}.${format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setBacktestError(reason instanceof Error ? reason.message : 'Backtest export failed');
    }
  };

  const deleteBacktest = async () => {
    if (!backtest) return;
    if (!window.confirm('Delete this backtest run?')) return;
    setRunActionBusy(true);
    setBacktestError(null);
    try {
      await client.deleteBacktestRun(backtest.id);
      setBacktest(null);
    } catch (reason) {
      setBacktestError(reason instanceof Error ? reason.message : 'Backtest could not be deleted');
    } finally {
      setRunActionBusy(false);
    }
  };

  const applyTemplate = (id: string) => {
    setTemplateId(id);
    const template = templates.find((t) => t.id === id);
    if (!template) return;
    setComparator(template.comparator);
    setInterval_(template.interval);
    if (template.window_seconds != null) {
      setWindowSeconds(String(template.window_seconds));
    }
    setThreshold(template.threshold != null ? String(template.threshold) : "");
  };

  const removeRule = async (rule: AlertRule) => {
    if (!window.confirm(`Delete alert rule for ${rule.symbol}?`)) return;
    setDeletingId(rule.id);
    setError(null);
    setSuccess(null);
    try {
      await client.deleteAlertRule(rule.id);
      setSuccess(`Alert rule for ${rule.symbol} deleted`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Rule could not be deleted');
    } finally {
      setDeletingId(null);
    }
  };

  const toggleRule = async (rule: AlertRule) => {
    const snoozed = !!rule.snoozed_until && new Date(rule.snoozed_until).getTime() > Date.now();
    const next = rule.status === 'active' && !snoozed ? 'paused' : 'active';
    setTogglingId(rule.id);
    setError(null);
    setSuccess(null);
    try {
      await client.updateAlertRuleStatus(rule.id, next);
      const msg = next === 'paused' ? 'paused' : (snoozed ? 'unsnoozed' : 'resumed');
      setSuccess(`Alert rule for ${rule.symbol} ${msg}`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Rule status could not be updated');
    } finally {
      setTogglingId(null);
    }
  };

  const snoozeRule = async (rule: AlertRule, seconds: number) => {
    setSnoozingId(rule.id);
    setError(null);
    setSuccess(null);
    try {
      await client.updateAlertRuleStatus(rule.id, 'active', seconds);
      const label = seconds >= 86400 ? `${seconds / 86400}d` : `${seconds / 3600}h`;
      setSuccess(`Alert rule for ${rule.symbol} snoozed for ${label}`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Rule could not be snoozed');
    } finally {
      setSnoozingId(null);
    }
  };

  const bulkStatus = async (status: 'active' | 'paused') => {
    const ids = rules.filter((r) => r.status !== 'deleted').map((r) => r.id);
    if (!ids.length) return;
    setBulkBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await client.bulkUpdateAlertRuleStatus(ids, status);
      setSuccess(`${res.updated.length} rule${res.updated.length === 1 ? '' : 's'} ${status === 'paused' ? 'paused' : 'resumed'}`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Bulk status update failed');
    } finally {
      setBulkBusy(false);
    }
  };

  const bulkSnooze = async () => {
    const ids = rules.filter((r) => r.status !== 'deleted').map((r) => r.id);
    if (!ids.length) return;
    const raw = window.prompt('Snooze all rules for how many minutes?', '60');
    if (raw === null) return;
    const minutes = Number(raw);
    if (!Number.isFinite(minutes) || minutes < 1) {
      setError('Snooze minutes must be a positive number');
      return;
    }
    setBulkBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await client.bulkSnoozeAlertRules(ids, Math.round(minutes * 60));
      setSuccess(`${res.updated.length} rule${res.updated.length === 1 ? '' : 's'} snoozed`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Bulk snooze failed');
    } finally {
      setBulkBusy(false);
    }
  };

  const bulkDelete = async () => {
    const ids = rules.filter((r) => r.status !== 'deleted').map((r) => r.id);
    if (!ids.length) return;
    if (!window.confirm(`Delete ${ids.length} alert rule${ids.length === 1 ? '' : 's'}? This cannot be undone.`)) return;
    setBulkBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await client.bulkDeleteAlertRules(ids);
      setSuccess(`${res.deleted.length} rule${res.deleted.length === 1 ? '' : 's'} deleted`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Bulk delete failed');
    } finally {
      setBulkBusy(false);
    }
  };

  const duplicateRule = async (rule: AlertRule) => {
    setDuplicatingId(rule.id);
    setError(null);
    setSuccess(null);
    try {
      await client.duplicateAlertRule(rule.id);
      setSuccess(`Alert rule for ${rule.symbol} duplicated`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Rule could not be duplicated');
    } finally {
      setDuplicatingId(null);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (paperAction && !paperPortfolioId) {
      setError("Choose a paper portfolio for the paper action");
      return;
    }
    if (composite) {
      const invalid = validateExpression(expression);
      if (invalid) {
        setError(invalid);
        return;
      }
      setCreating(true);
      setError(null);
      setSuccess(null);
      try {
        const template = templates.find((t) => t.id === templateId);
        await client.createAlertRule({
          expression,
          interval: interval_,
          cooldown_seconds: template?.cooldown_seconds ?? 300,
          paper_action: paperAction ? (paperAction as "buy" | "sell") : null,
          paper_portfolio_id: paperAction ? paperPortfolioId : null,
        });
        const primary = firstCondition(expression);
        setSuccess(
          `Composite rule created: ${summarizeExpression(expression)} (${interval_})`,
        );
        setTemplateId("");
        setPaperAction("");
        setPaperPortfolioId("");
        if (primary) {
          setSymbol(primary.symbol);
        }
        load();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "creation failed");
      } finally {
        setCreating(false);
      }
      return;
    }
    if (!symbol || !threshold) return;
    if (isSpread(comparator) && !symbolB) {
      setError("A spread rule needs a second symbol");
      return;
    }
    setCreating(true);
    setError(null);
    setSuccess(null);
    try {
      const value = parseFloat(threshold);
      if (isNaN(value)) {
        setError("Invalid threshold");
        return;
      }
      const template = templates.find((t) => t.id === templateId);
      await client.createAlertRule({
        symbol,
        symbol_b: isSpread(comparator) ? symbolB : null,
        comparator,
        threshold: value,
        interval: interval_,
        window_seconds: needsWindow(comparator) ? parseInt(windowSeconds, 10) : null,
        cooldown_seconds: template?.cooldown_seconds ?? 300,
        paper_action: paperAction ? (paperAction as "buy" | "sell") : null,
        paper_portfolio_id: paperAction ? paperPortfolioId : null,
      });
      setSuccess(
        `Rule created: ${symbol} ${comparatorLabel(comparator)} ${value} (${interval_})`,
      );
      setThreshold("");
      setSymbolB("");
      setTemplateId("");
      setPaperAction("");
      setPaperPortfolioId("");
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "creation failed");
    } finally {
      setCreating(false);
    }
  };

  const handlePreview = async () => {
    setPreviewing(true);
    setPreview(null);
    setPreviewError(null);
    try {
      if (composite) {
        const invalid = validateExpression(expression);
        if (invalid) throw new Error(invalid);
        setPreview(
          await client.previewAlertRule({ expression, interval: interval_ }),
        );
        return;
      }
      if (!symbol || !threshold) throw new Error("Choose a symbol and threshold first");
      const value = parseFloat(threshold);
      if (isNaN(value)) throw new Error("Invalid threshold");
      if (isSpread(comparator) && !symbolB) {
        throw new Error("A spread rule needs a second symbol");
      }
      setPreview(
        await client.previewAlertRule({
          symbol,
          symbol_b: isSpread(comparator) ? symbolB : null,
          comparator,
          threshold: value,
          interval: interval_,
          window_seconds: needsWindow(comparator)
            ? parseInt(windowSeconds, 10)
            : null,
        }),
      );
    } catch (reason) {
      setPreviewError(reason instanceof Error ? reason.message : "preview failed");
    } finally {
      setPreviewing(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h2 className="text-xl font-bold">Alert Rules</h2>
        <p className="text-sm text-gray-500 mt-1">
          Configure price, movement and RSI alert rules
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3"
      >
        <h3 className="text-sm font-medium text-gray-300">New Alert Rule</h3>

        {templates.length > 0 && (
          <div>
            <label className="block text-xs text-gray-500 mb-1">
              Template (optional)
            </label>
            <select
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              value={templateId}
              onChange={(e) => applyTemplate(e.target.value)}
            >
              <option value="">Custom rule</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
            {templateId && (
              <p className="text-xs text-gray-500 mt-1">
                {templates.find((t) => t.id === templateId)?.description}
              </p>
            )}
          </div>
        )}

        <label className="flex items-center gap-2 text-xs text-gray-300">
          <input
            type="checkbox"
            aria-label="Composite rule"
            checked={composite}
            onChange={(event) => setComposite(event.target.checked)}
          />
          Composite rule (AND / OR / NOT)
        </label>

        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs text-gray-500">
            Paper action (optional)
            <select
              aria-label="Paper action"
              className="mt-1 block rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={paperAction}
              onChange={(e) => setPaperAction(e.target.value)}
            >
              <option value="">None</option>
              <option value="buy">Buy on trigger</option>
              <option value="sell">Sell on trigger</option>
            </select>
          </label>
          {paperAction && (
            <label className="text-xs text-gray-500">
              Paper portfolio
              <select
                aria-label="Paper portfolio"
                className="mt-1 block rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
                value={paperPortfolioId}
                onChange={(e) => setPaperPortfolioId(e.target.value)}
                required
              >
                <option value="">Select portfolio…</option>
                {paperPortfolios.map((portfolio) => (
                  <option key={portfolio.id} value={portfolio.id}>
                    {portfolio.symbol} · {portfolio.status} · {portfolio.equity.toFixed(0)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        {composite && (
          <div className="space-y-3">
            <RuleExpressionBuilder
              value={expression}
              onChange={setExpression}
              symbols={symbolList}
            />
            <div className="flex flex-wrap items-end gap-3">
              <label className="text-xs text-gray-500">
                Interval
                <select
                  aria-label="Composite interval"
                  className="mt-1 block rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
                  value={interval_}
                  onChange={(e) => setInterval_(e.target.value)}
                >
                  {INTERVALS.map((iv) => (
                    <option key={iv} value={iv}>
                      {iv}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                disabled={creating}
                className="px-4 py-1.5 bg-violet-600 hover:bg-violet-500 disabled:opacity-50 rounded text-sm font-medium transition-colors"
              >
                {creating ? "Creating..." : "Create Composite Rule"}
              </button>
              <button
                type="button"
                onClick={() => void handlePreview()}
                disabled={previewing}
                className="px-4 py-1.5 bg-gray-800 hover:bg-gray-700 disabled:opacity-50 rounded text-sm font-medium transition-colors"
              >
                {previewing ? "Previewing..." : "Preview Composite"}
              </button>
            </div>
          </div>
        )}

        <div className={composite ? "hidden" : "grid grid-cols-1 sm:grid-cols-5 gap-3"}>
          <div>
            <label className="block text-xs text-gray-500 mb-1">Symbol</label>
            <select
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
            >
              {symbolList.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          {isSpread(comparator) && (
            <div>
              <label className="block text-xs text-gray-500 mb-1">
                Quote symbol
              </label>
              <select
                aria-label="Quote symbol"
                className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
                value={symbolB}
                onChange={(e) => setSymbolB(e.target.value)}
                required
              >
                <option value="">Select pair…</option>
                {symbolList
                  .filter((s) => s !== symbol)
                  .map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
              </select>
            </div>
          )}
          <div>
            <label className="block text-xs text-gray-500 mb-1">
              Comparator
            </label>
            <select
              aria-label="Comparator"
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              value={comparator}
              onChange={(e) => setComparator(e.target.value as Comparator)}
            >
              {COMPARATORS.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">
              Interval
            </label>
            <select
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              value={interval_}
              onChange={(e) => setInterval_(e.target.value)}
            >
              {INTERVALS.map((iv) => (
                <option key={iv} value={iv}>
                  {iv}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">
              {isPercentThreshold(comparator) ? "Threshold (%)" : "Threshold"}
            </label>
            <input
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              type="number"
              step="any"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              placeholder={isPercentThreshold(comparator) ? "5.0" : "10000.0"}
              required
            />
          </div>
          <div className={needsWindow(comparator) ? "" : "opacity-40"}>
            <label className="block text-xs text-gray-500 mb-1">
              Window (s)
            </label>
            <input
              className="w-full bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              type="number"
              value={windowSeconds}
              onChange={(e) => setWindowSeconds(e.target.value)}
              disabled={!needsWindow(comparator)}
              min={60}
              max={86400}
            />
          </div>
          <div className="flex items-end sm:col-span-5">
            <button
              type="submit"
              disabled={creating}
              className="px-4 py-1.5 bg-violet-600 hover:bg-violet-500 disabled:opacity-50 rounded text-sm font-medium transition-colors"
            >
              {creating ? "Creating..." : "Create Rule"}
            </button>
            <button
              type="button"
              onClick={() => void handlePreview()}
              disabled={previewing}
              className="ml-2 px-4 py-1.5 bg-gray-800 hover:bg-gray-700 disabled:opacity-50 rounded text-sm font-medium transition-colors"
            >
              {previewing ? "Previewing..." : "Preview"}
            </button>
          </div>
        </div>
        {error && <p className="text-sm text-red-400">{error}</p>}
        {success && <p className="text-sm text-green-400">{success}</p>}
        {previewError && <p className="text-sm text-red-400">{previewError}</p>}
        {preview && (
          <div className="rounded border border-gray-800 bg-gray-950/40 p-3 text-xs text-gray-300">
            <p className="mb-1 text-gray-200">
              Preview over {preview.bars} bars ({preview.interval}):{" "}
              {preview.trigger_count} trigger
              {preview.trigger_count === 1 ? "" : "s"}
              {!preview.window_fits_history && (
                <span className="text-yellow-400">
                  {" "}
                  · window exceeds retained history
                </span>
              )}
            </p>
            <p className="text-gray-500">{preview.note}</p>
            {preview.triggers.length > 0 && (
              <ul className="mt-1 space-y-0.5 font-mono text-gray-400">
                {preview.triggers.slice(0, 5).map((trigger) => (
                  <li key={`${trigger.open_time_ms}-${trigger.value}`}>
                    {new Date(trigger.open_time_ms).toISOString()} · close{" "}
                    {trigger.close} · value {trigger.value}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </form>

      <section className="overflow-hidden rounded-xl border border-gray-800 bg-gray-900">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-800 px-4 py-3">
          <h3 className="text-sm font-medium text-gray-200">All Rules ({rules.length})</h3>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => void exportRules('csv')} className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800">Export CSV</button>
            <button type="button" onClick={() => void exportRules('json')} className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800">Export JSON</button>
            <button type="button" onClick={() => void importRules()} className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800">Import JSON</button>
            <button type="button" disabled={bulkBusy || rules.length===0} onClick={() => void bulkStatus('paused')} className="rounded border border-amber-900/60 px-2 py-1 text-xs text-amber-200 hover:bg-amber-950/40 disabled:opacity-50">Pause all</button>
            <button type="button" disabled={bulkBusy || rules.length===0} onClick={() => void bulkStatus('active')} className="rounded border border-emerald-900/60 px-2 py-1 text-xs text-emerald-200 hover:bg-emerald-950/40 disabled:opacity-50">Resume all</button>
            <button type="button" disabled={bulkBusy || rules.length===0} onClick={() => void bulkSnooze()} className="rounded border border-sky-900/60 px-2 py-1 text-xs text-sky-200 hover:bg-sky-950/40 disabled:opacity-50">Snooze all</button>
            <button type="button" disabled={bulkBusy || rules.length===0} onClick={() => void bulkDelete()} className="rounded border border-red-900/60 px-2 py-1 text-xs text-red-200 hover:bg-red-950/40 disabled:opacity-50">Delete all</button>
            <label className="flex items-center gap-2 text-xs text-gray-400">
              Backtest lookback
              <select
                aria-label="Backtest lookback"
                className="rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm"
                value={backtestDays}
                onChange={(e) => setBacktestDays(e.target.value)}
              >
                {[1, 7, 30, 90].map((days) => (
                  <option key={days} value={days}>
                    {days} {days === 1 ? "day" : "days"}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        {rules.length === 0 ? (
          <p className="py-8 text-center text-sm text-gray-400">No alert rules configured.</p>
        ) : (
          <div className="overflow-x-auto">
            <table aria-label="Alert rules" className="w-full min-w-[760px] text-left text-sm">
              <thead className="bg-gray-800/60 text-xs uppercase tracking-wide text-gray-400">
                <tr>
                  <th scope="col" className="px-4 py-3">Symbol</th>
                  <th scope="col" className="px-4 py-3">Condition</th>
                  <th scope="col" className="px-4 py-3">Comparator</th>
                  <th scope="col" className="px-4 py-3">Threshold</th>
                  <th scope="col" className="px-4 py-3">Interval</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Created</th>
                  <th scope="col" className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {rules.map((rule) => (
                  <tr key={rule.id}>
                    <td className="whitespace-nowrap px-4 py-3 font-mono font-medium text-gray-100">
                      {rule.symbol}
                      {rule.symbol_b ? ` / ${rule.symbol_b}` : ""}
                    </td>
                    <td className="max-w-[22rem] px-4 py-3 text-xs text-gray-400">
                      {rule.expression ? summarizeExpression(rule.expression) : "Single condition"}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-gray-300">{comparatorLabel(rule.comparator)}</td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-gray-200">{rule.threshold}{(rule.comparator.startsWith('pct_change') || rule.comparator.startsWith('drawdown_pct_')) ? '%' : ''}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-gray-300">{rule.interval}</td>
                    <td className="px-4 py-3">
                      {(() => {
                        const snoozed = !!rule.snoozed_until && new Date(rule.snoozed_until).getTime() > Date.now();
                        const label = snoozed ? 'snoozed' : rule.status;
                        const cls = label === 'active' ? 'bg-emerald-900/40 text-emerald-300'
                          : label === 'snoozed' ? 'bg-sky-900/40 text-sky-300'
                          : label === 'paused' ? 'bg-amber-900/40 text-amber-300'
                          : 'bg-gray-800 text-gray-300';
                        return (
                          <div className="space-y-1">
                            <span className={`rounded-full px-2.5 py-1 text-xs ${cls}`}>{label}</span>
                            {snoozed && <div className="text-[10px] text-gray-500">until {new Date(rule.snoozed_until as string).toLocaleString()}</div>}
                          </div>
                        );
                      })()}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-gray-400">{new Date(rule.created_at).toLocaleDateString()}</td>
                    <td className="px-4 py-3">
                      <div className="flex gap-2">
                        {(() => { const snoozed = !!rule.snoozed_until && new Date(rule.snoozed_until).getTime() > Date.now(); const label = togglingId === rule.id ? 'Saving…' : (rule.status === 'active' && !snoozed ? 'Pause' : (snoozed ? 'Unsnooze' : 'Resume')); return (
                        <button type="button" aria-label={`${label} rule for ${rule.symbol}`} disabled={togglingId === rule.id || rule.status === 'deleted'} onClick={() => void toggleRule(rule)} className="min-h-10 rounded-lg border border-amber-900/60 px-3 text-xs font-medium text-amber-200 hover:bg-amber-950/40 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-400">{label}</button>
                        ); })()}
                        <button type="button" aria-label={`Backtest rule for ${rule.symbol}`} disabled={backtestingId === rule.id} onClick={() => void runBacktest(rule)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400">{backtestingId === rule.id ? 'Queueing…' : 'Test'}</button>
                        <button type="button" aria-label={`Optimize rule for ${rule.symbol}`} onClick={() => setOptimizingRule(rule)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400">Optimize</button>
                        <select aria-label={`Snooze rule for ${rule.symbol}`} disabled={snoozingId === rule.id || rule.status === 'deleted'} defaultValue="" onChange={(e) => { const v = Number(e.target.value); if (v) void snoozeRule(rule, v); e.currentTarget.value = ''; }} className="min-h-10 rounded-lg border border-sky-900/60 bg-gray-900 px-2 text-xs font-medium text-sky-200 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-400">
                          <option value="">{snoozingId === rule.id ? 'Snoozing…' : 'Snooze…'}</option>
                          <option value="3600">1 hour</option>
                          <option value="28800">8 hours</option>
                          <option value="86400">24 hours</option>
                        </select>
                        <button type="button" aria-label={`Duplicate rule for ${rule.symbol}`} disabled={duplicatingId === rule.id} onClick={() => void duplicateRule(rule)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400">{duplicatingId === rule.id ? 'Copying…' : 'Duplicate'}</button>
                        <button type="button" aria-label={`Notify rule for ${rule.symbol}`} onClick={() => void openRouting(rule)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400">Notify</button>
                        <button type="button" aria-label={`Delete rule for ${rule.symbol}`} disabled={deletingId === rule.id} onClick={() => void removeRule(rule)} className="min-h-10 rounded-lg border border-rose-900 px-3 text-xs font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-400">{deletingId === rule.id ? 'Deleting…' : 'Delete'}</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {routingRule && (
        <section aria-label="Rule notification routing" className="rounded-xl border border-gray-800 bg-gray-900 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-gray-200">
              Notify for {routingRule.symbol}
            </h3>
            <button
              type="button"
              className="text-xs text-gray-400 hover:text-gray-200"
              onClick={() => setRoutingRule(null)}
            >
              Close
            </button>
          </div>
          <p className="text-xs text-gray-500">
            Selected channels receive this rule's triggers. With none selected, the
            rule falls back to the environment-wide notification settings.
          </p>
          {channels.length === 0 ? (
            <p className="text-sm text-gray-400">
              No notification channels yet. Create one on the Notifications page first.
            </p>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2">
              {channels.map((channel) => (
                <label key={channel.id} className="flex items-center gap-2 text-sm text-gray-200">
                  <input
                    type="checkbox"
                    checked={routingSelection.includes(channel.id)}
                    onChange={(event) => {
                      setRoutingSelection((current) =>
                        event.target.checked
                          ? [...current, channel.id]
                          : current.filter((id) => id !== channel.id),
                      );
                    }}
                  />
                  {channel.name}
                  <span className="text-xs text-gray-500">{channel.kind}</span>
                  {!channel.enabled && <span className="text-xs text-amber-300">disabled</span>}
                </label>
              ))}
            </div>
          )}
          {routingError && <p className="text-sm text-red-400">{routingError}</p>}
          <button
            type="button"
            aria-label="Save rule routing"
            disabled={routingBusy || channels.length === 0}
            onClick={() => void saveRouting()}
            className="rounded bg-violet-600 px-4 py-1.5 text-sm font-medium hover:bg-violet-500 disabled:opacity-50"
          >
            {routingBusy ? "Saving…" : "Save routing"}
          </button>
        </section>
      )}

      {optimizingRule && (
        <OptimizationPanel
          rule={optimizingRule}
          onClose={() => setOptimizingRule(null)}
          onApply={(threshold, windowSeconds) => {
            setThreshold(String(threshold));
            if (windowSeconds != null) setWindowSeconds(String(windowSeconds));
            setSuccess(
              `Best parameters copied into the form: threshold ${threshold}` +
                (windowSeconds != null ? `, window ${windowSeconds}s` : ""),
            );
            setOptimizingRule(null);
          }}
        />
      )}

      <section aria-live="polite" className="overflow-hidden rounded-xl border border-gray-800 bg-gray-900">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-800 px-4 py-3">
          <h3 className="text-sm font-medium text-gray-200">Backtest result</h3>
          <div className="flex flex-wrap gap-2">
            {backtest && (
              <>
                <button
                  type="button"
                  onClick={() => void exportBacktest('csv')}
                  className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400"
                >
                  Export CSV
                </button>
                <button
                  type="button"
                  onClick={() => void exportBacktest('json')}
                  className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400"
                >
                  Export JSON
                </button>
                <button
                  type="button"
                  onClick={() => void deleteBacktest()}
                  disabled={runActionBusy}
                  className="min-h-10 rounded-lg border border-rose-900 px-3 text-xs font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-400"
                >
                  Delete
                </button>
              </>
            )}
            {backtest &&
              (backtest.status === "pending" || backtest.status === "running") && (
                <button
                  type="button"
                  aria-label="Cancel backtest run"
                  disabled={runActionBusy}
                  onClick={() => void cancelBacktest()}
                  className="min-h-10 rounded-lg border border-rose-900 px-3 text-xs font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-400"
                >
                  {runActionBusy ? "Cancelling…" : "Cancel"}
                </button>
              )}
          </div>
          {backtest?.status === "failed" && (
            <button
              type="button"
              aria-label="Retry backtest run"
              disabled={runActionBusy}
              onClick={() => void retryBacktest()}
              className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400"
            >
              {runActionBusy ? "Queueing…" : "Retry"}
            </button>
          )}
        </div>
        {!backtest ? (
          <p className="px-4 py-6 text-sm text-gray-400">
            Pick a lookback and press Test on a rule to replay it over stored
            candles. Backtests are evaluated on candle closes only.
          </p>
        ) : (
          <div className="space-y-4 px-4 py-4">
            <p className="text-sm text-gray-300">
              <span className="font-mono text-gray-100">{backtest.symbol}</span>
              {backtest.symbol_b && (
                <>
                  {" "}/ <span className="font-mono text-gray-100">{backtest.symbol_b}</span>
                </>
              )}{" "}
              {comparatorLabel(backtest.comparator)} {backtest.threshold} ·{" "}
              {backtest.interval} · {Math.round((backtest.to_ms - backtest.from_ms) / 86_400_000)} days
            </p>
            {backtest.result?.symbol_b && (
              <p className="text-xs text-gray-500">
                Cross-venue replay: only the {backtest.result.aligned_bars} bars where both
                legs have a candle were evaluated, and forward returns are
                measured on the {backtest.symbol} leg.
              </p>
            )}
            {backtest.status === "pending" || backtest.status === "running" ? (
              <p className="text-sm text-sky-300">Replaying candles…</p>
            ) : backtest.status === "cancelled" ? (
              <p className="text-sm text-amber-300">
                Backtest cancelled before it finished.
              </p>
            ) : backtest.status === "failed" ? (
              <p className="text-sm text-rose-300">{backtest.error ?? "Backtest failed"}</p>
            ) : backtest.result ? (
              <>
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <div>
                    <dt className="text-xs text-gray-500">Bars evaluated</dt>
                    <dd className="font-mono text-sm text-gray-100">{backtest.result.bars}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-gray-500">Triggers</dt>
                    <dd className="font-mono text-sm text-gray-100">{backtest.result.trigger_count}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-gray-500">Longest quiet period</dt>
                    <dd className="font-mono text-sm text-gray-100">
                      {formatQuiet(backtest.result.longest_quiet_seconds)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-gray-500">Worst adverse move</dt>
                    <dd className="font-mono text-sm text-gray-100">
                      {formatPct(backtest.result.max_adverse_excursion_pct)}
                    </dd>
                  </div>
                  {Object.entries(backtest.result.forward_returns).map(([horizon, value]) => (
                    <div key={horizon}>
                      <dt className="text-xs text-gray-500">
                        {horizon.toUpperCase()} after trigger
                      </dt>
                      <dd className="font-mono text-sm text-gray-100">
                        {formatPct(value.mean_pct)}{" "}
                        <span className="text-xs text-gray-500">
                          {value.samples > 0 ? `${value.samples} samples` : "no forward data"}
                        </span>
                      </dd>
                    </div>
                  ))}
                </dl>
                {!backtest.result.window_fits_history && (
                  <p className="text-sm text-amber-300">
                    This rule needs {backtest.result.warmup_bars} closes, more than
                    the alert engine keeps, so it cannot fire in production.
                  </p>
                )}
                <p className="text-xs text-gray-500">{backtest.result.note}</p>
                <figure className="rounded-lg border border-gray-800 bg-gray-950/40 p-3">
                  <figcaption className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-medium text-gray-300">
                      Candles and triggers ({visibleTriggers.length} of{" "}
                      {backtest.result.trigger_count} in view)
                    </span>
                    <span className="flex items-center gap-1.5 text-xs text-gray-500">
                      <span
                        aria-hidden="true"
                        className="inline-block h-2 w-2 rounded-full bg-amber-400"
                      />
                      Trigger close
                    </span>
                  </figcaption>
                  {chartLoading ? (
                    <p className="py-8 text-center text-sm text-gray-400">
                      Loading candles…
                    </p>
                  ) : chartError ? (
                    <p role="alert" className="py-8 text-center text-sm text-rose-300">
                      {chartError}
                    </p>
                  ) : (
                    <CandleChart candles={chartCandles} markers={visibleTriggers} />
                  )}
                  <p className="mt-2 text-xs text-gray-500">
                    {chartFrom > backtest.from_ms
                      ? `Showing the last ${CHART_BARS} ${backtest.interval} bars of the window; earlier triggers appear in the metrics only. `
                      : ""}
                    {backtest.result.triggers_truncated
                      ? "Only the first recorded triggers of a long run are recorded."
                      : ""}
                  </p>
                </figure>
              </>
            ) : null}
          </div>
        )}
        {backtestError && (
          <p role="alert" className="px-4 pb-4 text-sm text-rose-300">
            {backtestError}
          </p>
        )}
      </section>
    </div>
  );
}
