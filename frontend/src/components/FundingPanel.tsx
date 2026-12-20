import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { DerivativeSample } from '../types';

interface Props {
  symbol: string;
}

/** How far the gauge fills, as a percentage of the ±100% cap. */
export function gaugeWidth(annualizedPct: number): number {
  return Math.min(100, Math.abs(annualizedPct));
}

function SeriesSparkline({
  values,
  label,
  className,
}: {
  values: number[];
  label: string;
  className: string;
}) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 100;
      const y = 16 - ((value - min) / span) * 14;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(' ');
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox="0 0 100 18"
      preserveAspectRatio="none"
      className="h-12 w-full"
    >
      <polyline fill="none" strokeWidth="1.5" points={points} className={className} />
    </svg>
  );
}

/**
 * Perpetual funding, open interest, and long/short ratio for one symbol.
 *
 * Funding is the perpetual swap's periodic payment between longs and shorts;
 * positive means longs pay, so crowded long positioning shows as a hot gauge.
 * The history line is the annualized rate of the stored samples.
 */
export default function FundingPanel({ symbol }: Props) {
  const [samples, setSamples] = useState<DerivativeSample[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    client
      .listDerivatives(symbol, 96)
      .then((rows) => {
        if (cancelled) return;
        setSamples(rows);
        setError(null);
      })
      .catch((reason) => {
        if (cancelled) return;
        setError(reason instanceof Error ? reason.message : 'Could not load derivatives');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  const latest = samples[samples.length - 1];
  const annualized = latest?.annualized_funding_pct ?? 0;
  const width = gaugeWidth(annualized);
  const series = (pick: (sample: DerivativeSample) => number | null): number[] =>
    samples
      .map(pick)
      .filter((value): value is number => value !== null);

  return (
    <section aria-label="Funding and derivatives" className="rounded-xl border border-gray-800 bg-gray-900 p-5">
      <h3 className="text-sm font-semibold text-gray-200">Funding &amp; derivatives</h3>

      {loading && <p className="mt-2 text-sm text-gray-400">Loading…</p>}
      {error && (
        <p role="alert" className="mt-2 text-sm text-rose-300">
          {error}
        </p>
      )}
      {!loading && !error && !latest && (
        <p className="mt-2 text-sm text-gray-500">No derivatives samples yet.</p>
      )}

      {latest && !error && (
        <div className="mt-3 space-y-3">
          <div className="flex items-baseline justify-between">
            <p className="text-sm text-gray-400">Funding (annualized)</p>
            <p
              className={`text-lg font-semibold ${annualized > 0 ? 'text-rose-300' : annualized < 0 ? 'text-emerald-300' : 'text-gray-300'}`}
            >
              {annualized.toFixed(2)}%
            </p>
          </div>

          <div
            role="meter"
            aria-label="Funding gauge"
            aria-valuemin={-100}
            aria-valuemax={100}
            aria-valuenow={Number(annualized.toFixed(2))}
            className="relative h-2 rounded-full bg-gray-800"
          >
            <div className="absolute left-1/2 top-0 h-2 w-px bg-gray-600" />
            <div
              className={`absolute top-0 h-2 rounded-full ${annualized >= 0 ? 'bg-rose-500' : 'bg-emerald-500'}`}
              style={
                annualized >= 0
                  ? { left: '50%', width: `${width / 2}%` }
                  : { right: '50%', width: `${width / 2}%` }
              }
            />
          </div>
          <p className="text-xs text-gray-500">
            Positive funding means longs pay shorts; the gauge is clamped at ±100% a year.
          </p>

          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-gray-500">Mark price</dt>
              <dd className="text-gray-200">{latest.mark_price?.toLocaleString() ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-xs text-gray-500">Open interest</dt>
              <dd className="text-gray-200">{latest.open_interest?.toLocaleString() ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-xs text-gray-500">Long/short ratio</dt>
              <dd className="text-gray-200">{latest.long_short_ratio?.toFixed(2) ?? '—'}</dd>
            </div>
            <div>
              <dt className="text-xs text-gray-500">Source</dt>
              <dd className="text-gray-200">{latest.source}</dd>
            </div>
          </dl>

          <div>
            <p className="text-xs text-gray-500">Funding history (annualized)</p>
            <SeriesSparkline
              values={samples.map((sample) => sample.annualized_funding_pct)}
              label="Funding history"
              className="stroke-amber-400"
            />
          </div>
          <div>
            <p className="text-xs text-gray-500">Open interest history</p>
            <SeriesSparkline
              values={series((sample) => sample.open_interest)}
              label="Open interest history"
              className="stroke-sky-400"
            />
          </div>
          <div>
            <p className="text-xs text-gray-500">Long/short ratio history</p>
            <SeriesSparkline
              values={series((sample) => sample.long_short_ratio)}
              label="Long/short history"
              className="stroke-violet-400"
            />
          </div>
        </div>
      )}
    </section>
  );
}
