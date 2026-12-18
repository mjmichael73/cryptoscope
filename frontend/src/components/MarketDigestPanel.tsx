import { type FormEvent, useCallback, useEffect, useState } from 'react';
import { client } from '../api/client';
import type { MarketDigest, MarketDigestSettings } from '../types';

/**
 * Schedule and download the daily market digest.
 *
 * The digest summarizes movers, portfolio PnL, and alert activity; the toggle
 * here is the per-tenant opt-out the worker checks before it sends anything.
 */
export default function MarketDigestPanel() {
  const [settings, setSettings] = useState<MarketDigestSettings>({
    enabled: false,
    hour: 8,
  });
  const [reports, setReports] = useState<MarketDigest[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [current, rows] = await Promise.all([
        client.getMarketDigestSettings(),
        client.listMarketDigests(),
      ]);
      setSettings(current);
      setReports(rows);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load market digests');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      setSettings(await client.saveMarketDigestSettings(settings));
      setSuccess('Digest schedule saved');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Schedule could not be saved');
    } finally {
      setSaving(false);
    }
  };

  const download = async (report: MarketDigest) => {
    setError(null);
    try {
      const detail = await client.getMarketDigest(report.id);
      const url = URL.createObjectURL(new Blob([detail.content], { type: 'text/plain' }));
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `market-digest-${report.digest_date}.txt`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Digest could not be downloaded');
    }
  };

  return (
    <section aria-label="Market digest" className="space-y-4 rounded-xl border border-gray-800 bg-gray-900 p-5">
      <div>
        <h3 className="text-sm font-semibold text-gray-200">Market digest</h3>
        <p className="mt-1 text-xs text-gray-500">
          A daily summary of movers, portfolio PnL, and alert activity, delivered through your
          notification channels and kept here for download.
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-gray-400">Loading…</p>
      ) : (
        <>
          <form onSubmit={save} className="flex flex-wrap items-end gap-3">
            <label className="flex min-h-11 items-center gap-2 text-sm text-gray-300">
              <input
                type="checkbox"
                checked={settings.enabled}
                onChange={(event) =>
                  setSettings({ ...settings, enabled: event.target.checked })
                }
                className="accent-violet-500"
              />
              Daily market digest
            </label>
            <div>
              <label htmlFor="digest-hour" className="mb-1.5 block text-xs text-gray-400">
                Delivery hour (local)
              </label>
              <select
                id="digest-hour"
                value={settings.hour}
                onChange={(event) =>
                  setSettings({ ...settings, hour: Number(event.target.value) })
                }
                className="min-h-11 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100"
              >
                {Array.from({ length: 24 }, (_, hour) => (
                  <option key={hour} value={hour}>
                    {String(hour).padStart(2, '0')}:00
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              disabled={saving}
              className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
            >
              {saving ? 'Saving…' : 'Save schedule'}
            </button>
          </form>

          <div>
            <h4 className="text-xs font-medium uppercase tracking-wide text-gray-500">
              Recent digests
            </h4>
            {reports.length === 0 ? (
              <p className="mt-2 text-sm text-gray-500">No digests yet.</p>
            ) : (
              <ul className="mt-2 divide-y divide-gray-800">
                {reports.map((report) => (
                  <li key={report.id} className="flex items-center justify-between gap-3 py-2">
                    <span className="text-sm text-gray-200">{report.digest_date}</span>
                    <span className="text-xs text-gray-500">{report.status}</span>
                    <button
                      type="button"
                      aria-label={`Download digest ${report.digest_date}`}
                      onClick={() => void download(report)}
                      className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800"
                    >
                      Download
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}

      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="text-sm text-emerald-300">
          {success}
        </p>
      )}
    </section>
  );
}
