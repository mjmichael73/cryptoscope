import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { client } from "../api/client";
import type { CointegrationReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

export function signalLabel(signal: CointegrationReport["signal"]): string {
  if (signal === "long-spread") return "Long spread";
  if (signal === "short-spread") return "Short spread";
  return "Neutral";
}

export function signalTone(signal: CointegrationReport["signal"]): string {
  if (signal === "long-spread") return "text-green-400";
  if (signal === "short-spread") return "text-red-400";
  return "text-gray-400";
}

const DEFAULT_LEG = "ETHUSDT";

/**
 * Cointegration scan of the charted symbol against a chosen second leg. The
 * hedge ratio is what the spread is built from, the ADF statistic says whether
 * the gap reverts at all, and the z-score says where it sits now - so a pair
 * with a short half-life and an extreme z is the actionable one.
 */
export default function CointegrationPanel({ symbol, interval }: Props) {
  const [leg, setLeg] = useState(DEFAULT_LEG);
  const [committed, setCommitted] = useState(DEFAULT_LEG);
  const [report, setReport] = useState<CointegrationReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getCointegration(symbol, committed, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to scan the pair");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, committed, interval]);

  function scan(event: FormEvent) {
    event.preventDefault();
    setCommitted(leg.trim().toUpperCase() || DEFAULT_LEG);
  }

  return (
    <section
      aria-label={`Cointegration scan for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Cointegration scan — {symbol} vs {committed} ({interval})
        </h3>
        <form onSubmit={scan} className="flex items-center gap-2">
          <input
            aria-label="second leg"
            value={leg}
            onChange={(event) => setLeg(event.target.value)}
            className="w-28 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-xs text-gray-200"
          />
          <button
            type="submit"
            className="rounded bg-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-600"
          >
            Scan
          </button>
        </form>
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
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Verdict</dt>
              <dd
                data-testid="coint-stationarity"
                className={report.stationary ? "text-green-400" : "text-gray-400"}
              >
                {report.stationary ? "cointegrated" : "not cointegrated"}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Hedge</dt>
              <dd data-testid="coint-hedge" className="text-gray-300">
                {report.hedge_ratio.toFixed(3)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Half-life</dt>
              <dd className="text-gray-300">
                {report.half_life === null
                  ? "no reversion"
                  : `${report.half_life.toFixed(1)} bars`}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Signal</dt>
              <dd data-testid="coint-signal" className={signalTone(report.signal)}>
                {signalLabel(report.signal)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Z-score</dt>
              <dd className="text-gray-300">
                {report.z_score >= 0 ? "+" : ""}
                {report.z_score.toFixed(2)}
              </dd>
            </div>
          </dl>
          <p className="mt-2 text-xs text-gray-500">
            ADF {report.adf_stat.toFixed(2)} against {report.adf_critical_5.toFixed(2)}{" "}
            at 5% · {report.bars} aligned bars · {report.skipped} unaligned skipped
          </p>
        </>
      )}
    </section>
  );
}
