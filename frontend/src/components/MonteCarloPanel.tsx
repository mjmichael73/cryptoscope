import { useEffect, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { client } from "../api/client";
import type { MonteCarloReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** Colour a probability by which side of a coin flip it is on. */
export function probabilityTone(pct: number): string {
  if (pct >= 55) return "text-green-400";
  if (pct <= 45) return "text-red-400";
  return "text-gray-300";
}

function Stat({
  label,
  value,
  tone = "text-gray-300",
}: {
  label: string;
  value: string;
  tone?: string;
}) {
  return (
    <div data-testid="mc-stat" className="rounded bg-gray-800/60 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-gray-500">{label}</div>
      <div className={`text-sm font-medium ${tone}`}>{value}</div>
    </div>
  );
}

/**
 * Forward price cone from the symbol's own return distribution. The seeded
 * simulation is deterministic per request, so the same symbol and interval
 * always draw the same cone; the seed is shown so a different draw is explicit.
 */
export default function MonteCarloPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<MonteCarloReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getMonteCarlo(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load projection");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const terminal = report?.terminal ?? null;

  return (
    <section
      aria-label={`Monte Carlo projection for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Monte Carlo — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.paths} paths · {report.horizon} steps · seed {report.seed} ·{" "}
            {report.returns_sampled} returns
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

      {report && !terminal && (
        <p className="text-xs text-gray-500">
          Not enough history to resample yet.
        </p>
      )}

      {report && terminal && (
        <>
          <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Start" value={report.start_price.toFixed(2)} />
            <Stat label="Median" value={terminal.p50.toFixed(2)} />
            <Stat
              label="90% band"
              value={`${terminal.p5.toFixed(2)} – ${terminal.p95.toFixed(2)}`}
            />
            <Stat
              label="P(gain)"
              value={`${terminal.prob_gain_pct.toFixed(1)}%`}
              tone={probabilityTone(terminal.prob_gain_pct)}
            />
            <Stat
              label="P(+5%)"
              value={`${terminal.prob_gain_5_pct.toFixed(1)}%`}
            />
            <Stat
              label="P(-5%)"
              value={`${terminal.prob_loss_5_pct.toFixed(1)}%`}
            />
          </div>
          <ResponsiveContainer width="100%" height={180}>
            <LineChart
              data={report.steps}
              margin={{ top: 4, right: 8, bottom: 0, left: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
              <XAxis dataKey="step" stroke="#94a3b8" tick={{ fontSize: 10 }} />
              <YAxis
                domain={["auto", "auto"]}
                stroke="#94a3b8"
                tick={{ fontSize: 10 }}
                tickFormatter={(v: number) => v.toFixed(1)}
              />
              <Tooltip
                contentStyle={{
                  background: "#1e293b",
                  border: "1px solid #334155",
                  borderRadius: 6,
                  fontSize: 12,
                }}
                labelFormatter={(step) => `step ${step}`}
                formatter={(v: number) => v.toFixed(2)}
              />
              <Line dataKey="p95" name="p95" stroke="#22c55e" dot={false} strokeWidth={1} />
              <Line dataKey="p75" name="p75" stroke="#4ade80" dot={false} strokeWidth={1} strokeOpacity={0.6} />
              <Line dataKey="p50" name="p50" stroke="#fbbf24" dot={false} strokeWidth={2} />
              <Line dataKey="p25" name="p25" stroke="#f87171" dot={false} strokeWidth={1} strokeOpacity={0.6} />
              <Line dataKey="p5" name="p5" stroke="#ef4444" dot={false} strokeWidth={1} />
            </LineChart>
          </ResponsiveContainer>
          <p className="mt-2 text-xs text-gray-500">
            Bootstrap resample of this window's log returns; the band is the
            5th–95th percentile across {report.paths} seeded paths, and the
            median max drawdown is {terminal.median_max_drawdown_pct.toFixed(1)}%.
          </p>
        </>
      )}
    </section>
  );
}
