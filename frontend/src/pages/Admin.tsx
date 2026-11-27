import { type FormEvent, useCallback, useEffect, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { client } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import type { BackfillJob } from '../types';

const INTERVALS = ['1m', '5m', '1h', '1d'];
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
  const [symbol, setSymbol] = useState('BTCUSDT');
  const [interval, setInterval] = useState('1m');
  const [days, setDays] = useState('7');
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
    if (!Number.isInteger(parsedDays) || parsedDays < 1 || parsedDays > 90) {
      setError('Days must be a whole number between 1 and 90');
      return;
    }

    setCreating(true);
    try {
      const job = await client.createBackfillJob({
        symbol: symbol.trim().toUpperCase(),
        interval,
        days: parsedDays,
      });
      setSuccess(`Backfill queued for ${job.symbol} ${job.interval}`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Backfill could not be queued');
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
            <input
              id="backfill-symbol"
              className="w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              placeholder="BTCUSDT"
              required
            />
          </div>
          <div>
            <label htmlFor="backfill-interval" className="mb-1 block text-xs text-gray-500">
              Interval
            </label>
            <select
              id="backfill-interval"
              className="w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={interval}
              onChange={(event) => setInterval(event.target.value)}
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
              max={90}
              value={days}
              onChange={(event) => setDays(event.target.value)}
              required
            />
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={creating}
              className="min-h-11 rounded bg-violet-600 px-4 py-1.5 text-sm font-medium transition-colors hover:bg-violet-500 disabled:opacity-50"
            >
              {creating ? 'Queueing…' : 'Queue backfill'}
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
