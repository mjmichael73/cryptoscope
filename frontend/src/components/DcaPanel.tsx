import { useState, type FormEvent } from "react";
import { client } from "../api/client";
import type { DcaSimulation } from "../types";

function money(value: number, digits = 2): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function pct(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

const INTERVALS = ["1m", "5m", "1h", "1d"] as const;

/** Dollar-cost averaging vs lump-sum simulator (stateless; no orders placed). */
export default function DcaPanel() {
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval, setIntervalValue] = useState<string>("1h");
  const [lookbackDays, setLookbackDays] = useState("30");
  const [investment, setInvestment] = useState("100");
  const [everyBars, setEveryBars] = useState("24");
  const [feeBps, setFeeBps] = useState("0");
  const [result, setResult] = useState<DcaSimulation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const run = async (event: FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      setResult(
        await client.simulateDca({
          symbol: symbol.trim().toUpperCase(),
          interval,
          lookback_days: Number(lookbackDays),
          investment_usd: Number(investment),
          every_bars: Number(everyBars),
          fee_bps: Number(feeBps),
        }),
      );
    } catch (cause: unknown) {
      setResult(null);
      setError(cause instanceof Error ? cause.message : "simulation failed");
    } finally {
      setLoading(false);
    }
  };

  const diff = result ? result.return_pct - result.lump_sum.return_pct : 0;
  const dcaLeads = diff > 0;

  const stats: Array<{ label: string; value: string; tone?: string }> = result
    ? [
        { label: "Contributions", value: String(result.contributions) },
        { label: "Total invested", value: `$${money(result.total_invested_usd)}` },
        { label: "Fees", value: `$${money(result.total_fees_usd)}` },
        { label: "Units", value: result.units.toFixed(6) },
        { label: "Avg cost / unit", value: `$${money(result.average_cost)}` },
        { label: "Final value", value: `$${money(result.final_value_usd)}` },
      ]
    : [];

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3">
        <h2 className="text-sm font-semibold text-gray-200">DCA vs lump-sum simulator</h2>
        <p className="text-xs text-gray-500">
          Invest a fixed amount every N bars and compare dollar-cost averaging with deploying the
          same total at the first bar. Close-based, fees optional; no order is placed.
        </p>
      </header>

      <form onSubmit={(e) => void run(e)} className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-gray-400">
          Symbol
          <input
            aria-label="DCA symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="ml-1 w-28 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Interval
          <select
            aria-label="DCA interval"
            value={interval}
            onChange={(e) => setIntervalValue(e.target.value)}
            className="ml-1 rounded border border-gray-700 bg-gray-950 px-2 py-1 text-gray-200"
          >
            {INTERVALS.map((value) => (
              <option key={value} value={value}>{value}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-gray-400">
          Lookback days
          <input
            aria-label="DCA lookback days"
            type="number"
            min="1"
            max="365"
            value={lookbackDays}
            onChange={(e) => setLookbackDays(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          $ / contribution
          <input
            aria-label="Investment per contribution"
            type="number"
            min="1"
            step="any"
            value={investment}
            onChange={(e) => setInvestment(e.target.value)}
            className="ml-1 w-24 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Every N bars
          <input
            aria-label="Contribution frequency in bars"
            type="number"
            min="1"
            max="1000"
            value={everyBars}
            onChange={(e) => setEveryBars(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Fee bps
          <input
            aria-label="Fee in basis points"
            type="number"
            min="0"
            max="100"
            step="any"
            value={feeBps}
            onChange={(e) => setFeeBps(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <button
          type="submit"
          disabled={loading}
          className="rounded border border-violet-600 px-3 py-1.5 text-xs font-medium text-violet-300 hover:bg-violet-900/30 disabled:opacity-50"
        >
          {loading ? "Simulating…" : "Run simulation"}
        </button>
      </form>

      {error && <p role="alert" className="mt-2 text-xs text-red-400">{error}</p>}

      {result && (
        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            {stats.map((stat) => (
              <div key={stat.label} className="rounded-lg bg-gray-800/60 p-2.5">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">{stat.label}</p>
                <p className="mt-0.5 font-mono text-sm text-gray-100">{stat.value}</p>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-gray-800 bg-gray-950/40 p-3 text-xs">
            <div>
              <span className="text-gray-500">DCA return </span>
              <span
                data-testid="dca-return"
                className={`font-mono text-sm font-semibold ${result.return_pct >= 0 ? "text-emerald-400" : "text-rose-400"}`}
              >
                {pct(result.return_pct)}
              </span>
              <span className="ml-1 font-mono text-gray-500">
                (${money(result.return_usd)})
              </span>
            </div>
            <div>
              <span className="text-gray-500">Lump sum return </span>
              <span
                data-testid="dca-lump-return"
                className={`font-mono text-sm font-semibold ${result.lump_sum.return_pct >= 0 ? "text-emerald-400" : "text-rose-400"}`}
              >
                {pct(result.lump_sum.return_pct)}
              </span>
              <span className="ml-1 font-mono text-gray-500">
                (${money(result.lump_sum.return_usd)})
              </span>
            </div>
            <p
              data-testid="dca-verdict"
              className={`font-medium ${dcaLeads ? "text-emerald-300" : diff === 0 ? "text-gray-300" : "text-amber-300"}`}
            >
              {diff === 0
                ? "Both strategies tie over this window."
                : `${dcaLeads ? "DCA leads" : "Lump sum leads"} by ${Math.abs(diff).toFixed(2)} percentage points.`}
            </p>
          </div>

          {result.curve.length > 1 && (
            <div className="rounded-lg bg-gray-800/40 p-3">
              <p className="mb-1 text-[10px] uppercase tracking-wide text-gray-500">
                Portfolio value after each contribution
              </p>
              <svg
                width="100%"
                height="64"
                viewBox="0 0 600 64"
                preserveAspectRatio="none"
                role="img"
                aria-label="DCA portfolio value curve"
              >
                {(() => {
                  const values = result.curve.map((point) => point.value_usd);
                  const min = Math.min(...values);
                  const max = Math.max(...values);
                  const span = max - min || 1;
                  const points = values
                    .map((value, index) => {
                      const x = (index / (values.length - 1)) * 596 + 2;
                      const y = 60 - ((value - min) / span) * 54 - 4;
                      return `${x.toFixed(1)},${y.toFixed(1)}`;
                    })
                    .join(" ");
                  return (
                    <polyline
                      points={points}
                      fill="none"
                      stroke="#a78bfa"
                      strokeWidth="2"
                      vectorEffect="non-scaling-stroke"
                    />
                  );
                })()}
              </svg>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-gray-500">
                <tr>
                  <th className="py-1 pr-3 font-medium">#</th>
                  <th className="py-1 pr-3 font-medium">Date</th>
                  <th className="py-1 pr-3 font-medium">Price</th>
                  <th className="py-1 pr-3 font-medium">Invested</th>
                  <th className="py-1 pr-3 font-medium">Fee</th>
                  <th className="py-1 pr-3 font-medium">Units</th>
                  <th className="py-1 font-medium">Cumulative units</th>
                </tr>
              </thead>
              <tbody className="font-mono text-gray-300">
                {result.buys.slice(0, 8).map((buy) => (
                  <tr key={buy.index} className="border-t border-gray-800">
                    <td className="py-1 pr-3 text-gray-500">{buy.index}</td>
                    <td className="py-1 pr-3">{new Date(buy.ts_ms).toLocaleDateString()}</td>
                    <td className="py-1 pr-3">{money(buy.price, 4)}</td>
                    <td className="py-1 pr-3">{money(buy.investment_usd)}</td>
                    <td className="py-1 pr-3">{money(buy.fee_usd)}</td>
                    <td className="py-1 pr-3">{buy.units.toFixed(6)}</td>
                    <td className="py-1">{buy.cumulative_units.toFixed(6)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {result.buys.length > 8 && (
              <p className="mt-1 text-[11px] text-gray-500">
                Showing first 8 of {result.buys.length} contributions.
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
