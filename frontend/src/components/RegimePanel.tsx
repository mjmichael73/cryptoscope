import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { RegimeName, RegimeReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** Human label for the regime vocabulary. */
export function regimeLabel(regime: RegimeName): string {
  if (regime === "trend_up") return "Trend up";
  if (regime === "trend_down") return "Trend down";
  if (regime === "volatile") return "Volatile";
  return "Range";
}

/** Colour classes: direction first, turbulence amber, chop grey. */
export function regimeTone(regime: RegimeName): string {
  if (regime === "trend_up") return "bg-green-500/15 text-green-400";
  if (regime === "trend_down") return "bg-red-500/15 text-red-400";
  if (regime === "volatile") return "bg-amber-500/15 text-amber-400";
  return "bg-gray-700/50 text-gray-300";
}

function signedPct(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/**
 * Regime timeline for one series. The badge is the newest classification,
 * the bars are its share of the window, and the list shows how the market
 * moved between regimes, newest first.
 */
export default function RegimePanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<RegimeReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getRegime(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to load the regime",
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
      aria-label={`Market regime for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Market Regime — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            window {report.window} · efficiency ≥ {report.efficiency}
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {loading && !report && (
        <div className="flex h-20 items-center justify-center text-gray-500">
          Loading...
        </div>
      )}

      {report && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <span
              data-testid="regime-current"
              className={`rounded px-2 py-0.5 text-xs font-medium ${
                report.current ? regimeTone(report.current) : "bg-gray-700/50 text-gray-300"
              }`}
            >
              {report.current ? regimeLabel(report.current) : "No regime yet"}
            </span>
            {report.current_segment && (
              <span className="text-xs text-gray-500">
                {report.current_segment.bars} bars ·{" "}
                {signedPct(report.current_segment.change_pct)}
              </span>
            )}
          </div>

          {report.distribution.length > 0 && (
            <ul className="mb-3 space-y-1">
              {report.distribution.map((count) => (
                <li
                  key={count.regime}
                  data-testid="regime-share"
                  className="grid grid-cols-[5rem_1fr_3.5rem] items-center gap-2 text-xs"
                >
                  <span className="text-gray-400">{regimeLabel(count.regime)}</span>
                  <span className="h-1.5 overflow-hidden rounded bg-gray-800">
                    <span
                      className={`block h-full ${
                        count.regime === "trend_up"
                          ? "bg-green-500"
                          : count.regime === "trend_down"
                            ? "bg-red-500"
                            : count.regime === "volatile"
                              ? "bg-amber-500"
                              : "bg-gray-500"
                      }`}
                      style={{ width: `${count.share_pct}%` }}
                    />
                  </span>
                  <span className="text-right text-gray-500">
                    {count.share_pct.toFixed(1)}%
                  </span>
                </li>
              ))}
            </ul>
          )}

          {report.segments.length > 0 ? (
            <ol className="space-y-1">
              {[...report.segments].reverse().map((segment) => (
                <li
                  key={`${segment.regime}-${segment.start_ms}`}
                  data-testid="regime-segment"
                  className="flex items-center justify-between gap-2 rounded bg-gray-950/40 px-2 py-1 text-xs"
                >
                  <span className={regimeTone(segment.regime).split(" ")[1]}>
                    {regimeLabel(segment.regime)}
                  </span>
                  <span className="text-gray-500">
                    {new Date(segment.start_ms).toLocaleString()} →{" "}
                    {new Date(segment.end_ms).toLocaleTimeString()} ·{" "}
                    {segment.bars} bars
                  </span>
                  <span
                    className={
                      segment.change_pct >= 0 ? "text-green-400" : "text-red-400"
                    }
                  >
                    {signedPct(segment.change_pct)}
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-sm text-gray-500">
              Not enough history to classify a regime.
            </p>
          )}
        </>
      )}
    </section>
  );
}
