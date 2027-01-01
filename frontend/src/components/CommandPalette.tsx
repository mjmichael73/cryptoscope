import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { client } from "../api/client";
import {
  buildItems,
  filterItems,
  groupItems,
  type PaletteData,
  type PaletteItem,
} from "../lib/palette";

function settled<T>(promise: Promise<T>): Promise<T | null> {
  return promise.catch(() => null);
}

/**
 * Global command palette (Cmd/Ctrl+K). Searches static pages/actions and the
 * tenant's symbols, watchlists, rules, portfolios, and strategies. Data loads
 * once per open; every source is independently failure-tolerant.
 */
export default function CommandPalette({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const { isAdmin } = useAuth();
  const [query, setQuery] = useState("");
  const [data, setData] = useState<PaletteData>({});
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setQuery("");
    setActiveIndex(0);
    const focusTimer = window.setTimeout(() => inputRef.current?.focus(), 0);

    async function load() {
      const [symbols, watchlists, rules, portfolios, strategies] = await Promise.all([
        settled(client.listSymbols()),
        settled(client.listWatchlists()),
        settled(client.listAlertRules()),
        settled(client.listPortfolios()),
        settled(client.listStrategies()),
      ]);
      if (cancelled) return;
      setData({
        symbols: symbols?.symbols ?? [],
        watchlists: (watchlists ?? []).map((w) => ({ id: w.id, name: w.name })),
        rules: (rules ?? []).map((r) => ({ id: r.id, symbol: r.symbol, status: r.status })),
        portfolios: (portfolios ?? []).map((p) => ({ id: p.id, name: p.name })),
        strategies: (strategies ?? []).map((s) => ({ id: s.id, name: s.name })),
      });
    }
    void load();

    return () => {
      cancelled = true;
      window.clearTimeout(focusTimer);
    };
  }, [open]);

  const items = useMemo(() => buildItems(data, isAdmin), [data, isAdmin]);
  const visible = useMemo(() => filterItems(items, query), [items, query]);
  const groups = useMemo(() => groupItems(visible), [visible]);
  const indexById = useMemo(
    () => new Map(visible.map((item, index) => [item.id, index])),
    [visible],
  );
  const safeActive = Math.min(activeIndex, Math.max(0, visible.length - 1));

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  useEffect(() => {
    const activeElement = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    // scrollIntoView is absent in jsdom and some older browsers.
    activeElement?.scrollIntoView?.({ block: "nearest" });
  }, [safeActive]);

  if (!open) return null;

  const select = (item: PaletteItem | undefined) => {
    if (!item) return;
    if (item.to) navigate(item.to);
    if (item.symbol) {
      // Covers the case where Market Data is already mounted; a fresh mount
      // reads the same symbol from the ?symbol= query string.
      window.dispatchEvent(
        new CustomEvent("cryptoscope:set-symbol", { detail: item.symbol }),
      );
    }
    onClose();
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => Math.min(visible.length - 1, index + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => Math.max(0, index - 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      select(visible[safeActive]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    }
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center p-4 pt-[12vh]">
      <button
        type="button"
        aria-label="Close palette backdrop"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-black/60"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="relative w-full max-w-xl overflow-hidden rounded-xl border border-gray-700 bg-gray-900 shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-gray-800 px-3">
          <span aria-hidden="true" className="text-gray-500">⌕</span>
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
            aria-label="Search commands and symbols"
            placeholder="Search pages, symbols, and objects…"
            className="h-12 min-w-0 flex-1 bg-transparent text-sm text-gray-100 outline-none placeholder:text-gray-500"
          />
          <kbd className="hidden rounded border border-gray-700 px-1.5 py-0.5 text-[10px] text-gray-500 sm:inline">
            ESC
          </kbd>
        </div>

        <div ref={listRef} className="max-h-[55vh] overflow-y-auto p-2">
          {groups.length === 0 ? (
            <p className="p-6 text-center text-sm text-gray-500">
              No results for “{query}”.
            </p>
          ) : (
            groups.map((group) => (
              <div key={group.group} className="mb-1">
                <p className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-gray-600">
                  {group.group}
                </p>
                {group.items.map((item) => {
                  const index = indexById.get(item.id) ?? 0;
                  const active = index === safeActive;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      data-active={active}
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={() => select(item)}
                      className={`flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm transition-colors ${
                        active
                          ? "bg-violet-600/25 text-white"
                          : "text-gray-300 hover:bg-gray-800"
                      }`}
                    >
                      <span className="min-w-0">
                        <span className="block truncate">{item.title}</span>
                        {item.subtitle && (
                          <span className="block truncate text-[11px] text-gray-500">
                            {item.subtitle}
                          </span>
                        )}
                      </span>
                      <span className="shrink-0 text-[10px] uppercase tracking-wide text-gray-600">
                        {group.group}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <div className="flex items-center gap-3 border-t border-gray-800 px-3 py-1.5 text-[10px] text-gray-500">
          <span>↑↓ navigate</span>
          <span>↵ select</span>
          <span>esc close</span>
          <span className="ml-auto hidden sm:inline">⌘/Ctrl + K</span>
        </div>
      </div>
    </div>
  );
}
