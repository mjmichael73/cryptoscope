import type { DepthSnapshot } from '../types';

/** How many snapshots the heatmap draws, one column each. */
export const HEATMAP_COLUMNS = 60;
/** How many price buckets the vertical axis is split into. */
export const HEATMAP_ROWS = 14;

interface Props {
  snapshots: DepthSnapshot[];
}

interface Book {
  ts_ms: number;
  bids: { price: number; size: number }[];
  asks: { price: number; size: number }[];
}

/** A book missing a side, or with crossed best prices, cannot be drawn faithfully. */
function usable(snapshot: DepthSnapshot): boolean {
  if (snapshot.bids.length === 0 || snapshot.asks.length === 0) return false;
  return snapshot.bids[0].price < snapshot.asks[0].price;
}

/**
 * Price-by-time resting-liquidity map: columns are the newest snapshots, rows
 * are price buckets, and colour intensity is the resting size on that side.
 * Bids are green, asks are red. It is a summary of the sampled top of the book,
 * not the full ladder.
 */
export default function DepthHeatmap({ snapshots }: Props) {
  // Deduplicate by capture time, then keep the newest columns.
  const byTime = new Map<number, Book>();
  for (const snapshot of snapshots) {
    if (!usable(snapshot)) continue;
    byTime.set(snapshot.ts_ms, {
      ts_ms: snapshot.ts_ms,
      bids: snapshot.bids,
      asks: snapshot.asks,
    });
  }
  const books = [...byTime.values()]
    .sort((left, right) => left.ts_ms - right.ts_ms)
    .slice(-HEATMAP_COLUMNS);

  if (books.length === 0) {
    return (
      <p className="text-xs text-gray-500">No depth captured for this symbol yet.</p>
    );
  }

  let minPrice = Number.POSITIVE_INFINITY;
  let maxPrice = Number.NEGATIVE_INFINITY;
  for (const book of books) {
    for (const level of [...book.bids, ...book.asks]) {
      if (level.price < minPrice) minPrice = level.price;
      if (level.price > maxPrice) maxPrice = level.price;
    }
  }
  const step = maxPrice > minPrice ? (maxPrice - minPrice) / HEATMAP_ROWS : 0;
  const bucketOf = (price: number): number =>
    step > 0
      ? Math.min(HEATMAP_ROWS - 1, Math.max(0, Math.floor((price - minPrice) / step)))
      : 0;

  interface Aggregate {
    bid: number;
    ask: number;
  }
  const cells = new Map<string, Aggregate>();
  let maxSize = 0;
  books.forEach((book, column) => {
    for (const level of book.bids) {
      const key = `${column}:${bucketOf(level.price)}`;
      const cell = cells.get(key) ?? { bid: 0, ask: 0 };
      cell.bid += level.size;
      cells.set(key, cell);
      if (cell.bid > maxSize) maxSize = cell.bid;
    }
    for (const level of book.asks) {
      const key = `${column}:${bucketOf(level.price)}`;
      const cell = cells.get(key) ?? { bid: 0, ask: 0 };
      cell.ask += level.size;
      cells.set(key, cell);
      if (cell.ask > maxSize) maxSize = cell.ask;
    }
  });

  const rows = Array.from({ length: HEATMAP_ROWS }, (_, index) => HEATMAP_ROWS - 1 - index);

  return (
    <div>
      <div
        className="grid gap-px"
        style={{ gridTemplateColumns: `repeat(${books.length}, minmax(0, 1fr))` }}
        aria-hidden="true"
      >
        {rows.map((row) =>
          books.map((book, column) => {
            const cell = cells.get(`${column}:${row}`);
            const size = cell ? Math.max(cell.bid, cell.ask) : 0;
            const side = cell ? (cell.bid >= cell.ask ? 'bid' : 'ask') : null;
            if (!cell || !side) {
              return <div key={`${row}:${column}`} className="h-1.5 bg-gray-800/30" />;
            }
            const intensity = maxSize > 0 ? size / maxSize : 0;
            return (
              <div
                key={`${row}:${column}`}
                data-side={side}
                data-bucket={row}
                data-intensity={intensity.toFixed(2)}
                aria-label={`depth ${side} ${size.toFixed(4)}`}
                title={`${side} ${size.toFixed(4)} at ${book.ts_ms}`}
                className="h-1.5"
                style={{
                  backgroundColor: side === 'bid' ? '#10b981' : '#ef4444',
                  opacity: 0.15 + 0.85 * intensity,
                }}
              />
            );
          }),
        )}
      </div>
      <p className="mt-1 text-[10px] text-gray-500">
        <span>
          {snapshots.length > HEATMAP_COLUMNS
            ? `Showing the last ${HEATMAP_COLUMNS} of ${snapshots.length} snapshots.`
            : `${books.length} snapshot${books.length === 1 ? '' : 's'} drawn.`}
        </span>{' '}
        Bids green, asks red; intensity is resting size per price bucket.
      </p>
    </div>
  );
}
