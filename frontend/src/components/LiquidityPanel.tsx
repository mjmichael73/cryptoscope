import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { LiquidityReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const GRADE_LABELS: Record<LiquidityReport["grade"], string> = {
  tight: "Tight",
  normal: "Normal",
  wide: "Wide",
  unknown: "Unknown",
};

/** Badge tone for a liquidity grade. */
export function gradeColor(grade: LiquidityReport["grade"]): string {
  if (grade === "tight") return "bg-green-900/40 text-green-300";
  if (grade === "normal") return "bg-sky-900/40 text-sky-300";
  if (grade === "wide") return "bg-red-900/40 text-red-300";
  return "bg-gray-800 text-gray-400";
}

function bps(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(1)} bps`;
}

/**
 * Estimated bid-ask spread from bar geometry. The grade leads because a raw
 * basis-point number means little without the thresholds beside it; the Roll
 * estimate is shown separately since it exists only when price changes are
 * negatively autocorrelated.
 */
export default function LiquidityPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<LiquidityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getLiquidity(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load liquidity");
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
      aria-label={`Liquidity for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Liquidity — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.samples} spread samples over {report.bars} bars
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
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <span
              data-testid="liquidity-grade"
              className={`rounded px-1.5 py-0.5 text-xs ${gradeColor(report.grade)}`}
            >
              {GRADE_LABELS[report.grade]}
            </span>
            <span data-testid="liquidity-median" className="text-sm text-gray-300">
              median {bps(report.median_bps)}
            </span>
            <span className="text-xs text-gray-500">
              IQR {bps(report.p25_bps)} – {bps(report.p75_bps)}
            </span>
          </div>

          <dl className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
            <div className="rounded bg-gray-800/60 px-2 py-1">
              <dt className="text-gray-500">Mean (CS)</dt>
              <dd className="font-mono text-gray-300">{bps(report.mean_bps)}</dd>
            </div>
            <div className="rounded bg-gray-800/60 px-2 py-1">
              <dt className="text-gray-500">Roll</dt>
              <dd data-testid="liquidity-roll" className="font-mono text-gray-300">
                {bps(report.roll_bps)}
              </dd>
            </div>
            <div className="rounded bg-gray-800/60 px-2 py-1">
              <dt className="text-gray-500">Latest</dt>
              <dd className="font-mono text-gray-300">
                {report.points.length === 0
                  ? "—"
                  : bps(report.points[report.points.length - 1].corwin_schultz_bps)}
              </dd>
            </div>
          </dl>

          <p className="mt-2 text-xs text-gray-500">
            Corwin-Schultz infers the spread from consecutive bar ranges;
            Roll infers it from negative price-change autocorrelation and is
            shown only when that exists. Bars with no range carry no spread
            information, so a flat price reports nothing rather than zero.
          </p>
        </>
      )}
    </section>
  );
}
