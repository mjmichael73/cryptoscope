# Price Action Analysis (Phase 46) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a deterministic price-action engine to query-service with one REST report, a gateway route, and candle-chart overlays plus a panel in the frontend.

**Architecture:** A new `price_action` domain package composes canonical swings, a structure state machine, classical chart patterns, trendlines/channels, confluence against existing analytics, and MTF structure into one report served by `GET /v1/price-action`. The frontend fetches it on the Market Data page and renders overlays (interpolated line series, not category-axis segments) and a summary panel.

**Tech Stack:** Python 3 / FastAPI / Pydantic (query-service), Go (api-gateway), TypeScript / React / Recharts / Vitest (frontend).

**Spec:** `docs/superpowers/specs/2026-12-18-price-action-design.md`

## Global Constraints

- No lookahead: a value at time `t` uses only candles with `open_time_ms <= t`.
- Strict pivot comparison: ties never produce a pivot.
- Window cap: `screening.MAX_BARS` (5,000) bars per candle read.
- Caps: swings 200, events 50, patterns 20, trendlines 6, confluence factors 5 per anchor, MTF intervals 4.
- Defaults: `lookback=3`, `tolerance_pct=0.5`, MTF `5m,1h,1d`, `bars=200`.
- Tenant scoping on every read; uppercase symbols.
- Prices and scores rounded only at the schema boundary (6 decimals).
- Do not commit unless the user asks; the steps below show the conventional commit for when commits are requested.

## Review Focus

- A close exactly at a swing level must not count as a break (strict `>` / `<`).
- A pattern whose invalidation happens before its trigger must be `invalidated`, never `confirmed`.
- Truncating the window after a breakout must not flip a confirmed pattern.
- A gap exactly at `tolerance_pct` counts as equal; one hair over does not.
- MTF with a timeframe that has too few bars must be omitted, not scored flat.

---

### Task 1: Package skeleton and swing model

**Files:**
- Create: `services/query-service/app/domain/price_action/__init__.py`
- Create: `services/query-service/app/domain/price_action/models.py`
- Create: `services/query-service/app/domain/price_action/swings.py`
- Test: `services/query-service/tests/test_price_action_swings.py`

**Interfaces:**
- Produces: `models.Swing(kind, price, open_time_ms, confirmed_at_ms, label)`; `swings.DEFAULT_LOOKBACK = 3`, `MIN_LOOKBACK = 1`, `MAX_LOOKBACK = 50`; `swings.checked_lookback(lookback: int) -> int`; `swings.detect(candles: Sequence[Candle], lookback: int) -> tuple[Swing, ...]`.

- [ ] **Step 1: Write the failing tests**

```python
# test_price_action_swings.py
from app.domain.models import Candle
from app.domain.price_action import swings

def _candles(highs, lows=None):
    lows = lows or [h - 2 for h in highs]
    return [Candle(open_time_ms=i * 60_000, open=(h + l) / 2, high=h, low=l,
                   close=(h + l) / 2, volume=1.0)
            for i, (h, l) in enumerate(zip(highs, lows))]

def test_pivot_needs_a_full_window_and_is_confirmed_later():
    found = swings.detect(_candles([100, 105, 102, 106, 101, 104, 100], [98, 99, 96, 97, 93, 95, 92]), 1)
    assert [(s.kind, s.price) for s in found][0] == ("high", 105)
    assert found[0].confirmed_at_ms == 2 * 60_000

def test_ties_never_form_a_pivot():
    assert swings.detect(_candles([5, 10, 10, 5, 5, 5]), 1) == ()

def test_consecutive_same_kind_collapses_to_the_extreme_and_labels_alternate():
    found = swings.detect(_candles([100, 110, 105, 115, 108, 112, 104, 111, 100],
                                   [90, 100, 95, 105, 98, 102, 94, 101, 90]), 1)
    assert [s.kind for s in found] == ["high", "low", "high", "low", "high", "low"]
    assert [s.label for s in found] == [None, None, "HH", "HL", "LH", "LL"]

def test_lookback_is_validated():
    with pytest.raises(ValidationError):
        swings.checked_lookback(0)
    assert swings.checked_lookback(50) == 50
```

