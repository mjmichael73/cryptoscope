import type {
  PaChartPattern,
  PaConfluenceFactor,
  PaMtfInterval,
  PaStructureEvent,
  PaTrendline,
  PriceActionReport,
} from '../types';

/** Which overlay groups the candle chart draws. */
export interface PriceActionOverlays {
  swings: boolean;
  breaks: boolean;
  trendlines: boolean;
  patterns: boolean;
}

interface Props {
  report: PriceActionReport | null;
  error: string | null;
  overlays: PriceActionOverlays;
  onOverlaysChange: (next: PriceActionOverlays) => void;
}

const TOGGLES: { key: keyof PriceActionOverlays; label: string }[] = [
  { key: 'swings', label: 'Swing labels' },
  { key: 'breaks', label: 'Structure breaks' },
  { key: 'trendlines', label: 'Trendlines' },
  { key: 'patterns', label: 'Pattern outlines' },
];

function capitalize(value: string): string {
  return value[0].toUpperCase() + value.slice(1);
}

function price(value: number | null): string {
  return value === null ? '—' : String(Number(value.toFixed(2)));
}

function clock(ms: number): string {
  const date = new Date(ms);
  return `${date.getHours().toString().padStart(2, '0')}:${date
    .getMinutes()
    .toString()
    .padStart(2, '0')}`;
}

function tone(direction: string): string {
  if (direction === 'bullish') return 'text-green-400';
  if (direction === 'bearish') return 'text-red-400';
  return 'text-amber-400';
}

function chipClass(direction: string): string {
  if (direction === 'bullish') return 'bg-green-500/15 text-green-400';
  if (direction === 'bearish') return 'bg-red-500/15 text-red-400';
  return 'bg-gray-700/50 text-gray-300';
}

function ConfluenceChips({ factors }: { factors: PaConfluenceFactor[] }) {
  if (factors.length === 0) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-1">
      {factors.map((factor, index) => (
        <li
          key={`${factor.source}-${index}`}
          className={`rounded px-1.5 py-0.5 text-[10px] ${chipClass(factor.direction)}`}
        >
          {factor.detail}
        </li>
      ))}
    </ul>
  );
}

function EventRow({ event }: { event: PaStructureEvent }) {
  return (
    <li
      data-testid="pa-event-row"
      className="rounded bg-gray-800/60 px-2 py-1 text-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <span className={tone(event.direction)}>
          {event.kind.toUpperCase()} {event.direction}
        </span>
        <span className="font-mono text-gray-300">
          {price(event.level)} @ {clock(event.open_time_ms)}
        </span>
      </div>
      <ConfluenceChips factors={event.confluence} />
    </li>
  );
}

function PatternRow({ pattern }: { pattern: PaChartPattern }) {
  return (
    <li
      data-testid="pa-pattern-row"
      className="rounded bg-gray-800/60 px-2 py-1 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`font-medium ${tone(pattern.direction)}`}>
          {pattern.name.replaceAll('_', ' ')}
        </span>
        <span
          className={`rounded px-1.5 py-0.5 text-[10px] ${
            pattern.status === 'confirmed'
              ? 'bg-green-500/15 text-green-400'
              : pattern.status === 'invalidated'
                ? 'bg-gray-700/50 text-gray-400'
                : 'bg-amber-500/15 text-amber-400'
          }`}
        >
          {capitalize(pattern.status)}
        </span>
      </div>
      <div className="mt-0.5 flex flex-wrap gap-3 text-gray-400">
        <span>Trigger {price(pattern.trigger)}</span>
        <span>Invalidation {price(pattern.invalidation)}</span>
        <span>Target {price(pattern.target)}</span>
        {pattern.breakout_ms !== null && (
          <span>Broke {clock(pattern.breakout_ms)}</span>
        )}
      </div>
      <ConfluenceChips factors={pattern.confluence} />
    </li>
  );
}

function TrendlineRow({ trendline }: { trendline: PaTrendline }) {
  return (
    <li
      data-testid="pa-trendline-row"
      className="flex items-center justify-between gap-2 rounded bg-gray-800/60 px-2 py-1 text-xs"
    >
      <span
        className={
          trendline.kind === 'support' ? 'text-amber-400' : 'text-violet-400'
        }
      >
        {trendline.kind}
        {trendline.broken ? ' (broken)' : ''}
      </span>
      <span className="text-gray-400">
        {trendline.touches} touches · slope{' '}
        {trendline.slope_per_bar >= 0 ? '▲' : '▼'}
      </span>
    </li>
  );
}

