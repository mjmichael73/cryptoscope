import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { EntropyReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const NAMES: Record<string, string> = {
  "012": "rising",
  "021": "peak",
  "102": "trough",
  "120": "fading",
  "201": "recovering",
  "210": "falling",
};

/** A readable name for an ordinal pattern. */
export function patternName(pattern: string): string {
  return NAMES[pattern] ?? pattern;
}

/** How to read the normalized entropy. */
export function entropyLabel(normalized: number): string {
  if (normalized >= 0.9) return "near-random";
  if (normalized >= 0.6) return "mixed";
  return "structured";
}

/**
 * Permutation entropy: the distribution of ordinal shapes over overlapping
 * closes. One tall bar means the series repeats a shape and is predictable;
 * six even bars mean the ordering carries no information.
 */
export default function EntropyPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<EntropyReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getEntropy(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to measure entropy",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  return (
    <section
      aria-label={`Permutation entropy for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Permutation entropy — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.windows} windows · order {report.order}
            {report.ties > 0 && ` · ${report.ties} tied`}
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {loading && !report && (
        <div className="flex h-24 items-center justify-center text-gray-500">
          Loading...
        </div>
      )}

      {report && (
        <>
          <ul data-testid="entropy-distribution" className="mb-3 space-y-1">
            {report.distribution.map((row) => (
              <li key={row.pattern} className="flex items-center gap-2 text-xs">
                <span className="w-28 shrink-0 text-gray-400">
                  {row.pattern} {patternName(row.pattern)}
                </span>
                <span className="h-2 flex-1 overflow-hidden rounded bg-gray-800">
                  <span
                    className="block h-full rounded bg-violet-500"
                    style={{ width: `${row.share * 100}%` }}
                  />
                </span>
                <span className="w-10 text-right text-gray-500">
                  {(row.share * 100).toFixed(0)}%
                </span>
              </li>
            ))}
          </ul>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Normalized</dt>
              <dd data-testid="entropy-normalized" className="text-gray-300">
                {report.normalized.toFixed(3)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Predictability</dt>
              <dd className="text-gray-300">
                {(report.predictability * 100).toFixed(0)}%
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Effective</dt>
              <dd className="text-gray-300">
                {report.effective_patterns.toFixed(2)} patterns
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Read</dt>
              <dd data-testid="entropy-label" className="text-gray-300">
                {entropyLabel(report.normalized)}
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
