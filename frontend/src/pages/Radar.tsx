import { type FormEvent, useEffect, useState } from 'react';
import { client } from '../api/client';
import type { Anomaly, AnomalyParams } from '../types';

const KIND_LABELS: Record<Anomaly['kind'], string> = {
  volume_spike: 'Volume spike',
  volatility_burst: 'Volatility burst',
  price_jump: 'Price jump',
  spread_blowout: 'Spread blowout',
  large_print: 'Large print',
};

interface AlertDraft {
  hit: Anomaly;
  comparator: string;
  threshold: string;
}

export default function Radar() {
  const [interval, setIntervalValue] = useState('1h');
  const [sigma, setSigma] = useState('2.5');
  const [benchmark, setBenchmark] = useState('BTCUSDT');
  const [symbol, setSymbol] = useState('');
  const [filters, setFilters] = useState<AnomalyParams>({
    interval: '1h',
    sigma: 2.5,
    benchmark: 'BTCUSDT',
  });
  const [hits, setHits] = useState<Anomaly[]>([]);
  const [status, setStatus] = useState<'connecting' | 'live' | 'stopped'>('connecting');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [draft, setDraft] = useState<AlertDraft | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setStatus('connecting');
    setError(null);
    client
      .streamAnomalies(
        filters,
        (hit) => {
          setStatus('live');
          setHits((current) => {
            const key = `${hit.symbol}:${hit.kind}:${hit.open_time_ms}`;
            const seen = current.some(
              (row) => `${row.symbol}:${row.kind}:${row.open_time_ms}` === key,
            );
            return seen ? current : [hit, ...current].slice(0, 100);
          });
        },
        controller.signal,
      )
      .catch((reason) => {
        if (controller.signal.aborted) return;
        setStatus('stopped');
        setError(reason instanceof Error ? reason.message : 'Radar stream failed');
      });
    return () => controller.abort();
  }, [filters]);

  const applyFilters = (event: FormEvent) => {
    event.preventDefault();
    setFilters({
      interval,
      sigma: Number(sigma),
      benchmark: benchmark.trim(),
      symbol: symbol.trim() || undefined,
    });
    setHits([]);
  };

  const beginAlert = (hit: Anomaly) => {
    setNotice(null);
    setDraft({
      hit,
      comparator: hit.score >= 0 ? 'above' : 'below',
      threshold: String(hit.price),
    });
  };

  const createAlert = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    setSaving(true);
    setError(null);
    try {
      await client.createAlertRule({
        symbol: draft.hit.symbol,
        comparator: draft.comparator,
        threshold: Number(draft.threshold),
        interval: filters.interval ?? '1h',
      });
      setNotice(`Alert created for ${draft.hit.symbol} ${draft.comparator} ${draft.threshold}`);
      setDraft(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Alert could not be created');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-xl font-bold text-gray-100">Anomaly Radar</h2>
          <p className="mt-1 text-sm text-gray-400">
            Live unusual activity ranked by z-score against each symbol&apos;s own history
          </p>
        </div>
        <span
          role="status"
          className={`rounded-full border px-3 py-1 text-xs font-medium ${status === 'live' ? 'border-emerald-800 bg-emerald-950/50 text-emerald-300' : status === 'connecting' ? 'border-amber-800 bg-amber-950/40 text-amber-300' : 'border-gray-700 text-gray-400'}`}
        >
          {status === 'live' ? 'live' : status === 'connecting' ? 'connecting…' : 'stopped'}
        </span>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-rose-900 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-3 text-sm text-emerald-300">
          {notice}
        </p>
      )}

      <form onSubmit={applyFilters} className="grid gap-3 rounded-xl border border-gray-800 bg-gray-900 p-5 sm:grid-cols-5">
        <div>
          <label htmlFor="radar-interval" className="mb-1.5 block text-xs text-gray-400">Interval</label>
          <select id="radar-interval" value={interval} onChange={(event) => setIntervalValue(event.target.value)} className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100">
            <option value="1m">1m</option>
            <option value="5m">5m</option>
            <option value="1h">1h</option>
            <option value="1d">1d</option>
          </select>
        </div>
        <div>
          <label htmlFor="radar-sigma" className="mb-1.5 block text-xs text-gray-400">Sigma</label>
          <input id="radar-sigma" value={sigma} onChange={(event) => setSigma(event.target.value)} inputMode="decimal" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100" />
        </div>
        <div>
          <label htmlFor="radar-benchmark" className="mb-1.5 block text-xs text-gray-400">Benchmark</label>
          <input id="radar-benchmark" value={benchmark} onChange={(event) => setBenchmark(event.target.value)} className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 font-mono text-sm text-gray-100" />
        </div>
        <div>
          <label htmlFor="radar-symbol" className="mb-1.5 block text-xs text-gray-400">Symbol (optional)</label>
          <input id="radar-symbol" value={symbol} onChange={(event) => setSymbol(event.target.value)} placeholder="BTCUSDT" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 font-mono text-sm text-gray-100" />
        </div>
        <div className="flex items-end">
          <button type="submit" className="min-h-11 w-full rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500">
            Apply filters
          </button>
        </div>
      </form>

      {draft && (
        <form onSubmit={createAlert} aria-label="Create alert from anomaly" className="space-y-3 rounded-xl border border-violet-900 bg-violet-950/20 p-5">
          <h3 className="text-sm font-semibold text-gray-100">
            Alert for {draft.hit.symbol} · {KIND_LABELS[draft.hit.kind]}
          </h3>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label htmlFor="draft-comparator" className="mb-1 block text-xs text-gray-400">Comparator</label>
              <select id="draft-comparator" value={draft.comparator} onChange={(event) => setDraft({ ...draft, comparator: event.target.value })} className="min-h-11 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100">
                <option value="above">above</option>
                <option value="below">below</option>
              </select>
            </div>
            <div>
              <label htmlFor="draft-threshold" className="mb-1 block text-xs text-gray-400">Threshold</label>
              <input id="draft-threshold" value={draft.threshold} onChange={(event) => setDraft({ ...draft, threshold: event.target.value })} inputMode="decimal" className="min-h-11 w-32 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100" />
            </div>
            <button type="submit" disabled={saving} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
              {saving ? 'Creating…' : 'Confirm alert'}
            </button>
            <button type="button" onClick={() => setDraft(null)} className="min-h-11 rounded-lg border border-gray-700 px-4 text-sm text-gray-300 hover:bg-gray-800">
              Cancel
            </button>
          </div>
        </form>
      )}

      <section aria-label="Anomaly feed" className="space-y-3">
        {hits.length === 0 ? (
          <p className="rounded-xl border border-gray-800 bg-gray-900 p-5 text-sm text-gray-500">
            Waiting for unusual activity…
          </p>
        ) : (
          hits.map((hit) => (
            <article
              key={`${hit.symbol}:${hit.kind}:${hit.open_time_ms}`}
              aria-label={`Anomaly ${hit.symbol} ${hit.kind}`}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gray-800 bg-gray-900 p-4"
            >
              <div className="min-w-0">
                <p className="flex items-baseline gap-2">
                  <span className="font-mono text-sm font-semibold text-gray-100">{hit.symbol}</span>
                  <span className="rounded bg-gray-800 px-1.5 py-0.5 text-xs text-gray-300">{KIND_LABELS[hit.kind]}</span>
                  <span className={`text-xs font-medium ${hit.severity === 'extreme' ? 'text-rose-300' : 'text-amber-300'}`}>{hit.severity}</span>
                </p>
                <p className="mt-1 text-xs text-gray-400">
                  price {hit.price} · value {hit.value.toFixed(2)} · z {hit.score.toFixed(2)} (mean {hit.mean.toFixed(2)}, σ {hit.stddev.toFixed(2)})
                </p>
              </div>
              <button
                type="button"
                onClick={() => beginAlert(hit)}
                aria-label={`Create alert for ${hit.symbol} ${hit.kind}`}
                className="min-h-9 rounded-lg border border-violet-800 px-3 text-sm text-violet-200 hover:bg-violet-950/50"
              >
                Create alert
              </button>
            </article>
          ))
        )}
      </section>
    </div>
  );
}
