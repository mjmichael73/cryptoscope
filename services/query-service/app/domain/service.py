"""Read-side use cases.

The service fetches candles from the read repository and, for indicators, folds
them through a pure function. It stays free of transport and storage concerns so
the same instance serves both the REST and gRPC surfaces.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace

from app.domain import (
    anchored_vwap,
    anomaly,
    basis,
    book_imbalance,
    breakouts,
    cascades,
    chart_types,
    cointegration,
    compare,
    correlation,
    data_quality,
    dca,
    divergence,
    entropy,
    fibonacci,
    footprint,
    garch,
    half_life,
    hurst,
    indicators,
    kalman,
    kyle_lambda,
    lead_lag,
    levels,
    liquidation_heatmap,
    liquidity,
    market_breadth,
    markov_regime,
    momentum,
    monte_carlo,
    mtf,
    orderflow,
    pattern_stats,
    patterns,
    portfolio,
    portfolio_risk,
    portfolio_stress,
    position_sizing,
    regime,
    replay,
    risk,
    screening,
    seasonality,
    sentiment,
    sessions,
    smc,
    volatility_cone,
    volume_profile,
    vpin,
)
from app.domain.errors import UnavailableError, ValidationError
from app.domain.models import (
    Candle,
    DepthSnapshot,
    IndicatorPoint,
    LargePrint,
    Liquidation,
    SymbolSummary,
)
from app.domain.price_action import build as price_action_build
from app.domain.price_action import chart_patterns as price_action_patterns
from app.domain.price_action import mtf as price_action_mtf
from app.domain.price_action import swings as price_action_swings
from app.domain.repository import ReadRepository, TickRepository

_INTERVALS = {"1m", "5m", "1h", "1d"}

# One batched request may ask for this many series. The Market Data page uses
# every supported type, so the cap is a guard against unbounded work per call,
# not a limit that clients hit in normal use.
MAX_BATCH_INDICATORS = 20

# One large-print request may return this many markers. It bounds a single
# response while still covering a dense 24-hour window at a coarse threshold.
MAX_LARGE_PRINTS = 1000

# One depth request may return this many snapshots. At the one-second capture
# cadence that is about an hour of book history, which is enough for a heatmap
# panel without shipping an unbounded series.
MAX_DEPTH_SNAPSHOTS = 3600

# One liquidation request may return this many forced orders. A cascade emits
# thousands in seconds, so the page is bounded rather than unbounded.
MAX_LIQUIDATIONS = 1000

# A footprint grid is bounded like a volume profile: enough bins for detail,
# few enough that one bar's level list stays small.
MAX_FOOTPRINT_BINS = 200


@dataclass(frozen=True)
class ScreenerResult:
    """A screener snapshot over one fixed window."""

    interval: str
    sigma: float
    from_ms: int
    to_ms: int
    rows: list[screening.ScreenerRow]

@dataclass(frozen=True)
class LeaderboardResult:
    interval: str
    lookback_days: int
    direction: str
    from_ms: int
    to_ms: int
    rows: list[screening.LeaderboardRow]


@dataclass(frozen=True)
class TickerResult:
    interval: str
    window_hours: int
    from_ms: int
    to_ms: int
    rows: list[screening.TickerRow]


@dataclass(frozen=True)
class VolumeLeadersResult:
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    rows: list[screening.VolumeLeaderRow]


@dataclass(frozen=True)
class CorrelationResult:
    """Pairwise correlations and relative strength over one fixed window."""

    interval: str
    from_ms: int
    to_ms: int
    benchmark: str
    min_bars: int
    matrix: correlation.CorrelationMatrix


@dataclass(frozen=True)
class DataQualityResult:
    """The grid audit for one interval and window."""

    interval: str
    from_ms: int
    to_ms: int
    report: data_quality.QualityReport


@dataclass(frozen=True)
class DivergenceRadarResult:
    """The ranked divergence scan over every tracked symbol."""

    interval: str
    from_ms: int
    to_ms: int
    scanned: int
    bullish: int
    bearish: int
    rows: tuple[divergence.RadarHit, ...]


class QueryService:
    def __init__(self, repo: ReadRepository, tick_repo: TickRepository | None = None) -> None:
        self._repo = repo
        # The raw-tick archive backs the footprint read. It is optional so a
        # deployment without MongoDB still serves every other endpoint.
        self._tick_repo = tick_repo

    async def get_candles(
        self, tenant_id: str, symbol: str, interval: str, from_ms: int, to_ms: int
    ) -> list[Candle]:
        self._check_interval(interval)
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        return await self._repo.candles(tenant_id, symbol.upper(), interval, from_ms, to_ms)

    async def value_portfolio(
        self,
        tenant_id: str,
        holdings: list[portfolio.Holding],
        interval: str = "1m",
    ) -> portfolio.PortfolioValuation:
        """Mark manually tracked holdings to the latest candle closes.

        Symbols are normalized and de-duplicated before one batched latest-
        candle read prices every position. A holding without a candle is
        reported as missing rather than valued at zero.
        """
        self._check_interval(interval)
        normalized = self._normalized_holdings(holdings)

        symbols = list(dict.fromkeys(h.symbol for h in normalized))
        candles = await self._repo.latest_candles(tenant_id, symbols, interval)
        prices = {
            symbol: portfolio.PricePoint(
                open_time_ms=candle.open_time_ms, price=candle.close
            )
            for symbol, candle in candles.items()
        }
        return portfolio.value(normalized, prices)

    async def portfolio_risk(
        self,
        tenant_id: str,
        holdings: list[portfolio.Holding],
        interval: str = "1m",
        benchmark: str = "BTCUSDT",
        lookback: int = portfolio_risk.DEFAULT_LOOKBACK,
    ) -> portfolio_risk.PortfolioRiskReport:
        """Concentration, historical VaR, and benchmark beta for holdings.

        One latest-candle read anchors the window, then each symbol's closes
        are read once over it. The benchmark is normalized like a holding;
        a window without two aligned closes cannot support a risk estimate
        and is rejected rather than reported as zero risk.
        """
        self._check_interval(interval)
        normalized = self._normalized_holdings(holdings)
        benchmark = benchmark.strip().upper()
        if not benchmark:
            raise ValidationError("benchmark is required")
        if not portfolio_risk.MIN_LOOKBACK <= lookback <= portfolio_risk.MAX_LOOKBACK:
            raise ValidationError(
                "lookback must be between "
                f"{portfolio_risk.MIN_LOOKBACK} and {portfolio_risk.MAX_LOOKBACK}"
            )

        symbols = list(dict.fromkeys([h.symbol for h in normalized] + [benchmark]))
        latest = await self._repo.latest_candles(tenant_id, symbols, interval)
        if not latest:
            raise ValidationError("no candles for the requested symbols")
        to_ms = max(candle.open_time_ms for candle in latest.values())
        from_ms = to_ms - lookback * portfolio_risk.INTERVAL_MS[interval]
        series: dict[str, list[tuple[int, float]]] = {}
        for symbol in symbols:
            candles = await self._repo.candles(
                tenant_id, symbol, interval, from_ms, to_ms
            )
            series[symbol] = [
                (candle.open_time_ms, candle.close) for candle in candles
            ]

        report = portfolio_risk.build_portfolio_risk(
            normalized, series, benchmark=benchmark
        )
        if report.bars < 2:
            raise ValidationError("not enough aligned candles for a risk read")
        return report

    async def portfolio_stress(
        self,
        tenant_id: str,
        holdings: list[portfolio.Holding],
        interval: str = "1m",
        benchmark: str = "BTCUSDT",
        benchmark_shock_pct: float | None = None,
        shocks: dict[str, float] | None = None,
    ) -> portfolio_stress.StressReport:
        """Reprice holdings under a benchmark shock plus per-symbol overrides.

        One latest-candle read prices every holding under the caller's tenant;
        symbols without a positive close are reported as missing.
        """
        self._check_interval(interval)
        normalized = self._normalized_holdings(holdings)
        benchmark = benchmark.strip().upper()
        if not benchmark:
            raise ValidationError("benchmark is required")
        symbols = list(dict.fromkeys(h.symbol for h in normalized))
        candles = await self._repo.latest_candles(tenant_id, symbols, interval)
        if not candles:
            raise ValidationError("no candles for the requested symbols")
        prices = {
            symbol: candle.close
            for symbol, candle in candles.items()
            if candle.close > 0
        }
        return portfolio_stress.build_stress(
            normalized,
            prices,
            as_of_ms=max(candle.open_time_ms for candle in candles.values()),
            benchmark=benchmark,
            benchmark_shock_pct=benchmark_shock_pct,
            shocks=shocks,
        )

    @staticmethod
    def _normalized_holdings(
        holdings: list[portfolio.Holding],
    ) -> list[portfolio.Holding]:
        """Validate and normalize holdings the way both portfolio reads expect."""
        if not holdings:
            raise ValidationError("at least one position is required")
        if len(holdings) > portfolio.MAX_PORTFOLIO_HOLDINGS:
            raise ValidationError(
                f"at most {portfolio.MAX_PORTFOLIO_HOLDINGS} positions per request"
            )

        normalized: list[portfolio.Holding] = []
        for holding in holdings:
            symbol = holding.symbol.strip().upper()
            if not symbol:
                raise ValidationError("symbol is required")
            if len(symbol) > 32:
                raise ValidationError("symbol must be at most 32 characters")
            if holding.side not in portfolio.POSITION_SIDES:
                raise ValidationError("side must be long or short")
            if holding.quantity <= 0:
                raise ValidationError("quantity must be positive")
            if holding.average_cost < 0:
                raise ValidationError("average_cost must not be negative")
            normalized.append(
                portfolio.Holding(
                    symbol=symbol,
                    side=holding.side,
                    quantity=holding.quantity,
                    average_cost=holding.average_cost,
                )
            )
        return normalized

    async def scan_anomalies(
        self,
        tenant_id: str,
        interval: str = "1h",
        days: int = 7,
        sigma: float = anomaly.DEFAULT_SIGMA,
        benchmark: str | None = "BTCUSDT",
        symbol: str | None = None,
        to_ms: int | None = None,
    ) -> list[anomaly.AnomalyHit]:
        """Rank unusual events across every tracked symbol from one read.

        The window and sigma validation is shared with the screener, so the
        radar accepts exactly what the screener does. Large prints are only
        scanned for an explicit symbol (that read is per symbol), and the
        spread detector pairs each symbol with ``benchmark``.
        """
        window_ms = screening.checked_window(interval, days)
        sigma = screening.checked_sigma(sigma)
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]

        series = await self._repo.screener_candles(
            tenant_id, interval, start_ms, end_ms
        )

        prints: dict[str, list[LargePrint]] | None = None
        if symbol:
            clean_symbol = symbol.strip().upper()
            if not clean_symbol:
                raise ValidationError("symbol must not be empty")
            prints = {
                clean_symbol: await self._repo.large_prints(
                    tenant_id,
                    clean_symbol,
                    start_ms,
                    end_ms,
                    0.0,
                    MAX_LARGE_PRINTS,
                )
            }

        clean_benchmark = (benchmark or "").strip().upper() or None
        return anomaly.scan(
            series, sigma=sigma, benchmark=clean_benchmark, prints=prints
        )

    async def get_indicator(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        kind: str,
        period: int,
        from_ms: int,
        to_ms: int,
    ) -> list[IndicatorPoint]:
        self._check_interval(interval)
        candles = await self._repo.candles(
            tenant_id, symbol.upper(), interval, from_ms, to_ms
        )
        return indicators.compute(kind, candles, period)

    async def get_indicators(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        kinds: list[str],
        period: int,
        from_ms: int,
        to_ms: int,
    ) -> dict[str, list[IndicatorPoint]]:
        """Compute several indicators from a single candle read.

        The candle range is fetched once so a page that shows many series does
        not multiply storage reads. Unknown types are rejected before the read,
        and the single-type path keeps its own validation and response shape.
        """
        self._check_interval(interval)
        if not kinds:
            raise ValidationError("types is required")
        if len(kinds) > MAX_BATCH_INDICATORS:
            raise ValidationError(
                f"at most {MAX_BATCH_INDICATORS} indicator types per request"
            )
        for kind in kinds:
            if kind not in indicators.SUPPORTED:
                raise ValidationError(f"unsupported indicator: {kind}")
        if period <= 0:
            raise ValidationError("period must be positive")

        candles = await self._repo.candles(
            tenant_id, symbol.upper(), interval, from_ms, to_ms
        )
        return {kind: indicators.compute(kind, candles, period) for kind in kinds}

    async def screener(
        self,
        tenant_id: str,
        interval: str = "1h",
        days: int = 7,
        sigma: float = screening.DEFAULT_SIGMA,
        to_ms: int | None = None,
        symbols: list[str] | None = None,
    ) -> ScreenerResult:
        """Rank every tracked symbol from one candle read.

        Returns are measured over trailing windows rather than bar counts, so
        the same request means the same thing at every interval. ``sigma`` is
        the anomaly threshold: a symbol is flagged when its 24-hour return or
        its latest volume sits that many standard deviations away from its own
        recent distribution. When ``symbols`` is given, only those symbols are
        included.
        """
        window_ms = screening.checked_window(interval, days)
        sigma = screening.checked_sigma(sigma)
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        # Pad by one bar so the longest lookback has a base candle: a window of
        # exactly ``days`` would otherwise make a ``days``-long return null.
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]

        series = await self._repo.screener_candles(
            tenant_id, interval, start_ms, end_ms
        )
        wanted: set[str] | None = None
        if symbols is not None:
            wanted = {s.strip().upper() for s in symbols if s and s.strip()}
        rows = [
            screening.row_for(symbol, candles, interval, sigma)
            for symbol, candles in series.items()
            if candles and (wanted is None or symbol.upper() in wanted)
        ]
        return ScreenerResult(
            interval=interval,
            sigma=sigma,
            from_ms=start_ms,
            to_ms=end_ms,
            rows=screening.rank(rows),
        )

    async def leaderboard(
        self,
        tenant_id: str,
        interval: str = "1h",
        lookback_days: int = 1,
        direction: str = "both",
        limit: int = 10,
        to_ms: int | None = None,
        symbols: list[str] | None = None,
    ) -> LeaderboardResult:
        """Rank symbols by return over a bounded window."""
        window_ms = screening.checked_window(interval, lookback_days)
        if direction not in {"gainers", "losers", "both"}:
            raise ValidationError("direction must be gainers, losers, or both")
        if limit < 1 or limit > 100:
            raise ValidationError("limit must be between 1 and 100")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]
        series = await self._repo.screener_candles(tenant_id, interval, start_ms, end_ms)
        wanted: set[str] | None = None
        if symbols is not None:
            wanted = {s.strip().upper() for s in symbols if s and s.strip()}
        rows = [
            screening.leaderboard_row(symbol, candles, interval, lookback_days)
            for symbol, candles in series.items()
            if candles and (wanted is None or symbol.upper() in wanted)
        ]
        ranked = screening.rank_leaderboard(rows, direction)
        return LeaderboardResult(
            interval=interval,
            lookback_days=lookback_days,
            direction=direction,
            from_ms=start_ms,
            to_ms=end_ms,
            rows=ranked[:limit],
        )

    async def ticker(
        self,
        tenant_id: str,
        interval: str = "1m",
        window_hours: int = 24,
        limit: int = 50,
        to_ms: int | None = None,
        symbols: list[str] | None = None,
    ) -> TickerResult:
        """Compact per-symbol market snapshot over a bounded window."""
        if interval not in screening.INTERVAL_MS:
            raise ValidationError(f"unsupported interval: {interval}")
        if window_hours < 1 or window_hours > 168:
            raise ValidationError("window_hours must be between 1 and 168")
        if limit < 1 or limit > 100:
            raise ValidationError("limit must be between 1 and 100")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        window_ms = window_hours * 3_600_000
        # Pad by one bar so the window has a base candle for change %.
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]
        series = await self._repo.screener_candles(tenant_id, interval, start_ms, end_ms)
        wanted: set[str] | None = None
        if symbols is not None:
            wanted = {s.strip().upper() for s in symbols if s and s.strip()}
        rows = [
            screening.ticker_row(symbol, candles, interval, window_hours)
            for symbol, candles in series.items()
            if candles and (wanted is None or symbol.upper() in wanted)
        ]
        ranked = screening.rank_ticker(rows)
        return TickerResult(
            interval=interval,
            window_hours=window_hours,
            from_ms=start_ms,
            to_ms=end_ms,
            rows=ranked[:limit],
        )

    async def volume_leaders(
        self,
        tenant_id: str,
        interval: str = "1h",
        lookback_days: int = 1,
        limit: int = 10,
        to_ms: int | None = None,
        symbols: list[str] | None = None,
    ) -> VolumeLeadersResult:
        """Rank symbols by traded volume over a bounded window."""
        window_ms = screening.checked_window(interval, lookback_days)
        if limit < 1 or limit > 100:
            raise ValidationError("limit must be between 1 and 100")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]
        series = await self._repo.screener_candles(tenant_id, interval, start_ms, end_ms)
        wanted: set[str] | None = None
        if symbols is not None:
            wanted = {s.strip().upper() for s in symbols if s and s.strip()}
        rows = [
            screening.volume_leader_row(symbol, candles, interval, lookback_days)
            for symbol, candles in series.items()
            if candles and (wanted is None or symbol.upper() in wanted)
        ]
        ranked = screening.rank_volume_leaders(rows)
        return VolumeLeadersResult(
            interval=interval,
            lookback_days=lookback_days,
            from_ms=start_ms,
            to_ms=end_ms,
            rows=ranked[:limit],
        )

    async def correlation(
        self,
        tenant_id: str,
        interval: str = "1h",
        days: int = 7,
        benchmark: str = "BTCUSDT",
        min_bars: int = correlation.DEFAULT_MIN_BARS,
        to_ms: int | None = None,
    ) -> CorrelationResult:
        """Pairwise log-return correlation plus relative strength.

        The read is the same all-symbols candle query the screener uses, so a
        matrix costs one storage query. ``benchmark`` names the symbol excess
        returns are measured against; a benchmark with no candles leaves the
        benchmark and excess columns null rather than guessing.
        """
        window_ms = screening.checked_window(interval, days)
        try:
            min_bars = correlation.checked_min_bars(min_bars)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        normalized = benchmark.strip().upper()
        if not normalized:
            raise ValidationError("benchmark is required")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]

        series = await self._repo.screener_candles(
            tenant_id, interval, start_ms, end_ms
        )
        return CorrelationResult(
            interval=interval,
            from_ms=start_ms,
            to_ms=end_ms,
            benchmark=normalized,
            min_bars=min_bars,
            matrix=correlation.compute(series, normalized, min_bars),
        )

    async def data_quality(
        self,
        tenant_id: str,
        interval: str = "1m",
        from_ms: int | None = None,
        to_ms: int | None = None,
        symbol: str | None = None,
        min_coverage_pct: float = data_quality.MIN_COVERAGE,
        limit: int = data_quality.MAX_ROWS,
    ) -> DataQualityResult:
        """Audit the stored candle grid for every tracked or one named symbol.

        The read is bounded: without a start it covers the last seven days,
        and any explicit window is capped at the same bar limit as the
        screener, so an audit cannot materialize a tenant's whole history.
        A named symbol reads that series alone; otherwise the all-symbols
        read the screener uses backs the audit. ``min_coverage_pct`` filters
        the returned rows only; the summary always describes everything
        scanned, and ``worst`` ranks the lowest-coverage non-empty series.
        """
        self._check_interval(interval)
        if from_ms is not None and from_ms < 0:
            raise ValidationError("from_ms must not be negative")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        step_ms = screening.INTERVAL_MS[interval]
        # A week is the default lookback, but never more bars than the cap:
        # at 1m a week is 10,080 bars, so the default itself would be rejected.
        default_span = min(7 * 86_400_000, screening.MAX_BARS * step_ms)
        start_ms = (
            from_ms if from_ms is not None else max(end_ms - default_span, 0)
        )
        if start_ms > end_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if (end_ms - start_ms) // step_ms > screening.MAX_BARS:
            raise ValidationError(
                f"at most {screening.MAX_BARS} bars are allowed; "
                "narrow the window or use a coarser interval"
            )
        try:
            min_coverage_pct = data_quality.checked_min_coverage(min_coverage_pct)
            limit = data_quality.checked_limit(limit)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        if symbol is not None and symbol.strip():
            normalized = symbol.strip().upper()
            series = {
                normalized: await self._repo.candles(
                    tenant_id, normalized, interval, start_ms, end_ms
                )
            }
        else:
            wanted = await self._repo.symbols(tenant_id)
            stored = await self._repo.screener_candles(
                tenant_id, interval, start_ms, end_ms
            )
            series = {name: stored.get(name, []) for name in wanted}
        report = data_quality.build(
            series,
            step_ms,
            now_ms=end_ms,
            min_coverage_pct=min_coverage_pct,
            limit=limit,
        )
        return DataQualityResult(interval, start_ms, end_ms, report)

    async def divergence_radar(
        self,
        tenant_id: str,
        interval: str = "1h",
        days: int = 7,
        period: int = divergence.DEFAULT_PERIOD,
        left: int = divergence.DEFAULT_LEFT,
        right: int = divergence.DEFAULT_RIGHT,
        max_age_bars: int = divergence.DEFAULT_MAX_AGE_BARS,
        limit: int = 50,
        to_ms: int | None = None,
    ) -> DivergenceRadarResult:
        """Rank the newest RSI divergence of every tracked symbol.

        One all-symbols candle read backs the whole scan, so the cost does not
        grow with the watchlist. Every parameter is validated before the read,
        and only the newest hit per symbol inside ``max_age_bars`` is kept.
        """
        window_ms = screening.checked_window(interval, days)
        try:
            period = divergence.checked_period(period)
            left = divergence.checked_swing(left, "left")
            right = divergence.checked_swing(right, "right")
            max_age_bars = divergence.checked_max_age(max_age_bars)
            limit = divergence.checked_limit(limit)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        # Pad by one bar so the oldest return has a preceding candle, exactly
        # as the screener does.
        start_ms = end_ms - window_ms - screening.INTERVAL_MS[interval]

        series = await self._repo.screener_candles(
            tenant_id, interval, start_ms, end_ms
        )
        rows = divergence.radar(
            {symbol: candles for symbol, candles in series.items() if candles},
            period,
            left,
            right,
            max_age_bars,
            limit,
        )
        return DivergenceRadarResult(
            interval=interval,
            from_ms=start_ms,
            to_ms=end_ms,
            scanned=sum(1 for candles in series.values() if candles),
            bullish=sum(1 for row in rows if row.direction == "bullish"),
            bearish=sum(1 for row in rows if row.direction == "bearish"),
            rows=rows,
        )

    async def get_levels(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        lookback: int = levels.DEFAULT_LOOKBACK,
        tolerance_pct: float = levels.DEFAULT_TOLERANCE_PCT,
        max_levels: int = levels.DEFAULT_MAX_LEVELS,
        min_touches: int = levels.DEFAULT_MIN_TOUCHES,
    ) -> levels.LevelSet:
        """Swing-pivot support and resistance for one candle window.

        Every parameter is validated before the read. Levels are clustered by
        price, so a wick and a close at nearly the same price count as two
        touches of one level rather than two separate lines.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        lookback = levels.checked_lookback(lookback)
        tolerance_pct = levels.checked_tolerance(tolerance_pct)
        max_levels = levels.checked_max_levels(max_levels)
        min_touches = levels.checked_min_touches(min_touches)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return levels.build(candles, lookback, tolerance_pct, max_levels, min_touches)

    async def get_anchored_vwap(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        anchor_ms: int | None = None,
        bands: int = anchored_vwap.DEFAULT_BANDS,
    ) -> anchored_vwap.AnchoredVwapSeries:
        """Volume-weighted mean and deviation bands from one anchor bar.

        The anchor defaults to the window start; when given it must fall
        inside the window so the series always describes the candles the
        caller asked for. Band count is bounded because each band is another
        drawn line.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if anchor_ms is not None and not from_ms <= anchor_ms <= to_ms:
            raise ValidationError("anchor_ms must be inside the requested window")
        bands = anchored_vwap.checked_bands(bands)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return anchored_vwap.build(candles, anchor_ms, bands)

    async def get_risk(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> risk.RiskReport:
        """Return, dispersion, tail, and drawdown statistics for one series.

        The interval decides the annualization factor, so the same window at
        `1m` and `1d` intentionally reports different volatility and ratios.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return risk.build(candles, interval)

    async def get_patterns(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> tuple[patterns.PatternHit, ...]:
        """Classic candlestick patterns detected in one candle window.

        Every bar can contribute several hits; the tuple is ordered by bar
        time and then pattern name so the response is stable.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return patterns.detect(candles)

    async def pattern_stats(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> pattern_stats.PatternStatsReport:
        """Forward-return edge of every candlestick pattern in the window.

        Each hit is measured at fixed forward horizons from the pattern bar's
        close, direction-adjusted, so a row says whether the shape paid.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return pattern_stats.build(candles)

    async def get_seasonality(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> seasonality.SeasonalityReport:
        """Return the weekday-hour return grid and its pooled summaries.

        Each return belongs to the bar that closed it, bucketed by UTC time,
        so the grid is deterministic for a fixed window.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return seasonality.build(candles)

    async def smc_structure(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        displacement_atr: float = smc.DEFAULT_DISPLACEMENT_ATR,
    ) -> smc.StructureReport:
        """Return fair value gaps and order blocks for one window.

        ``displacement_atr`` scales how large a candle body must be, in
        average true ranges, to count as displacement.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = smc.checked_displacement(displacement_atr)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return smc.build(candles, checked)

    async def fibonacci_map(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        lookback: int = fibonacci.DEFAULT_LOOKBACK,
    ) -> fibonacci.FibMap:
        """Fibonacci ladder anchored to the newest confirmed swing pair.

        ``lookback`` is the symmetric pivot window; the newest alternating
        pivot pair defines the leg.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = fibonacci.checked_lookback(lookback)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return fibonacci.build(candles, checked)

    async def hurst_gauge(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        min_lag: int = hurst.DEFAULT_MIN_LAG,
        max_lag: int = hurst.DEFAULT_MAX_LAG,
    ) -> hurst.HurstReport:
        """Estimate whether returns persist or mean-revert by R/S analysis.

        Lags are window sizes in returns; a lag needs at least two chunks and
        the fit needs at least three usable lags, so a short window reports no
        estimate rather than a misleading one.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked_min, checked_max = hurst.checked_lags(min_lag, max_lag)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return hurst.build(candles, checked_min, checked_max)

    async def liquidity_report(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> liquidity.LiquidityReport:
        """Estimate the effective spread from bar ranges and serial covariance.

        Both estimators are inferred from OHLC only; a window with no bar
        range reports no estimate rather than a zero spread.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return liquidity.build(candles)

    async def volatility_cone(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        horizons: list[int] | None = None,
    ) -> volatility_cone.VolatilityConeReport:
        """Rank current realized volatility per horizon against its history.

        Volatility is annualized with the interval's bar count, so readings
        are comparable across intervals; the expected move is the one-sigma
        price range over each horizon.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = volatility_cone.checked_horizons(
            horizons
            if horizons is not None
            else list(volatility_cone.DEFAULT_HORIZONS)
        )
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return volatility_cone.build(candles, interval, checked)

    async def chart_transform(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        kind: str = chart_types.DEFAULT_KIND,
        brick_pct: float = chart_types.DEFAULT_BRICK_PCT,
        reversal_pct: float = chart_types.DEFAULT_REVERSAL_PCT,
    ) -> chart_types.ChartTransform:
        """Transform one candle window into Heikin-Ashi, Renko, or Kagi.

        ``brick_pct`` sizes Renko bricks and ``reversal_pct`` sizes the Kagi
        reversal, each as a percentage of the first close; both are validated
        whichever kind is requested so a typo never hides in another kind.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked_kind = chart_types.checked_kind(kind)
        checked_brick = chart_types.checked_pct(brick_pct, "brick_pct")
        checked_reversal = chart_types.checked_pct(reversal_pct, "reversal_pct")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return chart_types.build(
            candles, checked_kind, checked_brick, checked_reversal
        )

    async def cascade_events(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        wick_body_ratio: float = cascades.DEFAULT_WICK_BODY,
        wick_atr: float = cascades.DEFAULT_WICK_ATR,
        volume_mult: float = cascades.DEFAULT_VOLUME_MULT,
        follow_bars: int = cascades.DEFAULT_FOLLOW_BARS,
    ) -> cascades.CascadeReport:
        """Cluster wick-and-volume flushes into liquidation events.

        A bar is a candidate when its dominant wick is large against both its
        body and ATR on abnormal volume; same-direction candidates within a
        few bars merge. ``follow_bars`` sets the return measured after each
        cluster.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = cascades.checked_params(
            wick_body_ratio, wick_atr, volume_mult, follow_bars
        )
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return cascades.build(candles, *checked)

    async def lead_lag(
        self,
        tenant_id: str,
        symbol: str,
        symbol_b: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        max_lag: int = lead_lag.DEFAULT_MAX_LAG,
    ) -> lead_lag.LeadLagReport:
        """Cross-correlate two series' aligned returns over a lag range.

        A positive best lag means the first symbol leads the second. Only
        shared timestamps are paired; nothing is interpolated.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if not symbol_b.strip():
            raise ValidationError("symbol_b is required")
        leg = symbol.strip().upper()
        other = symbol_b.strip().upper()
        if leg == other:
            raise ValidationError("symbol_b must differ from symbol")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = lead_lag.checked_max_lag(max_lag)
        candles_a = await self._repo.candles(tenant_id, leg, interval, from_ms, to_ms)
        candles_b = await self._repo.candles(tenant_id, other, interval, from_ms, to_ms)
        return lead_lag.build(candles_a, candles_b, checked)

    async def cointegration_scan(
        self,
        tenant_id: str,
        symbol: str,
        symbol_b: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> cointegration.CointegrationReport:
        """Fit a hedge ratio between two series and test the spread.

        Both legs are read for the same tenant and aligned on candle open
        time; the ADF statistic decides whether the gap is stationary.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if not symbol_b.strip():
            raise ValidationError("symbol_b is required")
        leg = symbol.strip().upper()
        other = symbol_b.strip().upper()
        if leg == other:
            raise ValidationError("symbol_b must differ from symbol")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles_a = await self._repo.candles(tenant_id, leg, interval, from_ms, to_ms)
        candles_b = await self._repo.candles(tenant_id, other, interval, from_ms, to_ms)
        return cointegration.build(candles_a, candles_b)

    async def garch_forecast(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        horizon: int = garch.DEFAULT_HORIZON,
    ) -> garch.GarchReport:
        """Fit GARCH(1,1) to the window and forecast ``horizon`` bars.

        The fit is variance-targeted maximum likelihood, so the long-run
        volatility is the window's own sample level and the forecast says how
        fast the latest reading decays toward it.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = garch.checked_horizon(horizon)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return garch.build(candles, interval, checked)

    async def vpin_toxicity(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        buckets: int = vpin.DEFAULT_BUCKETS,
    ) -> vpin.VpinReport:
        """Score the window's equal-volume buckets by taker-buy imbalance.

        ``buckets`` sets the resolution: the window's volume is split into that
        many buckets, so the mean is comparable across windows and symbols.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = vpin.checked_buckets(buckets)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return vpin.build(candles, checked)

    async def kyle_lambda(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> kyle_lambda.KyleLambdaReport:
        """Regress bar returns on normalized signed taker flow.

        The slope is the window's price impact in basis points per average bar
        of net buying; its t-statistic and R² say how much to trust it.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return kyle_lambda.build(candles)

    async def half_life(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> half_life.HalfLifeReport:
        """Fit an Ornstein-Uhlenbeck process to the window's log closes.

        The half-life says how many bars a deviation takes to lose half its
        size; the z-score says how stretched the latest price is against the
        fitted process.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return half_life.build(candles)

    async def permutation_entropy(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> entropy.EntropyReport:
        """Measure the ordinal-pattern entropy of the window's closes.

        Low normalized entropy means the same few shapes repeat, so the next
        bar's ordering is relatively predictable; near one means the window
        behaves like noise.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return entropy.build(candles)

    async def markov_regime(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> markov_regime.MarkovReport:
        """Estimate the down/flat/up regime chain for the window.

        Persistence is the diagonal of the transition matrix, so its
        complement is how often the regime changes and 1/(1-p) is the expected
        duration.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return markov_regime.build(candles)

    async def kalman_trend(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        responsiveness: float = kalman.DEFAULT_RESPONSIVENESS,
    ) -> kalman.KalmanReport:
        """Filter closes through a local linear trend Kalman filter.

        ``responsiveness`` scales the process noise: larger values follow the
        newest price faster and widen the uncertainty bands.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked = kalman.checked_responsiveness(responsiveness)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return kalman.build(candles, checked)

    async def session_breakdown(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> sessions.SessionReport:
        """Return per-session volume, return, volatility, range, and VWAP.

        Each bar belongs to one fixed UTC window; a return belongs to the
        session of the bar that closed it.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return sessions.build(candles)

    async def mtf_alignment(
        self,
        tenant_id: str,
        symbol: str,
        intervals: list[str] | None = None,
        bars: int = 200,
        to_ms: int | None = None,
    ) -> mtf.Alignment:
        """Score several timeframes of one symbol and weight them together.

        Each interval is its own tenant-scoped candle read, bounded by
        ``bars``, so the request cost is the number of intervals rather than
        an unbounded history scan. Intervals are de-duplicated and every one
        must be a supported candle interval.
        """
        normalized = symbol.strip().upper()
        if not normalized:
            raise ValidationError("symbol is required")
        requested = list(
            dict.fromkeys(
                intervals if intervals is not None else ["5m", "1h", "1d"]
            )
        )
        if not requested:
            raise ValidationError("at least one interval is required")
        if len(requested) > len(mtf.INTERVAL_ORDER):
            raise ValidationError(
                f"at most {len(mtf.INTERVAL_ORDER)} intervals per request"
            )
        for interval in requested:
            if interval not in mtf.INTERVAL_ORDER:
                raise ValidationError(f"unsupported interval: {interval}")
        if bars < mtf.MIN_BARS or bars > mtf.MAX_BARS:
            raise ValidationError(
                f"bars must be between {mtf.MIN_BARS} and {mtf.MAX_BARS}"
            )
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")

        series: dict[str, list[Candle]] = {}
        for interval in requested:
            start_ms = end_ms - bars * screening.INTERVAL_MS[interval]
            series[interval] = await self._repo.candles(
                tenant_id, normalized, interval, start_ms, end_ms
            )
        return mtf.build(series)

    async def price_action(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int | None = None,
        to_ms: int | None = None,
        lookback: int = price_action_swings.DEFAULT_LOOKBACK,
        tolerance_pct: float = price_action_patterns.DEFAULT_TOLERANCE_PCT,
        intervals: list[str] | None = None,
        bars: int = price_action_mtf.DEFAULT_BARS,
    ) -> price_action_build.PriceActionReport:
        """Structure, patterns, trendlines, confluence, and MTF for one window.

        Every parameter is validated before the first read. The chart window
        defaults to the last ``DEFAULT_WINDOW_BARS`` bars and is capped at the
        screener's bar limit; each MTF interval is its own tenant-scoped read
        ending at the same time, so the cost is bounded by the ladder size.
        """
        self._check_interval(interval)
        normalized = symbol.strip().upper()
        if not normalized:
            raise ValidationError("symbol is required")
        if from_ms is not None and from_ms < 0:
            raise ValidationError("from_ms must not be negative")
        if to_ms is not None and to_ms < 0:
            raise ValidationError("to_ms must not be negative")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        step_ms = screening.INTERVAL_MS[interval]
        start_ms = (
            from_ms
            if from_ms is not None
            else max(end_ms - price_action_build.DEFAULT_WINDOW_BARS * step_ms, 0)
        )
        if start_ms > end_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if (end_ms - start_ms) // step_ms > screening.MAX_BARS:
            raise ValidationError(
                f"at most {screening.MAX_BARS} bars are allowed; "
                "narrow the window or use a coarser interval"
            )
        checked_lookback = price_action_swings.checked_lookback(lookback)
        checked_tolerance = price_action_patterns.checked_tolerance(tolerance_pct)
        requested = price_action_mtf.checked_intervals(
            intervals if intervals is not None else list(price_action_mtf.DEFAULT_INTERVALS)
        )
        checked_bars = price_action_mtf.checked_bars(bars)

        candles = await self._repo.candles(
            tenant_id, normalized, interval, start_ms, end_ms
        )
        series: dict[str, list[Candle]] = {}
        for name in requested:
            span = checked_bars * screening.INTERVAL_MS[name]
            series[name] = await self._repo.candles(
                tenant_id, normalized, name, end_ms - span, end_ms
            )
        report = price_action_build.assemble(
            candles, series, checked_lookback, checked_tolerance
        )
        return replace(report, from_ms=start_ms, to_ms=end_ms)
    async def regime_timeline(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int | None = None,
        to_ms: int | None = None,
        window: int = regime.DEFAULT_WINDOW,
        efficiency: float = regime.DEFAULT_EFFICIENCY,
    ) -> regime.RegimeReport:
        """Classify each bar as trend, range, or high volatility.

        The window and efficiency threshold are validated before the read, and
        the report merges runs of the same label into segments so a caller can
        show a timeline rather than a per-bar strip. The read is bounded like
        the data-quality audit: a week by default (capped at the screener's
        bar limit) and never more than that limit for an explicit range.
        """
        self._check_interval(interval)
        normalized = symbol.strip().upper()
        if not normalized:
            raise ValidationError("symbol is required")
        if from_ms is not None and from_ms < 0:
            raise ValidationError("from_ms must not be negative")
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        step_ms = screening.INTERVAL_MS[interval]
        default_span = min(7 * 86_400_000, screening.MAX_BARS * step_ms)
        start_ms = from_ms if from_ms is not None else max(end_ms - default_span, 0)
        if start_ms > end_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if (end_ms - start_ms) // step_ms > screening.MAX_BARS:
            raise ValidationError(
                f"at most {screening.MAX_BARS} bars are allowed; "
                "narrow the window or use a coarser interval"
            )
        try:
            window = regime.checked_window(window)
            efficiency = regime.checked_efficiency(efficiency)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        candles = await self._repo.candles(
            tenant_id, normalized, interval, start_ms, end_ms
        )
        report = regime.build(candles, window, efficiency)
        return replace(report, from_ms=start_ms, to_ms=end_ms)

    async def get_large_prints(
        self,
        tenant_id: str,
        symbol: str,
        from_ms: int,
        to_ms: int,
        min_notional: float = 0.0,
        limit: int = 500,
    ) -> list[LargePrint]:
        """Individual prints above the ingest threshold, oldest first.

        ``min_notional`` narrows the response without changing what ingest
        stored, so a client can raise the threshold without a reprocess.
        """
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if min_notional < 0:
            raise ValidationError("min_notional must not be negative")
        if limit < 1 or limit > MAX_LARGE_PRINTS:
            raise ValidationError(f"limit must be between 1 and {MAX_LARGE_PRINTS}")
        if not symbol.strip():
            raise ValidationError("symbol is required")
        return await self._repo.large_prints(
            tenant_id, symbol.strip().upper(), from_ms, to_ms, min_notional, limit
        )

    async def book_imbalance(
        self, tenant_id: str, symbol: str, limit: int = 60
    ) -> book_imbalance.BookImbalanceReport:
        """Summarize resting liquidity pressure from the newest depth snapshots.

        ``limit`` bounds how many stored books are read; the report skips
        crossed or empty snapshots and says how many it dropped.
        """
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if limit < 1 or limit > MAX_DEPTH_SNAPSHOTS:
            raise ValidationError(f"limit must be between 1 and {MAX_DEPTH_SNAPSHOTS}")
        snapshots = await self._repo.depth(
            tenant_id, symbol.strip().upper(), limit
        )
        return book_imbalance.build(snapshots)

    async def get_depth(
        self, tenant_id: str, symbol: str, limit: int = 60
    ) -> list[DepthSnapshot]:
        """The newest order-book snapshots for one symbol, oldest first.

        Each snapshot is a complete top-N book, so the series reads as a
        liquidity heatmap when plotted over time. ``limit`` is capped because
        every snapshot carries every level.
        """
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if limit < 1 or limit > MAX_DEPTH_SNAPSHOTS:
            raise ValidationError(
                f"limit must be between 1 and {MAX_DEPTH_SNAPSHOTS}"
            )
        return await self._repo.depth(tenant_id, symbol.strip().upper(), limit)

    async def get_liquidations(
        self, tenant_id: str, symbol: str, limit: int = 60
    ) -> list[Liquidation]:
        """The newest forced orders for one symbol, oldest first.

        Liquidation rows are exchange-level market data (the same force order
        is visible to every tenant), but the read stays tenant-scoped like the
        rest of the market-data surface. ``limit`` is capped because a cascade
        can produce thousands of rows in seconds.
        """
        normalized = symbol.strip().upper()
        if not normalized:
            raise ValidationError("symbol is required")
        if limit < 1 or limit > MAX_LIQUIDATIONS:
            raise ValidationError(f"limit must be between 1 and {MAX_LIQUIDATIONS}")
        return await self._repo.liquidations(tenant_id, normalized, limit)

    async def liquidation_heatmap(
        self,
        tenant_id: str,
        symbol: str,
        limit: int = MAX_LIQUIDATIONS,
        price_buckets: int = liquidation_heatmap.DEFAULT_PRICE_BUCKETS,
        time_buckets: int = liquidation_heatmap.DEFAULT_TIME_BUCKETS,
    ) -> liquidation_heatmap.LiquidationHeatmap:
        """Forced orders folded into a price × time notional grid.

        The grid summarizes the same tenant-scoped rows the tape reads; the
        bucketing itself is pure and lives in ``liquidation_heatmap``.
        """
        for name, value in (
            ("price_buckets", price_buckets),
            ("time_buckets", time_buckets),
        ):
            if not 1 <= value <= liquidation_heatmap.MAX_HEATMAP_BUCKETS:
                raise ValidationError(
                    f"{name} must be between 1 and "
                    f"{liquidation_heatmap.MAX_HEATMAP_BUCKETS}"
                )
        rows = await self.get_liquidations(tenant_id, symbol, limit)
        return liquidation_heatmap.aggregate(
            rows, price_buckets=price_buckets, time_buckets=time_buckets
        )

    async def get_footprint(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        bins: int = 48,
        min_delta_ratio: float = 0.6,
    ) -> footprint.FootprintReport:
        """Per-price-bucket footprint for one window.

        Candle totals come from ClickHouse; the price distribution inside each
        bar comes from the archived raw ticks, so this needs the tick archive to
        be configured.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if bins < 10 or bins > MAX_FOOTPRINT_BINS:
            raise ValidationError(f"bins must be between 10 and {MAX_FOOTPRINT_BINS}")
        if not 0.0 <= min_delta_ratio <= 1.0:
            raise ValidationError("min_delta_ratio must be between 0 and 1")
        if self._tick_repo is None:
            raise UnavailableError("raw tick archive is not configured")

        normalized = symbol.strip().upper()
        candles = await self._repo.candles(tenant_id, normalized, interval, from_ms, to_ms)
        ticks = await self._tick_repo.raw_ticks(tenant_id, normalized, from_ms, to_ms)
        return footprint.compute(
            candles,
            ticks,
            symbol=normalized,
            interval=interval,
            bins=bins,
            min_delta_ratio=min_delta_ratio,
        )

    async def replay(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        speed: int = 60,
        trigger_ms: list[int] | None = None,
    ) -> list[replay.ReplayEvent]:
        """Plan a paced replay of candles, large prints, and trigger markers
        over one window.

        The route streams the returned timeline; this method only reads and
        orders it, so the pacing rules stay testable without a server.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        try:
            replay.checked_speed(speed)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        normalized = symbol.strip().upper()
        candles = await self._repo.candles(
            tenant_id, normalized, interval, from_ms, to_ms
        )
        prints = await self._repo.large_prints(
            tenant_id, normalized, from_ms, to_ms, 0.0, MAX_LARGE_PRINTS
        )
        if len(candles) + len(prints) > replay.MAX_REPLAY_EVENTS:
            raise ValidationError(
                "range has too many events for one replay; narrow the window"
            )
        try:
            return replay.plan(candles, prints, speed, trigger_ms)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    async def order_flow(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        lookback: int = orderflow.DEFAULT_LOOKBACK,
    ) -> orderflow.OrderFlowSummary:
        """Per-bar taker delta, cumulative delta, and momentum divergences.

        The candle store already holds the taker split, so this is one read
        folded through the pure order-flow module -- the same numbers the
        frontend panel and any future rule evaluation should share.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        if lookback < 1 or lookback > 100:
            raise ValidationError("lookback must be between 1 and 100")
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return orderflow.compute(candles, lookback)

    async def volume_profile(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        bins: int = volume_profile.DEFAULT_BINS,
        value_area: float = volume_profile.DEFAULT_VALUE_AREA,
    ) -> volume_profile.VolumeProfile:
        """Where volume concentrated across price for one candle window.

        The candle read is the same tenant-scoped series the chart uses, so the
        profile reconciles with what the user sees. ``bins`` and ``value_area``
        are validated before the read to keep a malformed request off storage.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        bins = volume_profile.checked_bins(bins)
        value_area = volume_profile.checked_value_area(value_area)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return volume_profile.build(candles, bins, value_area)

    async def monte_carlo(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        from_ms: int,
        to_ms: int,
        horizon: int = monte_carlo.DEFAULT_HORIZON,
        paths: int = monte_carlo.DEFAULT_PATHS,
        seed: int = monte_carlo.DEFAULT_SEED,
    ) -> monte_carlo.Projection:
        """Bootstrap a forward price cone from the window's own returns.

        The same seed reproduces the same cone; a history too short to
        resample returns an empty projection.
        """
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        checked_horizon = monte_carlo.checked_horizon(horizon)
        checked_paths = monte_carlo.checked_paths(paths)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, to_ms
        )
        return monte_carlo.build(candles, checked_horizon, checked_paths, seed)

    async def compare(
        self,
        tenant_id: str,
        symbols: list[str],
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> list[compare.CompareSeries]:
        """Percent-normalized close series for several symbols over one window."""
        self._check_interval(interval)
        if not symbols:
            raise ValidationError("symbols is required")
        cleaned: list[str] = []
        seen: set[str] = set()
        for s in symbols:
            sym = s.strip().upper()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            cleaned.append(sym)
        if len(cleaned) < 2:
            raise ValidationError("at least two symbols are required")
        if len(cleaned) > compare.MAX_SYMBOLS:
            raise ValidationError(f"at most {compare.MAX_SYMBOLS} symbols are allowed")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")

        out: list[compare.CompareSeries] = []
        for sym in cleaned:
            candles = await self._repo.candles(tenant_id, sym, interval, from_ms, to_ms)
            out.append(compare.normalize(sym, candles))
        return out

    async def basis(
        self,
        tenant_id: str,
        symbol_a: str,
        symbol_b: str,
        interval: str,
        from_ms: int,
        to_ms: int,
    ) -> basis.BasisResult:
        """Aligned basis (bps) and ratio series between two symbols."""
        self._check_interval(interval)
        a = symbol_a.strip().upper()
        b = symbol_b.strip().upper()
        if not a or not b:
            raise ValidationError("symbol_a and symbol_b are required")
        if a == b:
            raise ValidationError("symbol_a and symbol_b must be different")
        if from_ms < 0 or to_ms < 0:
            raise ValidationError("from_ms and to_ms must not be negative")
        if from_ms > to_ms:
            raise ValidationError("from_ms must not be after to_ms")
        candles_a = await self._repo.candles(tenant_id, a, interval, from_ms, to_ms)
        candles_b = await self._repo.candles(tenant_id, b, interval, from_ms, to_ms)
        return basis.compute(a, candles_a, b, candles_b)

    async def momentum_rotation(
        self,
        tenant_id: str,
        symbols: list[str] | None = None,
        interval: str = "1h",
        to_ms: int | None = None,
    ) -> momentum.MomentumReport:
        """Rank tracked (or explicitly named) symbols by multi-horizon momentum.

        Every symbol's read shares the same tenant and window, and the symbol
        set is bounded so one call cannot fan out unbounded ClickHouse queries.
        """
        self._check_interval(interval)
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        raw = await self._repo.symbols(tenant_id) if symbols is None else symbols
        normalized = list(
            dict.fromkeys(s.strip().upper() for s in raw if s.strip())
        )
        if len(normalized) > momentum.MAX_SYMBOLS:
            raise ValidationError(f"at most {momentum.MAX_SYMBOLS} symbols are supported")
        from_ms = momentum.bounded_from_ms(end_ms, interval)
        candles_by_symbol: dict[str, list[Candle]] = {}
        for symbol in normalized:
            candles_by_symbol[symbol] = await self._repo.candles(
                tenant_id, symbol, interval, from_ms, end_ms
            )
        return momentum.MomentumReport(
            interval=interval,
            from_ms=from_ms,
            to_ms=end_ms,
            rows=momentum.build(normalized, candles_by_symbol, interval),
        )

    async def breakouts(
        self,
        tenant_id: str,
        symbols: list[str] | None = None,
        interval: str = "1h",
        lookback: int = breakouts.DEFAULT_LOOKBACK,
        to_ms: int | None = None,
    ) -> breakouts.BreakoutReport:
        """Rank symbols by N-bar high/low breakout magnitude."""
        self._check_interval(interval)
        if not isinstance(lookback, int) or isinstance(lookback, bool):
            raise ValidationError("lookback must be an integer")
        if lookback < breakouts.MIN_LOOKBACK or lookback > breakouts.MAX_LOOKBACK:
            raise ValidationError(
                f"lookback must be between {breakouts.MIN_LOOKBACK} and {breakouts.MAX_LOOKBACK}"
            )
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        raw = await self._repo.symbols(tenant_id) if symbols is None else symbols
        normalized = list(dict.fromkeys(s.strip().upper() for s in raw if s.strip()))
        if len(normalized) > breakouts.MAX_SYMBOLS:
            raise ValidationError(f"at most {breakouts.MAX_SYMBOLS} symbols are supported")
        from_ms = breakouts.bounded_from_ms(end_ms, interval, lookback)
        candles_by_symbol: dict[str, list[Candle]] = {}
        for symbol in normalized:
            candles_by_symbol[symbol] = await self._repo.candles(
                tenant_id, symbol, interval, from_ms, end_ms
            )
        return breakouts.BreakoutReport(
            interval=interval,
            lookback=lookback,
            from_ms=from_ms,
            to_ms=end_ms,
            rows=breakouts.build(normalized, candles_by_symbol, lookback),
        )

    async def market_breadth(
        self,
        tenant_id: str,
        symbols: list[str] | None = None,
        interval: str = "1h",
        lookback_days: int = market_breadth.DEFAULT_LOOKBACK_DAYS,
        to_ms: int | None = None,
    ) -> market_breadth.MarketBreadth:
        """Summarize advancers/decliners and average return for a symbol set."""
        self._check_interval(interval)
        if not isinstance(lookback_days, int) or isinstance(lookback_days, bool):
            raise ValidationError("lookback_days must be an integer")
        if lookback_days < 1 or lookback_days > market_breadth.MAX_LOOKBACK_DAYS:
            raise ValidationError(
                f"lookback_days must be between 1 and {market_breadth.MAX_LOOKBACK_DAYS}"
            )
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")
        raw = await self._repo.symbols(tenant_id) if symbols is None else symbols
        normalized = list(dict.fromkeys(s.strip().upper() for s in raw if s.strip()))
        if len(normalized) > market_breadth.MAX_SYMBOLS:
            raise ValidationError(f"at most {market_breadth.MAX_SYMBOLS} symbols are supported")
        from_ms = market_breadth.bounded_from_ms(end_ms, interval, lookback_days)
        candles_by_symbol: dict[str, list[Candle]] = {}
        for symbol in normalized:
            candles_by_symbol[symbol] = await self._repo.candles(
                tenant_id, symbol, interval, from_ms, end_ms
            )
        return market_breadth.build(normalized, candles_by_symbol, interval, lookback_days, from_ms, end_ms)

    async def market_sentiment(
        self,
        tenant_id: str,
        interval: str = "1h",
        lookback_days: int = sentiment.DEFAULT_LOOKBACK_DAYS,
        symbols: list[str] | None = None,
        history_bars: int = sentiment.DEFAULT_HISTORY_BARS,
        to_ms: int | None = None,
    ) -> sentiment.SentimentReport:
        """Composite Fear/Greed-style sentiment across a bounded symbol set."""
        self._check_interval(interval)
        if not isinstance(lookback_days, int) or isinstance(lookback_days, bool):
            raise ValidationError("lookback_days must be an integer")
        if lookback_days < sentiment.MIN_LOOKBACK_DAYS or lookback_days > sentiment.MAX_LOOKBACK_DAYS:
            raise ValidationError(
                f"lookback_days must be between {sentiment.MIN_LOOKBACK_DAYS} and {sentiment.MAX_LOOKBACK_DAYS}"
            )
        if not isinstance(history_bars, int) or isinstance(history_bars, bool):
            raise ValidationError("history_bars must be an integer")
        if history_bars < sentiment.MIN_HISTORY_BARS or history_bars > sentiment.MAX_HISTORY_BARS:
            raise ValidationError(
                f"history_bars must be between {sentiment.MIN_HISTORY_BARS} and {sentiment.MAX_HISTORY_BARS}"
            )
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")

        raw = await self._repo.symbols(tenant_id) if symbols is None else symbols
        normalized = list(dict.fromkeys(s.strip().upper() for s in raw if s.strip()))
        if len(normalized) > sentiment.MAX_SYMBOLS:
            raise ValidationError(f"at most {sentiment.MAX_SYMBOLS} symbols are supported")

        interval_ms = screening.INTERVAL_MS[interval]
        # Pad one bar so the window return has a base candle for the full span.
        start_ms = end_ms - lookback_days * 86_400_000 - interval_ms
        series_all = await self._repo.screener_candles(tenant_id, interval, start_ms, end_ms)
        series = {symbol: series_all.get(symbol, []) for symbol in normalized}
        return sentiment.build_report(
            series,
            interval=interval,
            lookback_days=lookback_days,
            from_ms=start_ms,
            to_ms=end_ms,
            history_bars=history_bars,
        )

    async def dca_simulator(
        self,
        tenant_id: str,
        *,
        symbol: str,
        interval: str = "1h",
        lookback_days: int = 30,
        investment_usd: float,
        every_bars: int = dca.DEFAULT_EVERY_BARS,
        fee_bps: float = 0.0,
        max_contributions: int = dca.DEFAULT_CONTRIBUTIONS,
        to_ms: int | None = None,
    ) -> dca.DcaResult:
        """Compare periodic DCA investing with an equal lump sum."""
        self._check_interval(interval)
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol:
            raise ValidationError("symbol is required")
        if not isinstance(lookback_days, int) or isinstance(lookback_days, bool):
            raise ValidationError("lookback_days must be an integer")
        if lookback_days < 1 or lookback_days > dca.MAX_LOOKBACK_DAYS:
            raise ValidationError(
                f"lookback_days must be between 1 and {dca.MAX_LOOKBACK_DAYS}"
            )
        end_ms = to_ms if to_ms is not None else int(time.time() * 1000)
        if end_ms < 0:
            raise ValidationError("to_ms must not be negative")

        interval_ms = screening.INTERVAL_MS[interval]
        estimated_bars = lookback_days * 86_400_000 // interval_ms + 1
        if estimated_bars > dca.MAX_BARS:
            raise ValidationError(
                f"the {lookback_days}-day {interval} window needs about {estimated_bars} bars; "
                f"at most {dca.MAX_BARS} are supported, so use a coarser interval or shorter window"
            )
        start_ms = end_ms - lookback_days * 86_400_000 - interval_ms
        candles = await self._repo.candles(
            tenant_id, normalized_symbol, interval, start_ms, end_ms
        )
        return dca.simulate(
            candles,
            symbol=normalized_symbol,
            interval=interval,
            investment_usd=investment_usd,
            every_bars=every_bars,
            fee_bps=fee_bps,
            max_contributions=max_contributions,
        )

    async def position_sizing(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        equity: float,
        risk_pct: float = position_sizing.DEFAULT_RISK_PCT,
        atr_period: int = position_sizing.DEFAULT_ATR_PERIOD,
        atr_multiple: float = position_sizing.DEFAULT_ATR_MULTIPLE,
        stop_pct: float | None = None,
        max_notional_pct: float | None = None,
        side: str = "long",
    ) -> position_sizing.SizingResult:
        """Size a paper position from stored candle volatility and a risk budget."""
        self._check_interval(interval)
        if not symbol.strip():
            raise ValidationError("symbol is required")
        end_ms = int(time.time() * 1000)
        step = momentum.INTERVAL_MS[interval]
        from_ms = max(0, end_ms - position_sizing.MAX_LOOKBACK_BARS * step)
        candles = await self._repo.candles(
            tenant_id, symbol.strip().upper(), interval, from_ms, end_ms
        )
        return position_sizing.size(
            symbol.strip().upper(),
            candles,
            interval,
            equity,
            risk_pct,
            atr_period,
            atr_multiple,
            stop_pct,
            max_notional_pct,
            side,
        )

    async def list_symbols(self, tenant_id: str) -> list[str]:
        return await self._repo.symbols(tenant_id)

    async def search_symbols(
        self, tenant_id: str, query: str, limit: int
    ) -> list[SymbolSummary]:
        if limit < 1 or limit > 200:
            raise ValidationError("limit must be between 1 and 200")
        if len(query) > 100:
            raise ValidationError("query must be at most 100 characters")
        normalized = query.strip().upper()
        return await self._repo.search_symbols(tenant_id, normalized, limit)

    @staticmethod
    def _check_interval(interval: str) -> None:
        if interval not in _INTERVALS:
            raise ValidationError(f"unsupported interval: {interval}")
