import { useState } from 'react';
import { client } from '../api/client';

type CompareSeries = { symbol: string; points: { time_ms: number; value: number }[] };

const COLORS = ['#60a5fa', '#f59e0b', '#34d399', '#f472b6', '#a78bfa', '#fb7185', '#22d3ee', '#facc15', '#4ade80', '#c084fc'];

function CompareChart({ series }: { series: CompareSeries[] }) {
  const all = series.flatMap((s) => s.points);
  if (all.length === 0) return <p className="text-xs text-gray-500">No data for the selected window.</p>;
  const values = all.map((p) => p.value);
  const minV = Math.min(...values, 0);
  const maxV = Math.max(...values, 0);
  const range = maxV - minV || 1;
  const w = 800;
  const h = 220;
  const pad = { l: 40, r: 10, t: 10, b: 20 };
  const x0 = pad.l, y0 = pad.t, iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;
  const times = all.map((p) => p.time_ms);
  const minT = Math.min(...times);
  const maxT = Math.max(...times);
  const tr = maxT - minT || 1;
  const x = (t: number) => x0 + ((t - minT) / tr) * iw;
  const y = (v: number) => y0 + ih - ((v - minV) / range) * ih;
  const zeroY = y(0);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-56" role="img" aria-label="Normalized symbol comparison chart">
      <line x1={x0} x2={w - pad.r} y1={zeroY} y2={zeroY} stroke="#374151" strokeDasharray="4 3" />
      <text x={2} y={zeroY + 4} fontSize="10" fill="#9ca3af">0%</text>
      <text x={2} y={y0 + 8} fontSize="10" fill="#9ca3af">{maxV.toFixed(1)}%</text>
      <text x={2} y={y0 + ih} fontSize="10" fill="#9ca3af">{minV.toFixed(1)}%</text>
      {series.map((s, i) => {
        if (s.points.length === 0) return null;
        const d = s.points.map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${x(p.time_ms).toFixed(1)} ${y(p.value).toFixed(1)}`).join(' ');
        return <path key={s.symbol} d={d} fill="none" stroke={COLORS[i % COLORS.length]} strokeWidth="2" />;
      })}
    </svg>
  );
}

export default function SymbolComparePanel({ defaultSymbols, interval }: { defaultSymbols: string[]; interval: string }) {
  const [input, setInput] = useState(defaultSymbols.slice(0, 4).join(','));
  const [series, setSeries] = useState<CompareSeries[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastQuery, setLastQuery] = useState<{ symbols: string[]; interval: string; fromMs: number; toMs: number } | null>(null);

  const run = async () => {
    const symbols = input.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean);
    if (symbols.length < 2) { setError('Enter at least two symbols (comma-separated).'); return; }
    setLoading(true); setError(null);
    try {
      const toMs = Date.now();
      const fromMs = toMs - 7 * 24 * 3600 * 1000;
      const iv = interval || '1h';
      const res = await client.compareSymbols(symbols, iv, fromMs, toMs);
      setSeries(res.series);
      setLastQuery({ symbols, interval: iv, fromMs, toMs });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Compare failed');
    } finally { setLoading(false); }
  };

  const exportCompare = async (format: 'csv' | 'json') => {
    if (!lastQuery) return;
    setError(null);
    try {
      const blob = await client.exportCompare(lastQuery.symbols, lastQuery.interval, lastQuery.fromMs, lastQuery.toMs, format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `compare.${format}`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Export failed');
    }
  };

  return (
    <section className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3">
      <div>
        <h3 className="text-sm font-medium text-gray-300">Symbol comparison</h3>
        <p className="text-xs text-gray-500 mt-1">Normalized % performance over the last 7 days (rebased to 0%).</p>
      </div>
      <div className="flex flex-wrap gap-2 items-end">
        <label className="block">
          <span className="block text-xs text-gray-500 mb-1">Symbols (comma-separated)</span>
          <input aria-label="Compare symbols" value={input} onChange={(e) => setInput(e.target.value)} className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm min-w-[260px]" placeholder="BTCUSDT,ETHUSDT" />
        </label>
        <button type="button" onClick={() => void run()} disabled={loading} className="min-h-9 rounded bg-violet-600 px-4 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50">
          {loading ? 'Loading…' : 'Compare'}
        </button>
        {series.length > 0 && (['csv','json'] as const).map((fmt) => (
          <button key={fmt} type="button" onClick={() => void exportCompare(fmt)} className="min-h-9 rounded border border-gray-700 px-3 text-sm text-gray-300 hover:bg-gray-800">
            Export {fmt.toUpperCase()}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
      {series.length > 0 && (
        <>
          <div className="flex flex-wrap gap-3 text-xs">
            {series.map((s, i) => (
              <span key={s.symbol} className="flex items-center gap-1 text-gray-300">
                <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: COLORS[i % COLORS.length] }} />
                {s.symbol}
              </span>
            ))}
          </div>
          <CompareChart series={series} />
        </>
      )}
    </section>
  );
}
