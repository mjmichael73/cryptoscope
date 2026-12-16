import type { FibLeg, FibonacciReport } from "../types";

interface Props {
  report: FibonacciReport | null;
  error?: string | null;
}

/** One-line description of the swing the ladder is anchored to. */
export function legLabel(leg: FibLeg): string {
  const change = `${leg.change_pct >= 0 ? "+" : ""}${leg.change_pct.toFixed(2)}%`;
  return `${leg.direction === "up" ? "Up" : "Down"} leg · ${leg.low.toFixed(2)} – ${leg.high.toFixed(2)} · ${change}`;
}

/**
 * Fibonacci ladder for the current series. The zone line answers the first
 * question a trader asks (where is price inside the swing), so it stays above
 * the full ladder rather than being buried in it.
 */
export default function FibonacciPanel({ report, error }: Props) {
  return (
    <section
      aria-label={`Fibonacci map${report ? ` for ${report.symbol}` : ""}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Fibonacci map{report && ` — ${report.symbol} (${report.interval})`}
        </h3>
        {report?.leg && (
          <span className="text-xs text-gray-500">{legLabel(report.leg)}</span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}

      {report && !report.leg && (
        <p className="text-xs text-gray-500">
          No confirmed swing in this window.
        </p>
      )}

      {report?.leg && (
        <>
          <div
            data-testid="fib-zone"
            className="mb-3 flex flex-wrap items-center gap-4 text-xs text-gray-400"
          >
            <span className="text-amber-400">
              Zone {report.current_zone ?? "—"}
            </span>
            <span>
              Retracement{" "}
              {report.retracement_pct === null
                ? "—"
                : `${report.retracement_pct.toFixed(1)}%`}
            </span>
            <span>
              Nearest{" "}
              {report.nearest_level
                ? `${report.nearest_level.label} @ ${report.nearest_level.price.toFixed(2)}`
                : "—"}
              {report.distance_pct !== null &&
                ` (${report.distance_pct.toFixed(2)}% away)`}
            </span>
          </div>
          <ul className="space-y-1">
            {report.levels.map((level) => (
              <li
                key={`${level.kind}-${level.ratio}`}
                data-testid="fib-level-row"
                className="flex items-center justify-between gap-2 rounded bg-gray-800/60 px-2 py-1 text-xs"
              >
                <span
                  className={
                    level.kind === "extension" ? "text-amber-400" : "text-gray-400"
                  }
                >
                  {level.label}
                  {level.kind === "extension" && " ext"}
                </span>
                <span className="font-mono text-gray-300">
                  {level.price.toFixed(2)}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-gray-500">
            Retracements sit inside the swing; extensions sit beyond its end.
            The zone is the band between two adjacent retracements.
          </p>
        </>
      )}
    </section>
  );
}
