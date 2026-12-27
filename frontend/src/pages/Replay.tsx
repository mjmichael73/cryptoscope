import { useEffect, useRef, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import type { AlertRule, BacktestTrigger, Candle, LargePrint, ReplaySession } from "../types";

const GATEWAY = "/api";
const INTERVALS = ["1m", "5m", "1h", "1d"];
const WINDOWS = [
  { label: "1h", hours: 1 },
  { label: "6h", hours: 6 },
  { label: "24h", hours: 24 },
  { label: "7d", hours: 168 },
];
const SPEEDS = [1, 10, 60, 300, 1000];

/**
 * Market replay ("time machine"): re-streams a historical window in time
 * order, paced by the server at the selected speed. Candles and large prints
 * arrive over SSE and are drawn as they happened, so a past session can be
 * watched bar by bar instead of as a finished chart.
 */
export default function Replay() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [symbol, setSymbol] = useState("");
  const [interval_, setInterval_] = useState("1m");
  const [windowHours, setWindowHours] = useState(24);
  const [speed, setSpeed] = useState(60);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [ruleId, setRuleId] = useState("");
  const [activeTriggers, setActiveTriggers] = useState<BacktestTrigger[]>([]);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [prints, setPrints] = useState<LargePrint[]>([]);
  const [total, setTotal] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [session, setSession] = useState<ReplaySession | null>(null);
  const [tradeSize, setTradeSize] = useState(1);
  const [feeBps, setFeeBps] = useState("");
  const [slippageBps, setSlippageBps] = useState("");
  const [trading, setTrading] = useState(false);
  const [tradeError, setTradeError] = useState("");
  const sourceRef = useRef<EventSource | null>(null);
  // The markers fetched before the stream starts, so a trigger event can be
  // expanded with the rule's evaluated close and value as it arrives.
  const triggerByTimeRef = useRef(new Map<number, BacktestTrigger>());

  useEffect(() => {
    client
      .listSymbols()
      .then(({ symbols }) => {
        setSymbols(symbols);
        setSymbol((current) => current || symbols[0] || "");
      })
      .catch(() => setError("Could not load symbols"));
    client
      .listAlertRules()
      .then(setRules)
      .catch(() => setError("Could not load alert rules"));
    return () => {
      sourceRef.current?.close();
    };
  }, []);

  const stop = () => {
    sourceRef.current?.close();
    sourceRef.current = null;
    setRunning(false);
  };

  const start = async () => {
    stop();
    setCandles([]);
    setPrints([]);
    setActiveTriggers([]);
    setTotal(0);
    setError("");
    // A practice account is bound to one symbol and interval; a new replay
    // starts a fresh one rather than trading a different series by mistake.
    setSession(null);
    setTradeError("");
    setRunning(true);
    try {
      const to = Date.now();
      const from = to - windowHours * 3_600_000;

      // Evaluate the chosen rule before opening the stream so its markers can
      // be interleaved with the replayed bars by timestamp.
      const markerByTime = new Map<number, BacktestTrigger>();
      if (ruleId) {
        const evaluation = await client.getReplayTriggers(ruleId, from, to);
        for (const trigger of evaluation.triggers) {
          markerByTime.set(trigger.open_time_ms, trigger);
        }
      }
      triggerByTimeRef.current = markerByTime;

      const { token } = await client.createStreamToken([symbol], interval_);
      const params = new URLSearchParams({
        token,
        symbol,
        interval: interval_,
        from_ms: String(from),
        to_ms: String(to),
        speed: String(speed),
      });
      if (markerByTime.size > 0) {
        params.set(
          "triggers",
          [...markerByTime.keys()]
            .sort((a, b) => a - b)
            .join(","),
        );
      }
      const source = new EventSource(`${GATEWAY}/v1/replay?${params}`);
      sourceRef.current = source;

      source.addEventListener("replay_started", (event: MessageEvent) => {
        try {
          setTotal(JSON.parse(event.data).events ?? 0);
        } catch {
          // Ignore malformed events.
        }
      });
      source.addEventListener("candle", (event: MessageEvent) => {
        try {
          setCandles((previous) => [...previous, JSON.parse(event.data)]);
        } catch {
          // Ignore malformed events.
        }
      });
      source.addEventListener("print", (event: MessageEvent) => {
        try {
          setPrints((previous) => [...previous, JSON.parse(event.data)]);
        } catch {
          // Ignore malformed events.
        }
      });
      source.addEventListener("trigger", (event: MessageEvent) => {
        try {
          const { open_time_ms } = JSON.parse(event.data);
          const marker = triggerByTimeRef.current.get(open_time_ms) ?? {
            open_time_ms,
            close: 0,
            value: 0,
          };
          setActiveTriggers((previous) => [...previous, marker]);
        } catch {
          // Ignore malformed events.
        }
      });
      source.addEventListener("replay_finished", () => {
        source.close();
        sourceRef.current = null;
        setRunning(false);
      });
      source.onerror = () => {
        if (sourceRef.current !== source) return;
        source.close();
        sourceRef.current = null;
        setRunning(false);
      };
    } catch (err) {
      setRunning(false);
      setError(err instanceof Error ? err.message : "Could not start the replay");
    }
  };

  const lastCandle = candles.length > 0 ? candles[candles.length - 1] : null;
  const markPrice = lastCandle?.close ?? 0;
  const markTime = lastCandle?.open_time_ms ?? 0;
  const canTrade =
    session !== null &&
    session.status === "active" &&
    lastCandle !== null &&
    running &&
    !trading;

  const startPractice = async () => {
    setTradeError("");
    try {
      const bps = (value: string) => {
        const parsed = Number(value);
        return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
      };
      const { id } = await client.createReplaySession({
        symbol,
        interval: interval_,
        initial_equity: 10_000,
        feeBps: bps(feeBps),
        slippageBps: bps(slippageBps),
      });
      setSession(await client.getReplaySession(id));
    } catch (err) {
      setTradeError(err instanceof Error ? err.message : "Could not start practice trading");
    }
  };

  const trade = async (side: "buy" | "sell") => {
    if (!session || !lastCandle) return;
    setTradeError("");
    setTrading(true);
    try {
      setSession(
        await client.placeReplayOrder(session.id, {
          side,
          price: markPrice,
          time_ms: markTime,
          ...(side === "buy" ? { size: tradeSize } : {}),
        }),
      );
    } catch (err) {
      setTradeError(err instanceof Error ? err.message : "Could not place the order");
    } finally {
      setTrading(false);
    }
  };

  const closePractice = async () => {
    if (!session || !lastCandle) return;
    setTradeError("");
    setTrading(true);
    try {
      setSession(
        await client.closeReplaySession(session.id, {
          price: markPrice,
          time_ms: markTime,
        }),
      );
    } catch (err) {
      setTradeError(err instanceof Error ? err.message : "Could not close the account");
    } finally {
      setTrading(false);
    }
  };

  const deletePractice = async () => {
    if (!session) return;
    if (!window.confirm('Delete this replay session and its orders?')) return;
    setTradeError('');
    setTrading(true);
    try {
      await client.deleteReplaySession(session.id);
      setSession(null);
    } catch (err) {
      setTradeError(err instanceof Error ? err.message : 'Could not delete the session');
    } finally {
      setTrading(false);
    }
  };

  return (
    <div className="space-y-6 max-w-6xl">
      <div>
        <h2 className="text-xl font-bold">Replay</h2>
        <p className="text-sm text-gray-500 mt-1">
          Step through a historical window as if it were live
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs text-gray-500 mb-1" htmlFor="replay-symbol">
            Symbol
          </label>
          <select
            id="replay-symbol"
            className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {symbols.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-gray-500 mb-1" htmlFor="replay-rule">
            Alert rule
          </label>
          <select
            id="replay-rule"
            className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
            value={ruleId}
            onChange={(e) => setRuleId(e.target.value)}
          >
            <option value="">None</option>
            {rules.map((rule) => (
              <option key={rule.id} value={rule.id}>
                {rule.symbol} · {rule.comparator} {rule.threshold}
              </option>
            ))}
          </select>
        </div>
        <div>
          <span className="block text-xs text-gray-500 mb-1">Interval</span>
          <div className="flex gap-1">
            {INTERVALS.map((iv) => (
              <button
                key={iv}
                type="button"
                onClick={() => setInterval_(iv)}
                className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
                  interval_ === iv
                    ? "bg-violet-600 text-white"
                    : "bg-gray-800 text-gray-400 hover:bg-gray-700"
                }`}
              >
                {iv}
              </button>
            ))}
          </div>
        </div>
        <div>
          <span className="block text-xs text-gray-500 mb-1">Window</span>
          <div className="flex gap-1">
            {WINDOWS.map((w) => (
              <button
                key={w.label}
                type="button"
                onClick={() => setWindowHours(w.hours)}
                className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
                  windowHours === w.hours
                    ? "bg-violet-600 text-white"
                    : "bg-gray-800 text-gray-400 hover:bg-gray-700"
                }`}
              >
                {w.label}
              </button>
            ))}
          </div>
        </div>
        <div>
          <label className="block text-xs text-gray-500 mb-1" htmlFor="replay-speed">
            Speed
          </label>
          <select
            id="replay-speed"
            className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
            value={speed}
            onChange={(e) => setSpeed(Number(e.target.value))}
          >
            {SPEEDS.map((s) => (
              <option key={s} value={s}>
                {s}x
              </option>
            ))}
          </select>
        </div>
        <div className="ml-auto flex gap-1">
          <button
            type="button"
            onClick={() => void start()}
            disabled={running || !symbol}
            className="px-3 py-1.5 rounded text-xs font-medium bg-violet-600 text-white hover:bg-violet-500 disabled:opacity-50"
          >
            {running ? "Replaying…" : "Start replay"}
          </button>
          <button
            type="button"
            onClick={stop}
            disabled={!running}
            className="px-3 py-1.5 rounded text-xs font-medium bg-gray-800 text-gray-400 hover:bg-gray-700 disabled:opacity-50"
          >
            Stop
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-800 bg-red-900/20 p-3 text-sm text-red-400">
          {error}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_260px]">
        <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-gray-300">
              Replay — {symbol} ({interval_})
            </h3>
            <span className="text-xs text-gray-500">
              {candles.length} candles · {prints.length} prints
              {total > 0 ? ` · ${candles.length + prints.length}/${total} events` : ""}
            </span>
          </div>
          {candles.length === 0 ? (
            <div className="flex h-64 items-center justify-center text-gray-500">
              {running ? "Waiting for the first event…" : "Start a replay to see history unfold"}
            </div>
          ) : (
            <CandleChart candles={candles} prints={prints} markers={activeTriggers} />
          )}
        </div>

        <aside className="rounded-lg border border-gray-800 bg-gray-900 p-4">
          <h3 className="mb-3 text-sm font-medium text-gray-300">Trigger log</h3>
          {activeTriggers.length === 0 ? (
            <p className="text-xs text-gray-500">
              {ruleId
                ? "No triggers reached yet."
                : "Choose an alert rule to mark its triggers."}
            </p>
          ) : (
            <ul className="space-y-2 text-xs">
              {activeTriggers.map((trigger, index) => (
                <li
                  key={`${trigger.open_time_ms}-${index}`}
                  className="rounded bg-gray-800/40 px-2 py-1"
                >
                  <span className="font-mono text-gray-400">
                    {new Date(trigger.open_time_ms).toLocaleTimeString()}
                  </span>
                  <span className="ml-2 text-gray-300">close {trigger.close.toFixed(2)}</span>
                  <span className="ml-2 text-violet-400">value {trigger.value.toFixed(2)}</span>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>

      <section className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">Practice trading</h3>
          <span className="text-xs text-gray-500">
            {session
              ? `${session.symbol} · ${session.interval} · ${session.status}`
              : "A discretionary paper account driven by the replay clock"}
          </span>
        </div>

        {!session ? (
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1 text-xs text-gray-400">
              Fee bps
              <input
                aria-label="Replay fee bps"
                className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
                type="number"
                min={0}
                max={1000}
                value={feeBps}
                onChange={(e) => setFeeBps(e.target.value)}
              />
            </label>
            <label className="flex items-center gap-1 text-xs text-gray-400">
              Slippage bps
              <input
                aria-label="Replay slippage bps"
                className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
                type="number"
                min={0}
                max={1000}
                value={slippageBps}
                onChange={(e) => setSlippageBps(e.target.value)}
              />
            </label>
            <button
              type="button"
              onClick={() => void startPractice()}
              disabled={!running || !symbol}
              className="px-3 py-1.5 rounded text-xs font-medium bg-violet-600 text-white hover:bg-violet-500 disabled:opacity-50"
            >
              Start practice account
            </button>
            <span className="text-xs text-gray-500">
              Orders fill at the close of the candle the replay has reached.
              Start a replay first.
            </span>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              {[
                { label: "Equity", value: session.equity },
                { label: "Cash", value: session.cash },
                { label: "Realized PnL", value: session.realized_pnl },
                { label: "Unrealized PnL", value: session.unrealized_pnl },
              ].map((stat) => (
                <div key={stat.label} className="rounded bg-gray-800/40 px-2 py-1">
                  <div className="text-gray-500">{stat.label}</div>
                  <div className="font-mono text-gray-200">{stat.value.toFixed(2)}</div>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-end gap-2">
              <div>
                <label
                  className="block text-xs text-gray-500 mb-1"
                  htmlFor="replay-size"
                >
                  Size
                </label>
                <input
                  id="replay-size"
                  type="number"
                  min={0.0001}
                  step="any"
                  value={tradeSize}
                  onChange={(e) => setTradeSize(Number(e.target.value))}
                  className="w-24 bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-xs"
                />
              </div>
              <button
                type="button"
                onClick={() => void trade("buy")}
                disabled={!canTrade}
                className="px-3 py-1.5 rounded text-xs font-medium bg-emerald-700 text-white hover:bg-emerald-600 disabled:opacity-50"
              >
                Buy
              </button>
              <button
                type="button"
                onClick={() => void trade("sell")}
                disabled={!canTrade || !session.open_position}
                className="px-3 py-1.5 rounded text-xs font-medium bg-red-800 text-white hover:bg-red-700 disabled:opacity-50"
              >
                Sell
              </button>
              <button
                type="button"
                onClick={() => void closePractice()}
                disabled={trading || session.status !== "active" || !lastCandle}
                className="ml-auto px-3 py-1.5 rounded text-xs font-medium bg-gray-800 text-gray-300 hover:bg-gray-700 disabled:opacity-50"
              >
                Close account
              </button>
              <button
                type="button"
                onClick={() => void deletePractice()}
                disabled={trading}
                className="px-3 py-1.5 rounded text-xs font-medium border border-rose-900 text-rose-300 hover:bg-rose-950/60 disabled:opacity-50"
              >
                Delete
              </button>
            </div>

            {session.open_position ? (
              <p className="text-xs text-gray-400">
                Long {session.open_position.size} @{" "}
                {session.open_position.entry_price.toFixed(2)} · mark{" "}
                {markPrice.toFixed(2)}
              </p>
            ) : (
              <p className="text-xs text-gray-500">No open position.</p>
            )}

            {session.fills.length > 0 && (
              <ul className="max-h-40 space-y-1 overflow-auto text-xs">
                {session.fills.map((fill, index) => (
                  <li
                    key={`${fill.fill_time_ms}-${index}`}
                    className="flex items-center justify-between gap-2 rounded bg-gray-800/40 px-2 py-1"
                  >
                    <span
                      className={
                        fill.side === "buy" ? "text-emerald-400" : "text-red-400"
                      }
                    >
                      {fill.side.toUpperCase()}
                    </span>
                    <span className="font-mono text-gray-400">
                      {fill.size} @ {fill.price.toFixed(2)}
                    </span>
                    <span className="text-gray-500">
                      {new Date(fill.fill_time_ms).toLocaleTimeString()}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {tradeError && (
          <div className="mt-3 rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
            {tradeError}
          </div>
        )}
      </section>

      <p className="text-xs text-gray-500">
        The server paces the stream: each event is sent after its gap in market
        time divided by the selected speed (idle gaps are capped). A short-lived
        stream token authorizes the connection; the replay is read-only and
        tenant-scoped.
      </p>
    </div>
  );
}
