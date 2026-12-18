# Phase 46 - Price action analysis (design)

## Context

The platform already draws candle-derived annotations on the chart: clustered
support/resistance (`levels.py`), candlestick pattern hits (`patterns.py`), SMC
fair-value gaps and order blocks (`smc.py`), Fibonacci rungs (`fibonacci.py`),
and a multi-timeframe EMA/RSI alignment (`mtf.py`). Each answers one question.
Price action analysis asks a different one: what is the market doing
structurally - which swing sequence is in force, where the structure broke,
which classical pattern is forming or confirmed, and does that line up across
timeframes?

This phase adds one coherent engine for that question, one API report, chart
overlays, and a panel. It reuses the existing analytics for confluence rather
than re-deriving them.

## Goal

`GET /v1/price-action` returns, for one tenant-scoped candle window:

- market structure: swing sequence labeled HH/HL/LH/LL, trend state, and
  BOS/CHoCH events;
- classical chart patterns with forming/confirmed/invalidated states, trigger,
  invalidation, and measured-move target;
- trendlines and channels with touch counts and broken state;
- confluence factors between those anchors and the existing analytics;
- multi-timeframe structure alignment with explicit conflicts.

The Market Data page renders it as a `PriceActionPanel` plus candle-chart
overlays.

## Non-goals

- No alert-rule, screener, or copilot integration (a later phase can consume
  the report).
- No manual drawing tools or user annotations (chart notes already exist).
- No ML-based pattern recognition: every detector is deterministic geometry.
- No cross-symbol analysis.

## Architecture

### Backend

New package `services/query-service/app/domain/price_action/`:

| Module | Responsibility |
| --- | --- |
| `models.py` | Frozen dataclasses for the report and its sections |
| `swings.py` | Canonical fractal pivots, alternating sequence, labels |
| `structure.py` | Trend state machine and BOS/CHoCH events |
| `chart_patterns.py` | Classical pattern detection with lifecycle states |
| `trendlines.py` | Support/resistance line fit and parallel channels |
| `confluence.py` | Anchor-to-existing-analysis proximity factors |
| `mtf.py` | Per-interval structure and weighted consensus |
| `build.py` | Parameter validation, caps, assembly, ordering |

`QueryService.price_action(...)` validates every parameter before reading
candles (the `get_levels` precedent), reads the window once, reads each MTF
interval tenant-scoped, and returns the report. `routes.py` exposes it with
`PriceActionOut` Pydantic models in `schemas.py`.

### Gateway

One proxy route in `services/api-gateway/internal/gateway/gateway.go` next to
`/v1/levels` and `/v1/mtf-alignment`, inheriting the same tenant propagation and
interval validation. A Go test asserts forwarding and rejection of an
unsupported interval.

### Frontend

- `PriceActionReport` types in `frontend/src/types/index.ts`.
- `client.getPriceAction(...)` in `frontend/src/api/client.ts`.
- New `frontend/src/components/PriceActionPanel.tsx` (+ Vitest).
- `CandleChart.tsx` gains optional overlay props; `AlertRules` and `Replay`
  keep working unchanged because every prop is optional.
- `MarketData.tsx` fetches on symbol/interval change and passes enabled
  overlay groups.

## Algorithms

All detectors are deterministic, ordered, and free of lookahead: a value at
time `t` is computed only from candles with `open_time_ms <= t`.

### Swings (`swings.py`)

- A bar `i` is a swing high when `high[i]` is strictly greater than the high of
  every bar in the symmetric window `[i-lookback, i+lookback]`; swing lows
  mirror on `low`. Strict comparison means ties (flat tops) never produce a
  pivot. `lookback` defaults to 3 and is validated to `1..50`.
- A pivot is only available once the window is complete:
  `confirmed_at_ms = open_time[i + lookback]`.
- Consecutive same-kind pivots collapse to the more extreme one (higher high /
  lower low), producing an alternating high/low sequence.
