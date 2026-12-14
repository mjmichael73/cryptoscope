import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { DepthSnapshot } from "../types";

const GATEWAY = "/api";
/** How many snapshots the panel keeps; the API captures one per second. */
const MAX_SNAPSHOTS = 240;

export interface DepthStream {
  /** Snapshots oldest-first, deduplicated by timestamp. */
  snapshots: DepthSnapshot[];
  connected: boolean;
  error: string;
}

/**
 * Streams order-book snapshots for one symbol over SSE, seeded with the REST
 * history.
 *
 * Depth has no interval, so the stream token is minted with the shortest one;
 * the gateway does not check the interval on a depth stream. As with the candle
 * stream, the browser's EventSource cannot send an Authorization header, so the
 * session's bearer token is exchanged for a short-lived stream token first.
 */
export function useDepthStream(symbol: string): DepthStream {
  const [snapshots, setSnapshots] = useState<DepthSnapshot[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setSnapshots([]);
    setConnected(false);
    setError("");
    if (!symbol) return;

    let source: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let disposed = false;

    const merge = (incoming: DepthSnapshot[]) => {
      setSnapshots((previous) => {
        const byTs = new Map(previous.map((snapshot) => [snapshot.ts_ms, snapshot]));
        for (const snapshot of incoming) byTs.set(snapshot.ts_ms, snapshot);
        return [...byTs.values()]
          .sort((a, b) => a.ts_ms - b.ts_ms)
          .slice(-MAX_SNAPSHOTS);
      });
    };

    async function loadHistory() {
      try {
        const book = await client.getDepth(symbol, 120);
        if (disposed) return;
        merge(book.snapshots);
        setError("");
      } catch (err) {
        if (disposed) return;
        setError(err instanceof Error ? err.message : "Depth unavailable");
      }
    }

    function scheduleReconnect() {
      if (disposed) return;
      setConnected(false);
      const baseDelay = Math.min(1000 * 2 ** attempt, 30_000);
      const jitteredDelay = Math.round(baseDelay * (0.8 + Math.random() * 0.4));
      const delay = Math.min(30_000, jitteredDelay);
      attempt += 1;
      reconnectTimer = setTimeout(connect, delay);
    }

    async function connect() {
      if (disposed) return;
      reconnectTimer = undefined;

      let token: string;
      try {
        ({ token } = await client.createStreamToken([symbol], "1m"));
      } catch {
        scheduleReconnect();
        return;
      }
      if (disposed) return;

      const params = new URLSearchParams({ token, symbol });
      const current = new EventSource(`${GATEWAY}/v1/depth/stream?${params}`);
      source = current;

      current.addEventListener("connected", () => {
        attempt = 0;
        setConnected(true);
      });

      current.addEventListener("depth", (event: MessageEvent) => {
        try {
          const data = JSON.parse(event.data);
          if (data.symbol !== symbol) return;
          merge([
            {
              ts_ms: data.ts_ms,
              source: data.source,
              bids: data.bids,
              asks: data.asks,
              imbalance: data.imbalance,
            },
          ]);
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

    void loadHistory();
    void connect();
    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) clearTimeout(reconnectTimer);
      source?.close();
      setConnected(false);
    };
  }, [symbol]);

  return { snapshots, connected, error };
}
