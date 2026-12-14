import { useEffect, useRef, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import type { AlertRule, BacktestTrigger, Candle, LargePrint } from "../types";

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

      <p className="text-xs text-gray-500">
        The server paces the stream: each event is sent after its gap in market
        time divided by the selected speed (idle gaps are capped). A short-lived
        stream token authorizes the connection; the replay is read-only and
        tenant-scoped.
      </p>
    </div>
  );
}
