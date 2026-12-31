import type { SentimentReport } from "../types";

/** Hex colors keyed to the five Fear/Greed bands (matches the Dashboard palette). */
export function sentimentColor(score: number | null | undefined): string {
  if (score == null) return "#6b7280";
  if (score < 25) return "#f87171"; // red-400
  if (score < 45) return "#fb923c"; // orange-400
  if (score <= 55) return "#facc15"; // yellow-400
  if (score <= 75) return "#a3e635"; // lime-400
  return "#34d399"; // emerald-400
}

function sentimentTextClass(score: number | null | undefined): string {
  if (score == null) return "text-gray-400";
  if (score < 25) return "text-red-400";
  if (score < 45) return "text-orange-400";
  if (score <= 55) return "text-yellow-300";
  if (score <= 75) return "text-lime-400";
  return "text-emerald-400";
}

function formatReturn(value: number | null): string {
  if (value == null) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/** Compact 0–100 trend line for the sentiment history. */
function SentimentTrend({ values }: { values: number[] }) {
  const width = 132;
  const height = 40;
  if (values.length < 2) {
    return <span aria-hidden="true" className="inline-block" style={{ width, height }} />;
  }
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * (width - 4) + 2;
      const y = height - 4 - (Math.max(0, Math.min(100, value)) / 100) * (height - 8);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Sentiment history over the window"
      className="shrink-0"
    >
      <line x1="2" y1={height / 2} x2={width - 2} y2={height / 2} stroke="#1f2937" strokeWidth="1" />
      <polyline
        points={points}
        fill="none"
        stroke="#a78bfa"
        strokeWidth="1.75"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function SentimentCard({ report }: { report: SentimentReport }) {
  if (!report.available || report.score == null) {
    return (
      <section
        aria-label="Market sentiment"
        className="rounded-lg border border-gray-800 bg-gray-900 p-4"
      >
        <div className="mb-2 flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Market sentiment</h3>
          <span className="text-xs text-gray-500">Fear &amp; Greed</span>
        </div>
        <p className="text-sm text-gray-500">Not enough candle history to score sentiment yet.</p>
      </section>
    );
  }

  const score = report.score;
  const strongest = report.rows.slice(0, 3);
  const weakest = report.rows.length > 3 ? report.rows.slice(-3).reverse() : [];

  return (
    <section
      aria-label="Market sentiment"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">Market sentiment</h3>
        <span data-testid="sentiment-label" className={`text-xs font-semibold ${sentimentTextClass(score)}`}>
          {report.label}
        </span>
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        <div>
          <div className="flex items-center gap-4">
            <div className="flex items-end gap-1.5">
              <span
                data-testid="sentiment-score"
                className={`text-5xl font-bold leading-none ${sentimentTextClass(score)}`}
              >
                {Math.round(score)}
              </span>
              <span className="pb-1 text-xs text-gray-500">/ 100</span>
            </div>
            <SentimentTrend values={report.history.map((point) => point.score)} />
          </div>

          <div
            className="relative mt-3 h-2.5 overflow-hidden rounded-full bg-gray-800"
            role="img"
            aria-label={`Sentiment gauge at ${Math.round(score)} out of 100`}
          >
            <div
              className="h-full rounded-full transition-[width]"
              style={{ width: `${score}%`, backgroundColor: sentimentColor(score) }}
            />
          </div>
          <div className="mt-1 flex justify-between text-[10px] uppercase tracking-wide text-gray-600">
            <span>Extreme fear</span>
            <span>Neutral</span>
            <span>Extreme greed</span>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
            <div>
              <p className="mb-1 text-gray-500">Strongest</p>
              {strongest.map((row) => (
                <div key={row.symbol} className="flex items-center justify-between gap-2 py-0.5">
                  <span className="font-mono text-gray-300">{row.symbol}</span>
                  <span className="font-mono text-emerald-400">{formatReturn(row.return_pct)}</span>
                </div>
              ))}
            </div>
            <div>
              <p className="mb-1 text-gray-500">Weakest</p>
              {weakest.length === 0 ? (
                <p className="text-gray-600">Need more symbols</p>
              ) : (
                weakest.map((row) => (
                  <div key={row.symbol} className="flex items-center justify-between gap-2 py-0.5">
                    <span className="font-mono text-gray-300">{row.symbol}</span>
                    <span className="font-mono text-rose-400">{formatReturn(row.return_pct)}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <ul className="space-y-2.5">
          {report.components.map((component) => (
            <li key={component.key}>
              <div className="flex items-center justify-between text-xs">
                <span className="text-gray-400">{component.label}</span>
                <span className="font-mono text-gray-300">
                  {component.score == null ? "—" : component.score.toFixed(0)}
                </span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-gray-800">
                <div
                  className="h-full rounded-full"
                  style={{
                    width: `${component.score ?? 0}%`,
                    backgroundColor: sentimentColor(component.score),
                  }}
                />
              </div>
            </li>
          ))}
        </ul>
      </div>

      <p className="mt-3 text-[11px] text-gray-600">
        {report.symbols_evaluated} symbols · {report.interval} · {report.lookback_days}d window ·
        composite of momentum, trend, breadth, volatility and taker buying
      </p>
    </section>
  );
}
