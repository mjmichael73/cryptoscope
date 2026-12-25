import { useState } from 'react';
import { client } from '../api/client';
import type { ExecutionQuality } from '../types';

export default function ExecutionQualityPanel({ portfolioId }: { portfolioId: string }) {
  const [report, setReport] = useState<ExecutionQuality | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setReport(await client.getExecutionQuality(portfolioId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Failed to load execution quality');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mt-3 rounded-lg border border-gray-800 bg-gray-950/40 p-3">
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="text-xs font-medium text-gray-300">Execution quality</p>
          <p className="text-xs text-gray-500">Slippage and fee drag from recorded fills.</p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="min-h-9 rounded border border-gray-700 px-3 text-xs text-gray-200 hover:bg-gray-800 disabled:opacity-50"
        >
          {loading ? 'Loading…' : 'Load quality'}
        </button>
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-rose-300">{error}</p>}
      {report && (
        <dl className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          <div><dt className="text-gray-500">Grade</dt><dd className="font-mono text-gray-100">{report.grade}</dd></div>
          <div><dt className="text-gray-500">Fills</dt><dd className="font-mono text-gray-100">{report.fills}</dd></div>
          <div><dt className="text-gray-500">Avg slippage</dt><dd className="font-mono text-gray-100">{report.avg_slippage_bps.toFixed(2)} bps</dd></div>
          <div><dt className="text-gray-500">Avg fee</dt><dd className="font-mono text-gray-100">{report.avg_fee_bps.toFixed(2)} bps</dd></div>
          <div><dt className="text-gray-500">Cost drag</dt><dd className="font-mono text-gray-100">{report.cost_drag_bps.toFixed(2)} bps</dd></div>
          <div><dt className="text-gray-500">Total drag</dt><dd className="font-mono text-gray-100">{report.total_cost_drag.toFixed(4)}</dd></div>
          <div><dt className="text-gray-500">Worst slippage</dt><dd className="font-mono text-gray-100">{report.worst_slippage_bps.toFixed(2)} bps</dd></div>
          <div><dt className="text-gray-500">Notional</dt><dd className="font-mono text-gray-100">{report.total_notional.toFixed(2)}</dd></div>
        </dl>
      )}
    </div>
  );
}
