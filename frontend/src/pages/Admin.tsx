import { type FormEvent, useCallback, useEffect, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { client } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import type { BackfillJob } from '../types';

const INTERVALS = ['1m', '5m', '1h', '1d'];
// Whole-day request limits whose worker windows cover at most 481 candles.
const MAX_LOOKBACK_DAYS: Record<string, number> = {
  '1m': 1,
  '5m': 2,
  '1h': 21,
  '1d': 481,
};
const MAX_LOOKBACK_RANGE: Record<string, string> = {
  '1m': '8 hours, 1 minute',
  '5m': '1 day, 16 hours, 5 minutes',
  '1h': '20 days, 1 hour',
  '1d': '481 days',
};
const POLL_MS = 2000;

const STATUS_STYLES: Record<BackfillJob['status'], string> = {
  pending: 'bg-amber-900/40 text-amber-300',
  running: 'bg-sky-900/40 text-sky-300',
  succeeded: 'bg-emerald-900/40 text-emerald-300',
  failed: 'bg-rose-900/40 text-rose-300',
  cancelled: 'bg-gray-800 text-gray-300',
};

function isActive(job: BackfillJob): boolean {
  return job.status === 'pending' || job.status === 'running';
}

export default function Admin() {
  const { isAdmin } = useAuth();
  const [symbol, setSymbol] = useState('');
  const [symbols, setSymbols] = useState<string[]>([]);
  const [allSymbols, setAllSymbols] = useState(false);
  const [interval, setInterval] = useState('1m');
  const [days, setDays] = useState('1');
  const [creating, setCreating] = useState(false);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<BackfillJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setJobs(await client.listBackfillJobs());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load backfill jobs');
    }
  }, []);

  useEffect(() => {
    if (isAdmin) void load();
  }, [isAdmin, load]);

  useEffect(() => {
    if (!isAdmin) return;
    void client.listSymbols().then((result) => {
      setSymbols(result.symbols);
      setSymbol((current) => current || result.symbols[0] || '');
    }).catch((reason) => {
      setError(reason instanceof Error ? reason.message : 'Could not load symbols');
    });
  }, [isAdmin]);

  // Refresh while a job is queued or running so the status reaches the
  // terminal state without the admin reloading the page.
  useEffect(() => {
    if (!jobs.some(isActive)) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [jobs, load]);

  if (!isAdmin) return <Navigate to="/" replace />;

  const cancelJob = async (job: BackfillJob) => {
    if (!window.confirm(`Cancel the backfill job for ${job.symbol} ${job.interval}?`)) {
      return;
    }
    setError(null);
    setSuccess(null);
    setCancellingId(job.id);
    try {
      const cancelled = await client.cancelBackfillJob(job.id);
      setSuccess(`Backfill job for ${cancelled.symbol} ${cancelled.interval} cancelled`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Job could not be cancelled');
    } finally {
      setCancellingId(null);
    }
  };

  const retryJob = async (job: BackfillJob) => {
    setError(null);
    setSuccess(null);
    setRetryingId(job.id);
    try {
      await client.retryBackfillJob(job.id);
      setSuccess(`Backfill job for ${job.symbol} ${job.interval} queued again`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Job could not be retried');
    } finally {
      setRetryingId(null);
    }
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSuccess(null);

    const parsedDays = Number(days);
    if (!Number.isInteger(parsedDays) || parsedDays < 1 || parsedDays > MAX_LOOKBACK_DAYS[interval]) {
      setError(`Days must be a whole number between 1 and ${MAX_LOOKBACK_DAYS[interval]} for ${interval}`);
      return;
    }
    const targets = allSymbols ? symbols : [symbol];
    if (targets.length === 0) {
      setError('No registered symbols are available to backfill');
      return;
    }

    setCreating(true);
    let queued = 0;
    try {
      for (const target of targets) {
        await client.createBackfillJob({
          symbol: target,
          interval,
          days: parsedDays,
        });
        queued += 1;
        if (allSymbols) {
          setSuccess(`Queued ${queued} of ${targets.length} symbol backfills (${interval})`);
        }
        if (allSymbols && queued < targets.length) {
          await new Promise((resolve) => window.setTimeout(resolve, 550));
        }
      }
      setSuccess(allSymbols
        ? `Backfills queued for all ${queued} symbols (${interval})`
        : `Backfill queued for ${targets[0]} ${interval}`);
      await load();
    } catch (reason) {
      const detail = reason instanceof Error ? reason.message : 'Backfill could not be queued';
      const queuedText = allSymbols ? `Queued ${queued} of ${targets.length} symbol backfills before an error. ` : '';
      setError(`${queuedText}${detail}`);
      if (allSymbols) await load();
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="max-w-5xl space-y-6">
      <div>
        <h2 className="text-xl font-bold">Admin</h2>
        <p className="mt-1 text-sm text-gray-500">
          Administrative operations for the alert engine
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        noValidate
        className="space-y-3 rounded-lg border border-gray-800 bg-gray-900 p-4"
      >
        <h3 className="text-sm font-medium text-gray-300">Price history backfill</h3>
        <p className="text-xs text-gray-400">
          Queues a background job that copies historical closes from ClickHouse
          into the alert service&apos;s persisted history, so percent-change and
          RSI rules have full windows immediately. Candle data and rule
          definitions are not changed.
        </p>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div>
            <label htmlFor="backfill-symbol" className="mb-1 block text-xs text-gray-500">
              Symbol
            </label>
            <select
              id="backfill-symbol"
              className="w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              disabled={allSymbols || symbols.length === 0}
              required
            >
              {symbols.map((item) => <option key={item} value={item}>{item}</option>)}
              {symbols.length === 0 && <option value="">No registered symbols</option>}
            </select>
            <label className="mt-2 flex min-h-11 items-center gap-2 text-xs text-gray-300">
              <input
                type="checkbox"
                checked={allSymbols}
                onChange={(event) => setAllSymbols(event.target.checked)}
                disabled={symbols.length === 0 || creating}
              />
              Backfill all {symbols.length} registered symbols
            </label>
          </div>
          <div>
            <label htmlFor="backfill-interval" className="mb-1 block text-xs text-gray-500">
              Interval
            </label>
            <select
              id="backfill-interval"
              className="w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={interval}
              onChange={(event) => {
                const nextInterval = event.target.value;
                setInterval(nextInterval);
                setDays((current) => String(Math.min(Number(current) || 1, MAX_LOOKBACK_DAYS[nextInterval])));
              }}
            >
              {INTERVALS.map((iv) => (
                <option key={iv} value={iv}>
                  {iv}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="backfill-days" className="mb-1 block text-xs text-gray-500">
              Lookback (days)
            </label>
            <input
              id="backfill-days"
              className="w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              type="number"
              min={1}
              max={MAX_LOOKBACK_DAYS[interval]}
              value={days}
              onChange={(event) => setDays(event.target.value)}
              required
            />
            <p className="mt-1 text-xs text-gray-500">
              Accepted: 1–{MAX_LOOKBACK_DAYS[interval]} days. The worker caps this at {MAX_LOOKBACK_RANGE[interval]}.
            </p>
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={creating || symbols.length === 0}
              className="min-h-11 rounded bg-violet-600 px-4 py-1.5 text-sm font-medium transition-colors hover:bg-violet-500 disabled:opacity-50"
            >
              {creating
                ? `Queueing ${allSymbols ? 'all symbols' : 'backfill'}…`
                : allSymbols ? 'Queue all backfills' : 'Queue backfill'}
            </button>
          </div>
        </div>

        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {success && <p role="status" className="text-sm text-green-400">{success}</p>}
      </form>

      <section className="overflow-hidden rounded-xl border border-gray-800 bg-gray-900">
        <div className="border-b border-gray-800 px-4 py-3">
          <h3 className="text-sm font-medium text-gray-200">Recent backfill jobs</h3>
        </div>
        {jobs.length === 0 ? (
          <p className="py-8 text-center text-sm text-gray-400">No backfill jobs yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table aria-label="Backfill jobs" className="w-full min-w-[760px] text-left text-sm">
              <thead className="bg-gray-800/60 text-xs uppercase tracking-wide text-gray-400">
                <tr>
                  <th scope="col" className="px-4 py-3">Series</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Imported</th>
                  <th scope="col" className="px-4 py-3">Stored</th>
                  <th scope="col" className="px-4 py-3">Requested</th>
                  <th scope="col" className="px-4 py-3">Details</th>
                  <th scope="col" className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-gray-100">
                      {job.symbol} <span className="text-gray-500">{job.interval}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`rounded-full px-2.5 py-1 text-xs ${STATUS_STYLES[job.status]}`}>
                        {job.status}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-gray-200">{job.imported}</td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-gray-200">{job.stored}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-gray-400">
                      {new Date(job.created_at).toLocaleString()}
                    </td>
                    <td className="max-w-[18rem] truncate px-4 py-3 text-xs text-rose-300" title={job.error ?? ''}>
                      {job.error ?? '—'}
                    </td>
                    <td className="px-4 py-3">
                      {isActive(job) ? (
                        <button
                          type="button"
                          aria-label={`Cancel backfill job for ${job.symbol}`}
                          disabled={cancellingId === job.id}
                          onClick={() => void cancelJob(job)}
                          className="min-h-10 rounded-lg border border-rose-900 px-3 text-xs font-medium text-rose-300 hover:bg-rose-950/60 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-400"
                        >
                          {cancellingId === job.id ? 'Cancelling…' : 'Cancel'}
                        </button>
                      ) : job.status === 'failed' ? (
                        <button
                          type="button"
                          aria-label={`Retry backfill job for ${job.symbol}`}
                          disabled={retryingId === job.id}
                          onClick={() => void retryJob(job)}
                          className="min-h-10 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-gray-400"
                        >
                          {retryingId === job.id ? 'Queueing…' : 'Retry'}
                        </button>
                      ) : (
                        <span className="text-xs text-gray-500">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
