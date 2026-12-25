import { useState } from "react";
import { client } from "../api/client";
import type { ChartNote } from "../types";

interface Anchor {
  open_time_ms: number;
  price: number;
}

interface Props {
  symbol: string;
  interval: string;
  /** Notes for the current series, oldest anchor first. */
  notes: ChartNote[];
  /** Latest candle a new note is anchored to; null before candles load. */
  anchor: Anchor | null;
  /** Re-reads the series after a write. */
  onChanged: () => void | Promise<void>;
}

function time(ms: number): string {
  return new Date(ms).toLocaleString();
}

/**
 * Trade-journal notes for the visible chart. A new note is anchored to the
 * latest candle's time and close, so it is drawn where the trader was looking;
 * text and tag are the only editable parts afterwards.
 */
export default function NotesPanel({
  symbol,
  interval,
  notes,
  anchor,
  onChanged,
}: Props) {
  const [text, setText] = useState("");
  const [tag, setTag] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const add = async () => {
    if (!anchor || !text.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await client.createChartNote({
        symbol,
        interval,
        open_time_ms: anchor.open_time_ms,
        price: anchor.price,
        note: text,
        tag,
      });
      setText("");
      setTag("");
      await onChanged();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "could not save the note");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    setError(null);
    try {
      await client.deleteChartNote(id);
      await onChanged();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "could not delete the note");
    }
  };

  return (
    <section
      aria-label={`Chart notes for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Chart notes — {symbol} ({interval})
        </h3>
        <div className="flex gap-2">
          <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportChartNotes('csv', symbol, interval).then((blob) => {
              const url = URL.createObjectURL(blob); const a = document.createElement('a');
              a.href = url; a.download = `chart-notes-${symbol}-${interval}.csv`; a.click(); URL.revokeObjectURL(url);
            });
          }}>Export CSV</button>
          <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportChartNotes('json', symbol, interval).then((blob) => {
              const url = URL.createObjectURL(blob); const a = document.createElement('a');
              a.href = url; a.download = `chart-notes-${symbol}-${interval}.json`; a.click(); URL.revokeObjectURL(url);
            });
          }}>Export JSON</button>
        </div>
        <span className="text-xs text-gray-500">
          {anchor
            ? `New notes anchor to ${time(anchor.open_time_ms)} at ${anchor.price}`
            : "Waiting for candle data…"}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label="Note"
          placeholder="What did you see?"
          value={text}
          maxLength={1000}
          onChange={(event) => setText(event.target.value)}
          className="min-w-56 flex-1 rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
        />
        <input
          aria-label="Tag"
          placeholder="tag"
          value={tag}
          maxLength={32}
          onChange={(event) => setTag(event.target.value)}
          className="w-24 rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
        />
        <button
          type="button"
          onClick={() => void add()}
          disabled={!anchor || !text.trim() || saving}
          className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-violet-500 disabled:opacity-50"
        >
          Add note
        </button>
      </div>

      {error && (
        <p role="alert" className="mt-2 text-sm text-red-400">
          {error}
        </p>
      )}

      {notes.length === 0 ? (
        <p className="mt-3 text-xs text-gray-500">No notes for this series yet.</p>
      ) : (
        <ul className="mt-3 space-y-2">
          {notes.map((note) => (
            <li
              key={note.id}
              className="flex items-start gap-3 rounded border border-gray-800 p-2 text-sm"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
                  <time>{time(note.open_time_ms)}</time>
                  <span className="font-mono text-gray-400">@ {note.price}</span>
                  {note.tag && (
                    <span className="rounded bg-gray-800 px-1.5 py-0.5 text-gray-300">
                      {note.tag}
                    </span>
                  )}
                </div>
                <p className="mt-1 whitespace-pre-wrap text-gray-200">{note.note}</p>
              </div>
              <button
                type="button"
                aria-label={`Delete note from ${time(note.open_time_ms)}`}
                onClick={() => void remove(note.id)}
                className="rounded border border-rose-900 px-2 py-1 text-xs text-rose-300 transition-colors hover:bg-rose-950/60"
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
