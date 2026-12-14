import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { AlertInsights } from '../types';

interface Props {
  days?: number;
}

function formatGap(seconds: number | null | undefined): string {
  if (seconds == null) return '—';
  if (seconds >= 3600) return `${(seconds / 3600).toFixed(1)}h`;
  if (seconds >= 60) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds)}s`;
}

/**
 * Trigger-history summary: totals, the busiest rule, its median gap, the
 * top symbol, and the hour-of-day distribution. It reads the same tenant-scoped
 * history the list below shows, rolled up by the alert service.
 */
export default function AlertInsightsPanel({ days = 30 }: Props) {
  const [report, setReport] = useState<AlertInsights | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const result = await client.getAlertInsights(days);
        if (cancelled) return;
        setReport(result);
        setError('');
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Alert insights unavailable');
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [days]);

  const busiest = report?.rules.find((rule) => rule.rule_id === report.busiest_rule_id);
  const maxHour = Math.max(...(report?.hours ?? []), 0);

  return (
    <section
      aria-label="Alert insights"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Trigger insights · last {days} days
        </h3>
        {report && (
          <span className="text-xs text-gray-500">{report.total} triggers</span>
        )}
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!report && !error && (
        <p className="text-xs text-gray-500">Loading insights...</p>
      )}

      {report && report.total === 0 && (
        <p className="text-xs text-gray-500">No triggers in this window.</p>
      )}

      {report && report.total > 0 && (
        <>
          <div className="grid gap-2 text-xs sm:grid-cols-4">
            <div className="rounded bg-gray-800/50 p-2">
              <div className="text-gray-500">Triggers</div>
              <div className="font-mono text-gray-200">{report.total}</div>
            </div>
            <div className="rounded bg-gray-800/50 p-2">
              <div className="text-gray-500">Busiest rule</div>
              <div className="font-mono text-gray-200">
                {busiest ? `${busiest.symbol} · ${busiest.triggers}` : '—'}
              </div>
            </div>
            <div className="rounded bg-gray-800/50 p-2">
              <div className="text-gray-500">Median gap</div>
              <div className="font-mono text-gray-200">
                {formatGap(busiest?.median_gap_seconds)}
              </div>
            </div>
            <div className="rounded bg-gray-800/50 p-2">
              <div className="text-gray-500">Top symbol</div>
              <div className="font-mono text-gray-200">
                {report.symbols[0]
                  ? `${report.symbols[0].symbol} · ${report.symbols[0].triggers}`
                  : '—'}
              </div>
            </div>
          </div>

          <div className="mt-3">
            <h4 className="mb-1 text-xs font-medium text-gray-400">
              Triggers by UTC hour
            </h4>
            <div className="flex h-10 items-end gap-px" role="img" aria-label="Trigger count by UTC hour">
              {report.hours.map((count, hour) => (
                <div
                  key={hour}
                  className="flex-1 rounded-t bg-violet-700"
                  title={`${hour.toString().padStart(2, '0')}:00 UTC · ${count}`}
                  style={{ height: `${maxHour > 0 ? Math.max(2, (count / maxHour) * 100) : 2}%` }}
                />
              ))}
            </div>
            <div className="flex justify-between text-[10px] text-gray-500">
              <span>00</span>
              <span>06</span>
              <span>12</span>
              <span>18</span>
              <span>23</span>
            </div>
          </div>

          <ul className="mt-3 space-y-1">
            {report.rules.slice(0, 5).map((rule) => (
              <li key={rule.rule_id} className="flex items-center gap-2 text-[10px]">
                <span className="w-20 shrink-0 truncate font-mono text-gray-300">
                  {rule.symbol}
                </span>
                <div className="h-1.5 flex-1 rounded-sm bg-gray-800/40">
                  <div
                    className="h-full rounded-sm bg-violet-600"
                    style={{ width: `${rule.share_pct}%` }}
                  />
                </div>
                <span className="w-16 shrink-0 text-right font-mono text-gray-400">
                  {rule.triggers} · {rule.share_pct.toFixed(0)}%
                </span>
                <span className="w-12 shrink-0 text-right font-mono text-gray-500">
                  {formatGap(rule.median_gap_seconds)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