- Each pivot is labeled against the previous same-kind pivot: high above it
  `HH`, below it `LH`; low above it `HL`, below it `LL`. The first pivot of
  each kind has no label.

### Structure (`structure.py`)

- Walk bars in time order. Only swings confirmed at or before the current bar
  participate.
- A bullish break is a candle **close** above the most recent unconsumed swing
  high; a bearish break is a close below the most recent unconsumed swing low.
  A wick through the level is not a break. Each swing produces at most one
  event.
- Event kind: `choch` when the break opposes an established trend (`up` or
  `down`), otherwise `bos`. The first break out of `range` is a `bos`.
- Trend becomes `up` after a bullish break and `down` after a bearish one;
  it stays `range` until the first break.
- Bias is `bullish`/`bearish`/`neutral` from the trend.

### Chart patterns (`chart_patterns.py`)

Input is the alternating swing sequence plus candles (ATR for pole sizing,
closes for lifecycle). Two prices are equal within `tolerance_pct`
(`|a-b| / b * 100 <= tolerance_pct`, default 0.5, range 0.05..5).

Detected set:

- **Reversal:** `double_top`, `double_bottom`, `triple_top`,
  `triple_bottom`, `head_and_shoulders`, `inverse_head_and_shoulders`.
- **Continuation:** `bull_flag`, `bear_flag`, `bull_pennant`,
  `bear_pennant`, `ascending_triangle`, `descending_triangle`.
- **Bilateral:** `symmetrical_triangle`, `rectangle`, `rising_wedge`,
  `falling_wedge`, `broadening`.

Rules (each pinned by fixtures):

- `double_top`: two swing highs equal within tolerance, at least one swing low
  between them (neckline = that low), and a minimum span. Trigger = neckline,
  invalidation = the higher top, target = neckline - (mean tops - neckline).
  `double_bottom` mirrors. Triple variants require three equal peaks and two
  equal valleys.
- `head_and_shoulders`: five alternating swings `h1 v1 h2 v2 h3` with
  `h2 > h1`, `h2 > h3`, `h1` equal `h3`, and `v1` equal `v2`. Neckline =
  mean of the two valleys; trigger = neckline; invalidation = max(h1, h3);
  target = neckline - (h2 - neckline). Inverse mirrors.
- Triangles: at least two boundary touches per side. Ascending = flat
  resistance + rising support; descending = flat support + falling resistance;
  symmetrical = falling highs + rising lows that converge. Trigger is the
  boundary line value at the breakout bar; target is the base height projected
  from the breakout.
- `rectangle`: two horizontal boundaries with at least two touches each.
- `rising_wedge` / `falling_wedge`: both boundaries sloping the same way and
  converging, with at least three total touches; rising wedge is bearish,
  falling wedge bullish.
- `broadening`: highs rising while lows fall, at least two touches each.
- Flags and pennants: a pole of at least 3 ATR within at most 10 bars, then a
  consolidation retracing at most 50% of the pole with at least two boundary
  touches (parallel for a flag, converging for a pennant); trigger = pole
  extreme, target = breakout + pole height.

Lifecycle, evaluated bar by bar after the last boundary point:

1. first close beyond `invalidation` -> `invalidated` (record time, stop);
2. otherwise first close beyond `trigger` -> `confirmed` (record
   `breakout_ms`, stop);
3. otherwise `forming` at window end.

A confirmed pattern can therefore never have been invalidated earlier, and
truncating candles after the breakout cannot change the status.

### Trendlines (`trendlines.py`)

- Candidate lines join pairs of same-kind swings spanning at least
  `MIN_SPAN_BARS`. A line is valid when no intervening candle violates it by
  more than tolerance (lows below a support line, highs above a resistance
  line). Touches count same-kind pivots within tolerance of the line.
- The best line per kind is kept by (touches, span). Broken state is the first
  close beyond the line by more than tolerance, recorded with its time.