function MtfRow({ row }: { row: PaMtfInterval }) {
  return (
    <li
      data-testid="pa-mtf-row"
      className="flex items-center justify-between gap-2 text-xs"
    >
      <span className="font-medium text-gray-300">{row.interval}</span>
      <span className={tone(row.bias)}>
        {row.trend}
        {row.last_event ? ` · last ${row.last_event.toUpperCase()}` : ''}
      </span>
      <span className="text-gray-500">{row.bars} bars</span>
    </li>
  );
}

/**
 * Price-action summary: structure and MTF state at the top, then the detected
 * patterns, breaks, and trendlines. The page owns the fetch because the candle
 * chart draws the same report; this panel only presents it and the overlay
 * toggles.
 */
export default function PriceActionPanel({
  report,
  error,
  overlays,
  onOverlaysChange,
}: Props) {
  return (
    <section
      aria-label={`Price action${report ? ` for ${report.symbol}` : ''}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Price action
          {report && ` — ${report.symbol} (${report.interval})`}
        </h3>
        {report && (
          <div className="flex items-center gap-2 text-xs">
            <span
              data-testid="pa-trend"
              className={`rounded px-2 py-0.5 font-medium ${
                report.structure.bias === 'bullish'
                  ? 'bg-green-500/15 text-green-400'
                  : report.structure.bias === 'bearish'
                    ? 'bg-red-500/15 text-red-400'
                    : 'bg-gray-700/50 text-gray-300'
              }`}
            >
              {capitalize(report.structure.trend)}
            </span>
            <span
              data-testid="pa-mtf-consensus"
              className={`rounded px-2 py-0.5 font-medium ${
                report.mtf.consensus.label === 'bullish'
                  ? 'bg-green-500/15 text-green-400'
                  : report.mtf.consensus.label === 'bearish'
                    ? 'bg-red-500/15 text-red-400'
                    : 'bg-gray-700/50 text-gray-300'
              }`}
            >
              {capitalize(report.mtf.consensus.label)}
            </span>
          </div>
        )}
      </div>

      <div className="mb-3 flex flex-wrap gap-3 text-xs text-gray-400">
        {TOGGLES.map((toggle) => (
          <label key={toggle.key} className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={overlays[toggle.key]}
              onChange={() =>
                onOverlaysChange({
                  ...overlays,
                  [toggle.key]: !overlays[toggle.key],
                })
              }
            />
            {toggle.label}
          </label>
        ))}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}

      {report && (
        <div className="grid gap-3 lg:grid-cols-2">
          <div>
            <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500">
              Structure breaks
            </h4>
            {report.structure.events.length === 0 ? (
              <p className="text-xs text-gray-500">No breaks in this window.</p>
            ) : (
              <ul className="space-y-1">
                {report.structure.events.map((event) => (
                  <EventRow
                    key={`${event.kind}-${event.open_time_ms}`}
                    event={event}
                  />
                ))}
              </ul>
            )}

            <h4 className="mb-1 mt-3 text-xs font-medium uppercase tracking-wide text-gray-500">
              Trendlines
            </h4>
            {report.trendlines.length === 0 ? (
              <p className="text-xs text-gray-500">No validated lines.</p>
            ) : (
              <ul className="space-y-1">
                {report.trendlines.map((trendline) => (
                  <TrendlineRow
                    key={`${trendline.kind}-${trendline.start_ms}`}
                    trendline={trendline}
                  />
                ))}
              </ul>
            )}

            <h4 className="mb-1 mt-3 text-xs font-medium uppercase tracking-wide text-gray-500">
              Timeframes
            </h4>
            <ul className="space-y-1">
              {report.mtf.intervals.map((row) => (
                <MtfRow key={row.interval} row={row} />
              ))}
            </ul>
            {report.mtf.conflicts.map((conflict) => (
              <p
                key={conflict}
                data-testid="pa-mtf-conflict"
                className="mt-1 text-xs text-amber-400"
              >
                {conflict}
              </p>
            ))}
          </div>

          <div>
            <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500">
              Chart patterns
            </h4>
            {report.patterns.length === 0 ? (
              <p className="text-xs text-gray-500">No patterns in this window.</p>
            ) : (
              <ul className="space-y-1">
                {report.patterns.map((pattern, index) => (
                  <PatternRow
                    key={`${pattern.name}-${pattern.points[0]?.open_time_ms}-${index}`}
                    pattern={pattern}
                  />
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
