import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { Strategy, StrategyOptimizationRun } from "../types";

const POLL_MS = 1500;
/** How many ranked combinations the panel shows. */
export const VISIBLE_ROWS = 10;

function thresholds(value: string): number[] {
  return value
    .split(",")
    .map((part) => Number(part.trim()))
    .filter((value_) => Number.isFinite(value_));
}

function pct(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/**
 * Inline walk-forward sweep for one saved strategy: queue a run, poll it, and
 * show the ranked combinations with their overfit delta.
 */
export default function StrategyOptimizerPanel({ strategy }: { strategy: Strategy }) {
  const [days, setDays] = useState("7");
  const [trainFraction, setTrainFraction] = useState("0.7");
  const [entryThresholds, setEntryThresholds] = useState("");
  const [exitThresholds, setExitThresholds] = useState("");
  const [run, setRun] = useState<StrategyOptimizationRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const queue = async () => {
    setBusy(true);
    setError("");
    try {
      setRun(
        await client.createStrategyOptimization(strategy.id, {
          days: Number(days),
          train_fraction: Number(trainFraction),
          grid: {
            entry_thresholds: thresholds(entryThresholds),
            exit_thresholds: thresholds(exitThresholds),
          },
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sweep could not be queued");
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    if (!run) return;
    setBusy(true);
    try {
      setRun(await client.cancelStrategyOptimization(run.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sweep could not be cancelled");
    } finally {
      setBusy(false);
    }
  };

  const deleteRun = async () => {
    if (!run) return;
    if (!window.confirm('Delete this optimization run?')) return;
    setBusy(true);
    setError(null);
    try {
      await client.deleteStrategyOptimization(run.id);
      setRun(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sweep could not be deleted");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!run || (run.status !== "pending" && run.status !== "running")) return;
    const id = run.id;
    const timer = window.setInterval(() => {
      client
        .getStrategyOptimization(id)
        .then(setRun)
        .catch((err: unknown) =>
          setError(err instanceof Error ? err.message : "Sweep status could not be loaded"),
        );
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [run]);

  const rows = (run?.result?.rows ?? []).slice(0, VISIBLE_ROWS);

  return (
    <div className="mt-3 rounded border border-gray-800 bg-gray-950/60 p-3 text-xs">
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-gray-500">
          Days
          <input
            aria-label="Optimization days"
            className="mt-1 w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
            type="number"
            min={1}
            max={90}
            value={days}
            onChange={(event) => setDays(event.target.value)}
          />
        </label>
        <label className="text-gray-500">
          Train share
          <input
            aria-label="Train fraction"
            className="mt-1 w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
            type="number"
            min={0.5}
            max={0.9}
            step={0.1}
            value={trainFraction}
            onChange={(event) => setTrainFraction(event.target.value)}
          />
        </label>
        <label className="text-gray-500">
          Entry thresholds
          <input
            aria-label="Entry thresholds"
            className="mt-1 w-32 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
            placeholder="e.g. 100,105,110"
            value={entryThresholds}
            onChange={(event) => setEntryThresholds(event.target.value)}
          />
        </label>
        <label className="text-gray-500">
          Exit thresholds
          <input
            aria-label="Exit thresholds"
            className="mt-1 w-32 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
            placeholder="e.g. 90,95"
            value={exitThresholds}
            onChange={(event) => setExitThresholds(event.target.value)}
          />
        </label>
        <button
          type="button"
          onClick={() => void queue()}
          disabled={busy}
          className="rounded bg-violet-700 px-3 py-1.5 font-medium text-white hover:bg-violet-600 disabled:opacity-50"
        >
          {busy ? "Working…" : "Queue sweep"}
        </button>
        {run && (run.status === "pending" || run.status === "running") && (
          <button
            type="button"
            onClick={() => void cancel()}
            disabled={busy}
            className="rounded bg-gray-800 px-3 py-1.5 text-red-400 hover:bg-gray-700 disabled:opacity-50"
          >
            Cancel
          </button>
        )}
        {run && run.status !== "pending" && run.status !== "running" && (
          <button
            type="button"
            onClick={() => void deleteRun()}
            disabled={busy}
            className="rounded border border-rose-900 px-3 py-1.5 text-rose-300 hover:bg-rose-950/60 disabled:opacity-50"
          >
            Delete
          </button>
        )}
      </div>

      {error && <p className="mt-2 text-red-400">{error}</p>}
      {run && (
        <p className="mt-2 text-gray-500">
          {run.status} · {run.completed}/{run.combinations} combinations ·{" "}
          {run.symbol} {run.interval}
          {run.error ? ` · ${run.error}` : ""}
        </p>
      )}

      {rows.length > 0 && (
        <table className="mt-2 w-full text-left">
          <thead className="text-gray-500">
            <tr>
              <th className="py-1">Entry</th>
              <th>Exit</th>
              <th>In %</th>
              <th>Out %</th>
              <th>Overfit</th>
              <th>Trades (in/out)</th>
            </tr>
          </thead>
          <tbody className="text-gray-300">
            {rows.map((row, index) => (
              <tr key={index} className="border-t border-gray-800/60">
                <td className="py-1 font-mono">{row.entry_threshold}</td>
                <td className="font-mono">{row.exit_threshold}</td>
                <td className="font-mono">{pct(row.in_sample_return_pct)}</td>
                <td className="font-mono">{pct(row.out_sample_return_pct)}</td>
                <td
                  className={`font-mono ${
                    row.overfit_delta > 0 ? "text-amber-400" : "text-gray-400"
                  }`}
                >
                  {pct(row.overfit_delta)}
                </td>
                <td className="font-mono">
                  {row.in_sample_trades}/{row.out_sample_trades}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
