import { useEffect, useMemo, useState } from "react";
import { client } from "../api/client";
import type { CopilotUsage } from "../types";

const TOKEN_FORMAT = new Intl.NumberFormat("en-US");

function tokens(value: number): string {
  return TOKEN_FORMAT.format(Math.round(value));
}

function cost(value: number): string {
  return `$${value.toFixed(4)}`;
}

const RANGES = [7, 30, 90] as const;

/** Modal showing the tenant's copilot token/cost ledger and today's budget. */
export default function CopilotUsagePanel({ onClose }: { onClose?: () => void }) {
  const [days, setDays] = useState<number>(30);
  const [usage, setUsage] = useState<CopilotUsage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setUsage(null);
    setError(null);
    client
      .getCopilotUsage(days)
      .then((result) => {
        if (!cancelled) setUsage(result);
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load usage");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [days]);

  useEffect(() => {
    if (!onClose) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const maxDailyTokens = useMemo(
    () => (usage ? Math.max(1, ...usage.daily.map((day) => day.tokens)) : 1),
    [usage],
  );

  const tokenBudgetPct =
    usage && usage.token_limit > 0
      ? Math.min(100, (usage.today_tokens / usage.token_limit) * 100)
      : 0;
  const costBudgetPct =
    usage && usage.cost_limit_usd > 0
      ? Math.min(100, (usage.today_cost_usd / usage.cost_limit_usd) * 100)
      : 0;

  const recent = usage ? [...usage.daily].slice(-8).reverse() : [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button
        type="button"
        aria-label="Close usage backdrop"
        onClick={onClose}
        className="absolute inset-0 h-full w-full cursor-default bg-black/60"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Copilot usage"
        className="relative max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-gray-700 bg-gray-900 p-5 shadow-2xl"
      >
        <header className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-gray-100">Copilot usage &amp; cost</h2>
            <p className="mt-0.5 text-xs text-gray-500">
              Daily token and estimated-cost totals for this tenant.
            </p>
          </div>
          {onClose && (
            <button
              type="button"
              aria-label="Close usage"
              onClick={onClose}
              className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-lg text-gray-400 hover:bg-gray-800 hover:text-gray-100"
            >
              ×
            </button>
          )}
        </header>

        <div className="mb-4 flex gap-1" role="group" aria-label="Usage range">
          {RANGES.map((range) => (
            <button
              key={range}
              type="button"
              aria-pressed={days === range}
              onClick={() => setDays(range)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                days === range
                  ? "bg-violet-600 text-white"
                  : "border border-gray-700 text-gray-300 hover:bg-gray-800"
              }`}
            >
              {range}d
            </button>
          ))}
        </div>

        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {!error && !usage && <p className="text-sm text-gray-500">Loading usage…</p>}

        {usage && (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded-lg bg-gray-800/60 p-3">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">Tokens ({usage.days}d)</p>
                <p data-testid="usage-total-tokens" className="mt-1 font-mono text-lg font-semibold text-gray-100">
                  {tokens(usage.total_tokens)}
                </p>
              </div>
              <div className="rounded-lg bg-gray-800/60 p-3">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">Cost ({usage.days}d)</p>
                <p data-testid="usage-total-cost" className="mt-1 font-mono text-lg font-semibold text-emerald-400">
                  {cost(usage.total_cost_usd)}
                </p>
              </div>
              <div className="rounded-lg bg-gray-800/60 p-3">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">Active days</p>
                <p className="mt-1 font-mono text-lg font-semibold text-gray-100">{usage.active_days}</p>
              </div>
              <div className="rounded-lg bg-gray-800/60 p-3">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">Today tokens</p>
                <p data-testid="usage-today-tokens" className="mt-1 font-mono text-lg font-semibold text-violet-300">
                  {tokens(usage.today_tokens)}
                </p>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <div className="mb-1 flex items-baseline justify-between text-xs">
                  <span className="text-gray-400">Today&apos;s token budget</span>
                  <span className="font-mono text-gray-300">
                    {usage.token_limit > 0
                      ? `${tokens(usage.today_tokens)} / ${tokens(usage.token_limit)}`
                      : "No limit"}
                  </span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-gray-800">
                  <div
                    data-testid="token-budget-bar"
                    className="h-full rounded-full bg-violet-500"
                    style={{ width: `${tokenBudgetPct}%` }}
                  />
                </div>
                {usage.tokens_remaining != null && (
                  <p className="mt-1 text-[11px] text-gray-500">
                    {tokens(usage.tokens_remaining)} tokens remaining today
                  </p>
                )}
              </div>
              <div>
                <div className="mb-1 flex items-baseline justify-between text-xs">
                  <span className="text-gray-400">Today&apos;s cost budget</span>
                  <span className="font-mono text-gray-300">
                    {usage.cost_limit_usd > 0
                      ? `${cost(usage.today_cost_usd)} / ${cost(usage.cost_limit_usd)}`
                      : "No limit"}
                  </span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-gray-800">
                  <div
                    data-testid="cost-budget-bar"
                    className="h-full rounded-full bg-emerald-500"
                    style={{ width: `${costBudgetPct}%` }}
                  />
                </div>
                {usage.cost_remaining_usd != null && (
                  <p className="mt-1 text-[11px] text-gray-500">
                    {cost(usage.cost_remaining_usd)} remaining today
                  </p>
                )}
              </div>
            </div>

            <div>
              <p className="mb-2 text-[10px] uppercase tracking-wide text-gray-500">
                Daily tokens · last {usage.days} days
              </p>
              <div className="flex h-28 items-end gap-[2px] rounded-lg bg-gray-950/40 p-2">
                {usage.daily.map((day) => (
                  <div
                    key={day.day}
                    data-testid="usage-bar"
                    title={`${day.day}: ${tokens(day.tokens)} tokens, ${cost(day.cost_usd)}`}
                    className="group flex h-full flex-1 items-end"
                  >
                    <div
                      className="w-full rounded-t bg-violet-500/70 transition-colors group-hover:bg-violet-400"
                      style={{
                        height: `${Math.max(day.tokens > 0 ? 3 : 0, (day.tokens / maxDailyTokens) * 100)}%`,
                      }}
                    />
                  </div>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-gray-500">
                  <tr>
                    <th className="py-1 pr-3 font-medium">Day</th>
                    <th className="py-1 pr-3 font-medium">Tokens</th>
                    <th className="py-1 font-medium">Est. cost</th>
                  </tr>
                </thead>
                <tbody className="font-mono text-gray-300">
                  {recent.map((day) => (
                    <tr key={day.day} className="border-t border-gray-800">
                      <td className="py-1 pr-3 text-gray-400">{day.day}</td>
                      <td className="py-1 pr-3">{tokens(day.tokens)}</td>
                      <td className="py-1">{cost(day.cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
