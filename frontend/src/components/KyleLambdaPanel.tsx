import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { KyleLambdaReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** What the R² band means for the window. */
export function impactLabel(label: string): string {
  if (label === "flow-driven") return "flow explains returns";
  if (label === "mixed") return "flow partly explains returns";
  return "returns are mostly noise";
}

const WIDTH = 100;
const HEIGHT = 40;
const PAD = 4;

function extent(values: number[]): [number, number] {
  const low = Math.min(...values);
  const high = Math.max(...values);
  return low === high ? [low - 1, high + 1] : [low, high];
}

/**
 * Kyle's lambda: the slope of return on net taker flow. The scatter is every
 * bar (flow, return); the line is the fitted impact. A steep line with tight
 * points means flow moves price; a flat line through a cloud means it does not.
 */
export default function KyleLambdaPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<KyleLambdaReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getKyleLambda(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to estimate impact",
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

  let scatter: { x: number; y: number }[] = [];
  let line: { x1: number; y1: number; x2: number; y2: number } | null = null;
  if (report && report.points.length > 0) {
    const [xMin, xMax] = extent(report.points.map((point) => point.flow));
    const [yMin, yMax] = extent(report.points.map((point) => point.return_bps));
    const px = (x: number) => PAD + ((x - xMin) / (xMax - xMin)) * (WIDTH - 2 * PAD);
    const py = (y: number) => HEIGHT - PAD - ((y - yMin) / (yMax - yMin)) * (HEIGHT - 2 * PAD);
    scatter = report.points.map((point) => ({ x: px(point.flow), y: py(point.return_bps) }));
    const fit = (flow: number) => report.intercept_bps + report.lambda_bps * flow;
    line = {
      x1: px(xMin),
      y1: py(fit(xMin)),
      x2: px(xMax),
      y2: py(fit(xMax)),
    };
  }

  return (
    <section
      aria-label={`Kyle's lambda price impact for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Kyle&apos;s lambda price impact — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.returns} returns · buy share {(report.buy_share * 100).toFixed(0)}%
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
        <p className="text-xs text-gray-500">Not enough flow history in this window.</p>
      )}

      {report && report.points.length > 0 && line && (
        <>
          <svg
            data-testid="kyle-scatter"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-2 h-16 w-full"
            role="img"
            aria-label="return against signed flow"
          >
            {scatter.map((point, index) => (
              <circle
                key={index}
                cx={point.x}
                cy={point.y}
                r="0.7"
                className="fill-slate-400"
              />
            ))}
            <line
              x1={line.x1}
              y1={line.y1}
              x2={line.x2}
              y2={line.y2}
              strokeWidth="0.8"
              className="stroke-amber-400"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Lambda</dt>
              <dd data-testid="kyle-lambda" className="text-gray-300">
                {report.lambda_bps.toFixed(2)} bps
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">t-stat</dt>
              <dd className="text-gray-300">{report.t_stat.toFixed(2)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">R²</dt>
              <dd className="text-gray-300">{report.r_squared.toFixed(2)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">1σ impact</dt>
              <dd className="text-gray-300">
                {report.impact_1sigma_bps.toFixed(2)} bps
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 sm:col-span-2">
              <dt className="text-gray-500">Read</dt>
              <dd data-testid="kyle-label" className="text-gray-300">
                {report.impact_label} ({impactLabel(report.impact_label)})
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
