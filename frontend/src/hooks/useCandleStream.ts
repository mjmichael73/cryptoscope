import { useEffect, useMemo, useState } from "react";
import { client } from "../api/client";
import type { Candle } from "../types";

const GATEWAY = "/api";
const MAX_CANDLES = 500;

export interface SeriesStream {
  /** Latest candles per symbol, newest last and deduplicated by open time. */
  candles: Record<string, Candle[]>;
  connected: boolean;
  reconnects: number;
}

/**
 * Streams several series over one SSE connection, so a watchlist updates live
 * instead of polling every symbol separately.
 *
 * Browser EventSource connections cannot send an Authorization header, so each
 * connection first exchanges the session's bearer token for a short-lived
 * stream token bound to the tenant, the interval, and this exact symbol set.
 * Events for a symbol that was not requested are ignored even if the server
 * sent them, so a client never displays a series it did not ask for.
 */
export function useSeriesStream(
  symbols: string[],
  interval: string,
): SeriesStream {
  const key = symbols.join(",");
  const [candles, setCandles] = useState<Record<string, Candle[]>>({});
  const [connected, setConnected] = useState(false);
  const [reconnects, setReconnects] = useState(0);

  useEffect(() => {
    // A new symbol set is a new subscription: stale series must not linger.
    setCandles({});
    setConnected(false);
    setReconnects(0);

    const wanted = key === "" ? [] : key.split(",");
    if (wanted.length === 0) return;

    let source: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let disposed = false;

    function scheduleReconnect() {
      if (disposed) return;
      setConnected(false);
      const baseDelay = Math.min(1000 * 2 ** attempt, 30_000);
      const jitteredDelay = Math.round(baseDelay * (0.8 + Math.random() * 0.4));
      const delay = Math.min(30_000, jitteredDelay);
      attempt += 1;
      setReconnects((count) => count + 1);
      reconnectTimer = setTimeout(connect, delay);
    }

    async function connect() {
      if (disposed) return;
      reconnectTimer = undefined;

      let token: string;
      try {
        ({ token } = await client.createStreamToken(wanted, interval));
      } catch {
        scheduleReconnect();
        return;
      }
      if (disposed) return;

      const params = new URLSearchParams({
        token,
        symbols: wanted.join(","),
        interval,
      });
      const current = new EventSource(`${GATEWAY}/v1/candles/stream?${params}`);
      source = current;

      current.addEventListener('connected', () => {
        attempt = 0;
        setConnected(true);
      });

      current.addEventListener('candle', (event: MessageEvent) => {
        try {
          const data = JSON.parse(event.data);
          if (data.interval !== interval) return;
          if (!wanted.includes(data.symbol)) return;

          const candle: Candle = {
            open_time_ms: data.open_time_ms,
            open: data.open,
            high: data.high,
            low: data.low,
            close: data.close,
            volume: data.volume,
          };

          setCandles((previous) => {
            const series = previous[data.symbol] ?? [];
            const existing = series.findIndex(
              (c) => c.open_time_ms === candle.open_time_ms,
            );
            const next =
              existing === -1
                ? [...series, candle].sort((a, b) => a.open_time_ms - b.open_time_ms)
                : series.map((c) =>
                    c.open_time_ms === candle.open_time_ms ? candle : c,
                  );
            return {
              ...previous,
              [data.symbol]: next.slice(-MAX_CANDLES),
            };
          });
        } catch {
          // Ignore malformed events.
        }
      });

      current.onerror = () => {
        if (disposed || source !== current || reconnectTimer !== undefined) return;
        current.close();
        scheduleReconnect();
      };
    }

    void connect();
    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) clearTimeout(reconnectTimer);
      source?.close();
      setConnected(false);
    };
  }, [key, interval]);

  return { candles, connected, reconnects };
}

/**
 * Hook that connects to the SSE candle stream for one series and merges the
 * streamed candles with any already-loaded history.
 */
export function useCandleStream(
  symbol: string,
  interval: string,
  initialCandles: Candle[],
): { candles: Candle[]; connected: boolean; reconnects: number } {
  const { candles: streamed, connected, reconnects } = useSeriesStream(
    [symbol],
    interval,
  );

  const candles = useMemo(() => {
    const byTime = new Map<number, Candle>();
    for (const candle of initialCandles) byTime.set(candle.open_time_ms, candle);
    for (const candle of streamed[symbol] ?? []) byTime.set(candle.open_time_ms, candle);
    return [...byTime.values()]
      .sort((a, b) => a.open_time_ms - b.open_time_ms)
      .slice(-MAX_CANDLES);
  }, [initialCandles, streamed, symbol]);

  return { candles, connected, reconnects };
}

/**
 * Downloads a blob and triggers a file save in the browser.
 */
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
