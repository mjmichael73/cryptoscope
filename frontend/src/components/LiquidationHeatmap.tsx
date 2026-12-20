import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import type { LiquidationHeatmap as LiquidationHeatmapData } from "../types";

/** How many forced orders the heatmap summarizes. */
export const HEATMAP_ROWS = 1000;

interface Props {
  symbol: string;
}

function intensity(notional: number, max: number): number {
  if (max <= 0 || notional <= 0) return 0;
  // Square root keeps small clusters visible next to one huge cascade.
  return Math.min(1, Math.sqrt(notional / max));
}

function time(ts: number): string {
  return new Date(ts).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Forced-order heatmap: price bands down the rows, time slices across the
 * columns, brightness by liquidated notional. It summarizes the same venue
 * rows as the tape, so the two panels always agree on what was captured.
 */
export default function LiquidationHeatmap({ symbol }: Props) {
  const [grid, setGrid] = useState<LiquidationHeatmapData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (!symbol) return;
    setLoading(true);
    try {
      setGrid(await client.getLiquidationHeatmap(symbol, HEATMAP_ROWS));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Heatmap unavailable");
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    void load();
  }, [load]);

  const byKey = new Map(
    (grid?.cells ?? []).map((cell) => [
      `${cell.price_bucket}:${cell.time_bucket}`,
      cell,
    ]),
  );

  return (
    <section
      aria-label={`Liquidation heatmap for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Liquidation heatmap — {symbol}
        </h3>
        <button
          type="button"
          aria-label="Refresh liquidation heatmap"
          disabled={loading}
          onClick={() => void load()}
          className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-50"
        >
          {loading ? "Loading…" : "Refresh"}
        </button>
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!error && grid && grid.cells.length === 0 && (
        <p className="text-xs text-gray-500">
          No forced orders captured for this symbol yet.
        </p>
      )}

      {grid && grid.cells.length > 0 && (
        <div className="flex gap-2">
          <div className="flex flex-col justify-between py-0.5 text-[10px] text-gray-500">
            <span>{grid.price_max.toFixed(2)}</span>
            <span>{grid.price_min.toFixed(2)}</span>
          </div>
          <div className="min-w-0 flex-1">
            <div
              role="img"
              aria-label={`Liquidation heatmap grid for ${symbol}`}
              className="grid gap-px"
              style={{
                gridTemplateColumns: `repeat(${grid.time_buckets}, minmax(0, 1fr))`,
              }}
            >
              {Array.from({ length: grid.price_buckets }, (_, i) => grid.price_buckets - 1 - i).map(
                (priceBucket) =>
                  Array.from({ length: grid.time_buckets }, (_, timeBucket) => {
                    const cell = byKey.get(`${priceBucket}:${timeBucket}`);
                    const level = intensity(cell?.notional ?? 0, grid.max_notional);
                    return (
                      <div
                        key={`${priceBucket}:${timeBucket}`}
                        data-testid="heatmap-cell"
                        title={
                          cell
                            ? `Long ${cell.long_notional.toFixed(0)} · Short ${cell.short_notional.toFixed(0)} · ${cell.count} orders`
                            : undefined
                        }
                        className="h-3 rounded-sm"
                        style={{
                          backgroundColor:
                            level > 0
                              ? `rgba(244, 63, 94, ${0.15 + level * 0.85})`
                              : "rgba(31, 41, 55, 0.6)",
                        }}
                      />
                    );
                  }),
              )}
            </div>
            <div className="mt-1 flex justify-between text-[10px] text-gray-500">
              <span>{time(grid.from_ms)}</span>
              <span>{time(grid.to_ms)}</span>
            </div>
          </div>
        </div>
      )}

      <p className="mt-2 text-[10px] text-gray-500">
        Brightness is liquidated notional per price band and time slice; long
        liquidations are exchange sells, short ones are buys.
      </p>
    </section>
  );
}
