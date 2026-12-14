import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { VolumeProfile } from '../types';

/**
 * How much history each interval reads. A profile over the whole stored history
 * would grow without bound, so the panel asks for a window that stays useful
 * while keeping one request small.
 */
export const PROFILE_WINDOW_MS: Record<string, number> = {
  '1m': 24 * 3_600_000,
  '5m': 3 * 86_400_000,
  '1h': 14 * 86_400_000,
  '1d': 365 * 86_400_000,
};

interface Props {
  symbol: string;
  interval: string;
}

function compact(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return value.toFixed(2);
}

/**
 * Volume profile for one symbol and interval: how much volume traded in each
 * price bucket over the recent window, highest price first. The point of
 * control (busiest bin) is labelled and the value-area bins are drawn solid,
 * so acceptance around the fair price is visible at a glance.
 */
export default function VolumeProfilePanel({ symbol, interval }: Props) {
  const [profile, setProfile] = useState<VolumeProfile | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const windowMs = PROFILE_WINDOW_MS[interval] ?? PROFILE_WINDOW_MS['1m'];
        const result = await client.getVolumeProfile(
          symbol,
          interval,
          Date.now() - windowMs,
        );
        if (cancelled) return;
        setProfile(result);
        setError('');
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Volume profile unavailable');
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const maxVolume = Math.max(...(profile?.bins.map((bin) => bin.volume) ?? []), 0);
  // Price runs bottom-up in the data; draw the highest price at the top. The
  // POC is the first busiest bin, matching the domain's tie-break.
  const rows = [...(profile?.bins ?? [])].reverse();
  const pocBin = profile?.bins.find((bin) => bin.volume === maxVolume && maxVolume > 0);
  const inValueArea = (price: number) =>
    profile?.value_area_low != null &&
    profile?.value_area_high != null &&
    price >= profile.value_area_low &&
    price <= profile.value_area_high;
  const hasPoc = profile?.poc != null;

  return (
    <section
      aria-label={`Volume profile for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Volume profile — {symbol} ({interval})
        </h3>
        {profile && hasPoc && (
          <span className="text-xs text-gray-500">
            POC {profile.poc!.toFixed(2)} · VA {profile.value_area_low!.toFixed(2)}–
            {profile.value_area_high!.toFixed(2)} · {compact(profile.total_volume)} vol
          </span>
        )}
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!profile && !error && (
        <p className="text-xs text-gray-500">Loading volume profile...</p>
      )}

      {profile && !hasPoc && !error && (
        <p className="text-xs text-gray-500">No traded volume in this window.</p>
      )}

      {profile && hasPoc && (
        <div className="space-y-px" role="img" aria-label="Volume by price bin, highest price first">
          {rows.map((bin) => {
            const isPoc = bin === pocBin;
            const accepted = inValueArea(bin.price_low);
            const buyShare = bin.volume > 0 ? bin.buy_volume / bin.volume : 0;
            return (
              <div key={bin.price_low} className="flex items-center gap-2">
                <span className="w-16 shrink-0 text-right font-mono text-[10px] text-gray-500">
                  {bin.price_low.toFixed(2)}
                </span>
                <div className="relative h-1.5 flex-1 rounded-sm bg-gray-800/30">
                  <div
                    className={`absolute inset-y-0 left-0 flex rounded-sm ${accepted ? 'opacity-100' : 'opacity-40'}`}
                    style={{
                      width: `${maxVolume > 0 ? (bin.volume / maxVolume) * 100 : 0}%`,
                    }}
                  >
                    <div className="bg-emerald-600" style={{ width: `${buyShare * 100}%` }} />
                    <div className="flex-1 bg-red-700" />
                  </div>
                </div>
                <span className="w-8 shrink-0 text-[10px] text-amber-400">
                  {isPoc ? 'POC' : ''}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {profile && hasPoc && (
        <p className="mt-2 text-[10px] text-gray-500">
          Bars are reconstructed from OHLCV: each candle's volume is spread across
          its high-low range. Green is taker buying, red taker selling.
        </p>
      )}
    </section>
  );
}
