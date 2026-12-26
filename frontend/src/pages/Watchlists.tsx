import { type FormEvent, useCallback, useEffect, useMemo, useState } from 'react';
import { client } from '../api/client';
import AlertCoveragePanel from '../components/AlertCoveragePanel';
import ShareDialog from '../components/ShareDialog';
import type { AssetSearchCoin, CorrelationPair, ScreenerRow, Watchlist } from '../types';

/** Pairs at or above this coefficient are called out as concentration risk. */
export const CONCENTRATION_THRESHOLD = 0.8;
const CONCENTRATION_INTERVAL = '1h';
const CONCENTRATION_WINDOW_DAYS = 7;

interface ConcentrationWarning {
  a: string;
  b: string;
  value: number;
}

/** The strongest correlated pair that is wholly inside one watchlist. */
function strongestPair(
  symbols: string[],
  pairs: CorrelationPair[],
): ConcentrationWarning | null {
  const watched = new Set(symbols);
  let best: ConcentrationWarning | null = null;
  for (const pair of pairs) {
    if (pair.a === pair.b || pair.correlation === null) continue;
    if (!watched.has(pair.a) || !watched.has(pair.b)) continue;
    if (pair.correlation < CONCENTRATION_THRESHOLD) continue;
    if (!best || pair.correlation > best.value) {
      best = { a: pair.a, b: pair.b, value: pair.correlation };
    }
  }
  return best;
}

interface PairPickerProps {
  label: string;
  selected: string[];
  onChange: (symbols: string[]) => void;
}