- [ ] **Step 2: Run to verify failure** - `cd services/query-service && pytest tests/test_price_action_swings.py -q` → collection error (module missing).
- [ ] **Step 3: Implement** the `Swing` dataclass and `detect`: raw fractal pivots over `[i-lookback, i+lookback]` with strict comparison, `confirmed_at_ms = candles[i+lookback].open_time_ms`, then collapse same-kind neighbors keeping the extreme, then label against the previous same-kind pivot.
- [ ] **Step 4: Run to verify pass** - same command → all pass.

### Task 2: Structure state machine

**Files:**
- Create: `services/query-service/app/domain/price_action/structure.py`
- Test: `services/query-service/tests/test_price_action_structure.py`

**Interfaces:**
- Consumes: `Swing` from Task 1.
- Produces: `models.StructureEvent(kind, direction, level, swing_time_ms, open_time_ms, close, confluence=())`; `models.StructureReport(trend, bias, swings, events)`; `structure.build(candles: Sequence[Candle], swings: Sequence[Swing]) -> StructureReport`.

- [ ] **Step 1: Write the failing tests** (synthetic swings, close series)
```python
def _swings(rows):  # ("high"|"low", price, ms, confirmed_ms)
    return [Swing(kind=k, price=p, open_time_ms=t, confirmed_at_ms=c, label=None) for k, p, t, c in rows]

def test_close_above_swing_high_marks_bos_and_sets_uptrend():
    report = structure.build(_closes([100, 101, 103]), _swings([("high", 102, 60_000, 60_000)]))
    assert [(e.kind, e.direction, e.level) for e in report.events] == [("bos", "bullish", 102)]
    assert (report.trend, report.bias) == ("up", "bullish")

def test_close_below_protective_low_is_choch_after_uptrend():
    ...  # bullish break first, then a new swing low, then a close below it
    assert report.events[-1].kind == "choch"
    assert report.trend == "down"

def test_a_wick_through_the_level_is_not_a_break():
    # high pierces but close stays below
    assert report.events == ()

def test_a_swing_is_only_usable_after_it_is_confirmed():
    # break candle is before confirmed_at_ms
    assert report.events == ()

def test_each_swing_produces_at_most_one_event():
    # two closes beyond the same high
    assert len(report.events) == 1
```
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement** the bar-by-bar walk: maintain confirmed swings by `confirmed_at_ms`, the most recent unconsumed high/low, and the trend; strict close comparison; consume on break; `choch` only against an established trend.
- [ ] **Step 4: Run to verify pass.**

### Task 3: Chart patterns

**Files:**
- Create: `services/query-service/app/domain/price_action/chart_patterns.py`
- Test: `services/query-service/tests/test_price_action_patterns.py`
- Test fixture helper: `services/query-service/tests/price_action_fixtures.py`

**Interfaces:**
- Consumes: `Swing`, `Candle`.
- Produces: `models.PatternPoint(open_time_ms, price)`; `models.ConfluenceFactor(source, detail, distance_pct, direction)`; `models.ChartPattern(name, family, direction, status, points, trigger, invalidation, target, breakout_ms, touches, confluence=())`; `chart_patterns.DEFAULT_TOLERANCE_PCT = 0.5`, `MIN_TOLERANCE_PCT = 0.05`, `MAX_TOLERANCE_PCT = 5.0`; `checked_tolerance(value: float) -> float`; `detect(candles, swings, tolerance_pct) -> tuple[ChartPattern, ...]`.