- A parallel channel line is offset from the primary line through the opposite
  extreme, and reported with the same points.

### Confluence (`confluence.py`)

For each pattern trigger and structure-event level, compare against:

- support/resistance from `levels.build`,
- fair-value gaps and order blocks from `smc.build`,
- Fibonacci levels from `fibonacci.build`,
- the candlestick pattern hit on the anchor candle from `patterns.detect`,
- the MTF consensus bias.

A factor is reported when its distance is within `CONFLUENCE_PCT` (1%),
with `source`, `detail`, `distance_pct`, and `direction` (the source's own
directional meaning; Fibonacci is neutral). At most five factors per anchor.

### MTF (`mtf.py`)

- Intervals are a comma-separated subset of the supported candle intervals,
  de-duplicated, maximum four, default `5m,1h,1d`; each interval reads
  `bars` (30..500, default 200) candles ending at the window end (or now).
- Each interval runs swings + structure independently. Trend maps to a score
  of +1/0/-1, weighted by duration rank (shorter intervals weigh less), and
  the weighted mean is the consensus in `[-1, 1]`: bullish at `>= 0.2`,
  bearish at `<= -0.2`, else mixed.
- `aligned` counts intervals agreeing with the consensus sign; intervals
  with too little history are omitted, never scored flat.
- Conflicts list pairs where two intervals have opposing non-range trends,
  at most three.

## API contract

`GET /v1/price-action`

| Param | Rule |
| --- | --- |
| `symbol` | required, non-empty, uppercased |
| `interval` | default `1m`, supported candle interval |
| `from_ms` / `to_ms` | window, non-negative, `from <= to`, at most 5,000 bars |
| `lookback` | 1..50, default 3 |
| `tolerance_pct` | 0.05..5, default 0.5 |
| `intervals` | MTF ladder, max 4, default `5m,1h,1d` |
| `bars` | MTF bars per interval, 30..500, default 200 |

Response sections: `symbol, interval, from_ms, to_ms, bars, close`,
`structure {trend, bias, swings[], events[]}`, `patterns[]`,
`trendlines[]`, `mtf {intervals[], consensus {score, label, aligned, total},
conflicts[]}`. Each pattern and event carries its `confluence[]`. Prices and
scores are rounded once at the schema boundary (6 decimals).

Caps: swings 200, structure events 50, patterns 20, trendlines 6, confluence
factors 5 per anchor, MTF intervals 4. Ordering: swings and events by time,
patterns by breakout or last boundary time, trendlines by touches.

## Frontend

- `PriceActionPanel` sections: header with structure trend and MTF consensus
  badges; structure events; patterns (name, direction, status chip,
  trigger/invalidation/target, confluence chips); trendlines; MTF rows with
  conflict notes; four overlay toggles.
- `CandleChart` overlays:
  - swing labels `HH/HL/LH/LL` above highs / below lows,
  - BOS/CHoCH dashed segments from broken swing to break candle, labeled,
  - trendlines and channels as interpolated line series (the x axis is
    `HH:MM` and repeats across days, so category-axis reference segments are
    not safe),
  - pattern outlines as polylines: solid confirmed, dashed forming.
- Every colored marker also carries text, so color is never the only signal.

## Testing

- Unit tests per detector module on hand-built candles: positive fixture,
  near-miss negative, boundary, and for patterns a no-lookahead truncation
  test and invalidation-before-confirmation case.
- Service tests with the fake repository: window cap, unsupported interval,
  reversed window, MTF validation, tenant scoping.
- Route/schema tests for the 200 shape and 422 validations.
- Gateway Go test for forwarding and interval rejection.
- Vitest for the panel and chart overlays.
- Final: `make test` and `make lint`.

## Documentation

- `docs/roadmap.md`: Phase 46 entry.
- `docs/API.md`: route row and a paragraph on the rules and limits.
- `docs/superpowers/plans/`: the implementation plan.
