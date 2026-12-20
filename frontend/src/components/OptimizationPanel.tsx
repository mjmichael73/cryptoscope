import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { AlertRule, OptimizationRun, OptimizationRow } from '../types';

/** How often a queued or running sweep is polled. */
export const POLL_MS = 2_000;
const DAY_OPTIONS = [1, 7, 30, 90];
const TRAIN_FRACTIONS = [0.5, 0.6, 0.7, 0.8, 0.9];

interface Props {
  rule: AlertRule;
  /** Copies a ranked row's parameters into the rule form; never saves. */
  onApply: (threshold: number, windowSeconds: number | null) => void;
  onClose: () => void;
}

function parseList(value: string): number[] {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
    .map(Number)
    .filter((item) => Number.isFinite(item));
}

function num(value: number | null): string {
  return value == null ? '—' : value.toFixed(2);
}

/**
 * Walk-forward sweep for one rule: queue a bounded grid, poll the run, and show
 * both splits so an overfitted winner is visible instead of flattering.
 */
export default function OptimizationPanel({ rule, onApply, onClose }: Props) {
  const [thresholds, setThresholds] = useState(String(rule.threshold));
  const [windows, setWindows] = useState(
    rule.window_seconds != null ? String(rule.window_seconds) : '',
  );
  const [trainFraction, setTrainFraction] = useState('0.7');
  const [days, setDays] = useState('7');
  const [run, setRun] = useState<OptimizationRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!run || (run.status !== 'pending' && run.status !== 'running')) return;
    const timer = window.setTimeout(() => {
      client
        .getOptimizationRun(run.id)
        .then(setRun)
        .catch((reason) => {
          setError(
            reason instanceof Error ? reason.message : 'Optimization status could not be loaded',
          );
        });
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [run]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const queued = await client.createOptimizationRun(rule.id, {
        days: Number(days),
        train_fraction: Number(trainFraction),
        grid: { thresholds: parseList(thresholds), windows: parseList(windows) },
      });
      setRun(queued);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Optimization could not be queued');
    } finally {
      setBusy(false);
    }
  };

  const rows: OptimizationRow[] = run?.result?.rows ?? [];

  return (
    <section
      aria-label={`Optimize rule for ${rule.symbol}`}
      className="space-y-3 rounded-xl border border-gray-800 bg-gray-900 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-200">
          Optimize {rule.symbol} ({rule.comparator})
        </h3>
        <button
          type="button"
          className="text-xs text-gray-400 hover:text-gray-200"
          onClick={onClose}
        >
          Close
        </button>
      </div>
      <p className="text-xs text-gray-500">
        Replays every combination over the first part of the window, then scores it on the
        part it never saw. Applying a row only fills the form; nothing is saved.
      </p>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <label className="text-xs text-gray-400">
          Lookback
          <select
            aria-label="Optimization lookback"
            className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm text-gray-100"
            value={days}
            onChange={(event) => setDays(event.target.value)}
          >
            {DAY_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {option} {option === 1 ? 'day' : 'days'}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-gray-400">
          Train share
          <select
            aria-label="Train fraction"
            className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm text-gray-100"
            value={trainFraction}
            onChange={(event) => setTrainFraction(event.target.value)}
          >
            {TRAIN_FRACTIONS.map((option) => (
              <option key={option} value={option}>
                {Math.round(option * 100)}% in-sample
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-gray-400">
          Threshold sweep
          <input
            aria-label="Threshold sweep"
            className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm text-gray-100"
            value={thresholds}
            onChange={(event) => setThresholds(event.target.value)}
            placeholder="100, 110, 120"
          />
        </label>
        <label className="text-xs text-gray-400">
          Window sweep (s)
          <input
            aria-label="Window sweep"
            className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm text-gray-100"
            value={windows}
            onChange={(event) => setWindows(event.target.value)}
            placeholder="300, 900"
          />
        </label>
        <div className="flex items-end">
          <button
            type="button"
            aria-label="Run optimization"
            disabled={busy}
            onClick={() => void start()}
            className="min-h-10 w-full rounded-lg bg-violet-600 px-4 text-sm font-medium text-white transition-colors hover:bg-violet-500 disabled:opacity-50"
          >
            {busy ? 'Queueing…' : 'Run'}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}

      {run && (run.status === 'pending' || run.status === 'running') && (
        <p className="text-sm text-amber-300" role="status">
          Sweeping {run.combinations > 0 ? `${run.completed}/${run.combinations} combinations` : 'combinations'}…
        </p>
      )}

      {run?.status === 'failed' && (
        <p className="text-sm text-rose-300">{run.error ?? 'Optimization failed'}</p>
      )}

      {run?.status === 'cancelled' && (
        <p className="text-sm text-gray-400">Optimization cancelled.</p>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label="Optimization ranking" className="w-full min-w-[640px] text-left text-sm">
            <thead className="bg-gray-800/60 text-xs uppercase tracking-wide text-gray-400">
              <tr>
                <th scope="col" className="px-3 py-2">Threshold</th>
                <th scope="col" className="px-3 py-2">Window</th>
                <th scope="col" className="px-3 py-2">In triggers</th>
                <th scope="col" className="px-3 py-2">In score</th>
                <th scope="col" className="px-3 py-2">Out triggers</th>
                <th scope="col" className="px-3 py-2">Out score</th>
                <th scope="col" className="px-3 py-2">Overfit</th>
                <th scope="col" className="px-3 py-2">Apply</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800">
              {rows.map((row, index) => (
                <tr key={`${row.threshold}-${row.window_seconds ?? 'none'}`}>
                  <td className="px-3 py-2 font-mono text-gray-100">
                    {row.threshold}
                    {index === 0 && (
                      <span className="ml-2 rounded-full bg-violet-900/50 px-2 py-0.5 text-[10px] text-violet-200">
                        best
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-gray-300">
                    {row.window_seconds == null ? '—' : `${row.window_seconds}s`}
                  </td>
                  <td className="px-3 py-2 text-gray-300">{row.in_sample_triggers}</td>
                  <td className="px-3 py-2 font-mono text-gray-300">{num(row.in_sample_score)}</td>
                  <td className="px-3 py-2 text-gray-300">{row.out_sample_triggers}</td>
                  <td className="px-3 py-2 font-mono text-gray-300">{num(row.out_sample_score)}</td>
                  <td
                    className={`px-3 py-2 font-mono ${
                      (row.overfit_delta ?? 0) > 0 ? 'text-amber-300' : 'text-gray-400'
                    }`}
                  >
                    {num(row.overfit_delta)}
                  </td>
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      aria-label={`Apply threshold ${row.threshold}`}
                      onClick={() => onApply(row.threshold, row.window_seconds)}
                      className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800"
                    >
                      Apply
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[10px] text-gray-500">
            Score is the mean forward return across the +1h/+4h/+1d horizons. The out-of-sample
            replay warms up from the split boundary, so early out-of-sample triggers are
            conservative. Evaluation is close-based, like the backtest.
          </p>
        </div>
      )}
    </section>
  );
}
