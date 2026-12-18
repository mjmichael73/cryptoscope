import { useEffect, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { client } from '../api/client';
import type { PublicShare } from '../types';

/**
 * Public, login-free rendering of one shared snapshot.
 *
 * The token in the path is the whole authorization, so the page only ever asks
 * for that one share. `?embed=1` drops the page chrome for an iframe widget.
 */
export default function SharedView() {
  const { token = '' } = useParams();
  const [params] = useSearchParams();
  const embed = params.get('embed') === '1';
  const [share, setShare] = useState<PublicShare | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    client
      .publicShare(token)
      .then((row) => {
        if (!cancelled) {
          setShare(row);
          setError(null);
        }
      })
      .catch((reason) => {
        if (!cancelled) {
          setError(
            reason instanceof Error
              ? reason.message
              : 'This share link is not available',
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  if (loading) {
    return <p className="p-6 text-sm text-gray-400">Loading shared view…</p>;
  }
  if (error) {
    return (
      <main className="mx-auto max-w-3xl p-6">
        <p role="alert" className="rounded-lg border border-rose-900 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">
          {error}
        </p>
      </main>
    );
  }
  if (!share) return null;

  const name =
    typeof share.snapshot.name === 'string' ? share.snapshot.name : share.title;
  const symbols = Array.isArray(share.snapshot.symbols)
    ? (share.snapshot.symbols as string[])
    : null;

  return (
    <main className="mx-auto max-w-3xl space-y-4 p-6">
      {embed ? (
        <h1 className="sr-only">{share.title}</h1>
      ) : (
        <header>
          <h1 className="text-xl font-bold text-gray-100">{share.title}</h1>
          <p className="mt-1 text-sm text-gray-400">
            Shared {share.target_type} · read-only ·{' '}
            {share.expires_at ? `expires ${new Date(share.expires_at).toLocaleDateString()}` : 'no expiry'}
          </p>
        </header>
      )}

      <section aria-label="Shared snapshot" className="rounded-xl border border-gray-800 bg-gray-900 p-5">
        {symbols ? (
          <div>
            <h2 className="text-lg font-semibold text-gray-100">{name}</h2>
            <ul className="mt-2 flex flex-wrap gap-2">
              {symbols.map((symbol) => (
                <li key={symbol} className="rounded-full border border-violet-800 bg-violet-950/50 px-3 py-1 font-mono text-xs text-violet-200">
                  {symbol}
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <pre className="overflow-x-auto text-xs text-gray-300">
            {JSON.stringify(share.snapshot, null, 2)}
          </pre>
        )}
      </section>
    </main>
  );
}
