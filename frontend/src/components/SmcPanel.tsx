import type { FairValueGap, OrderBlock, SmcReport } from "../types";

interface Props {
  report: SmcReport | null;
  error?: string | null;
}

/** How much of a gap later price consumed, as one short badge. */
export function gapStatus(gap: FairValueGap): string {
  if (gap.filled) return "filled";
  if (gap.mitigated) return `mitigated ${gap.filled_pct.toFixed(0)}%`;
  return "live";
}

/** One order block's lifecycle state. */
export function blockStatus(block: OrderBlock): string {
  if (block.invalidated) return "invalidated";
  if (block.mitigated) return "mitigated";
  return "live";
}

function gapRange(gap: FairValueGap): string {
  return `${gap.bottom.toFixed(2)} – ${gap.top.toFixed(2)}`;
}

/**
 * Fair value gaps and order blocks for the current series. Unmitigated gaps
 * are what matter for a trade, so the badge says how much of each gap later
 * price has already consumed rather than only whether it was touched.
 */
export default function SmcPanel({ report, error }: Props) {
  const recentGaps = report ? report.fvgs.slice(-10).reverse() : [];
  const recentBlocks = report ? report.order_blocks.slice(-8).reverse() : [];

  return (
    <section
      aria-label={`Smart-money structure${report ? ` for ${report.symbol}` : ""}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Smart-money structure
          {report && ` — ${report.symbol} (${report.interval})`}
        </h3>
        {report && (
          <span className="text-xs text-gray-500">{report.bars} bars scanned</span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}

      {report && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-4 text-xs text-gray-400">
            <span data-testid="smc-nearest">
              Close {report.close.toFixed(2)}
            </span>
            <span className="text-green-400">
              Above{" "}
              {report.nearest_gap_above
                ? gapRange(report.nearest_gap_above)
                : "—"}
            </span>
            <span className="text-red-400">
              Below{" "}
              {report.nearest_gap_below
                ? gapRange(report.nearest_gap_below)
                : "—"}
            </span>
          </div>

          <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500">
            Fair value gaps
          </h4>
          {recentGaps.length === 0 ? (
            <p className="mb-3 text-xs text-gray-500">No imbalances in this window.</p>
          ) : (
            <ul className="mb-3 space-y-1">
              {recentGaps.map((gap) => (
                <li
                  key={`${gap.kind}-${gap.open_time_ms}-${gap.bottom}`}
                  data-testid="smc-gap-row"
                  className="flex items-center justify-between gap-2 rounded bg-gray-800/60 px-2 py-1 text-xs"
                >
                  <span
                    className={
                      gap.kind === "bullish" ? "text-green-400" : "text-red-400"
                    }
                  >
                    {gap.kind === "bullish" ? "Gap up" : "Gap down"}
                  </span>
                  <span className="font-mono text-gray-300">{gapRange(gap)}</span>
                  <span
                    data-testid="smc-gap-status"
                    className={
                      gap.mitigated ? "text-gray-500" : "text-amber-400"
                    }
                  >
                    {gapStatus(gap)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500">
            Order blocks
          </h4>
          {recentBlocks.length === 0 ? (
            <p className="text-xs text-gray-500">
              No displacement candles in this window.
            </p>
          ) : (
            <ul className="space-y-1">
              {recentBlocks.map((block) => (
                <li
                  key={`${block.kind}-${block.open_time_ms}`}
                  data-testid="smc-block-row"
                  className="flex items-center justify-between gap-2 rounded bg-gray-800/60 px-2 py-1 text-xs"
                >
                  <span
                    className={
                      block.kind === "bullish" ? "text-green-400" : "text-red-400"
                    }
                  >
                    {block.kind === "bullish" ? "Demand" : "Supply"}
                  </span>
                  <span className="font-mono text-gray-300">
                    {block.bottom.toFixed(2)} – {block.top.toFixed(2)}
                  </span>
                  <span
                    className={
                      block.invalidated
                        ? "text-gray-600 line-through"
                        : block.mitigated
                          ? "text-gray-500"
                          : "text-amber-400"
                    }
                  >
                    {blockStatus(block)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          <p className="mt-2 text-xs text-gray-500">
            A gap is live until price trades into it; the badge shows how much
            of the range has been consumed. Order blocks are the last opposite
            candle before a displacement.
          </p>
        </>
      )}
    </section>
  );
}