function PairPicker({ label, selected, onChange }: PairPickerProps) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<AssetSearchCoin[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const search = async () => {
    if (query.trim().length < 2) {
      setSearchError('Enter at least two characters to search.');
      setResults([]);
      return;
    }
    setSearching(true);
    setSearchError(null);
    try {
      const response = await client.searchAssets(query.trim());
      setResults(response.coins);
      if (response.coins.length === 0) {
        setSearchError('No matching assets with available market pairs were found.');
      }
    } catch (reason) {
      setSearchError(reason instanceof Error ? reason.message : 'Asset search failed');
      setResults([]);
    } finally {
      setSearching(false);
    }
  };

  const togglePair = (pair: string) => {
    onChange(selected.includes(pair) ? selected.filter((item) => item !== pair) : [...selected, pair]);
  };

  return (
    <div className="space-y-3">
      <label className="block text-sm text-gray-300">{label}</label>
      <div className="flex gap-2">
        <input
          aria-label={`${label} search`}
          className="min-h-11 min-w-0 flex-1 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              void search();
            }
          }}
          placeholder="Search Bitcoin, BTC, Ethereum…"
        />
        <button type="button" onClick={() => void search()} disabled={searching} className="min-h-11 rounded-lg border border-gray-700 px-4 text-sm font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50">
          {searching ? 'Searching…' : 'Search'}
        </button>
      </div>
      <p className="text-xs text-gray-500">Search by asset name or ticker, then select the market pairs you want.</p>
      {searchError && <p role="status" className="text-sm text-amber-300">{searchError}</p>}
      {results.length > 0 && (
        <div className="max-h-64 space-y-2 overflow-y-auto rounded-lg border border-gray-800 p-2" aria-label="Asset search results">
          {results.map((coin) => (
            <div key={coin.id} className="rounded-md bg-gray-800/70 p-3">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-sm font-medium text-gray-100">{coin.name} <span className="font-mono text-xs text-gray-400">{coin.symbol}</span></p>
                {coin.market_cap_rank && <span className="text-xs text-gray-500">Rank #{coin.market_cap_rank}</span>}
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                {coin.pairs.map((pair) => (
                  <label key={pair} className={`inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-3 text-xs font-mono transition-colors ${selected.includes(pair) ? 'border-violet-500 bg-violet-950/60 text-violet-200' : 'border-gray-700 text-gray-300 hover:bg-gray-700'}`}>
                    <input type="checkbox" checked={selected.includes(pair)} onChange={() => togglePair(pair)} className="accent-violet-500" />
                    {pair}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
      <div>
        <p className="mb-2 text-xs font-medium uppercase tracking-wide text-gray-500">Selected pairs ({selected.length})</p>
        {selected.length ? (
          <div className="flex flex-wrap gap-2">
            {selected.map((pair) => (
              <button key={pair} type="button" onClick={() => togglePair(pair)} aria-label={`Remove ${pair}`} className="rounded-full border border-violet-800 bg-violet-950/50 px-3 py-1.5 font-mono text-xs text-violet-200 hover:bg-violet-900/60">
                {pair} <span aria-hidden="true">×</span>
              </button>
            ))}
          </div>
        ) : <p className="text-sm text-gray-500">No pairs selected yet.</p>}
      </div>
    </div>
  );
}

export default function Watchlists() {
  const [watchlists, setWatchlists] = useState<Watchlist[]>([]);
  const [name, setName] = useState('');
  const [symbols, setSymbols] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editSymbols, setEditSymbols] = useState<string[]>([]);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [sharing, setSharing] = useState<Watchlist | null>(null);
  const [mergingId, setMergingId] = useState<string | null>(null);
  const [mergeText, setMergeText] = useState('');
  const [mergeBusy, setMergeBusy] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [removeText, setRemoveText] = useState('');
  const [removeBusy, setRemoveBusy] = useState(false);
  const [pairs, setPairs] = useState<CorrelationPair[]>([]);
  const [perfRows, setPerfRows] = useState<Record<string, ScreenerRow>>({});
  const [duplicatingId, setDuplicatingId] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importContent, setImportContent] = useState('');
  const [importName, setImportName] = useState('');
  const [importFormat, setImportFormat] = useState<'auto' | 'csv' | 'json'>('auto');
  const [importing, setImporting] = useState(false);
  const [bulkDeleting, setBulkDeleting] = useState(false);

  const watchedSymbols = useMemo(
    () => Array.from(new Set(watchlists.flatMap((w) => w.symbols))).filter(Boolean),
    [watchlists],
  );

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setWatchlists(await client.listWatchlists());
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load watchlists');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // One filtered screener call covers every symbol across the user's watchlists.
  useEffect(() => {
    const symbols = Array.from(new Set(watchlists.flatMap((w) => w.symbols))).filter(Boolean);
    if (symbols.length === 0) {
      setPerfRows({});
      return;
    }
    let cancelled = false;
    client
      .getScreener('1h', 7, 2, symbols)
      .then((snap) => {
        if (cancelled) return;
        const map: Record<string, ScreenerRow> = {};
        for (const row of snap.rows) map[row.symbol] = row;
        setPerfRows(map);
      })
      .catch(() => {
        /* performance snapshot is advisory */
      });
    return () => { cancelled = true; };
  }, [watchlists]);

  // One correlation read covers every watchlist on the page. It is advisory:
  // a failure leaves the lists fully usable and shows nothing.
  useEffect(() => {
    let cancelled = false;
    client
      .getCorrelation(CONCENTRATION_INTERVAL, CONCENTRATION_WINDOW_DAYS)
      .then((snapshot) => {
        if (!cancelled) setPairs(snapshot.pairs);
      })
      .catch(() => {
        if (!cancelled) setPairs([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    setError(null);
    setSuccess(null);
    try {
      const submittedName = name.trim();
      await client.createWatchlist(submittedName, symbols);
      setSuccess(`Watchlist "${submittedName}" created`);
      setName('');
      setSymbols([]);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be created');
    } finally {
      setCreating(false);
    }
  };

  const handleImport = async (event: FormEvent) => {
    event.preventDefault();
    if (!importContent.trim()) return;
    setImporting(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await client.importWatchlist(
        importContent,
        importName.trim() || undefined,
        importFormat,
      );
      setSuccess(`Watchlist imported (${result.id.slice(0, 8)})`);
      setImportContent('');
      setImportName('');
      setImportOpen(false);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be imported');
    } finally {
      setImporting(false);
    }
  };

  const beginEdit = (watchlist: Watchlist) => {
    setEditingId(watchlist.id);
    setEditName(watchlist.name);
    setEditSymbols(watchlist.symbols);
    setError(null);
    setSuccess(null);
  };

  const saveEdit = async (watchlist: Watchlist) => {
    setSavingId(watchlist.id);
    setError(null);
    setSuccess(null);
    try {
      await client.updateWatchlist(watchlist.id, editName.trim(), editSymbols);
      setSuccess(`Watchlist "${editName.trim()}" updated`);
      setEditingId(null);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be updated');
    } finally {
      setSavingId(null);
    }
  };

  const remove = async (watchlist: Watchlist) => {
    if (!window.confirm(`Delete "${watchlist.name}"?`)) return;
    setError(null);
    setSuccess(null);
    try {
      await client.deleteWatchlist(watchlist.id);
      setSuccess(`Watchlist "${watchlist.name}" deleted`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be deleted');
    }
  };

  const exportWatchlist = async (watchlist: Watchlist, format: 'csv' | 'json') => {
    setError(null);
    try {
      const blob = await client.exportWatchlist(watchlist.id, format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `watchlist-${watchlist.name}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be exported');
    }
  };

  const duplicate = async (watchlist: Watchlist) => {
    setDuplicatingId(watchlist.id);
    setError(null);
    setSuccess(null);
    try {
      await client.duplicateWatchlist(watchlist.id);
      setSuccess(`Watchlist "${watchlist.name}" duplicated`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be duplicated');
    } finally {
      setDuplicatingId(null);
    }
  };

  const rename = async (watchlist: Watchlist) => {
    const next = window.prompt('Rename watchlist', watchlist.name);
    if (next === null) return;
    const name = next.trim();
    if (!name || name === watchlist.name) return;
    setError(null);
    setSuccess(null);
    try {
      await client.renameWatchlist(watchlist.id, name);
      setSuccess(`Watchlist renamed to "${name}"`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Watchlist could not be renamed');
    }
  };

  const mergeSymbols = async (watchlist: Watchlist) => {
    const symbols = mergeText.split(/[\s,]+/).map((v) => v.trim().toUpperCase()).filter(Boolean);
    if (!symbols.length) return;
    setMergeBusy(true);
    setError(null);
    try {
      const updated = await client.mergeWatchlistSymbols(watchlist.id, symbols);
      setWatchlists((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      setMergeText('');
      setMergingId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to add symbols');
    } finally {
      setMergeBusy(false);
    }
  };

  const removeSymbols = async (watchlist: Watchlist) => {
    const symbols = removeText.split(/[\s,]+/).map((v) => v.trim().toUpperCase()).filter(Boolean);
    if (!symbols.length) return;
    setRemoveBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await client.removeWatchlistSymbols(watchlist.id, symbols);
      setWatchlists((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      setRemovingId(null);
      setRemoveText('');
      setSuccess(`Removed ${symbols.length} symbol(s) from ${watchlist.name}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not remove symbols.');
    } finally {
      setRemoveBusy(false);
    }
  };

  const bulkDelete = async () => {
    const ids = watchlists.map((w) => w.id);
    if (!ids.length) return;
    if (!window.confirm(`Delete ${ids.length} watchlist${ids.length === 1 ? '' : 's'}? This cannot be undone.`)) return;
    setBulkDeleting(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await client.bulkDeleteWatchlists(ids);
      setSuccess(`${res.deleted.length} watchlist${res.deleted.length === 1 ? '' : 's'} deleted`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Bulk delete failed');
    } finally {
      setBulkDeleting(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header>
        <h2 className="text-xl font-bold text-gray-100">Watchlists</h2>
        <p className="mt-1 text-sm text-gray-400">Create and manage symbol watchlists</p>
      </header>

      <form onSubmit={handleCreate} className="space-y-4 rounded-xl border border-gray-800 bg-gray-900 p-5">
        <h3 className="text-sm font-semibold text-gray-200">New Watchlist</h3>
        <div>
          <label htmlFor="watchlist-name" className="mb-1.5 block text-sm text-gray-300">Name</label>
          <input id="watchlist-name" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400" value={name} onChange={(event) => setName(event.target.value)} placeholder="My Watchlist" required />
        </div>
        <PairPicker label="Find cryptocurrency or token" selected={symbols} onChange={setSymbols} />
        <button type="submit" disabled={creating || !symbols.length} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white transition-colors hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-300">
          {creating ? 'Creating…' : 'Create Watchlist'}
        </button>
      </form>

      <section className="rounded-xl border border-gray-800 bg-gray-900 p-5">
        <button
          type="button"
          aria-expanded={importOpen}
          onClick={() => setImportOpen((open) => !open)}
          className="min-h-10 text-sm font-semibold text-violet-300 hover:text-violet-200"
        >
          {importOpen ? 'Hide CSV / JSON import' : 'Import from CSV or JSON'}
        </button>
        {importOpen && (
          <form onSubmit={handleImport} className="mt-3 space-y-3">
            <p className="text-xs text-gray-400">
              Paste a JSON object with name and symbols, a plain symbol list, or a CSV exported from a watchlist. Duplicate symbols are removed (max 50).
            </p>
            <div className="flex flex-wrap gap-3">
              <label className="text-xs text-gray-300">
                Name (optional)
                <input
                  aria-label="Import watchlist name"
                  value={importName}
                  onChange={(event) => setImportName(event.target.value)}
                  className="ml-2 rounded-lg border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
                  placeholder="From CSV/JSON"
                />
              </label>
              <label className="text-xs text-gray-300">
                Format
                <select
                  aria-label="Import format"
                  value={importFormat}
                  onChange={(event) => setImportFormat(event.target.value as 'auto' | 'csv' | 'json')}
                  className="ml-2 rounded-lg border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
                >
                  <option value="auto">Auto</option>
                  <option value="csv">CSV</option>
                  <option value="json">JSON</option>
                </select>
              </label>
            </div>
            <textarea
              aria-label="Watchlist CSV or JSON content"
              value={importContent}
              onChange={(event) => setImportContent(event.target.value)}
              rows={5}
              className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 font-mono text-xs text-gray-100"
              placeholder={'{"name": "Majors", "symbols": ["BTCUSDT", "ETHUSDT"]}'}
            />
            <button
              type="submit"
              disabled={importing || !importContent.trim()}
              className="min-h-10 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
            >
              {importing ? 'Importing…' : 'Import Watchlist'}
            </button>
          </form>
        )}
      </section>

      {error && <p role="alert" className="rounded-lg border border-rose-900 bg-rose-950/50 px-4 py-3 text-sm text-rose-200">{error}</p>}
      {success && <p role="status" className="rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-3 text-sm text-emerald-200">{success}</p>}

      {sharing && (
        <ShareDialog
          targetType="watchlist"
          targetId={sharing.id}
          defaultTitle={sharing.name}
          snapshot={{ name: sharing.name, symbols: sharing.symbols }}
          onClose={() => setSharing(null)}
        />
      )}

      <AlertCoveragePanel symbols={watchedSymbols} />

      <section aria-label="Saved watchlists" className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-gray-200">Saved watchlists</h3>
          <button
            type="button"
            disabled={bulkDeleting || watchlists.length === 0}
            onClick={() => void bulkDelete()}
            className="rounded border border-red-900/60 px-2 py-1 text-xs text-red-200 hover:bg-red-950/40 disabled:opacity-50"
          >
            {bulkDeleting ? 'Deleting…' : 'Delete all'}
          </button>
        </div>
        {loading ? <p className="py-8 text-center text-sm text-gray-400">Loading watchlists…</p> : watchlists.length === 0 ? (
          <p className="rounded-xl border border-dashed border-gray-700 py-10 text-center text-sm text-gray-400">No watchlists yet. Create one above.</p>
        ) : watchlists.map((watchlist) => {
          const warning = strongestPair(watchlist.symbols, pairs);
          return (
          <article key={watchlist.id} className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            {editingId === watchlist.id ? (
              <div className="space-y-4">
                <div>
                  <label htmlFor={`edit-name-${watchlist.id}`} className="mb-1.5 block text-sm text-gray-300">Name</label>
                  <input id={`edit-name-${watchlist.id}`} aria-label={`Edit name for ${watchlist.name}`} value={editName} onChange={(event) => setEditName(event.target.value)} className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400" />
                </div>
                <PairPicker label="Find cryptocurrency or token" selected={editSymbols} onChange={setEditSymbols} />
                <div className="flex gap-2">
                  <button type="button" disabled={savingId === watchlist.id || !editSymbols.length} onClick={() => void saveEdit(watchlist)} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">{savingId === watchlist.id ? 'Saving…' : 'Save changes'}</button>
                  <button type="button" onClick={() => setEditingId(null)} className="min-h-11 rounded-lg border border-gray-700 px-4 text-sm text-gray-300 hover:bg-gray-800">Cancel</button>
                </div>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-base font-semibold text-gray-100">{watchlist.name}</h3>
                    {watchlist.created_at && <p className="mt-1 text-xs text-gray-400">Created {new Date(watchlist.created_at).toLocaleDateString()}</p>}
                  </div>
                  <div className="flex gap-2">
                    <button type="button" aria-label={`Export ${watchlist.name} CSV`} onClick={() => void exportWatchlist(watchlist, 'csv')} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Export CSV</button>
                    <button type="button" aria-label={`Export ${watchlist.name} JSON`} onClick={() => void exportWatchlist(watchlist, 'json')} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Export JSON</button>
                    <button type="button" aria-label={`Duplicate ${watchlist.name}`} disabled={duplicatingId === watchlist.id} onClick={() => void duplicate(watchlist)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">{duplicatingId === watchlist.id ? 'Duplicating…' : 'Duplicate'}</button>
                    <button type="button" aria-label={`Share ${watchlist.name}`} onClick={() => setSharing(watchlist)} className="min-h-10 rounded-lg border border-violet-800 px-3 text-sm text-violet-200 hover:bg-violet-950/50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Share</button>
                    <button type="button" aria-label={`Rename ${watchlist.name}`} onClick={() => void rename(watchlist)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Rename</button>
                    <button type="button" aria-label={`Edit ${watchlist.name}`} onClick={() => beginEdit(watchlist)} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Edit</button>
                    <button type="button" aria-label={`Add symbols to ${watchlist.name}`} onClick={() => { setMergingId(mergingId === watchlist.id ? null : watchlist.id); setMergeText(''); }} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Add symbols</button>
                    <button type="button" aria-label={`Remove symbols from ${watchlist.name}`} onClick={() => { setRemovingId(removingId === watchlist.id ? null : watchlist.id); setRemoveText(''); }} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">Remove symbols</button>
                    <button type="button" aria-label={`Delete ${watchlist.name}`} onClick={() => void remove(watchlist)} className="min-h-10 rounded-lg border border-rose-900 px-3 text-sm text-rose-300 hover:bg-rose-950/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-400">Delete</button>
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  {watchlist.symbols.map((symbol) => <span key={symbol} className="rounded-full bg-gray-800 px-3 py-1 font-mono text-xs text-gray-200">{symbol}</span>)}
                  {watchlist.symbols.length === 0 && <span className="text-sm text-gray-400">No symbols yet.</span>}
                </div>
                {mergingId === watchlist.id && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <input
                      aria-label={`Symbols to add to ${watchlist.name}`}
                      value={mergeText}
                      onChange={(e) => setMergeText(e.target.value)}
                      placeholder="BTCUSDT, ETHUSDT"
                      className="min-h-10 flex-1 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100"
                    />
                    <button type="button" disabled={mergeBusy} onClick={() => void mergeSymbols(watchlist)} className="min-h-10 rounded-lg bg-violet-600 px-3 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">{mergeBusy ? 'Adding…' : 'Add'}</button>
                    <button type="button" onClick={() => { setMergingId(null); setMergeText(''); }} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:bg-gray-800">Cancel</button>
                  </div>
                )}
                {removingId === watchlist.id && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <input
                      aria-label={`Symbols to remove from ${watchlist.name}`}
                      value={removeText}
                      onChange={(e) => setRemoveText(e.target.value)}
                      placeholder="BTCUSDT, ETHUSDT"
                      className="min-h-10 flex-1 rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100"
                    />
                    <button type="button" disabled={removeBusy} onClick={() => void removeSymbols(watchlist)} className="min-h-10 rounded-lg bg-rose-700 px-3 text-sm font-semibold text-white hover:bg-rose-600 disabled:opacity-50">{removeBusy ? 'Removing…' : 'Remove'}</button>
                    <button type="button" onClick={() => { setRemovingId(null); setRemoveText(''); }} className="min-h-10 rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:bg-gray-800">Cancel</button>
                  </div>
                )}
                {watchlist.symbols.length > 0 && (
                  <div className="mt-4 overflow-x-auto">
                    <table className="min-w-full text-left text-xs" aria-label={`Performance for ${watchlist.name}`}>
                      <thead className="text-gray-500">
                        <tr>
                          <th className="py-1 pr-4 font-medium">Symbol</th>
                          <th className="py-1 pr-4 font-medium">Price</th>
                          <th className="py-1 pr-4 font-medium">1h</th>
                          <th className="py-1 pr-4 font-medium">24h</th>
                          <th className="py-1 pr-4 font-medium">7d</th>
                          <th className="py-1 font-medium">RSI</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-800/60 text-gray-300">
                        {watchlist.symbols.map((symbol) => {
                          const row = perfRows[symbol];
                          const fmtPct = (v: number | null) => v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`;
                          const cls = (v: number | null) => v == null ? 'text-gray-500' : v >= 0 ? 'text-emerald-400' : 'text-rose-400';
                          return (
                            <tr key={symbol}>
                              <td className="py-1.5 pr-4 font-mono text-gray-200">{symbol}</td>
                              <td className="py-1.5 pr-4 font-mono">{row ? row.close.toLocaleString() : '—'}</td>
                              <td className={`py-1.5 pr-4 font-mono ${cls(row?.return_1h_pct ?? null)}`}>{fmtPct(row?.return_1h_pct ?? null)}</td>
                              <td className={`py-1.5 pr-4 font-mono ${cls(row?.return_24h_pct ?? null)}`}>{fmtPct(row?.return_24h_pct ?? null)}</td>
                              <td className={`py-1.5 pr-4 font-mono ${cls(row?.return_7d_pct ?? null)}`}>{fmtPct(row?.return_7d_pct ?? null)}</td>
                              <td className="py-1.5 font-mono text-gray-300">{row?.rsi != null ? row.rsi.toFixed(1) : '—'}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
            {warning && (
              <p role="status" className="mt-3 rounded-lg border border-amber-900 bg-amber-950/40 px-3 py-2 text-xs text-amber-200">
                Concentration risk: {warning.a} and {warning.b} moved together at{' '}
                {warning.value.toFixed(2)} over the last {CONCENTRATION_WINDOW_DAYS} days.
              </p>
            )}
          </article>
          );
        })}
      </section>
    </div>
  );
}
