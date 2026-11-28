import Sparkline from "./Sparkline";
import { useSeriesStream } from "../hooks/useCandleStream";

/** The gateway rejects a stream token that names more series than this. */
export const LIVE_SERIES_CAP = 20;

/** Closes already known for a symbol, oldest first. */
export interface LiveSeed {
  closes: number[];
}

interface Props {
  symbols: string[];
  seed: Record<string, LiveSeed>;
  interval: string;
}

function percentChange(closes: number[]): number | null {
  if (closes.length < 2) return null;
  const previous = closes[closes.length - 2];
  const latest = closes[closes.length - 1];
  if (previous === 0) return null;
  return ((latest - previous) / previous) * 100;
}

/**
 * Watchlist grid fed by one multi-series SSE connection.
 *
 * Each row starts from the closes the page already loaded and then follows the
 * live stream for that symbol, so the price and last-bar change move without a
 * refetch. Symbols beyond the gateway's per-token cap are listed as omitted
 * rather than silently dropped.
 */
export default function LiveWatchlist({ symbols, seed, interval }: Props) {
  const live = symbols.slice(0, LIVE_SERIES_CAP);
  const omitted = symbols.length - live.length;
  const { candles, connected } = useSeriesStream(live, interval);

  const rows = live.map((symbol) => {
    const streamed = candles[symbol] ?? [];
    const closes = [
      ...(seed[symbol]?.closes ?? []),
      ...streamed.map((candle) => candle.close),
    ].slice(-48);
    const latest = closes.length > 0 ? closes[closes.length - 1] : null;
    const change = percentChange(closes);
    return { symbol, closes, latest, change };
  });

  return (
    <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">Live Watchlist</h3>
        <span
          className={`flex items-center gap-1.5 text-xs ${
            connected ? "text-green-400" : "text-gray-500"
          }`}
        >
          <span
            aria-hidden="true"
            className={`inline-block h-1.5 w-1.5 rounded-full ${
              connected ? "bg-green-400" : "bg-gray-600"
            }`}
          />
          {connected ? "live" : "connecting"}
        </span>
      </div>

      {rows.length === 0 ? (
        <p className="text-sm text-gray-500">No symbols tracked yet.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wider text-gray-500">
              <th className="pb-2 font-normal">Symbol</th>
              <th className="pb-2 text-right font-normal">Price</th>
              <th className="pb-2 text-right font-normal">Last bar</th>
              <th className="pb-2 pl-4 text-right font-normal">Trend</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-800/60">
            {rows.map((row) => (
              <tr key={row.symbol}>
                <td className="py-2 font-mono text-gray-200">{row.symbol}</td>
                <td className="py-2 text-right font-mono text-gray-100">
                  {row.latest === null ? "—" : row.latest.toFixed(2)}
                </td>
                <td
                  className={`py-2 text-right font-mono ${
                    row.change === null
                      ? "text-gray-500"
                      : row.change >= 0
                        ? "text-green-400"
                        : "text-red-400"
                  }`}
                >
                  {row.change === null
                    ? "—"
                    : `${row.change >= 0 ? "+" : ""}${row.change.toFixed(2)}%`}
                </td>
                <td className="py-2 pl-4 text-right">
                  <Sparkline
                    values={row.closes}
                    positive={row.change === null ? null : row.change >= 0}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <p className="mt-3 text-xs text-gray-500">
        {live.length > 0
          ? `${live.length} series on one ${interval} stream`
          : `An ${interval} stream opens once a symbol is tracked`}
        {omitted > 0 &&
          ` · ${omitted} more symbol${omitted === 1 ? "" : "s"} not shown (limit ${LIVE_SERIES_CAP})`}
        .
      </p>
    </div>
  );
}
