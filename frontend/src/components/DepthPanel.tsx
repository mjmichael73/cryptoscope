import { useDepthStream } from '../hooks/useDepthStream';
import DepthHeatmap from './DepthHeatmap';

/** How many price levels of each side are drawn; the API returns the full book. */
export const DEPTH_LEVELS_SHOWN = 8;
/** How many recent imbalance observations the mini history keeps. */
export const IMBALANCE_HISTORY = 40;

interface Props {
  symbol: string;
}

/**
 * Liquidity panel for one symbol: the newest top-of-book snapshot as mirrored
 * bid/ask ladders plus the recent imbalance history. The book arrives live over
 * SSE, seeded with the REST history.
 */
export default function DepthPanel({ symbol }: Props) {
  const { snapshots, connected, error } = useDepthStream(symbol);

  const latest = snapshots[snapshots.length - 1];
  const maxSize = latest
    ? Math.max(
        ...latest.bids.map((level) => level.size),
        ...latest.asks.map((level) => level.size),
        0,
      )
    : 0;
  const spread =
    latest && latest.bids.length > 0 && latest.asks.length > 0
      ? latest.asks[0].price - latest.bids[0].price
      : 0;
  const history = snapshots.slice(-IMBALANCE_HISTORY);

  return (
    <section
      aria-label={`Order book depth for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Liquidity depth — {symbol}
          {connected && (
            <span className="ml-2 text-xs text-emerald-400" aria-label="live">
              ● live
            </span>
          )}
        </h3>
        {latest && (
          <span className="text-xs text-gray-500">
            spread {spread.toFixed(2)} · imbalance{' '}
            <span className={latest.imbalance >= 0 ? 'text-emerald-400' : 'text-red-400'}>
              {(latest.imbalance * 100).toFixed(1)}%
            </span>
          </span>
        )}
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!latest && !error && (
        <p className="text-xs text-gray-500">No depth captured for this symbol yet.</p>
      )}

      {latest && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <h4 className="mb-1 text-xs font-medium text-emerald-400">Bids</h4>
            <ul className="space-y-1">
              {latest.bids.slice(0, DEPTH_LEVELS_SHOWN).map((level) => (
                <li key={`bid-${level.price}`} className="relative flex justify-between rounded bg-gray-800/40 px-2 py-0.5 text-xs">
                  <span
                    aria-hidden="true"
                    className="absolute inset-y-0 left-0 rounded bg-emerald-900/40"
                    style={{ width: `${maxSize > 0 ? (level.size / maxSize) * 100 : 0}%` }}
                  />
                  <span className="relative font-mono text-gray-300">{level.price.toFixed(2)}</span>
                  <span className="relative font-mono text-gray-400">{level.size.toFixed(4)}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h4 className="mb-1 text-xs font-medium text-red-400">Asks</h4>
            <ul className="space-y-1">
              {latest.asks.slice(0, DEPTH_LEVELS_SHOWN).map((level) => (
                <li key={`ask-${level.price}`} className="relative flex justify-between rounded bg-gray-800/40 px-2 py-0.5 text-xs">
                  <span
                    aria-hidden="true"
                    className="absolute inset-y-0 right-0 rounded bg-red-900/40"
                    style={{ width: `${maxSize > 0 ? (level.size / maxSize) * 100 : 0}%` }}
                  />
                  <span className="relative font-mono text-gray-300">{level.price.toFixed(2)}</span>
                  <span className="relative font-mono text-gray-400">{level.size.toFixed(4)}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {history.length > 1 && (
        <div className="mt-3">
          <h4 className="mb-1 text-xs font-medium text-gray-400">Imbalance history</h4>
          <div className="flex h-10 items-end gap-px" aria-hidden="true">
            {history.map((snapshot) => (
              <div
                key={snapshot.ts_ms}
                className={`flex-1 rounded-t ${snapshot.imbalance >= 0 ? 'bg-emerald-700' : 'bg-red-700'}`}
                style={{
                  height: `${Math.max(4, Math.abs(snapshot.imbalance) * 100)}%`,
                  alignSelf: snapshot.imbalance >= 0 ? 'flex-end' : 'flex-start',
                }}
              />
            ))}
          </div>
        </div>
      )}

      {snapshots.length > 0 && (
        <div className="mt-3">
          <h4 className="mb-1 text-xs font-medium text-gray-400">Depth heatmap</h4>
          <DepthHeatmap snapshots={snapshots} />
        </div>
      )}
    </section>
  );
}
