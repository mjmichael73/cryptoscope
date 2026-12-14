"""Replay planning: turn a historical window into a paced event timeline.

The planner is pure so the pacing rules -- speed scaling, the cap on idle
gaps, and the ordering between candles and prints -- are tested without a
running server or real sleeping.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Candle, LargePrint

MIN_SPEED = 1
MAX_SPEED = 1000

# The longest real-time wait between two replayed events. A quiet window (or a
# slow speed over a coarse interval) would otherwise stall the stream for
# minutes; capping keeps the replay responsive while preserving order.
MAX_GAP_MS = 5_000

# One replay session may stream this many events. It bounds the memory the
# route holds before streaming and keeps an accidental "replay everything at
# 1x" from becoming an hours-long open connection.
MAX_REPLAY_EVENTS = 10_000

# One replay may carry this many alert-trigger markers. A rule over a long
# window normally fires a handful of times, so the cap only stops a client from
# stuffing the URL with thousands of timestamps.
MAX_REPLAY_TRIGGERS = 500


@dataclass(frozen=True)
class ReplayEvent:
    """One event on the replay timeline.

    ``kind`` is ``candle``, ``print``, or ``trigger``; ``delay_ms`` is the
    real-time wait before the event is emitted at the requested speed. A
    trigger's ``data`` is its Unix-millisecond timestamp.
    """

    kind: str
    at_ms: int
    delay_ms: int
    data: Candle | LargePrint | int


def checked_speed(speed: int) -> int:
    if speed < MIN_SPEED or speed > MAX_SPEED:
        raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
    return speed


def plan(
    candles: list[Candle],
    prints: list[LargePrint],
    speed: int,
    trigger_ms: list[int] | None = None,
) -> list[ReplayEvent]:
    """Merge candles, prints, and trigger markers into one time-ordered,
    speed-scaled timeline.

    Candles come first at equal timestamps: a print inside a candle's second is
    shown after the bar it belongs to, and a trigger fires after the bar that
    produced it. Delays are the gap since the previous event divided by the
    speed, capped at :data:`MAX_GAP_MS`.
    """
    speed = checked_speed(speed)
    trigger_times = sorted({ts for ts in (trigger_ms or []) if ts >= 0})
    if len(trigger_times) > MAX_REPLAY_TRIGGERS:
        raise ValueError(f"at most {MAX_REPLAY_TRIGGERS} trigger markers are allowed")

    timeline: list[tuple[int, int, str, Candle | LargePrint | int]] = []
    for candle in candles:
        timeline.append((candle.open_time_ms, 0, "candle", candle))
    for print_ in prints:
        timeline.append((print_.ts_ms, 1, "print", print_))
    for ts in trigger_times:
        timeline.append((ts, 2, "trigger", ts))
    timeline.sort(key=lambda item: (item[0], item[1]))

    events: list[ReplayEvent] = []
    previous_ms: int | None = None
    for at_ms, _order, kind, data in timeline:
        gap = 0 if previous_ms is None else max(0, at_ms - previous_ms)
        delay = min(MAX_GAP_MS, gap // speed)
        events.append(ReplayEvent(kind=kind, at_ms=at_ms, delay_ms=delay, data=data))
        previous_ms = at_ms
    return events
