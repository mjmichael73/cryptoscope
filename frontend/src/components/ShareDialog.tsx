import { type FormEvent, useState } from 'react';
import { client } from '../api/client';
import type { ShareLink } from '../types';

interface Props {
  targetType: string;
  targetId?: string | null;
  defaultTitle: string;
  snapshot: Record<string, unknown>;
  onClose: () => void;
}

/**
 * Captures a snapshot behind a signed read-only link.
 *
 * The snapshot is sent at creation time, so the public page renders exactly
 * what the owner saw - later edits to the source never leak through the link.
 */
export default function ShareDialog({
  targetType,
  targetId,
  defaultTitle,
  snapshot,
  onClose,
}: Props) {
  const [title, setTitle] = useState(defaultTitle);
  const [expiresInDays, setExpiresInDays] = useState('7');
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<ShareLink | null>(null);
  const [error, setError] = useState<string | null>(null);

  const create = async (event: FormEvent) => {
    event.preventDefault();
    setCreating(true);
    setError(null);
    try {
      setCreated(
        await client.createShareLink({
          target_type: targetType,
          target_id: targetId ?? null,
          title: title.trim(),
          snapshot,
          expires_in_days: expiresInDays === 'never' ? null : Number(expiresInDays),
        }),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Share link could not be created');
    } finally {
      setCreating(false);
    }
  };

  const shareUrl = created ? `${window.location.origin}${created.path}` : '';

  return (
    <section aria-label="Share" className="space-y-3 rounded-xl border border-gray-800 bg-gray-900 p-5">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-semibold text-gray-200">Share a read-only view</h3>
        <button type="button" onClick={onClose} aria-label="Close share dialog" className="min-h-9 rounded-lg px-2 text-gray-400 hover:bg-gray-800">
          ×
        </button>
      </div>

      {created ? (
        <div className="space-y-2">
          <p className="text-sm text-gray-400">
            Anyone with this link can view the snapshot. It stays read-only and can be revoked
            from the API.
          </p>
          <input
            aria-label="Share link"
            readOnly
            value={shareUrl}
            onFocus={(event) => event.currentTarget.select()}
            className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 font-mono text-xs text-gray-100"
          />
          <button type="button" onClick={onClose} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500">
            Done
          </button>
        </div>
      ) : (
        <form onSubmit={create} className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <label htmlFor="share-title" className="mb-1.5 block text-sm text-gray-300">Share title</label>
            <input id="share-title" value={title} onChange={(event) => setTitle(event.target.value)} className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100" required />
          </div>
          <div>
            <label htmlFor="share-expiry" className="mb-1.5 block text-sm text-gray-300">Expires</label>
            <select id="share-expiry" value={expiresInDays} onChange={(event) => setExpiresInDays(event.target.value)} className="min-h-11 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100">
              <option value="1">1 day</option>
              <option value="7">7 days</option>
              <option value="30">30 days</option>
              <option value="never">Never</option>
            </select>
          </div>
          <button type="submit" disabled={creating || !title.trim()} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
            {creating ? 'Creating…' : 'Create link'}
          </button>
          <button type="button" onClick={onClose} className="min-h-11 rounded-lg border border-gray-700 px-4 text-sm text-gray-300 hover:bg-gray-800">
            Cancel
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}
    </section>
  );
}
