import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { JournalInsights } from "../types";

interface Props {
  /**
   * Bump this after a note is added or deleted so the card re-reads. The
   * parent already knows when the journal changed; the panel does not.
   */
  version?: number;
}

/** The busiest bucket of a fixed-length histogram, ties to the lowest index. */
export function busiestBucket(
  values: number[],
): { index: number; count: number } {
  let index = 0;
  for (let position = 1; position < values.length; position += 1) {
    if (values[position] > values[index]) index = position;
  }
  return { index, count: values[index] ?? 0 };
}

function hourLabel(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00 UTC`;
}

/**
 * Aggregate feedback on the trade journal: how many notes exist, what they are
 * tagged with, which symbols they cover, and when they are written. Renders
 * beside the notes panel so a note's effect on the totals is one glance away.
 */
export default function JournalInsightsPanel({ version = 0 }: Props) {
  const [insights, setInsights] = useState<JournalInsights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getJournalInsights()
      .then((result) => {
        if (!cancelled) setInsights(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "failed to load the journal insights",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  const busiest = insights ? busiestBucket(insights.hours) : null;

  return (
    <section
      aria-label="Journal insights"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">Journal Insights</h3>
        {insights && insights.total > 0 && (
          <span
            data-testid="journal-totals"
            className="text-xs text-gray-500"
          >
            {insights.total} notes · {insights.tagged} tagged ·{" "}
            {insights.untagged} untagged
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {loading && !insights && (
        <div className="flex h-16 items-center justify-center text-gray-500">
          Loading...
        </div>
      )}

      {insights && insights.total === 0 && (
        <p className="text-sm text-gray-500">
          No notes yet. Journal entries you add to a chart show up here as
          totals, tags, and timing.
        </p>
      )}

      {insights && insights.total > 0 && (
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div data-testid="journal-tags">
              <h4 className="mb-1 text-gray-500">Tags</h4>
              {insights.tags.length === 0 ? (
                <p className="text-gray-600">Every note is untagged.</p>
              ) : (
                <ul className="space-y-0.5">
                  {insights.tags.map((tag) => (
                    <li key={tag.key} className="flex justify-between">
                      <span className="text-gray-300">{tag.key}</span>
                      <span className="font-mono text-gray-500">{tag.count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div data-testid="journal-symbols">
              <h4 className="mb-1 text-gray-500">Symbols</h4>
              <ul className="space-y-0.5">
                {insights.symbols.map((symbol) => (
                  <li key={symbol.key} className="flex justify-between">
                    <span className="text-gray-300">{symbol.key}</span>
                    <span className="font-mono text-gray-500">{symbol.count}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-gray-500">
            {busiest && (
              <span>
                Busiest hour {hourLabel(busiest.index)} · {busiest.count} notes
              </span>
            )}
            <span>
              avg {insights.avg_note_length} characters · {insights.shortest_note_length}
              –{insights.longest_note_length}
            </span>
          </div>

          {insights.first_anchor_ms !== null && insights.last_anchor_ms !== null && (
            <p className="text-gray-500">
              {new Date(insights.first_anchor_ms).toLocaleString()} →{" "}
              {new Date(insights.last_anchor_ms).toLocaleString()}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