- [ ] **Step 1: Write the failing tests** using `_swings(...)` + `_closes(...)` fixtures:
```python
# canonical positive fixtures: one per pattern name
@pytest.mark.parametrize("name", ["double_top", "double_bottom", "triple_top",
    "triple_bottom", "head_and_shoulders", "inverse_head_and_shoulders",
    "bull_flag", "bear_flag", "bull_pennant", "bear_pennant",
    "ascending_triangle", "descending_triangle", "symmetrical_triangle",
    "rectangle", "rising_wedge", "falling_wedge", "broadening"])
def test_each_pattern_detects_its_canonical_fixture(name):
    result = chart_patterns.detect(*FIXTURES[name], 0.5)
    assert name in {p.name for p in result}

@pytest.mark.parametrize("name", [...same list...])
def test_each_pattern_rejects_a_perturbed_fixture(name):
    # move the second peak/valley 2 * tolerance away
    assert name not in {p.name for p in chart_patterns.detect(*FIXTURES[name + "_near_miss"], 0.5)}
```
plus lifecycle tests:
```python
def test_tolerance_boundary_is_inclusive():
    # exactly 0.5% apart matches; 0.6% does not

def test_invalidation_before_trigger_is_never_confirmed():
    pattern = _one(chart_patterns.detect(...))
    assert pattern.status == "invalidated"

def test_truncating_after_breakout_keeps_the_confirmed_status():
    full = _by_name(chart_patterns.detect(candles, swings, 0.5), "double_top")
    cut = _by_name(chart_patterns.detect(candles[:breakout_index + 1], swings[:last_boundary + 1], 0.5), "double_top")
    assert full.status == cut.status == "confirmed"
    assert full.breakout_ms == cut.breakout_ms
```
- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement** the geometry per the spec table: tolerance helper, per-pattern finders over the alternating swing list, the shared lifecycle scanner (`invalidation` checked before `trigger` on every bar after the last boundary point), bilateral breakout handling for triangles/rectangles/wedges/broadening, and dedupe by `(name, first point time)` keeping the most touched.
- [ ] **Step 4: Run to verify pass.**

### Task 4: Trendlines and channels

**Files:**
- Create: `services/query-service/app/domain/price_action/trendlines.py`
- Test: `services/query-service/tests/test_price_action_trendlines.py`

**Interfaces:**
- Produces: `models.Trendline(kind, slope_per_bar, start_ms, end_ms, points, touches, broken, broken_at_ms, channel_offset, channel_points)`; `trendlines.MIN_SPAN_BARS = 5`; `fit(candles, swings, tolerance_pct) -> tuple[Trendline, ...]` (at most one support and one resistance entry).

- [ ] **Step 1: Failing tests:** two-touch minimum; a third touch raises touches; a close beyond the line sets `broken=True` and `broken_at_ms`; a line through a candle that spikes beyond tolerance is rejected; channel offset equals the opposite extreme distance.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** pair enumeration over same-kind swings, line equation by bar index, validation against intervening candles, best-by-(touches, span), broken detection by close, channel through the opposite extreme.
- [ ] **Step 4: Pass run.**

### Task 5: Confluence

**Files:**
- Create: `services/query-service/app/domain/price_action/confluence.py`
- Test: `services/query-service/tests/test_price_action_confluence.py`

**Interfaces:**
- Produces: `ConfluenceContext(levels, gaps, blocks, fib_levels, candle_hits, mtf_label)`; `CONFLUENCE_PCT = 1.0`; `MAX_FACTORS = 5`; `context(candles, mtf_label) -> ConfluenceContext`; `factors(ctx, anchor_ms, anchor_price, direction) -> tuple[ConfluenceFactor, ...]`.

- [ ] **Step 1: Failing tests:** a level 0.3% below the anchor is reported as `support`/`bullish`; a level 2% away is not; FVG midpoint proximity reports the gap range; a Fibonacci rung is `neutral`; a candlestick hit on the anchor candle is included; results are capped at 5 and ordered by distance.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** by calling `levels.build`, `smc.build`, `fibonacci.build`, `patterns.detect` once in `context`, then filtering by distance.
- [ ] **Step 4: Pass run.**

### Task 6: Multi-timeframe structure

**Files:**
- Create: `services/query-service/app/domain/price_action/mtf.py`
- Test: `services/query-service/tests/test_price_action_mtf.py`

**Interfaces:**
- Produces: `models.MtfInterval(interval, bars, trend, last_event, bias, score)`, `MtfConsensus(score, label, aligned, total)`, `MtfReport(intervals, consensus, conflicts)`; `mtf.MIN_BARS = 30`, `MAX_BARS = 500`, `MAX_INTERVALS = 4`, `DEFAULT_INTERVALS = ("5m", "1h", "1d")`, `DEFAULT_BARS = 200`, `CONSENSUS_THRESHOLD = 0.2`; `checked_intervals(intervals) -> list[str]`; `checked_bars(bars) -> int`; `build(series: dict[str, list[Candle]]) -> MtfReport`.

- [ ] **Step 1: Failing tests:** agree-all → consensus `bullish`, aligned 3/3; one opposing higher timeframe flips label to `mixed` when weighted; a series under `MIN_BARS` is omitted from `intervals` and `total`; conflicts name both intervals, capped at 3; unsupported interval and out-of-range bars raise `ValidationError`.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** per-interval swings+structure, trend score ±1/0, duration-rank weights, weighted mean, threshold label, aligned count, pairwise conflicts.
- [ ] **Step 4: Pass run.**

