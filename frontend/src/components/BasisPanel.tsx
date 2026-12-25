import { useState } from 'react';
import { client } from '../api/client';
import type { BasisResponse } from '../types';

function BasisChart({ points }: { points: BasisResponse['points'] }) {
  if (points.length === 0) return <p className="text-xs text-gray-500">No aligned data for the selected window.</p>;
  const values = points.map((p) => p.bps);
  const minV = Math.min(...values, 0);
  const maxV = Math.max(...values, 0);
  const range = maxV - minV || 1;
  const w = 800, h = 220;
  const pad = { l: 48, r: 10, t: 10, b: 20 };
  const x0 = pad.l, y0 = pad.t, iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;
  const minT = points[0].time_ms; const maxT = points[points.length - 1].time_ms; const tr = maxT - minT || 1;
  const x = (t: number) => x0 + ((t - minT) / tr) * iw;
  const y = (v: number) => y0 + ih - ((v - minV) / range) * ih;
  const zeroY = y(0);
  const d = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${x(p.time_ms).toFixed(1)} ${y(p.bps).toFixed(1)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-56" role="img" aria-label="Pair basis chart">
      <line x1={x0} x2={w - pad.r} y1={zeroY} y2={zeroY} stroke="#374151" strokeDasharray="4 3" />
      <text x={2} y={zeroY + 4} fontSize="10" fill="#9ca3af">0 bps</text>
      <text x={2} y={y0 + 8} fontSize="10" fill="#9ca3af">{maxV.toFixed(1)}</text>
      <text x={2} y={y0 + ih} fontSize="10" fill="#9ca3af">{minV.toFixed(1)}</text>
      <path d={d} fill="none" stroke="#a78bfa" strokeWidth="2" />
    </svg>
  );
}

export default function BasisPanel({ symbolA, symbolBDefault, interval }: { symbolA: string; symbolBDefault: string; interval: string }) {
  const [symbolB, setSymbolB] = useState(symbolBDefault);
  const [data, setData] = useState<BasisResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    const b = symbolB.trim().toUpperCase();
    if (!b) { setError('Enter a quote symbol.'); return; }
    setLoading(true); setError(null);
    try {
      const toMs = Date.now();
      const fromMs = toMs - 7 * 24 * 3600 * 1000;
      setData(await client.getBasis(symbolA, b, interval || '1h', fromMs, toMs));
    } catch (e) { setError(e instanceof Error ? e.message : 'Basis failed'); }
    finally { setLoading(false); }
  };

  const s = data?.summary;
  return (
    <section className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3">
      <div>
        <h3 className="text-sm font-medium text-gray-300">Pair basis</h3>
        <p className="text-xs text-gray-500 mt-1">Basis in bps ({symbolA} vs quote) over the last 7 days: (A−B)/B × 10,000.</p>
      </div>
      <div className="flex flex-wrap gap-2 items-end">
        <label className="block">
          <span className="block text-xs text-gray-500 mb-1">Quote symbol (B)</span>
          <input aria-label="Basis quote symbol" value={symbolB} onChange={(e) => setSymbolB(e.target.value)} className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm" placeholder="ETHUSDT" />
        </label>
        <button type="button" onClick={() => void run()} disabled={loading} className="min-h-9 rounded bg-violet-600 px-4 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50">
          {loading ? 'Loading…' : 'Load basis'}
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
      {s && (
        <div className="flex flex-wrap gap-4 text-xs text-gray-300">
          <span>Current <span className="font-mono text-gray-100">{s.current_bps?.toFixed(2) ?? '—'} bps</span></span>
          <span>Mean <span className="font-mono text-gray-100">{s.mean_bps?.toFixed(2) ?? '—'}</span></span>
          <span>Std <span className="font-mono text-gray-100">{s.std_bps?.toFixed(2) ?? '—'}</span></span>
          <span>Min/Max <span className="font-mono text-gray-100">{s.min_bps?.toFixed(2) ?? '—'} / {s.max_bps?.toFixed(2) ?? '—'}</span></span>
          <span>Ratio <span className="font-mono text-gray-100">{s.current_ratio?.toFixed(4) ?? '—'}</span></span>
        </div>
      )}
      {data && <BasisChart points={data.points} />}
    </section>
  );
}
