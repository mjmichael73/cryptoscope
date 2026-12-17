import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { VpinReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** How one-sided the flow is: the mean bucket imbalance bands. */
export function toxicityLabel(toxicity: string): string {
  if (toxicity === "toxic") return "one-sided flow";
  if (toxicity === "elevated") return "leaning flow";
  return "two-sided flow";
}

function tone(toxicity: string): string {
  if (toxicity === "toxic") return "text-red-400";
  if (toxicity === "elevated") return "text-amber-400";
  return "text-emerald-400";
}

const WIDTH = 100;
const HEIGHT = 32;
const CENTER = HEIGHT / 2;

function pct(value: number): string {
  return `${(value * 100).toFixed(0)}%`;
}

/**
 * Volume-synchronized order-flow toxicity. Each bar is one equal-volume
 * bucket: its height is the absolute buy/sell imbalance and its color is the
 * side that dominated. A tall run of one color is informed, urgent flow;
 * short mixed bars are two-sided noise.
 */
export default function VpinPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<VpinReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getVpin(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to read flow");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const slot =
    report && report.points.length > 0 ? WIDTH / report.points.length : WIDTH;

  return (
    <section
      aria-label={`VPIN order-flow toxicity for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          VPIN order-flow toxicity — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.buckets} buckets · {report.bars} bars · buy share{" "}
            {pct(report.buy_share)}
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

      {report && report.points.length === 0 && (
        <p className="text-xs text-gray-500">No volume in this window.</p>
      )}

      {report && report.points.length > 0 && (
        <>
          <svg
            data-testid="vpin-series"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-2 h-12 w-full"
            role="img"
            aria-label="bucket imbalance series"
          >
            <line
              x1="0"
              x2={WIDTH}
              y1={CENTER}
              y2={CENTER}
              strokeWidth="0.3"
              className="stroke-gray-600"
              vectorEffect="non-scaling-stroke"
            />
            {report.points.map((point) => {
              const height = point.imbalance * (HEIGHT / 2 - 1);
              const buying = point.buy_volume >= point.sell_volume;
              return (
                <rect
                  key={point.index}
                  x={point.index * slot + slot * 0.15}
                  y={buying ? CENTER - height : CENTER}
                  width={slot * 0.7}
                  height={Math.max(height, 0.2)}
                  className={buying ? "fill-emerald-500" : "fill-red-500"}
                />
              );
            })}
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Mean VPIN</dt>
              <dd data-testid="vpin-mean" className="text-gray-300">
                {report.mean_vpin.toFixed(3)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Latest</dt>
              <dd className="text-gray-300">{report.latest_vpin.toFixed(3)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Max</dt>
              <dd className="text-gray-300">{report.max_vpin.toFixed(3)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Toxicity</dt>
              <dd data-testid="vpin-toxicity" className={tone(report.toxicity)}>
                {report.toxicity} ({toxicityLabel(report.toxicity)})
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