### Task 7: Report assembly, caps, and ordering

**Files:**
- Create: `services/query-service/app/domain/price_action/build.py`
- Modify: `services/query-service/app/domain/price_action/__init__.py` (re-export `assemble`)
- Test: `services/query-service/tests/test_price_action_build.py`

**Interfaces:**
- Produces: `models.PriceActionReport(bars, close, structure, patterns, trendlines, mtf)`; `build.MAX_SWINGS = 200`, `MAX_EVENTS = 50`, `MAX_PATTERNS = 20`, `MAX_TRENDLINES = 6`; `assemble(candles, mtf_series, lookback=..., tolerance_pct=...) -> PriceActionReport`.

- [ ] **Step 1: Failing tests:** empty candles → zeroed report with empty sections (no exception); 250 swings → 200 newest kept; events and patterns carry confluence; caps and ordering by time/touches hold; MTF section equals `mtf.build(series)`.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** assembly: detect swings, structure, MTF, confluence context, patterns/events annotated with factors, trendlines, caps.
- [ ] **Step 4: Pass run.**

### Task 8: QueryService method with validation

**Files:**
- Modify: `services/query-service/app/domain/service.py`
- Test: `services/query-service/tests/test_query_service.py` (append class or function)

**Interfaces:**
- Produces: `QueryService.price_action(tenant_id, symbol, interval, from_ms=None, to_ms=None, lookback=3, tolerance_pct=0.5, intervals=None, bars=200) -> PriceActionReport`.
- Consumes: `build.assemble`, `swings.checked_lookback`, `chart_patterns.checked_tolerance`, `mtf.checked_intervals/checked_bars`, `screening.INTERVAL_MS/MAX_BARS`.

- [ ] **Step 1: Failing tests** (fake repository): default window is the last 500 bars ending now (assert the read range passed to the repo); explicit window over 5,000 bars raises `ValidationError`; unsupported interval raises; reversed window raises; negative window raises; empty symbol raises; MTF interval invalid raises; the chart read and each MTF read use `TENANT_ID`.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** validation before any read, then the candle read and one read per MTF interval ending at the window end.
- [ ] **Step 4: Pass run.**

### Task 9: Route and response schemas

**Files:**
- Modify: `services/query-service/app/api/schemas.py`
- Modify: `services/query-service/app/api/routes.py`
- Test: `services/query-service/tests/test_routes_errors.py` (or a new `test_price_action_route.py`)

**Interfaces:**
- Produces: `PriceActionOut` with nested `Pa*Out` models matching the spec JSON; `GET /v1/price-action` handler.
- Consumes: `QueryService.price_action`.

- [ ] **Step 1: Failing tests:** 200 shape for a seeded fake repo (structure keys, pattern keys, mtf keys, uppercased symbol); 422 for unsupported interval, reversed window, bad `lookback`/`tolerance_pct`/`bars`.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** the Pydantic models and route (params in the spec table), mapping domain dataclasses to schemas with rounding.
- [ ] **Step 4: Pass run.**

### Task 10: API gateway route

**Files:**
- Modify: `services/api-gateway/internal/gateway/gateway.go`
- Test: `services/api-gateway/internal/gateway/gateway_test.go`

**Interfaces:**
- Produces: `GET /v1/price-action` proxied to query-service under auth and rate limiting.

- [ ] **Step 1: Failing Go test:** the route reaches the fake upstream with the tenant header, and an unsupported interval is rejected with 400 like the other candle routes.
- [ ] **Step 2: Failure run:** `cd services/api-gateway && go test ./internal/gateway -run PriceAction -v`.
- [ ] **Step 3: Add** the one registration line next to `/v1/mtf-alignment`.
- [ ] **Step 4: Pass run.**

### Task 11: Frontend types, client, and overlay math

**Files:**
- Modify: `frontend/src/types/index.ts`
- Modify: `frontend/src/api/client.ts`
- Create: `frontend/src/lib/priceActionOverlays.ts`
- Test: `frontend/src/lib/priceActionOverlays.test.ts`

