"""Copilot planning: pick a market-data tool and summarize its result.

The copilot is a two-step loop over any LLM provider: the model first answers
with a small JSON tool request, the service executes it against query-service,
and a second call turns the tool payload into prose. Parsing and summarization
are pure, so the loop is testable without a model or a network.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from cryptoscope_shared.comparators import Comparator

# A question is bounded so one message cannot become an unbounded prompt.
MAX_QUESTION_CHARS = 2_000

# Tool output is summarized before it reaches the model: the full candle range
# would dwarf the question and burn tokens for no extra insight.
MAX_CONTEXT_CHARS = 6_000

# One conversation keeps at most this many messages; older context is the
# model's problem, not the database's.
MAX_CONVERSATION_MESSAGES = 200

TOOL_NAMES = {
    "candles",
    "indicator",
    "large_prints",
    "depth",
    "orderflow",
    "screener",
    "symbols",
}

# Write tools never execute from the model's output alone: they persist a draft
# that the user must confirm through a separate route.
DRAFT_TOOL_NAMES = {
    "draft_watchlist_item",
    "draft_alert_rule",
}

ALL_TOOL_NAMES = TOOL_NAMES | DRAFT_TOOL_NAMES

INTERVALS = {"1m", "5m", "1h", "1d"}

# Indicators the copilot may ask query-service for. It matches the query
# service's supported set closely enough for a read-only assistant.
INDICATORS = {
    "sma",
    "ema",
    "rsi",
    "macd",
    "atr",
    "bb_upper",
    "bb_middle",
    "bb_lower",
    "volatility",
    "obv",
    "vwap",
    "roc",
    "cvd",
    "taker_buy_ratio",
}

_SYMBOL = re.compile(r"\b[A-Z]{2,10}(?:USDT|USD)\b")
_INTERVAL = re.compile(r"\b(1m|5m|1h|1d)\b")

PLANNING_SYSTEM = (
    "You route a market-data question to one tool. Reply with only a JSON "
    "object, no prose: {\"tool\": one of "
    + ", ".join(sorted(ALL_TOOL_NAMES))
    + ", \"symbol\": optional pair like BTCUSDT, \"interval\": optional one of "
    + ", ".join(sorted(INTERVALS))
    + ", \"indicator\": optional name for the indicator tool, "
    "\"watchlist_id\": optional id for draft_watchlist_item, "
    "\"comparator\": and \"threshold\": optional for draft_alert_rule}. "
    "Read tools answer questions; draft tools only prepare a write that the "
    "user must confirm, so use them when the user asks to add a watchlist item "
    "or create an alert rule. Choose symbols or indicator only when the "
    "question names them."
)

ANSWER_SYSTEM = (
    "Answer the user's market-data question using only the supplied tool "
    "result. Cite the numbers you use, say when the data does not cover the "
    "question, and never give personalized financial advice or price "
    "predictions stated as certainty."
)


@dataclass(frozen=True)
class ToolCall:
    tool: str
    symbol: str | None = None
    interval: str | None = None
    indicator: str | None = None
    # Draft-only fields; read tools ignore them.
    watchlist_id: str | None = None
    comparator: str | None = None
    threshold: float | None = None


def planning_prompt(question: str) -> str:
    return f"Question: {question}\nReturn the JSON tool request."


def parse_tool_request(text: str) -> ToolCall | None:
    """Extract a valid tool request from the model's reply.

    Models wrap JSON in prose or code fences, so the first object spans from
    the first ``{`` to the last ``}``. An unknown tool or malformed field makes
    the whole request unusable, and the caller falls back to the heuristic.
    """
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    tool = str(data.get("tool", "")).strip().lower()
    if tool not in ALL_TOOL_NAMES:
        return None
    symbol = _symbol(data.get("symbol"))
    interval = _interval(data.get("interval"))
    indicator = str(data.get("indicator", "")).strip().lower() or None
    if indicator is not None and indicator not in INDICATORS:
        indicator = None
    watchlist_id = str(data.get("watchlist_id", "")).strip() or None
    comparator = str(data.get("comparator", "")).strip().lower() or None
    if comparator is not None and comparator not in {c.value for c in Comparator}:
        comparator = None
    threshold: float | None = None
    if data.get("threshold") is not None:
        try:
            threshold = float(data["threshold"])
        except (TypeError, ValueError):
            threshold = None
    return ToolCall(
        tool=tool,
        symbol=symbol,
        interval=interval,
        indicator=indicator,
        watchlist_id=watchlist_id,
        comparator=comparator,
        threshold=threshold,
    )


def fallback_tool(question: str) -> ToolCall | None:
    """Pick a tool from the question's own words when the model misses.

    This keeps a malformed planning reply from turning into a useless answer:
    the obvious intent (a named pair, a named indicator, a keyword) still reads
    real data.
    """
    text = question.upper()
    symbol = _symbol(text)
    interval = _interval(text)

    if "SCREEN" in text:
        return ToolCall(tool="screener", interval=interval)
    if "LARGE PRINT" in text or "WHALE" in text:
        return ToolCall(tool="large_prints", symbol=symbol)
    if "DEPTH" in text or "BOOK" in text or "LIQUIDITY" in text:
        return ToolCall(tool="depth", symbol=symbol)
    if "DELTA" in text or "ORDER FLOW" in text or "ORDERFLOW" in text:
        return ToolCall(tool="orderflow", symbol=symbol, interval=interval)
    if "RSI" in text:
        return ToolCall(tool="indicator", symbol=symbol, interval=interval, indicator="rsi")
    if "INDICATOR" in text:
        return ToolCall(tool="indicator", symbol=symbol, interval=interval)
    if symbol is not None:
        return ToolCall(tool="candles", symbol=symbol, interval=interval)
    if "SYMBOL" in text:
        return ToolCall(tool="symbols")
    return None


def tool_path(call: ToolCall) -> tuple[str, dict[str, str]]:
    """The query-service path and query parameters for one tool call."""
    params: dict[str, str] = {}
    if call.symbol:
        params["symbol"] = call.symbol
    if call.interval:
        params["interval"] = call.interval

    if call.tool == "candles":
        return "/v1/candles", params
    if call.tool == "indicator":
        params["type"] = call.indicator or "rsi"
        return "/v1/indicators", params
    if call.tool == "large_prints":
        params.pop("interval", None)
        return "/v1/large-prints", params
    if call.tool == "depth":
        params.pop("interval", None)
        params["limit"] = "60"
        return "/v1/depth", params
    if call.tool == "orderflow":
        return "/v1/orderflow", params
    if call.tool == "screener":
        params.pop("symbol", None)
        return "/v1/screener", params
    return "/v1/symbols", {}


def summarize(tool: str, payload: Any) -> str:
    """Compact, model-readable summary of one tool payload.

    Every branch is defensive about shape: query-service is ours, but a stale
    deployment must produce a degraded answer, not a crashed request.
    """
    try:
        if tool == "candles":
            return _summarize_candles(payload)
        if tool == "indicator":
            return _summarize_series(payload)
        if tool == "large_prints":
            return _summarize_prints(payload)
        if tool == "depth":
            return _summarize_depth(payload)
        if tool == "orderflow":
            return _summarize_orderflow(payload)
        if tool == "screener":
            return _summarize_screener(payload)
        if tool == "symbols":
            symbols = payload.get("symbols", []) if isinstance(payload, dict) else []
            return "Tracked symbols: " + ", ".join(str(s) for s in symbols[:100])
    except (AttributeError, KeyError, TypeError, ValueError):
        return "The tool returned data in an unexpected shape."
    return json.dumps(payload)[:MAX_CONTEXT_CHARS]


def _summarize_candles(payload: Any) -> str:
    candles = payload if isinstance(payload, list) else []
    if not candles:
        return "No candles in the requested range."
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"]) for c in candles]
    change = (closes[-1] - closes[0]) / closes[0] * 100 if closes[0] else 0.0
    lines = [
        (
            f"{len(candles)} candles, first close {closes[0]}, last close {closes[-1]}, "
            f"change {change:.2f}%, high {max(float(c['high']) for c in candles)}, "
            f"low {min(float(c['low']) for c in candles)}, total volume {sum(volumes):.4f}."
        )
    ]
    lines.append("Last 10 bars (open_time_ms open high low close volume buy_volume):")
    for candle in candles[-10:]:
        lines.append(
            " ".join(
                str(candle.get(key))
                for key in (
                    "open_time_ms",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "buy_volume",
                )
            )
        )
    return "\n".join(lines)


def _summarize_series(payload: Any) -> str:
    points = payload.get("points", []) if isinstance(payload, dict) else payload
    points = points or []
    if not points:
        return "No indicator points in the requested range."
    tail = points[-12:]
    values = [float(p["value"]) for p in tail]
    return (
        f"{len(points)} points; last 12 (time_ms value): "
        + ", ".join(f"{p['time_ms']} {p['value']}" for p in tail)
        + f"; last value {values[-1]:.6f}."
    )


def _summarize_prints(payload: Any) -> str:
    prints = payload.get("prints", []) if isinstance(payload, dict) else []
    if not prints:
        return "No large prints in the requested range."
    buys = sum(1 for p in prints if p.get("buy"))
    total = sum(float(p.get("notional", 0)) for p in prints)
    biggest = max(prints, key=lambda p: float(p.get("notional", 0)))
    return (
        f"{len(prints)} large prints, {buys} taker buys, total notional "
        f"{total:.2f}; largest: price {biggest.get('price')}, size "
        f"{biggest.get('size')}, notional {biggest.get('notional')}, buy "
        f"{biggest.get('buy')} at {biggest.get('ts_ms')}."
    )


def _summarize_depth(payload: Any) -> str:
    snapshots = payload.get("snapshots", []) if isinstance(payload, dict) else []
    if not snapshots:
        return "No depth captured for this symbol."
    latest = snapshots[-1]
    bids = latest.get("bids", [])[:5]
    asks = latest.get("asks", [])[:5]
    return (
        f"{len(snapshots)} snapshots; newest at {latest.get('ts_ms')} from "
        f"{latest.get('source')}: imbalance {latest.get('imbalance')}, top bids "
        + ", ".join(f"{b['price']}@{b['size']}" for b in bids)
        + ", top asks "
        + ", ".join(f"{a['price']}@{a['size']}" for a in asks)
        + "."
    )


def _summarize_orderflow(payload: Any) -> str:
    if not isinstance(payload, dict):
        return "No order flow returned."
    rows = payload.get("rows", [])
    return (
        f"Order flow: total delta {payload.get('total_delta')}, buy volume "
        f"{payload.get('buy_volume')}, sell volume {payload.get('sell_volume')}, "
        f"bullish divergences {payload.get('bullish_divergences')}, bearish "
        f"divergences {payload.get('bearish_divergences')} over {len(rows)} bars; "
        f"last cumulative delta {rows[-1]['cumulative_delta'] if rows else 'n/a'}."
    )


def _summarize_screener(payload: Any) -> str:
    rows = payload.get("rows", []) if isinstance(payload, dict) else []
    if not rows:
        return "The screener returned no rows."
    lines = [
        (
            f"Screener at {payload.get('interval')} (sigma {payload.get('sigma')}): "
            f"{len(rows)} symbols."
        )
    ]
    for row in rows[:10]:
        lines.append(
            f"{row.get('symbol')}: close {row.get('close')}, "
            f"24h {row.get('return_24h_pct')}%, rsi {row.get('rsi')}, "
            f"anomalies {row.get('anomalies')}"
        )
    return "\n".join(lines)


def answer_prompt(question: str, call: ToolCall | None, context: str | None) -> str:
    if call is None or context is None:
        return (
            f"Question: {question}\nNo market-data tool was used. Say briefly "
            "that you only answer market-data questions and suggest one."
        )
    return (
        f"Question: {question}\nTool used: {call.tool} "
        f"(symbol={call.symbol}, interval={call.interval}, "
        f"indicator={call.indicator})\nTool result:\n{context[:MAX_CONTEXT_CHARS]}"
    )


def draft_payload(call: ToolCall) -> dict[str, Any] | None:
    """The persisted intent for a draft tool, or None when it is incomplete.

    A draft is a write proposal, so every field the confirm step needs must be
    present before it is stored; the user then confirms or cancels it.
    """
    if call.tool == "draft_watchlist_item":
        if not call.watchlist_id or not call.symbol:
            return None
        return {"watchlist_id": call.watchlist_id, "symbol": call.symbol}
    if call.tool == "draft_alert_rule":
        if not call.symbol or not call.comparator or call.threshold is None:
            return None
        return {
            "symbol": call.symbol,
            "comparator": call.comparator,
            "threshold": call.threshold,
            "interval": call.interval or "1m",
        }
    return None


def draft_summary(call: ToolCall) -> str:
    """One line describing a draft for the answer prompt and the UI."""
    if call.tool == "draft_watchlist_item":
        return f"Add {call.symbol} to watchlist {call.watchlist_id}"
    if call.tool == "draft_alert_rule":
        return (
            f"Create alert rule: {call.symbol} {call.comparator} "
            f"{call.threshold} on {call.interval or '1m'}"
        )
    return call.tool


def draft_summary_for(kind: str, payload: dict[str, Any]) -> str:
    """One line describing a stored draft, reconstructed from its payload.

    The UI reads drafts back after a reload, when the originating tool call is
    gone, so the summary must come from the persisted fields alone.
    """
    if kind == "draft_watchlist_item":
        return f"Add {payload.get('symbol')} to watchlist {payload.get('watchlist_id')}"
    if kind == "draft_alert_rule":
        return (
            f"Create alert rule: {payload.get('symbol')} {payload.get('comparator')} "
            f"{payload.get('threshold')} on {payload.get('interval') or '1m'}"
        )
    return kind


def estimate_tokens(*texts: str) -> int:
    """Rough provider-independent token count (~4 characters per token).

    Used for the per-tenant budget ledger; it deliberately over-counts short
    strings rather than under-counting a long prompt.
    """
    return sum(max(1, math.ceil(len(text) / 4)) for text in texts if text)


def estimate_cost_usd(tokens: int, per_1k_tokens: float) -> float:
    """Dollar estimate for a token count at a blended price per 1K tokens."""
    return round(tokens / 1000 * per_1k_tokens, 6)


def _symbol(raw: Any) -> str | None:
    if raw is None:
        return None
    match = _SYMBOL.search(str(raw).upper())
    return match.group(0) if match else None


def _interval(raw: Any) -> str | None:
    if raw is None:
        return None
    match = _INTERVAL.search(str(raw).lower())
    return match.group(1) if match else None