**Interfaces:**
- Produces: `PriceActionReport`, `PaStructureEvent`, `PaChartPattern`, `PaTrendline`, `PaMtfReport`, `PaConfluenceFactor`; `client.getPriceAction(symbol, interval, options?)`; overlay helpers `OverlayLine {key,label,color,dashed,values:(number|undefined)[]}`, `trendlineLines(trendlines, candles)`, `patternLines(patterns, candles)`, `eventLines(events, candles)`, `swingMarks(swings)`.

- [ ] **Step 1: Failing tests:** a trendline segment yields values only between its endpoints; a confirmed pattern is solid and a forming one dashed; an event segment is horizontal at the broken level between the two times; swing labels map to `HH/HL/LH/LL`.
- [ ] **Step 2: Failure run:** `cd frontend && npm test -- --run src/lib/priceActionOverlays.test.ts`.
- [ ] **Step 3: Implement** the types, client method (query-string build like the neighbors), and the pure interpolation helpers.
- [ ] **Step 4: Pass run.**

### Task 12: PriceActionPanel

**Files:**
- Create: `frontend/src/components/PriceActionPanel.tsx`
- Test: `frontend/src/components/PriceActionPanel.test.tsx`

**Interfaces:**
- Produces: `PriceActionOverlays {swings, breaks, trendlines, patterns}`; `PriceActionPanel({report, error, overlays, onOverlaysChange})`.

- [ ] **Step 1: Failing tests:** renders the trend badge and MTF consensus; one row per pattern with its status chip; confluence chips; conflict notes; toggling a checkbox calls `onOverlaysChange` with only that key flipped; error alert renders.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** the panel following the `SmcPanel`/`MtfAlignmentPanel` styling.
- [ ] **Step 4: Pass run.**

### Task 13: CandleChart overlays

**Files:**
- Modify: `frontend/src/components/CandleChart.tsx`
- Test: `frontend/src/components/CandleChart.test.tsx`

**Interfaces:**
- Consumes: Task 11 helpers.
- Produces: optional props `paSwings`, `paEvents`, `paTrendlines`, `paPatterns`.

- [ ] **Step 1: Failing tests:** passing swings renders `HH` text; an event renders a `BOS`/`CHoCH` label; a trendline adds a line series only inside its range; without the new props the chart renders exactly as before.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** by merging line values into the data rows, rendering one `<Line>` per overlay line, and rendering swing labels through a Scatter series with a text shape.
- [ ] **Step 4: Pass run.**

### Task 14: MarketData wiring

**Files:**
- Modify: `frontend/src/pages/MarketData.tsx`
- Test: `frontend/src/pages/MarketData.test.tsx`

**Interfaces:**
- Consumes: `client.getPriceAction`, `PriceActionPanel`, new `CandleChart` props.

- [ ] **Step 1: Failing test:** with a mocked report the page shows the panel and the chart receives the enabled overlays; toggling off pattern outlines removes them.
- [ ] **Step 2: Failure run.**
- [ ] **Step 3: Implement** state, loader in the symbol/interval refresh effect, and prop wiring.
- [ ] **Step 4: Pass run.**

### Task 15: API documentation and full verification

**Files:**
- Modify: `docs/API.md`

- [ ] **Step 1: Add** the `/v1/price-action` row (params and response) plus a paragraph on the detection rules, caps, and the no-lookahead guarantee, next to the levels and MTF paragraphs.
- [ ] **Step 2:** `cd services/query-service && pytest tests/ -q`
- [ ] **Step 3:** `cd services/api-gateway && go test ./...`
- [ ] **Step 4:** `cd frontend && npm test -- --run && npm run lint`
- [ ] **Step 5:** `make lint` and `make test` when Docker is desired; report actual output honestly.

---

## Self-Review

- **Spec coverage:** roadmap entry (done before the plan), swings (1), structure (2), patterns (3), trendlines (4), confluence (5), MTF (6), report/caps (7), service validation (8), route (9), gateway (10), types/overlay math (11), panel (12), chart (13), page (14), docs/verification (15). Non-goals untouched.
- **Type consistency:** `Swing`, `StructureEvent`, `ChartPattern`, `Trendline`, `Mtf*`, `PriceActionReport` are defined once in `models.py` (Task 1/2/3/4/6/7) and consumed by name afterwards; frontend names mirror the schema.
- **Review focus:** each listed failure mode has a named test in Tasks 1-4 and 6.
