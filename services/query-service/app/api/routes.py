"""Query API routes.

Routes translate the request into a call on the read service and shape the
result for the wire. Query parameter validation errors map to 422.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

import httpx
from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from app.api.deps import require_tenant
from app.api.schemas import (
    AnchoredVwapOut,
    AnchoredVwapPointOut,
    AnomalyOut,
    AssetSearchOut,
    BasisOut,
    BasisPointOut,
    BasisSummaryOut,
    BookImbalanceOut,
    BreadthMoverOut,
    BreakoutReportOut,
    BreakoutRowOut,
    CandleOut,
    CandlePatternOut,
    CascadeEventOut,
    CascadesOut,
    ChartTypesOut,
    CointegrationOut,
    CompareOut,
    ComparePointOut,
    CompareSeriesOut,
    ConeRowOut,
    CorrelationOut,
    CorrelationPairOut,
    DataQualityOut,
    DataQualityRowOut,
    DcaBuyOut,
    DcaCurvePointOut,
    DcaLumpSumOut,
    DcaSimulatorIn,
    DcaSimulatorOut,
    DepthLevelOut,
    DepthOut,
    DepthSnapshotOut,
    DivergenceRadarOut,
    DivergenceRowOut,
    DrawdownEpisodeOut,
    EntropyOut,
    FairValueGapOut,
    FibLegOut,
    FibLevelOut,
    FibonacciOut,
    FootprintBarOut,
    FootprintLevelOut,
    FootprintOut,
    GarchOut,
    HalfLifeOut,
    HalfLifePointOut,
    HurstOut,
    HurstPointOut,
    ImbalancePointOut,
    ImpactPointOut,
    IndicatorBatchOut,
    IndicatorPointOut,
    KalmanOut,
    KalmanPointOut,
    KyleLambdaOut,
    LagCorrelationOut,
    LargePrintListOut,
    LargePrintOut,
    LeaderboardOut,
    LeaderboardRowOut,
    LeadLagOut,
    LevelOut,
    LevelsOut,
    LiquidationHeatmapCellOut,
    LiquidationHeatmapOut,
    LiquidationOut,
    LiquidationsOut,
    LiquidityOut,
    MarketBreadthOut,
    MarketPairSearchOut,
    MarkovRegimeOut,
    MomentumRotationOut,
    MomentumRowOut,
    MonteCarloOut,
    MonteCarloStepOut,
    MonteCarloTerrminalOut,
    MtfAlignmentOut,
    MtfConsensusOut,
    MtfIntervalOut,
    OrderBlockOut,
    OrderFlowOut,
    OrderFlowRowOut,
    PaChartPatternOut,
    PaConfluenceOut,
    PaMtfConsensusOut,
    PaMtfIntervalOut,
    PaMtfOut,
    PaPatternPointOut,
    PaStructureEventOut,
    PaStructureOut,
    PaSwingOut,
    PaTrendlineOut,
    PatternEdgeOut,
    PatternHorizonOut,
    PatternShareOut,
    PatternsOut,
    PatternStatsOut,
    PortfolioDriftIn,
    PortfolioDriftOut,
    PortfolioDriftRowOut,
    PortfolioPositionValuationOut,
    PortfolioRiskOut,
    PortfolioRiskRequest,
    PortfolioStressOut,
    PortfolioStressRequest,
    PortfolioValuationOut,
    PortfolioValuationRequest,
    PositionSizingIn,
    PositionSizingOut,
    PriceActionOut,
    RebalanceIn,
    RebalanceOut,
    RebalanceRowOut,
    RegimeCountOut,
    RegimeOut,
    RegimeSegmentOut,
    RegimeStateOut,
    RelativeStrengthOut,
    RiskOut,
    ScreenerOut,
    ScreenerRowOut,
    SeasonalityOut,
    SeasonBucketOut,
    SeasonCellOut,
    SentimentComponentOut,
    SentimentOut,
    SentimentPointOut,
    SentimentSymbolRowOut,
    SessionsOut,
    SessionStatsOut,
    SizingTargetOut,
    SmcOut,
    SpreadPointOut,
    StressPositionOut,
    SymbolSearchOut,
    SymbolsOut,
    SymbolSummaryOut,
    TickerOut,
    TickerRowOut,
    TransformedBarOut,
    VolatilityConeOut,
    VolumeBinOut,
    VolumeLeaderRowOut,
    VolumeLeadersOut,
    VolumeProfileOut,
    VpinBucketOut,
    VpinOut,
)
from app.domain import (
    anchored_vwap,
    anomaly,
    cascades,
    chart_types,
    correlation,
    data_quality,
    divergence,
    fibonacci,
    garch,
    hurst,
    kalman,
    lead_lag,
    levels,
    monte_carlo,
    mtf,
    portfolio,
    regime,
    screening,
    sessions,
    smc,
    volatility_cone,
    volume_profile,
    vpin,
)
from app.domain.models import Candle, LargePrint
from app.domain.price_action import chart_patterns as price_action_patterns
from app.domain.price_action import mtf as price_action_mtf
from app.domain.price_action import swings as price_action_swings
from app.domain.price_action.models import (
    ChartPattern,
    ConfluenceFactor,
    PatternPoint,
    Trendline,
)
from app.domain.service import QueryService
from app.infra.asset_search import search_assets, search_market_pairs

router = APIRouter(prefix="/v1")

# Query parameters shared by several routes; the defaults stay at the call site.
IntervalParam = Annotated[str, Query()]
FromMsParam = Annotated[int, Query()]
ToMsParam = Annotated[int, Query()]
PeriodParam = Annotated[int, Query(ge=1)]


def _service(request: Request) -> QueryService:
    return request.app.state.query_service


@router.get("/candles", response_model=list[CandleOut])
async def get_candles(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> list[CandleOut]:
    candles = await _service(request).get_candles(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return [
        CandleOut(
            open_time_ms=c.open_time_ms,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
            buy_volume=c.buy_volume,
        )
        for c in candles
    ]


@router.get("/indicators", response_model=list[IndicatorPointOut])
async def get_indicator(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    kind: str = Query(alias="type"),
    interval: IntervalParam = "1m",
    period: PeriodParam = 14,
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> list[IndicatorPointOut]:
    points = await _service(request).get_indicator(
        tenant.id, symbol, interval, kind, period, from_ms, to_ms
    )
    return [IndicatorPointOut(time_ms=p.time_ms, value=p.value) for p in points]


@router.get("/indicators/batch", response_model=IndicatorBatchOut)
async def get_indicators(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    types: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    period: PeriodParam = 14,
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> IndicatorBatchOut:
    """Compute several indicator series from one candle read.

    ``types`` is a comma-separated list. Unknown types and oversized lists are
    rejected with 422 before any candles are fetched.
    """
    kinds = [kind.strip() for kind in types.split(",") if kind.strip()]
    series = await _service(request).get_indicators(
        tenant.id, symbol, interval, kinds, period, from_ms, to_ms
    )
    return IndicatorBatchOut(
        series={
            kind: [IndicatorPointOut(time_ms=p.time_ms, value=p.value) for p in points]
            for kind, points in series.items()
        }
    )


def _parse_symbols(symbols: str | None) -> list[str] | None:
    if symbols is None:
        return None
    parts = [p.strip().upper() for p in symbols.split(",") if p.strip()]
    if not parts:
        return None
    if len(parts) > 100:
        raise HTTPException(status_code=422, detail="symbols must contain at most 100 entries")
    return parts


@router.get("/screener", response_model=ScreenerOut)
async def get_screener(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=screening.MAX_DAYS),
    sigma: float = Query(default=screening.DEFAULT_SIGMA),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
) -> ScreenerOut:
    """Rank every tracked symbol from one tenant-scoped candle read.

    ``sigma`` is the anomaly threshold in standard deviations against each
    symbol's own recent distribution. When ``symbols`` is given, only those
    symbols are returned.
    """
    result = await _service(request).screener(tenant.id, interval, days, sigma, symbols=_parse_symbols(symbols))
    return ScreenerOut(
        interval=result.interval,
        sigma=result.sigma,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            ScreenerRowOut(
                symbol=row.symbol,
                close=row.close,
                return_1h_pct=row.return_1h_pct,
                return_24h_pct=row.return_24h_pct,
                return_7d_pct=row.return_7d_pct,
                rsi=row.rsi,
                atr_pct=row.atr_pct,
                volume_zscore=row.volume_zscore,
                return_24h_zscore=row.return_24h_zscore,
                anomalies=list(row.anomalies),
                sparkline=list(row.sparkline),
            )
            for row in result.rows
        ],
    )


@router.get("/leaderboard", response_model=LeaderboardOut)
async def get_leaderboard(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    lookback_days: int = Query(default=1, ge=1, le=screening.MAX_DAYS),
    direction: str = Query(default="both"),
    limit: int = Query(default=10, ge=1, le=100),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
) -> LeaderboardOut:
    """Rank symbols by return over a bounded window."""
    result = await _service(request).leaderboard(
        tenant.id, interval, lookback_days, direction, limit, symbols=_parse_symbols(symbols)
    )
    return LeaderboardOut(
        interval=result.interval,
        lookback_days=result.lookback_days,
        direction=result.direction,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            LeaderboardRowOut(
                symbol=row.symbol,
                close=row.close,
                return_pct=row.return_pct,
                volume=row.volume,
            )
            for row in result.rows
        ],
    )


@router.get("/ticker", response_model=TickerOut)
async def get_ticker(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1m",
    window_hours: int = Query(default=24, ge=1, le=168),
    limit: int = Query(default=50, ge=1, le=100),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
) -> TickerOut:
    """Compact per-symbol market snapshot over a bounded window."""
    result = await _service(request).ticker(
        tenant.id, interval, window_hours, limit, symbols=_parse_symbols(symbols)
    )
    return TickerOut(
        interval=result.interval,
        window_hours=result.window_hours,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            TickerRowOut(
                symbol=row.symbol,
                last=row.last,
                change_pct=row.change_pct,
                high=row.high,
                low=row.low,
                volume=row.volume,
                buy_volume=row.buy_volume,
            )
            for row in result.rows
        ],
    )


@router.get("/volume-leaders", response_model=VolumeLeadersOut)
async def get_volume_leaders(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    lookback_days: int = Query(default=1, ge=1, le=screening.MAX_DAYS),
    limit: int = Query(default=10, ge=1, le=100),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
) -> VolumeLeadersOut:
    """Rank symbols by traded volume over a bounded window."""
    result = await _service(request).volume_leaders(
        tenant.id, interval, lookback_days, limit, symbols=_parse_symbols(symbols)
    )
    return VolumeLeadersOut(
        interval=result.interval,
        lookback_days=result.lookback_days,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            VolumeLeaderRowOut(
                symbol=row.symbol,
                close=row.close,
                volume=row.volume,
                buy_volume=row.buy_volume,
                change_pct=row.change_pct,
            )
            for row in result.rows
        ],
    )


@router.get("/sentiment", response_model=SentimentOut)
async def get_market_sentiment(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    lookback_days: int = Query(default=7, ge=1, le=30),
    history_bars: int = Query(default=24, ge=0, le=120),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
    to_ms: int | None = Query(default=None),
) -> SentimentOut:
    """Composite Fear/Greed-style sentiment across a bounded symbol set."""
    names = _parse_symbols(symbols) if symbols is not None else None
    result = await _service(request).market_sentiment(
        tenant.id,
        interval=interval,
        lookback_days=lookback_days,
        symbols=names,
        history_bars=history_bars,
        to_ms=to_ms,
    )
    return SentimentOut(
        interval=result.interval,
        lookback_days=result.lookback_days,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        available=result.available,
        score=result.score,
        label=result.label,
        components=[
            SentimentComponentOut(
                key=component.key,
                label=component.label,
                score=component.score,
                weight=component.weight,
                value=component.value,
            )
            for component in result.components
        ],
        history=[
            SentimentPointOut(ts_ms=point.ts_ms, score=point.score, label=point.label)
            for point in result.history
        ],
        symbols_evaluated=result.symbols_evaluated,
        rows=[
            SentimentSymbolRowOut(
                symbol=row.symbol,
                close=row.close,
                return_pct=row.return_pct,
                volatility_pct=row.volatility_pct,
                buy_ratio=row.buy_ratio,
            )
            for row in result.rows
        ],
    )


@router.get("/screener/export")
async def export_screener(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=screening.MAX_DAYS),
    sigma: float = Query(default=screening.DEFAULT_SIGMA),
    symbols: str | None = Query(default=None, description="Comma-separated symbols to include"),
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download the screener snapshot as CSV or JSON."""
    result = await _service(request).screener(tenant.id, interval, days, sigma, symbols=_parse_symbols(symbols))
    rows = [
        {
            "symbol": row.symbol,
            "close": row.close,
            "return_1h_pct": row.return_1h_pct,
            "return_24h_pct": row.return_24h_pct,
            "return_7d_pct": row.return_7d_pct,
            "rsi": row.rsi,
            "atr_pct": row.atr_pct,
            "volume_zscore": row.volume_zscore,
            "return_24h_zscore": row.return_24h_zscore,
            "anomalies": "|".join(row.anomalies),
        }
        for row in result.rows
    ]
    if fmt == "json":
        payload = {
            "interval": result.interval,
            "sigma": result.sigma,
            "from_ms": result.from_ms,
            "to_ms": result.to_ms,
            "rows": rows,
        }
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="screener_{interval}_{days}d.json"'},
        )

    buf = io.StringIO()
    fieldnames = [
        "symbol", "close", "return_1h_pct", "return_24h_pct", "return_7d_pct",
        "rsi", "atr_pct", "volume_zscore", "return_24h_zscore", "anomalies",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="screener_{interval}_{days}d.csv"'},
    )


@router.get("/correlation", response_model=CorrelationOut)
async def get_correlation(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=screening.MAX_DAYS),
    benchmark: str = Query(default="BTCUSDT", min_length=1),
    min_bars: int = Query(default=correlation.DEFAULT_MIN_BARS),
) -> CorrelationOut:
    """Pairwise correlation and relative strength over one window.

    ``pairs`` is the upper triangle of the matrix (``a`` sorts at or before
    ``b``), including each symbol's diagonal, so a client mirrors it into a
    square table. ``min_bars`` is the shared-return count a pair needs before a
    coefficient is reported.
    """
    result = await _service(request).correlation(
        tenant.id, interval, days, benchmark, min_bars
    )
    return CorrelationOut(
        interval=result.interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        benchmark=result.benchmark,
        min_bars=result.min_bars,
        symbols=list(result.matrix.symbols),
        pairs=[
            CorrelationPairOut(
                a=pair.a,
                b=pair.b,
                correlation=pair.correlation,
                overlap=pair.overlap,
            )
            for pair in result.matrix.pairs
        ],
        relative_strength=[
            RelativeStrengthOut(
                symbol=row.symbol,
                return_pct=row.return_pct,
                benchmark_return_pct=row.benchmark_return_pct,
                excess_pct=row.excess_pct,
            )
            for row in result.matrix.relative_strength
        ],
        clusters=[list(cluster) for cluster in result.matrix.clusters],
    )

@router.get("/correlation/export")
async def export_correlation(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=screening.MAX_DAYS),
    benchmark: str = Query(default="BTCUSDT", min_length=1),
    min_bars: int = Query(default=correlation.DEFAULT_MIN_BARS),
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download the correlation matrix/summary as CSV or JSON."""
    result = await _service(request).correlation(tenant.id, interval, days, benchmark, min_bars)
    rows = [{"a": p.a, "b": p.b, "correlation": p.correlation, "overlap": p.overlap} for p in result.matrix.pairs]
    if fmt == "json":
        payload = {
            "interval": result.interval, "from_ms": result.from_ms, "to_ms": result.to_ms,
            "benchmark": result.benchmark, "min_bars": result.min_bars,
            "symbols": list(result.matrix.symbols), "pairs": rows,
            "relative_strength": [
                {"symbol": r.symbol, "return_pct": r.return_pct, "benchmark_return_pct": r.benchmark_return_pct, "excess_pct": r.excess_pct}
                for r in result.matrix.relative_strength
            ],
            "clusters": [list(c) for c in result.matrix.clusters],
        }
        return Response(content=json.dumps(payload, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="correlation_{interval}_{days}d.json"'})
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["a", "b", "correlation", "overlap"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(content=buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="correlation_{interval}_{days}d.csv"'})



@router.get("/levels", response_model=LevelsOut)
async def get_levels(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    lookback: int = Query(default=levels.DEFAULT_LOOKBACK),
    tolerance_pct: float = Query(default=levels.DEFAULT_TOLERANCE_PCT),
    max_levels: int = Query(default=levels.DEFAULT_MAX_LEVELS),
    min_touches: int = Query(default=levels.DEFAULT_MIN_TOUCHES),
) -> LevelsOut:
    """Swing-pivot support and resistance prices for one window.

    ``lookback`` is the symmetric fractal window, ``tolerance_pct`` how far
    apart two pivots may be and still count as one level, and ``min_touches``
    the evidence a cluster needs before it is reported.
    """
    result = await _service(request).get_levels(
        tenant.id,
        symbol,
        interval,
        from_ms,
        to_ms,
        lookback,
        tolerance_pct,
        max_levels,
        min_touches,
    )
    return LevelsOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        close=result.close,
        pivot_count=result.pivot_count,
        levels=[
            LevelOut(
                price=level.price,
                kind=level.kind,
                touches=level.touches,
                last_touch_ms=level.last_touch_ms,
            )
            for level in result.levels
        ],
    )


@router.get("/anchored-vwap", response_model=AnchoredVwapOut)
async def get_anchored_vwap(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    anchor_ms: int | None = Query(default=None),
    bands: int = Query(default=anchored_vwap.DEFAULT_BANDS),
) -> AnchoredVwapOut:
    """Anchored VWAP with standard-deviation bands from one bar onward.

    ``anchor_ms`` defaults to the window start and must fall inside the
    requested window when given; ``bands`` is how many deviation pairs to
    return (1-3).
    """
    result = await _service(request).get_anchored_vwap(
        tenant.id, symbol, interval, from_ms, to_ms, anchor_ms, bands
    )
    return AnchoredVwapOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        anchor_ms=result.anchor_ms,
        bands=result.bands,
        points=[
            AnchoredVwapPointOut(
                open_time_ms=point.open_time_ms,
                vwap=point.vwap,
                upper=list(point.upper),
                lower=list(point.lower),
                cumulative_volume=point.cumulative_volume,
            )
            for point in result.points
        ],
    )


@router.get("/risk", response_model=RiskOut)
async def get_risk(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> RiskOut:
    """Return, volatility, ratios, tail loss, and drawdown episodes."""
    result = await _service(request).get_risk(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return RiskOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        first_close=result.first_close,
        last_close=result.last_close,
        total_return_pct=result.total_return_pct,
        annualized_volatility_pct=result.annualized_volatility_pct,
        sharpe=result.sharpe,
        sortino=result.sortino,
        max_drawdown_pct=result.max_drawdown_pct,
        current_drawdown_pct=result.current_drawdown_pct,
        var_95_pct=result.var_95_pct,
        expected_shortfall_95_pct=result.expected_shortfall_95_pct,
        win_rate_pct=result.win_rate_pct,
        best_bar_pct=result.best_bar_pct,
        worst_bar_pct=result.worst_bar_pct,
        drawdowns=[
            DrawdownEpisodeOut(
                peak_ms=episode.peak_ms,
                trough_ms=episode.trough_ms,
                drawdown_pct=episode.drawdown_pct,
                recovery_ms=episode.recovery_ms,
            )
            for episode in result.drawdowns
        ],
    )


@router.get("/patterns", response_model=PatternsOut)
async def get_patterns(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> PatternsOut:
    """Classic candlestick patterns with their direction and bar price."""
    hits = await _service(request).get_patterns(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return PatternsOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        patterns=[
            CandlePatternOut(
                open_time_ms=hit.open_time_ms,
                pattern=hit.pattern,
                direction=hit.direction,
                price=hit.price,
            )
            for hit in hits
        ],
    )


@router.get("/pattern-stats", response_model=PatternStatsOut)
async def get_pattern_stats(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> PatternStatsOut:
    """Forward-return edge of each candlestick pattern, ranked at 3 bars."""
    result = await _service(request).pattern_stats(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return PatternStatsOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        hits=result.hits,
        horizons=list(result.horizons),
        rows=[
            PatternEdgeOut(
                pattern=row.pattern,
                direction=row.direction,
                hits=row.hits,
                horizons=[
                    PatternHorizonOut(
                        horizon=item.horizon,
                        samples=item.samples,
                        mean_return_pct=item.mean_return_pct,
                        edge_pct=item.edge_pct,
                        win_rate_pct=item.win_rate_pct,
                    )
                    for item in row.horizons
                ],
            )
            for row in result.rows
        ],
    )


@router.get("/seasonality", response_model=SeasonalityOut)
async def get_seasonality(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> SeasonalityOut:
    """Weekday-hour return grid with pooled hour and weekday summaries."""
    result = await _service(request).get_seasonality(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return SeasonalityOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        hours=[
            SeasonBucketOut(
                key=bucket.key,
                samples=bucket.samples,
                mean_return_pct=bucket.mean_return_pct,
                median_return_pct=bucket.median_return_pct,
                hit_rate_pct=bucket.hit_rate_pct,
            )
            for bucket in result.hours
        ],
        weekdays=[
            SeasonBucketOut(
                key=bucket.key,
                samples=bucket.samples,
                mean_return_pct=bucket.mean_return_pct,
                median_return_pct=bucket.median_return_pct,
                hit_rate_pct=bucket.hit_rate_pct,
            )
            for bucket in result.weekdays
        ],
        cells=[
            SeasonCellOut(
                weekday=cell.weekday,
                hour=cell.hour,
                samples=cell.samples,
                mean_return_pct=cell.mean_return_pct,
                median_return_pct=cell.median_return_pct,
                hit_rate_pct=cell.hit_rate_pct,
            )
            for cell in result.cells
        ],
        best_cell=(
            SeasonCellOut(
                weekday=result.best_cell.weekday,
                hour=result.best_cell.hour,
                samples=result.best_cell.samples,
                mean_return_pct=result.best_cell.mean_return_pct,
                median_return_pct=result.best_cell.median_return_pct,
                hit_rate_pct=result.best_cell.hit_rate_pct,
            )
            if result.best_cell
            else None
        ),
        worst_cell=(
            SeasonCellOut(
                weekday=result.worst_cell.weekday,
                hour=result.worst_cell.hour,
                samples=result.worst_cell.samples,
                mean_return_pct=result.worst_cell.mean_return_pct,
                median_return_pct=result.worst_cell.median_return_pct,
                hit_rate_pct=result.worst_cell.hit_rate_pct,
            )
            if result.worst_cell
            else None
        ),
    )


def _gap_out(gap: smc.FairValueGap) -> FairValueGapOut:
    """Shape one gap the same way in the list and the nearest fields."""
    return FairValueGapOut(
        kind=gap.kind,
        top=gap.top,
        bottom=gap.bottom,
        open_time_ms=gap.open_time_ms,
        filled_pct=gap.filled_pct,
        mitigated=gap.mitigated,
        filled=gap.filled,
        mitigated_at_ms=gap.mitigated_at_ms,
    )


@router.get("/smc", response_model=SmcOut)
async def get_smc(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    displacement_atr: float = Query(
        default=smc.DEFAULT_DISPLACEMENT_ATR,
        ge=smc.MIN_DISPLACEMENT_ATR,
        le=smc.MAX_DISPLACEMENT_ATR,
    ),
) -> SmcOut:
    """Fair value gaps and order blocks with their mitigation state."""
    result = await _service(request).smc_structure(
        tenant.id, symbol, interval, from_ms, to_ms, displacement_atr
    )
    return SmcOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        close=result.close,
        fvgs=[_gap_out(gap) for gap in result.fvgs],
        order_blocks=[
            OrderBlockOut(
                kind=block.kind,
                top=block.top,
                bottom=block.bottom,
                open_time_ms=block.open_time_ms,
                mitigated=block.mitigated,
                invalidated=block.invalidated,
                mitigated_at_ms=block.mitigated_at_ms,
            )
            for block in result.order_blocks
        ],
        nearest_gap_above=(
            _gap_out(result.nearest_gap_above) if result.nearest_gap_above else None
        ),
        nearest_gap_below=(
            _gap_out(result.nearest_gap_below) if result.nearest_gap_below else None
        ),
    )


def _fib_level_out(level: fibonacci.Level) -> FibLevelOut:
    """Shape one ladder rung the same way in every field that carries it."""
    return FibLevelOut(
        ratio=level.ratio,
        label=level.label,
        price=level.price,
        kind=level.kind,
    )


@router.get("/fibonacci", response_model=FibonacciOut)
async def get_fibonacci(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    lookback: int = Query(
        default=fibonacci.DEFAULT_LOOKBACK,
        ge=fibonacci.MIN_LOOKBACK,
        le=fibonacci.MAX_LOOKBACK,
    ),
) -> FibonacciOut:
    """Fibonacci retracement and extension ladder from the newest swing."""
    result = await _service(request).fibonacci_map(
        tenant.id, symbol, interval, from_ms, to_ms, lookback
    )
    return FibonacciOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        close=result.close,
        leg=(
            FibLegOut(
                direction=result.leg.direction,
                origin_ms=result.leg.origin_ms,
                end_ms=result.leg.end_ms,
                low=result.leg.low,
                high=result.leg.high,
                change_pct=result.leg.change_pct,
            )
            if result.leg
            else None
        ),
        levels=[_fib_level_out(level) for level in result.levels],
        current_zone=result.current_zone,
        retracement_pct=result.retracement_pct,
        nearest_level=(
            _fib_level_out(result.nearest_level) if result.nearest_level else None
        ),
        distance_pct=result.distance_pct,
    )


@router.get("/hurst", response_model=HurstOut)
async def get_hurst(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    min_lag: int = Query(
        default=hurst.DEFAULT_MIN_LAG, ge=hurst.MIN_LAG, le=hurst.MAX_LAG
    ),
    max_lag: int = Query(
        default=hurst.DEFAULT_MAX_LAG, ge=hurst.MIN_LAG, le=hurst.MAX_LAG
    ),
) -> HurstOut:
    """Hurst exponent from rescaled-range analysis with its label and fit.

    ``min_lag``/``max_lag`` bound the window sizes in returns; the estimate is
    ``null`` with classification ``insufficient`` when fewer than three lags
    have enough chunks, as on a flat or very short series.
    """
    result = await _service(request).hurst_gauge(
        tenant.id, symbol, interval, from_ms, to_ms, min_lag, max_lag
    )
    return HurstOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        min_lag=result.min_lag,
        max_lag=result.max_lag,
        hurst=result.hurst,
        classification=result.classification,
        r_squared=result.r_squared,
        points=[
            HurstPointOut(lag=point.lag, chunks=point.chunks, mean_rs=point.mean_rs)
            for point in result.points
        ],
    )


@router.get("/liquidity", response_model=LiquidityOut)
async def get_liquidity(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> LiquidityOut:
    """Effective spread in basis points estimated from OHLC bars.

    The Corwin-Schultz high-low estimator gives the per-bar series and the
    distribution; Roll's serial-covariance estimator is reported when price
    changes are negatively autocorrelated. A window with no bar range reports
    no estimate instead of a zero spread.
    """
    result = await _service(request).liquidity_report(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return LiquidityOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        samples=result.samples,
        mean_bps=result.mean_bps,
        median_bps=result.median_bps,
        p25_bps=result.p25_bps,
        p75_bps=result.p75_bps,
        roll_bps=result.roll_bps,
        grade=result.grade,
        points=[
            SpreadPointOut(
                open_time_ms=point.open_time_ms,
                corwin_schultz_bps=point.corwin_schultz_bps,
            )
            for point in result.points
        ],
    )


@router.get("/volatility-cone", response_model=VolatilityConeOut)
async def get_volatility_cone(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    horizons: str = Query(default=",".join(str(h) for h in volatility_cone.DEFAULT_HORIZONS)),
) -> VolatilityConeOut:
    """Realized volatility per horizon ranked against its own history.

    ``horizons`` is a comma-separated list of window sizes in bars (2-200,
    at most six). Percentile 0 means the calmest window seen and 100 the
    most volatile; the expected move is one sigma over the horizon.
    """
    try:
        requested = [int(part) for part in horizons.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="horizons must be comma-separated integers",
        ) from exc
    result = await _service(request).volatility_cone(
        tenant.id, symbol, interval, from_ms, to_ms, requested
    )
    return VolatilityConeOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        horizons=list(result.horizons),
        rows=[
            ConeRowOut(
                horizon=row.horizon,
                samples=row.samples,
                current_vol_pct=row.current_vol_pct,
                percentile=row.percentile,
                min_vol_pct=row.min_vol_pct,
                median_vol_pct=row.median_vol_pct,
                max_vol_pct=row.max_vol_pct,
                expected_move_pct=row.expected_move_pct,
                label=row.label,
            )
            for row in result.rows
        ],
    )


@router.get("/chart-types", response_model=ChartTypesOut)
async def get_chart_types(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    kind: str = Query(default=chart_types.DEFAULT_KIND),
    brick_pct: float = Query(
        default=chart_types.DEFAULT_BRICK_PCT,
        ge=chart_types.MIN_PCT,
        le=chart_types.MAX_PCT,
    ),
    reversal_pct: float = Query(
        default=chart_types.DEFAULT_REVERSAL_PCT,
        ge=chart_types.MIN_PCT,
        le=chart_types.MAX_PCT,
    ),
) -> ChartTypesOut:
    """Transform candles into Heikin-Ashi, Renko, or Kagi.

    ``kind`` is ``heikin-ashi`` (smoothed bars), ``renko`` (bricks sized by
    ``brick_pct`` of the first close), or ``kagi`` (a line that reverses by
    ``reversal_pct``). The derived absolute sizes are echoed back.
    """
    result = await _service(request).chart_transform(
        tenant.id, symbol, interval, from_ms, to_ms, kind, brick_pct, reversal_pct
    )
    return ChartTypesOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        kind=result.kind,
        source_bars=result.source_bars,
        output_bars=result.output_bars,
        truncated=result.truncated,
        brick_size=result.brick_size,
        reversal_size=result.reversal_size,
        bars=[
            TransformedBarOut(
                open_time_ms=bar.open_time_ms,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                direction=bar.direction,
            )
            for bar in result.bars
        ],
    )


@router.get("/cascades", response_model=CascadesOut)
async def get_cascades(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    wick_body_ratio: float = Query(
        default=cascades.DEFAULT_WICK_BODY,
        ge=cascades.MIN_WICK_BODY,
        le=cascades.MAX_WICK_BODY,
    ),
    wick_atr: float = Query(
        default=cascades.DEFAULT_WICK_ATR,
        ge=cascades.MIN_WICK_ATR,
        le=cascades.MAX_WICK_ATR,
    ),
    volume_mult: float = Query(
        default=cascades.DEFAULT_VOLUME_MULT,
        ge=cascades.MIN_VOLUME_MULT,
        le=cascades.MAX_VOLUME_MULT,
    ),
    follow_bars: int = Query(
        default=cascades.DEFAULT_FOLLOW_BARS,
        ge=cascades.MIN_FOLLOW_BARS,
        le=cascades.MAX_FOLLOW_BARS,
    ),
) -> CascadesOut:
    """Cluster wick-and-volume flushes into liquidation cascade events.

    A bar is a candidate when its dominant wick is at least ``wick_body_ratio``
    bodies and ``wick_atr`` ATRs on volume at least ``volume_mult`` times its
    recent average; same-direction candidates within a few bars merge into one
    event, and ``follow_bars`` sets the return measured after each cluster.
    """
    result = await _service(request).cascade_events(
        tenant.id,
        symbol,
        interval,
        from_ms,
        to_ms,
        wick_body_ratio,
        wick_atr,
        volume_mult,
        follow_bars,
    )
    return CascadesOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        wick_body_ratio=wick_body_ratio,
        wick_atr=wick_atr,
        volume_mult=volume_mult,
        follow_bars=follow_bars,
        long_events=result.long_events,
        short_events=result.short_events,
        events=[
            CascadeEventOut(
                direction=event.direction,
                start_ms=event.start_ms,
                end_ms=event.end_ms,
                bars=event.bars,
                volume=event.volume,
                max_wick_pct=event.max_wick_pct,
                low=event.low,
                high=event.high,
                follow_through_pct=event.follow_through_pct,
            )
            for event in result.events
        ],
    )


@router.get("/lead-lag", response_model=LeadLagOut)
async def get_lead_lag(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    symbol_b: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    max_lag: int = Query(
        default=lead_lag.DEFAULT_MAX_LAG,
        ge=lead_lag.MIN_MAX_LAG,
        le=lead_lag.MAX_MAX_LAG,
    ),
) -> LeadLagOut:
    """Cross-correlate two series' aligned returns over a lag range.

    A positive ``best_lag`` means the first symbol leads the second. Each
    profile row needs a minimum overlap, so short windows cannot manufacture
    a lead from a handful of pairs.
    """
    result = await _service(request).lead_lag(
        tenant.id, symbol, symbol_b, interval, from_ms, to_ms, max_lag
    )
    return LeadLagOut(
        symbol=symbol.strip().upper(),
        symbol_b=symbol_b.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        returns=result.returns,
        skipped=result.skipped,
        max_lag=result.max_lag,
        best_lag=result.best_lag,
        best_corr=result.best_corr,
        zero_lag_corr=result.zero_lag_corr,
        direction=result.direction,
        profile=[
            LagCorrelationOut(
                lag=row.lag, correlation=row.correlation, pairs=row.pairs
            )
            for row in result.profile
        ],
    )


@router.get("/cointegration", response_model=CointegrationOut)
async def get_cointegration(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    symbol_b: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> CointegrationOut:
    """Test whether a pair's spread is stationary and where it sits now.

    The hedge ratio comes from regressing the first leg on the second; the ADF
    statistic on the residual decides ``stationary``, the AR(1) fit gives the
    ``half_life``, and the newest spread's z-score labels the ``signal``.
    """
    result = await _service(request).cointegration_scan(
        tenant.id, symbol, symbol_b, interval, from_ms, to_ms
    )
    return CointegrationOut(
        symbol=symbol.strip().upper(),
        symbol_b=symbol_b.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        skipped=result.skipped,
        hedge_ratio=result.hedge_ratio,
        intercept=result.intercept,
        adf_stat=result.adf_stat,
        adf_critical_5=result.adf_critical_5,
        adf_critical_10=result.adf_critical_10,
        stationary=result.stationary,
        half_life=result.half_life,
        spread_mean=result.spread_mean,
        spread_std=result.spread_std,
        z_score=result.z_score,
        signal=result.signal,
    )


@router.get("/garch", response_model=GarchOut)
async def get_garch(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    horizon: int = Query(
        default=garch.DEFAULT_HORIZON,
        ge=garch.MIN_HORIZON,
        le=garch.MAX_HORIZON,
    ),
) -> GarchOut:
    """Fit GARCH(1,1) and forecast volatility ``horizon`` bars ahead.

    ``persistence`` is ``alpha + beta``: how many bars a shock takes to decay.
    The forecast path converges to ``long_run_vol`` when it is below one.
    """
    result = await _service(request).garch_forecast(
        tenant.id, symbol, interval, from_ms, to_ms, horizon
    )
    return GarchOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        horizon=result.horizon,
        omega=result.omega,
        alpha=result.alpha,
        beta=result.beta,
        persistence=result.persistence,
        log_likelihood=result.log_likelihood,
        long_run_vol=result.long_run_vol,
        latest_vol=result.latest_vol,
        realized_vol=result.realized_vol,
        forecast=list(result.forecast),
        terminal_vol=result.terminal_vol,
    )


@router.get("/vpin", response_model=VpinOut)
async def get_vpin(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    buckets: int = Query(
        default=vpin.DEFAULT_BUCKETS, ge=vpin.MIN_BUCKETS, le=vpin.MAX_BUCKETS
    ),
) -> VpinOut:
    """Score volume-synchronized buckets by taker-buy imbalance (VPIN).

    Each bucket carries equal volume, so the mean is comparable across symbols.
    ``toxicity`` is ``toxic`` at a mean of 0.4 or more, ``elevated`` at 0.2, and
    ``calm`` below that; ``buy_share`` exposes windows with no taker split.
    """
    result = await _service(request).vpin_toxicity(
        tenant.id, symbol, interval, from_ms, to_ms, buckets
    )
    return VpinOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        buckets=result.buckets,
        bucket_volume=result.bucket_volume,
        volume=result.volume,
        buy_share=result.buy_share,
        mean_vpin=result.mean_vpin,
        latest_vpin=result.latest_vpin,
        max_vpin=result.max_vpin,
        toxicity=result.toxicity,
        points=[
            VpinBucketOut(
                index=point.index,
                buy_volume=point.buy_volume,
                sell_volume=point.sell_volume,
                imbalance=point.imbalance,
            )
            for point in result.points
        ],
    )


@router.get("/kyle-lambda", response_model=KyleLambdaOut)
async def get_kyle_lambda(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> KyleLambdaOut:
    """Regress bar returns on signed taker flow (Kyle's lambda).

    ``lambda_bps`` is the return, in basis points, of one average bar of net
    buying; ``t_stat`` and ``r_squared`` say whether the slope is real, and
    ``impact_1sigma_bps`` is what a one-sigma flow burst is worth.
    """
    result = await _service(request).kyle_lambda(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return KyleLambdaOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        skipped=result.skipped,
        mean_volume=result.mean_volume,
        buy_share=result.buy_share,
        lambda_bps=result.lambda_bps,
        intercept_bps=result.intercept_bps,
        stderr=result.stderr,
        t_stat=result.t_stat,
        r_squared=result.r_squared,
        impact_1sigma_bps=result.impact_1sigma_bps,
        impact_label=result.impact_label,
        points=[
            ImpactPointOut(
                open_time_ms=point.open_time_ms,
                return_bps=point.return_bps,
                flow=point.flow,
            )
            for point in result.points
        ],
    )


@router.get("/half-life", response_model=HalfLifeOut)
async def get_half_life(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> HalfLifeOut:
    """Fit an Ornstein-Uhlenbeck process to log closes.

    ``half_life`` is how many bars a deviation takes to lose half its size
    (null when ``phi`` is at or above one), ``z_score`` is the latest price's
    stretch against the fitted process, and the band is its ±2σ envelope.
    """
    result = await _service(request).half_life(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return HalfLifeOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        prices=result.prices,
        skipped=result.skipped,
        phi=result.phi,
        theta=result.theta,
        half_life=result.half_life,
        long_run_price=result.long_run_price,
        sigma=result.sigma,
        stationary_sigma=result.stationary_sigma,
        z_score=result.z_score,
        band_lower=result.band_lower,
        band_upper=result.band_upper,
        label=result.label,
        points=[
            HalfLifePointOut(open_time_ms=point.open_time_ms, z_score=point.z_score)
            for point in result.points
        ],
    )


@router.get("/entropy", response_model=EntropyOut)
async def get_entropy(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> EntropyOut:
    """Measure the ordinal-pattern entropy of overlapping closes.

    ``normalized`` scales Shannon entropy by its uniform maximum, so
    ``predictability`` is 1 - normalized: how much the window's ordering
    repeats. ``ties`` counts windows with repeated values (a flat window is one
    repeated pattern with every window tied).
    """
    result = await _service(request).permutation_entropy(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return EntropyOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        order=result.order,
        windows=result.windows,
        skipped=result.skipped,
        ties=result.ties,
        entropy=result.entropy,
        max_entropy=result.max_entropy,
        normalized=result.normalized,
        predictability=result.predictability,
        effective_patterns=result.effective_patterns,
        dominant_pattern=result.dominant_pattern,
        dominant_share=result.dominant_share,
        distribution=[
            PatternShareOut(
                pattern=row.pattern, count=row.count, share=row.share
            )
            for row in result.distribution
        ],
    )


@router.get("/markov-regime", response_model=MarkovRegimeOut)
async def get_markov_regime(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> MarkovRegimeOut:
    """Estimate the down/flat/up regime transition chain.

    Bars within half a standard deviation of zero are flat. The diagonal of
    ``counts`` over each row is persistence, ``stationary`` is the long-run
    share of each regime, and ``next_state`` is the most likely successor of
    the current one.
    """
    result = await _service(request).markov_regime(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return MarkovRegimeOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        threshold_bps=result.threshold_bps,
        switching_rate=result.switching_rate,
        current_state=result.current_state,
        next_state=result.next_state,
        next_state_probability=result.next_state_probability,
        counts=[list(row) for row in result.counts],
        states=[
            RegimeStateOut(
                state=row.state,
                observations=row.observations,
                transitions=row.transitions,
                persistence=row.persistence,
                expected_duration=row.expected_duration,
                stationary=row.stationary,
                next_down=row.next_down,
                next_flat=row.next_flat,
                next_up=row.next_up,
            )
            for row in result.states
        ],
    )


@router.get("/kalman", response_model=KalmanOut)
async def get_kalman(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    responsiveness: float = Query(
        default=kalman.DEFAULT_RESPONSIVENESS,
        ge=kalman.MIN_RESPONSIVENESS,
        le=kalman.MAX_RESPONSIVENESS,
    ),
) -> KalmanOut:
    """Filter closes through a local linear trend Kalman filter.

    The state carries a level and a slope per bar; bands are the filter's own
    one-standard-deviation interval, and a slope is labelled directional only
    when it clears its own uncertainty.
    """
    result = await _service(request).kalman_trend(
        tenant.id, symbol, interval, from_ms, to_ms, responsiveness
    )
    return KalmanOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        responsiveness=result.responsiveness,
        measurement_std=result.measurement_std,
        process_noise=result.process_noise,
        final_level=result.final_level,
        final_slope=result.final_slope,
        final_slope_pct=result.final_slope_pct,
        slope_std=result.slope_std,
        trend=result.trend,
        up_bars=result.up_bars,
        down_bars=result.down_bars,
        flat_bars=result.flat_bars,
        points=[
            KalmanPointOut(
                open_time_ms=point.open_time_ms,
                level=point.level,
                slope=point.slope,
                sigma=point.sigma,
                trend=point.trend,
            )
            for point in result.points
        ],
    )


def _session_out(row: sessions.SessionStats) -> SessionStatsOut:
    """Shape one session row the same way in the list and the extremes."""
    return SessionStatsOut(
        key=row.key,
        label=row.label,
        start_hour=row.start_hour,
        end_hour=row.end_hour,
        bars=row.bars,
        volume=row.volume,
        volume_share_pct=row.volume_share_pct,
        mean_return_pct=row.mean_return_pct,
        volatility_pct=row.volatility_pct,
        high=row.high,
        low=row.low,
        range_pct=row.range_pct,
        vwap=row.vwap,
        hit_rate_pct=row.hit_rate_pct,
    )


@router.get("/sessions", response_model=SessionsOut)
async def get_sessions(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
) -> SessionsOut:
    """Per-session volume share, return, volatility, range, and VWAP."""
    result = await _service(request).session_breakdown(
        tenant.id, symbol, interval, from_ms, to_ms
    )
    return SessionsOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bars=result.bars,
        returns=result.returns,
        total_volume=result.total_volume,
        sessions=[_session_out(row) for row in result.sessions],
        best=_session_out(result.best) if result.best else None,
        worst=_session_out(result.worst) if result.worst else None,
    )


@router.get("/monte-carlo", response_model=MonteCarloOut)
async def get_monte_carlo(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    horizon: int = Query(
        default=monte_carlo.DEFAULT_HORIZON,
        ge=monte_carlo.MIN_HORIZON,
        le=monte_carlo.MAX_HORIZON,
    ),
    paths: int = Query(
        default=monte_carlo.DEFAULT_PATHS,
        ge=monte_carlo.MIN_PATHS,
        le=monte_carlo.MAX_PATHS,
    ),
    seed: int = Query(default=monte_carlo.DEFAULT_SEED),
) -> MonteCarloOut:
    """Bootstrap a forward price cone from the window's own returns."""
    result = await _service(request).monte_carlo(
        tenant.id, symbol, interval, from_ms, to_ms, horizon, paths, seed
    )
    return MonteCarloOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        start_price=result.start_price,
        returns_sampled=result.returns_sampled,
        horizon=result.horizon,
        paths=result.paths,
        seed=result.seed,
        steps=[
            MonteCarloStepOut(
                step=step.step,
                p5=step.p5,
                p25=step.p25,
                p50=step.p50,
                p75=step.p75,
                p95=step.p95,
            )
            for step in result.steps
        ],
        terminal=(
            MonteCarloTerrminalOut(
                p5=result.terminal.p5,
                p25=result.terminal.p25,
                p50=result.terminal.p50,
                p75=result.terminal.p75,
                p95=result.terminal.p95,
                prob_gain_pct=result.terminal.prob_gain_pct,
                prob_gain_5_pct=result.terminal.prob_gain_5_pct,
                prob_loss_5_pct=result.terminal.prob_loss_5_pct,
                median_max_drawdown_pct=result.terminal.median_max_drawdown_pct,
            )
            if result.terminal
            else None
        ),
    )


@router.get("/mtf-alignment", response_model=MtfAlignmentOut)
async def get_mtf_alignment(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    intervals: str = Query(default="5m,1h,1d"),
    bars: int = Query(default=200, ge=mtf.MIN_BARS, le=mtf.MAX_BARS),
    to_ms: int | None = Query(default=None),
) -> MtfAlignmentOut:
    """Trend and momentum across several timeframes, with a weighted consensus.

    ``intervals`` is a comma-separated subset of ``1m``, ``5m``, ``1h``, ``1d``.
    Each interval is scored from its own last ``bars`` candles.
    """
    requested = [part.strip() for part in intervals.split(",") if part.strip()]
    result = await _service(request).mtf_alignment(
        tenant.id, symbol, requested, bars, to_ms
    )
    return MtfAlignmentOut(
        symbol=symbol.strip().upper(),
        bars=bars,
        intervals=[
            MtfIntervalOut(
                interval=row.interval,
                bars=row.bars,
                close=row.close,
                ema_fast=row.ema_fast,
                ema_slow=row.ema_slow,
                rsi=row.rsi,
                atr_pct=row.atr_pct,
                trend=row.trend,
                momentum=row.momentum,
                score=row.score,
            )
            for row in result.intervals
        ],
        consensus=MtfConsensusOut(
            score=result.score,
            label=result.label,
            aligned=result.aligned,
            total=result.total,
        ),
    )


def _round6(value: float) -> float:
    return round(value, 6)


def _confluence_out(factor: ConfluenceFactor) -> PaConfluenceOut:
    return PaConfluenceOut(
        source=factor.source,
        detail=factor.detail,
        distance_pct=_round6(factor.distance_pct),
        direction=factor.direction,
    )


def _point_out(point: PatternPoint) -> PaPatternPointOut:
    return PaPatternPointOut(
        open_time_ms=point.open_time_ms, price=_round6(point.price)
    )


def _pattern_out(pattern: ChartPattern) -> PaChartPatternOut:
    return PaChartPatternOut(
        name=pattern.name,
        family=pattern.family,
        direction=pattern.direction,
        status=pattern.status,
        points=[_point_out(point) for point in pattern.points],
        trigger=None if pattern.trigger is None else _round6(pattern.trigger),
        invalidation=(
            None if pattern.invalidation is None else _round6(pattern.invalidation)
        ),
        target=None if pattern.target is None else _round6(pattern.target),
        breakout_ms=pattern.breakout_ms,
        touches=pattern.touches,
        confluence=[_confluence_out(factor) for factor in pattern.confluence],
    )


def _trendline_out(line: Trendline) -> PaTrendlineOut:
    return PaTrendlineOut(
        kind=line.kind,
        slope_per_bar=_round6(line.slope_per_bar),
        start_ms=line.start_ms,
        end_ms=line.end_ms,
        points=[_point_out(point) for point in line.points],
        touches=line.touches,
        broken=line.broken,
        broken_at_ms=line.broken_at_ms,
        channel_offset=(
            None if line.channel_offset is None else _round6(line.channel_offset)
        ),
        channel_points=[_point_out(point) for point in line.channel_points],
    )


@router.get("/price-action", response_model=PriceActionOut)
async def get_price_action(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: int | None = Query(default=None),
    to_ms: int | None = Query(default=None),
    lookback: int = Query(default=price_action_swings.DEFAULT_LOOKBACK),
    tolerance_pct: float = Query(default=price_action_patterns.DEFAULT_TOLERANCE_PCT),
    intervals: str = Query(default="5m,1h,1d"),
    bars: int = Query(default=price_action_mtf.DEFAULT_BARS),
) -> PriceActionOut:
    """Market structure, chart patterns, trendlines, confluence, and MTF.

    ``from_ms``/``to_ms`` default to the last 500 bars and are capped at 5,000
    bars per request. ``intervals`` is the MTF ladder (at most four supported
    candle intervals) and ``bars`` is the history read for each of them.
    """
    requested = [part.strip() for part in intervals.split(",") if part.strip()]
    result = await _service(request).price_action(
        tenant.id,
        symbol,
        interval,
        from_ms,
        to_ms,
        lookback,
        tolerance_pct,
        requested,
        bars,
    )
    return PriceActionOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        bars=result.bars,
        close=_round6(result.close),
        structure=PaStructureOut(
            trend=result.structure.trend,
            bias=result.structure.bias,
            swings=[
                PaSwingOut(
                    kind=swing.kind,
                    price=_round6(swing.price),
                    open_time_ms=swing.open_time_ms,
                    confirmed_at_ms=swing.confirmed_at_ms,
                    label=swing.label,
                )
                for swing in result.structure.swings
            ],
            events=[
                PaStructureEventOut(
                    kind=event.kind,
                    direction=event.direction,
                    level=_round6(event.level),
                    swing_time_ms=event.swing_time_ms,
                    open_time_ms=event.open_time_ms,
                    close=_round6(event.close),
                    confluence=[
                        _confluence_out(factor) for factor in event.confluence
                    ],
                )
                for event in result.structure.events
            ],
        ),
        patterns=[_pattern_out(pattern) for pattern in result.patterns],
        trendlines=[_trendline_out(line) for line in result.trendlines],
        mtf=PaMtfOut(
            intervals=[
                PaMtfIntervalOut(
                    interval=row.interval,
                    bars=row.bars,
                    trend=row.trend,
                    last_event=row.last_event,
                    bias=row.bias,
                    score=_round6(row.score),
                )
                for row in result.mtf.intervals
            ],
            consensus=PaMtfConsensusOut(
                score=_round6(result.mtf.consensus.score),
                label=result.mtf.consensus.label,
                aligned=result.mtf.consensus.aligned,
                total=result.mtf.consensus.total,
            ),
            conflicts=list(result.mtf.conflicts),
        ),
    )


def _regime_segment(segment: regime.Segment) -> RegimeSegmentOut:
    return RegimeSegmentOut(
        regime=segment.regime,
        start_ms=segment.start_ms,
        end_ms=segment.end_ms,
        bars=segment.bars,
        change_pct=segment.change_pct,
    )


def _optional_regime_segment(
    segment: regime.Segment | None,
) -> RegimeSegmentOut | None:
    return _regime_segment(segment) if segment is not None else None


def _quality_row(row: data_quality.SeriesAudit) -> DataQualityRowOut:
    return DataQualityRowOut(
        symbol=row.symbol,
        bars=row.bars,
        expected_bars=row.expected_bars,
        missing_bars=row.missing_bars,
        gap_count=row.gap_count,
        max_gap_ms=row.max_gap_ms,
        duplicates=row.duplicates,
        off_grid=row.off_grid,
        zero_volume=row.zero_volume,
        coverage_pct=row.coverage_pct,
        stale=row.stale,
        stale_after_ms=row.stale_after_ms,
        status=row.status,
    )


@router.get("/compare", response_model=CompareOut)
async def compare_symbols(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    from_ms: FromMsParam,
    to_ms: ToMsParam,
    symbols: str = Query(..., description="Comma-separated symbols (2-10)"),
    interval: IntervalParam = "1h",
) -> CompareOut:
    """Percent-normalized close series for 2–10 symbols over one window."""
    parts = _parse_symbols(symbols) or []
    result = await _service(request).compare(tenant.id, parts, interval, from_ms, to_ms)
    return CompareOut(
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        series=[
            CompareSeriesOut(
                symbol=s.symbol,
                points=[ComparePointOut(time_ms=p.time_ms, value=p.value) for p in s.points],
            )
            for s in result
        ],
    )


@router.get("/compare/export")
async def export_compare(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    from_ms: FromMsParam,
    to_ms: ToMsParam,
    symbols: str = Query(..., description="Comma-separated symbols (2-10)"),
    interval: IntervalParam = "1h",
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download percent-normalized comparison series as CSV or JSON."""
    parts = _parse_symbols(symbols) or []
    result = await _service(request).compare(tenant.id, parts, interval, from_ms, to_ms)
    rows = [
        {"symbol": s.symbol, "time_ms": p.time_ms, "value": p.value}
        for s in result
        for p in s.points
    ]
    if fmt == "json":
        payload = {
            "interval": interval,
            "from_ms": from_ms,
            "to_ms": to_ms,
            "series": [
                {
                    "symbol": s.symbol,
                    "points": [{"time_ms": p.time_ms, "value": p.value} for p in s.points],
                }
                for s in result
            ],
        }
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="compare.json"'},
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["symbol", "time_ms", "value"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="compare.csv"'},
    )


@router.get("/basis", response_model=BasisOut)
async def get_basis(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    from_ms: FromMsParam,
    to_ms: ToMsParam,
    symbol_a: str = Query(..., min_length=1),
    symbol_b: str = Query(..., min_length=1),
    interval: IntervalParam = "1h",
) -> BasisOut:
    """Aligned basis (bps) and ratio series between two symbols."""
    result = await _service(request).basis(
        tenant.id, symbol_a, symbol_b, interval, from_ms, to_ms
    )
    return BasisOut(
        symbol_a=result.symbol_a,
        symbol_b=result.symbol_b,
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        points=[
            BasisPointOut(
                time_ms=p.time_ms,
                bps=p.bps,
                ratio=p.ratio,
                close_a=p.close_a,
                close_b=p.close_b,
            )
            for p in result.points
        ],
        summary=BasisSummaryOut(
            current_bps=result.summary.current_bps,
            mean_bps=result.summary.mean_bps,
            std_bps=result.summary.std_bps,
            min_bps=result.summary.min_bps,
            max_bps=result.summary.max_bps,
            current_ratio=result.summary.current_ratio,
        ),
    )


@router.get("/momentum-rotation", response_model=MomentumRotationOut)
async def get_momentum_rotation(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbols: str | None = None,
    interval: IntervalParam = "1h",
    to_ms: int | None = Query(default=None),
) -> MomentumRotationOut:
    """Multi-horizon returns and momentum rank for tracked or named symbols."""
    names = _parse_symbols(symbols) if symbols is not None else None
    result = await _service(request).momentum_rotation(
        tenant.id, names, interval, to_ms
    )
    return MomentumRotationOut(
        interval=result.interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            MomentumRowOut(
                symbol=r.symbol,
                return_1h_pct=r.return_1h_pct,
                return_24h_pct=r.return_24h_pct,
                return_7d_pct=r.return_7d_pct,
                score=r.score,
                rank=r.rank,
                horizons=r.horizons,
                bars=r.bars,
                latest_close=r.latest_close,
                latest_time_ms=r.latest_time_ms,
            )
            for r in result.rows
        ],
    )


@router.get("/breakouts", response_model=BreakoutReportOut)
async def get_breakouts(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbols: str | None = None,
    interval: IntervalParam = "1h",
    lookback: int = Query(default=20, ge=5, le=200),
    to_ms: int | None = Query(default=None),
) -> BreakoutReportOut:
    """Rank symbols by N-bar breakout magnitude over the given interval."""
    names = _parse_symbols(symbols) if symbols is not None else None
    result = await _service(request).breakouts(tenant.id, names, interval, lookback, to_ms)
    return BreakoutReportOut(
        interval=result.interval,
        lookback=result.lookback,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        rows=[
            BreakoutRowOut(
                symbol=r.symbol,
                direction=r.direction,
                close=r.close,
                level=r.level,
                magnitude_pct=r.magnitude_pct,
                lookback=r.lookback,
                bars=r.bars,
                latest_time_ms=r.latest_time_ms,
            )
            for r in result.rows
        ],
    )

@router.get("/market-breadth", response_model=MarketBreadthOut)
async def get_market_breadth(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbols: str | None = None,
    interval: IntervalParam = "1h",
    lookback_days: int = Query(default=1, ge=1, le=30),
    to_ms: int | None = Query(default=None),
) -> MarketBreadthOut:
    """Summarize advancers/decliners and momentum for a bounded symbol set."""
    names = _parse_symbols(symbols) if symbols is not None else None
    result = await _service(request).market_breadth(tenant.id, names, interval, lookback_days, to_ms)
    def mover(m):
        if m is None:
            return None
        return BreadthMoverOut(symbol=m.symbol, return_pct=m.return_pct, close=m.close, volume=m.volume)
    return MarketBreadthOut(
        interval=result.interval,
        lookback_days=result.lookback_days,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        symbols_evaluated=result.symbols_evaluated,
        advancers=result.advancers,
        decliners=result.decliners,
        unchanged=result.unchanged,
        avg_return_pct=result.avg_return_pct,
        total_volume=result.total_volume,
        top_gainer=mover(result.top_gainer),
        top_loser=mover(result.top_loser),
    )



@router.get("/market-breadth/export")
async def export_market_breadth(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbols: str | None = None,
    interval: IntervalParam = "1h",
    lookback_days: int = Query(default=1, ge=1, le=30),
    to_ms: int | None = Query(default=None),
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download the market breadth snapshot as CSV or JSON."""
    names = _parse_symbols(symbols) if symbols is not None else None
    result = await _service(request).market_breadth(tenant.id, names, interval, lookback_days, to_ms)
    row = {
        "interval": result.interval,
        "lookback_days": result.lookback_days,
        "from_ms": result.from_ms,
        "to_ms": result.to_ms,
        "symbols_evaluated": result.symbols_evaluated,
        "advancers": result.advancers,
        "decliners": result.decliners,
        "unchanged": result.unchanged,
        "avg_return_pct": result.avg_return_pct,
        "total_volume": result.total_volume,
        "top_gainer_symbol": result.top_gainer.symbol if result.top_gainer else None,
        "top_gainer_return_pct": result.top_gainer.return_pct if result.top_gainer else None,
        "top_gainer_close": result.top_gainer.close if result.top_gainer else None,
        "top_gainer_volume": result.top_gainer.volume if result.top_gainer else None,
        "top_loser_symbol": result.top_loser.symbol if result.top_loser else None,
        "top_loser_return_pct": result.top_loser.return_pct if result.top_loser else None,
        "top_loser_close": result.top_loser.close if result.top_loser else None,
        "top_loser_volume": result.top_loser.volume if result.top_loser else None,
    }
    if fmt == "json":
        return Response(
            content=json.dumps(row, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="market-breadth_{interval}_{lookback_days}d.json"'},
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(row.keys()))
    writer.writeheader()
    writer.writerow(row)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="market-breadth_{interval}_{lookback_days}d.csv"'},
    )


@router.post("/position-sizing", response_model=PositionSizingOut)
async def get_position_sizing(
    request: Request,
    body: PositionSizingIn,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> PositionSizingOut:
    """Size a paper position from stored candles, equity, and a risk budget."""
    result = await _service(request).position_sizing(
        tenant.id,
        body.symbol,
        body.interval,
        body.equity,
        body.risk_pct,
        body.atr_period,
        body.atr_multiple,
        body.stop_pct,
        body.max_notional_pct,
        body.side,
    )
    return PositionSizingOut(
        symbol=result.symbol,
        interval=result.interval,
        side=result.side,
        latest_close=result.latest_close,
        latest_time_ms=result.latest_time_ms,
        atr=result.atr,
        stop_source=result.stop_source,
        stop_distance=result.stop_distance,
        stop_distance_pct=result.stop_distance_pct,
        stop_price=result.stop_price,
        equity=result.equity,
        risk_pct=result.risk_pct,
        requested_risk=result.requested_risk,
        risk_amount=result.risk_amount,
        quantity=result.quantity,
        notional=result.notional,
        capped=result.capped,
        targets=[
            SizingTargetOut(r_multiple=t.r_multiple, price=t.price)
            for t in result.targets
        ],
    )


@router.post("/dca-simulator", response_model=DcaSimulatorOut)
async def post_dca_simulator(
    request: Request,
    body: DcaSimulatorIn,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> DcaSimulatorOut:
    """Compare periodic DCA investing with an equal lump sum over stored candles."""
    result = await _service(request).dca_simulator(
        tenant.id,
        symbol=body.symbol,
        interval=body.interval,
        lookback_days=body.lookback_days,
        investment_usd=body.investment_usd,
        every_bars=body.every_bars,
        fee_bps=body.fee_bps,
        max_contributions=body.max_contributions,
        to_ms=body.to_ms,
    )
    return DcaSimulatorOut(
        symbol=result.symbol,
        interval=result.interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        investment_usd=result.investment_usd,
        every_bars=result.every_bars,
        fee_bps=result.fee_bps,
        contributions=result.contributions,
        total_invested_usd=result.total_invested_usd,
        total_fees_usd=result.total_fees_usd,
        units=result.units,
        average_cost=result.average_cost,
        final_price=result.final_price,
        final_ts_ms=result.final_ts_ms,
        final_value_usd=result.final_value_usd,
        return_usd=result.return_usd,
        return_pct=result.return_pct,
        lump_sum=DcaLumpSumOut(
            invested_usd=result.lump_sum.invested_usd,
            fee_usd=result.lump_sum.fee_usd,
            units=result.lump_sum.units,
            entry_price=result.lump_sum.entry_price,
            average_cost=result.lump_sum.average_cost,
            final_value_usd=result.lump_sum.final_value_usd,
            return_usd=result.lump_sum.return_usd,
            return_pct=result.lump_sum.return_pct,
        ),
        buys=[
            DcaBuyOut(
                index=buy.index,
                ts_ms=buy.ts_ms,
                price=buy.price,
                investment_usd=buy.investment_usd,
                fee_usd=buy.fee_usd,
                units=buy.units,
                cumulative_units=buy.cumulative_units,
                cumulative_invested_usd=buy.cumulative_invested_usd,
            )
            for buy in result.buys
        ],
        curve=[
            DcaCurvePointOut(ts_ms=point.ts_ms, invested_usd=point.invested_usd, value_usd=point.value_usd)
            for point in result.curve
        ],
    )


@router.get("/data-quality", response_model=DataQualityOut)
async def get_data_quality(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1m",
    from_ms: int | None = Query(default=None),
    to_ms: int | None = Query(default=None),
    symbol: str | None = Query(default=None),
    min_coverage_pct: float = Query(
        default=data_quality.MIN_COVERAGE,
        ge=data_quality.MIN_COVERAGE,
        le=data_quality.MAX_COVERAGE,
    ),
    limit: int = Query(default=data_quality.MAX_ROWS, ge=1, le=data_quality.MAX_ROWS),
) -> DataQualityOut:
    """Grid audit: coverage, gaps, duplicates, zero-volume bars, staleness.

    With no ``symbol`` every tracked symbol is audited; the summary always
    covers all of them, while ``min_coverage_pct`` only narrows the rows.
    """
    result = await _service(request).data_quality(
        tenant.id, interval, from_ms, to_ms, symbol, min_coverage_pct, limit
    )
    report = result.report
    return DataQualityOut(
        interval=result.interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        step_ms=report.step_ms,
        symbols=report.symbols,
        healthy=report.healthy,
        degraded=report.degraded,
        stale=report.stale,
        empty=report.empty,
        total_bars=report.total_bars,
        total_missing=report.total_missing,
        rows=[_quality_row(row) for row in report.rows],
        worst=[_quality_row(row) for row in report.worst],
    )


@router.get("/divergences", response_model=DivergenceRadarOut)
async def get_divergences(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=screening.MAX_DAYS),
    period: int = Query(
        default=divergence.DEFAULT_PERIOD, ge=2, le=divergence.MAX_PERIOD
    ),
    left: int = Query(default=divergence.DEFAULT_LEFT, ge=1, le=divergence.MAX_SWING),
    right: int = Query(default=divergence.DEFAULT_RIGHT, ge=1, le=divergence.MAX_SWING),
    max_age_bars: int = Query(
        default=divergence.DEFAULT_MAX_AGE_BARS, ge=1, le=divergence.MAX_AGE_BARS
    ),
    limit: int = Query(default=50, ge=1, le=divergence.MAX_RADAR_ROWS),
    to_ms: int | None = Query(default=None),
) -> DivergenceRadarOut:
    """RSI divergences across every tracked symbol, strongest first.

    Each symbol reports its newest hit; a hit older than ``max_age_bars`` is
    dropped rather than ranked, because the radar shows what is diverging now.
    """
    result = await _service(request).divergence_radar(
        tenant.id,
        interval,
        days,
        period,
        left,
        right,
        max_age_bars,
        limit,
        to_ms,
    )
    return DivergenceRadarOut(
        interval=result.interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        scanned=result.scanned,
        bullish=result.bullish,
        bearish=result.bearish,
        rows=[
            DivergenceRowOut(
                symbol=row.symbol,
                kind=row.kind,
                direction=row.direction,
                time_ms=row.time_ms,
                price=row.price,
                rsi=row.rsi,
                price_delta=row.price_delta,
                rsi_delta=row.rsi_delta,
                strength=row.strength,
                bars_ago=row.bars_ago,
            )
            for row in result.rows
        ],
    )


@router.get("/regime", response_model=RegimeOut)
async def get_regime(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: int | None = Query(default=None),
    to_ms: int | None = Query(default=None),
    window: int = Query(
        default=regime.DEFAULT_WINDOW, ge=regime.MIN_WINDOW, le=regime.MAX_WINDOW
    ),
    efficiency: float = Query(
        default=regime.DEFAULT_EFFICIENCY,
        ge=regime.MIN_EFFICIENCY,
        le=regime.MAX_EFFICIENCY,
    ),
) -> RegimeOut:
    """Trend, range, and volatility regimes merged into a timeline.

    ``window`` is the efficiency-ratio lookback and ``efficiency`` the ratio at
    which a directional move counts as a trend.
    """
    result = await _service(request).regime_timeline(
        tenant.id, symbol, interval, from_ms, to_ms, window, efficiency
    )
    return RegimeOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=result.from_ms,
        to_ms=result.to_ms,
        bars=result.bars,
        window=result.window,
        efficiency=result.efficiency,
        current=result.current,
        current_segment=_optional_regime_segment(result.current_segment),
        segments=[_regime_segment(segment) for segment in result.segments],
        distribution=[
            RegimeCountOut(
                regime=count.regime,
                bars=count.bars,
                share_pct=count.share_pct,
                avg_segment_bars=count.avg_segment_bars,
            )
            for count in result.distribution
        ],
    )


@router.get("/large-prints", response_model=LargePrintListOut)
async def get_large_prints(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    min_notional: float = Query(default=0.0),
    limit: int = Query(default=500),
) -> LargePrintListOut:
    """Trades above the ingest threshold, oldest first.

    ``min_notional`` filters what is returned; it does not change what ingest
    stored, so raising it never requires a reprocess.
    """
    prints = await _service(request).get_large_prints(
        tenant.id, symbol, from_ms, to_ms, min_notional, limit
    )
    return LargePrintListOut(
        prints=[
            LargePrintOut(
                ts_ms=p.ts_ms,
                price=p.price,
                size=p.size,
                buy=p.buy,
                notional=p.notional,
            )
            for p in prints
        ]
    )


@router.get("/book-imbalance", response_model=BookImbalanceOut)
async def get_book_imbalance(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    limit: int = Query(default=60, ge=1),
) -> BookImbalanceOut:
    """Summarize resting liquidity pressure from stored depth snapshots.

    The mean imbalance names the dominant side, the trend says whether that
    pressure is building, and the spread is the cost of crossing the book.
    Crossed or empty snapshots are skipped and counted.
    """
    result = await _service(request).book_imbalance(tenant.id, symbol, limit)
    return BookImbalanceOut(
        symbol=symbol.strip().upper(),
        snapshots=result.snapshots,
        skipped=result.skipped,
        sources=list(result.sources),
        mean_imbalance=result.mean_imbalance,
        median_imbalance=result.median_imbalance,
        latest_imbalance=result.latest_imbalance,
        trend=result.trend,
        pressure=result.pressure,
        mean_spread_bps=result.mean_spread_bps,
        latest_spread_bps=result.latest_spread_bps,
        mid_drift_bps=result.mid_drift_bps,
        best_bid_size=result.best_bid_size,
        best_ask_size=result.best_ask_size,
        points=[
            ImbalancePointOut(
                ts_ms=point.ts_ms,
                imbalance=point.imbalance,
                spread_bps=point.spread_bps,
                mid=point.mid,
                best_bid_size=point.best_bid_size,
                best_ask_size=point.best_ask_size,
            )
            for point in result.points
        ],
    )


@router.get("/depth", response_model=DepthOut)
async def get_depth(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    limit: int = Query(default=60, ge=1),
) -> DepthOut:
    """Order-book snapshots for one symbol, oldest first.

    Every snapshot is a complete top-N book, so a client can draw a liquidity
    heatmap (price level over time) or read the imbalance series directly.
    """
    snapshots = await _service(request).get_depth(tenant.id, symbol, limit)
    return DepthOut(
        symbol=symbol.upper(),
        snapshots=[
            DepthSnapshotOut(
                ts_ms=snapshot.ts_ms,
                source=snapshot.source,
                bids=[
                    DepthLevelOut(price=level.price, size=level.size)
                    for level in snapshot.bids
                ],
                asks=[
                    DepthLevelOut(price=level.price, size=level.size)
                    for level in snapshot.asks
                ],
                imbalance=snapshot.imbalance,
            )
            for snapshot in snapshots
        ],
    )


@router.get("/liquidations", response_model=LiquidationsOut)
async def get_liquidations(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    limit: int = Query(default=60, ge=1),
) -> LiquidationsOut:
    """Forced orders for one symbol, oldest first.

    The rows are exchange-level market data, but the read is tenant-scoped
    like every other market-data route. A cascade can produce thousands of
    rows, so ``limit`` is capped by the service.
    """
    rows = await _service(request).get_liquidations(tenant.id, symbol, limit)
    return LiquidationsOut(
        symbol=symbol.strip().upper(),
        liquidations=[
            LiquidationOut(
                symbol=row.symbol,
                ts_ms=row.ts_ms,
                source=row.source,
                side=row.side,
                price=row.price,
                size=row.size,
            )
            for row in rows
        ],
    )


@router.get("/liquidations/heatmap", response_model=LiquidationHeatmapOut)
async def get_liquidation_heatmap(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    limit: int = Query(default=1000, ge=1),
    price_buckets: int = Query(default=20, ge=1, le=60),
    time_buckets: int = Query(default=40, ge=1, le=60),
) -> LiquidationHeatmapOut:
    """Forced orders folded into a price × time notional grid.

    The same tenant-scoped rows the tape reads, bucketed for the heatmap. A
    cell splits the liquidated notional by the side that was liquidated, and
    ``max_notional`` is the brightest cell so a client can scale intensity.
    """
    grid = await _service(request).liquidation_heatmap(
        tenant.id, symbol, limit, price_buckets, time_buckets
    )
    return LiquidationHeatmapOut(
        symbol=symbol.strip().upper(),
        from_ms=grid.from_ms,
        to_ms=grid.to_ms,
        price_min=grid.price_min,
        price_max=grid.price_max,
        price_buckets=grid.price_buckets,
        time_buckets=grid.time_buckets,
        max_notional=grid.max_notional,
        cells=[
            LiquidationHeatmapCellOut(
                price_bucket=cell.price_bucket,
                time_bucket=cell.time_bucket,
                long_notional=cell.long_notional,
                short_notional=cell.short_notional,
                notional=cell.notional,
                count=cell.count,
            )
            for cell in grid.cells
        ],
    )


@router.get("/replay")
async def replay_market_data(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    speed: int = Query(default=60, ge=1, le=1000),
    triggers: str = Query(default="", max_length=8192),
) -> StreamingResponse:
    """Replay a historical window as paced SSE events.

    Candles and large prints arrive in time order, each after the gap since
    the previous event divided by ``speed`` (capped so an idle window does not
    stall). ``triggers`` is an optional comma-separated list of Unix
    millisecond timestamps (from alert-service's rule evaluation); each is
    interleaved as a ``trigger`` event after the candle at that time.
    ``replay_started`` and ``replay_finished`` bracket the stream so a client
    can tell a completed replay from a dropped connection.
    """
    trigger_ms: list[int] = []
    if triggers.strip():
        try:
            trigger_ms = sorted({int(part) for part in triggers.split(",") if part.strip()})
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="triggers must be comma-separated Unix millisecond timestamps",
            ) from exc
        if any(ts < 0 for ts in trigger_ms):
            raise HTTPException(
                status_code=422, detail="triggers must not be negative"
            )

    events = await _service(request).replay(
        tenant.id, symbol, interval, from_ms, to_ms, speed, trigger_ms
    )

    def sse(event: str, data: dict[str, object]) -> str:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n"

    async def stream() -> AsyncIterator[str]:
        yield sse(
            "replay_started",
            {
                "symbol": symbol.upper(),
                "interval": interval,
                "speed": speed,
                "events": len(events),
            },
        )
        for event in events:
            if event.delay_ms > 0:
                await asyncio.sleep(event.delay_ms / 1000)
            if event.kind == "candle" and isinstance(event.data, Candle):
                candle = event.data
                yield sse(
                    "candle",
                    {
                        "open_time_ms": candle.open_time_ms,
                        "open": candle.open,
                        "high": candle.high,
                        "low": candle.low,
                        "close": candle.close,
                        "volume": candle.volume,
                        "buy_volume": candle.buy_volume,
                    },
                )
            elif event.kind == "print" and isinstance(event.data, LargePrint):
                print_ = event.data
                yield sse(
                    "print",
                    {
                        "ts_ms": print_.ts_ms,
                        "price": print_.price,
                        "size": print_.size,
                        "buy": print_.buy,
                        "notional": print_.notional,
                    },
                )
            elif event.kind == "trigger":
                yield sse("trigger", {"open_time_ms": event.at_ms})
        yield sse("replay_finished", {"events": len(events)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/orderflow", response_model=OrderFlowOut)
async def get_order_flow(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    lookback: int = Query(default=5, ge=1, le=100),
) -> OrderFlowOut:
    """Order flow for one candle range: delta, cumulative delta, divergences.

    Each row splits the bar into taker buy and sell volume. ``divergence`` marks
    a bearish bar (price higher while cumulative delta is lower) or a bullish
    one (price lower while cumulative delta is higher) against the bar
    ``lookback`` positions earlier; consecutive same-type markers collapse to
    their newest bar.
    """
    summary = await _service(request).order_flow(
        tenant.id, symbol, interval, from_ms, to_ms, lookback
    )
    return OrderFlowOut(
        symbol=symbol.upper(),
        total_delta=summary.total_delta,
        buy_volume=summary.buy_volume,
        sell_volume=summary.sell_volume,
        bullish_divergences=summary.bullish_divergences,
        bearish_divergences=summary.bearish_divergences,
        rows=[
            OrderFlowRowOut(
                open_time_ms=row.open_time_ms,
                close=row.close,
                volume=row.volume,
                buy_volume=row.buy_volume,
                sell_volume=row.sell_volume,
                delta=row.delta,
                cumulative_delta=row.cumulative_delta,
                buy_ratio=row.buy_ratio,
                divergence=row.divergence,
            )
            for row in summary.rows
        ],
    )


@router.get("/footprint", response_model=FootprintOut)
async def get_footprint(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    bins: int = Query(default=48, ge=10, le=200),
    min_delta_ratio: float = Query(default=0.6, ge=0, le=1),
) -> FootprintOut:
    """Per-price-bucket footprint from the raw tick archive.

    Each bar's archived ticks are bucketed on a shared price grid and scaled
    onto the candle's own ``volume``/``buy_volume``, so the buckets reconcile
    with the candle store. ``absorption`` marks a bar whose delta is at least
    ``min_delta_ratio`` of its volume against a flat or opposite close move.
    The route answers 503 when the tick archive is not configured.
    """
    report = await _service(request).get_footprint(
        tenant.id, symbol, interval, from_ms, to_ms, bins, min_delta_ratio
    )
    return FootprintOut(
        symbol=report.symbol,
        interval=report.interval,
        from_ms=report.from_ms,
        to_ms=report.to_ms,
        bins=report.bins,
        bucket_size=report.bucket_size,
        price_low=report.price_low,
        price_high=report.price_high,
        bars=[
            FootprintBarOut(
                open_time_ms=bar.open_time_ms,
                close=bar.close,
                volume=bar.volume,
                buy_volume=bar.buy_volume,
                sell_volume=bar.sell_volume,
                delta=bar.delta,
                delta_ratio=bar.delta_ratio,
                absorption=bar.absorption,
                levels=[
                    FootprintLevelOut(
                        price_low=level.price_low,
                        price_high=level.price_high,
                        buy_volume=level.buy_volume,
                        sell_volume=level.sell_volume,
                        delta=level.delta,
                    )
                    for level in bar.levels
                ],
            )
            for bar in report.bars
        ],
        total_delta=report.total_delta,
        buy_volume=report.buy_volume,
        sell_volume=report.sell_volume,
        bullish_absorptions=report.bullish_absorptions,
        bearish_absorptions=report.bearish_absorptions,
    )


@router.get("/volume-profile", response_model=VolumeProfileOut)
async def get_volume_profile(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    bins: int = Query(default=volume_profile.DEFAULT_BINS),
    value_area: float = Query(default=volume_profile.DEFAULT_VALUE_AREA),
) -> VolumeProfileOut:
    """Volume distributed across price, with POC and value area.

    Each bar's volume is spread over its high-low range, so the histogram is a
    reconstruction from OHLCV rather than tick-level data. The value area is
    the contiguous band around the POC holding ``value_area`` percent of the
    window volume.
    """
    profile = await _service(request).volume_profile(
        tenant.id, symbol, interval, from_ms, to_ms, bins, value_area
    )
    return VolumeProfileOut(
        symbol=symbol.strip().upper(),
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        bins=[
            VolumeBinOut(
                price_low=row.price_low,
                price_high=row.price_high,
                volume=row.volume,
                buy_volume=row.buy_volume,
                sell_volume=row.sell_volume,
            )
            for row in profile.bins
        ],
        poc=profile.poc,
        value_area_low=profile.value_area_low,
        value_area_high=profile.value_area_high,
        total_volume=profile.total_volume,
        buy_volume=profile.buy_volume,
        sell_volume=profile.sell_volume,
    )


@router.get("/symbols", response_model=SymbolsOut)
async def list_symbols(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> SymbolsOut:
    symbols = await _service(request).list_symbols(tenant.id)
    return SymbolsOut(symbols=symbols)


@router.get("/symbols/search", response_model=SymbolSearchOut)
async def search_symbols(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    q: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
) -> SymbolSearchOut:
    summaries = await _service(request).search_symbols(tenant.id, q, limit)
    return SymbolSearchOut(
        symbols=[
            SymbolSummaryOut(
                symbol=s.symbol,
                first_open_time_ms=s.first_open_time_ms,
                last_open_time_ms=s.last_open_time_ms,
                candle_count=s.candle_count,
                intervals=s.intervals,
            )
            for s in summaries
        ]
    )


@router.get("/assets/search", response_model=AssetSearchOut)
async def search_assets_for_watchlist(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    q: str = Query(min_length=2, max_length=100),
) -> AssetSearchOut:
    try:
        available_symbols = await _service(request).list_symbols(tenant.id)
        coins = await search_assets(
            q, available_symbols, request.app.state.settings.coingecko_api_key
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Asset search provider is unavailable"
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Asset search provider is unavailable"
        ) from exc
    return AssetSearchOut.model_validate({"coins": coins})


@router.get("/admin/market-pairs/search", response_model=MarketPairSearchOut)
async def search_market_pairs_for_admin(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    q: str = Query(min_length=2, max_length=100),
) -> MarketPairSearchOut:
    del tenant  # Gateway enforces the realm admin role before proxying this route.
    try:
        coins = await search_market_pairs(
            q, request.app.state.settings.coingecko_api_key
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Market search providers are unavailable"
        ) from exc
    return MarketPairSearchOut.model_validate({"coins": coins})


@router.get("/candles/export")
async def export_candles(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    symbol: str = Query(min_length=1),
    interval: IntervalParam = "1m",
    from_ms: FromMsParam = 0,
    to_ms: ToMsParam = 2**63 - 1,
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    candles = await _service(request).get_candles(
        tenant.id, symbol, interval, from_ms, to_ms
    )

    if fmt == "json":
        payload = [
            {
                "open_time_ms": c.open_time_ms,
                "open_time": datetime.fromtimestamp(
                    c.open_time_ms / 1000, tz=UTC
                ).isoformat(),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "buy_volume": c.buy_volume,
            }
            for c in candles
        ]
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{symbol}_{interval}_candles.json"'
            },
        )

    # Default: CSV
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "open_time_ms",
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "buy_volume",
    ])
    for c in candles:
        ts = datetime.fromtimestamp(c.open_time_ms / 1000, tz=UTC).isoformat()
        writer.writerow([
            c.open_time_ms,
            ts,
            c.open,
            c.high,
            c.low,
            c.close,
            c.volume,
            c.buy_volume,
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{symbol}_{interval}_candles.csv"'
        },
    )


@router.post("/portfolio-valuation", response_model=PortfolioValuationOut)
async def value_portfolio(
    body: PortfolioValuationRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> PortfolioValuationOut:
    """Mark a set of holdings to the latest candle closes.

    The command service owns the stored positions; this endpoint only prices
    them, so the portfolio page reads positions from command-service and posts
    them here. A symbol without candles is reported in ``missing_symbols``
    instead of being valued at zero.
    """
    result = await _service(request).value_portfolio(
        tenant.id,
        [
            portfolio.Holding(
                symbol=holding.symbol,
                side=holding.side,
                quantity=holding.quantity,
                average_cost=holding.average_cost,
            )
            for holding in body.positions
        ],
        body.interval,
    )
    return PortfolioValuationOut(
        as_of_ms=result.as_of_ms,
        positions=[
            PortfolioPositionValuationOut(
                symbol=position.symbol,
                side=position.side,
                quantity=position.quantity,
                average_cost=position.average_cost,
                price=position.price,
                market_value=position.market_value,
                cost_basis=position.cost_basis,
                unrealized_pnl=position.unrealized_pnl,
                unrealized_pnl_pct=position.unrealized_pnl_pct,
                allocation_pct=position.allocation_pct,
            )
            for position in result.positions
        ],
        total_market_value=result.total_market_value,
        total_cost_basis=result.total_cost_basis,
        total_unrealized_pnl=result.total_unrealized_pnl,
        missing_symbols=list(result.missing_symbols),
    )


@router.post("/portfolio-rebalance", response_model=RebalanceOut)
async def portfolio_rebalance(
    body: RebalanceIn,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> RebalanceOut:
    """Stateless rebalance plan: current weights and buy/sell deltas to reach targets."""
    from app.domain import rebalance as rebalance_domain
    try:
        result = rebalance_domain.plan(
            [rebalance_domain.HoldingInput(p.symbol, p.side, p.quantity, p.price) for p in body.positions],
            [rebalance_domain.TargetInput(t.symbol, t.weight) for t in (body.targets or [])] if body.targets is not None else None,
            body.mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RebalanceOut(
        total_value=result.total_value,
        rows=[RebalanceRowOut(**r.__dict__) for r in result.rows],
    )

@router.post("/portfolio-drift", response_model=PortfolioDriftOut)
async def portfolio_drift(
    body: PortfolioDriftIn,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> PortfolioDriftOut:
    """Stateless drift report: current vs target weights and max absolute drift."""
    from app.domain import portfolio_drift as drift_domain
    try:
        result = drift_domain.compute(
            [drift_domain.HoldingInput(p.symbol, p.side, p.quantity, p.price) for p in body.positions],
            [drift_domain.TargetInput(t.symbol, t.weight) for t in (body.targets or [])] if body.targets is not None else None,
            body.mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PortfolioDriftOut(
        total_value=result.total_value,
        max_abs_drift_pct=result.max_abs_drift_pct,
        rows=[PortfolioDriftRowOut(**r.__dict__) for r in result.rows],
    )


@router.post("/portfolio-risk", response_model=PortfolioRiskOut)
async def portfolio_risk(
    body: PortfolioRiskRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> PortfolioRiskOut:
    """Concentration, historical VaR, and benchmark beta for a set of holdings.

    Like valuation, this only prices what command-service stores: the page
    reads positions from command-service and posts them here. The benchmark
    and every holding are read from stored closes over one bounded window.
    """
    result = await _service(request).portfolio_risk(
        tenant.id,
        [
            portfolio.Holding(
                symbol=holding.symbol,
                side=holding.side,
                quantity=holding.quantity,
                average_cost=holding.average_cost,
            )
            for holding in body.positions
        ],
        body.interval,
        body.benchmark,
        body.lookback,
    )
    return PortfolioRiskOut(
        as_of_ms=result.as_of_ms,
        bars=result.bars,
        holdings=result.holdings,
        top_holding_pct=result.top_holding_pct,
        hhi=result.hhi,
        var_95_pct=result.var_95_pct,
        var_95=result.var_95,
        beta=result.beta,
        benchmark=result.benchmark,
        missing_symbols=list(result.missing_symbols),
    )


@router.post("/portfolio-stress", response_model=PortfolioStressOut)
async def portfolio_stress(
    body: PortfolioStressRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> PortfolioStressOut:
    """Reprice holdings under a benchmark shock and per-symbol overrides.

    Like valuation and risk, this prices the positions the page reads from
    command-service; no orders are placed and unknown symbols are reported in
    ``missing_symbols`` rather than valued at zero.
    """
    result = await _service(request).portfolio_stress(
        tenant.id,
        [
            portfolio.Holding(
                symbol=holding.symbol,
                side=holding.side,
                quantity=holding.quantity,
                average_cost=holding.average_cost,
            )
            for holding in body.positions
        ],
        body.interval,
        body.benchmark,
        body.benchmark_shock_pct,
        body.shocks,
    )
    return PortfolioStressOut(
        as_of_ms=result.as_of_ms,
        benchmark=result.benchmark,
        benchmark_shock_pct=result.benchmark_shock_pct,
        positions=[
            StressPositionOut(
                symbol=row.symbol,
                side=row.side,
                quantity=row.quantity,
                base_price=row.base_price,
                shocked_price=row.shocked_price,
                base_value=row.base_value,
                shocked_value=row.shocked_value,
                pnl=row.pnl,
                base_weight_pct=row.base_weight_pct,
                shocked_weight_pct=row.shocked_weight_pct,
            )
            for row in result.positions
        ],
        base_market_value=result.base_market_value,
        stressed_market_value=result.stressed_market_value,
        pnl=result.pnl,
        pnl_pct=result.pnl_pct,
        missing_symbols=list(result.missing_symbols),
    )


def _anomaly_out(hit: anomaly.AnomalyHit) -> AnomalyOut:
    return AnomalyOut(
        symbol=hit.symbol,
        kind=hit.kind,
        open_time_ms=hit.open_time_ms,
        price=hit.price,
        value=hit.value,
        mean=hit.mean,
        stddev=hit.stddev,
        score=hit.score,
        severity=hit.severity,
    )


@router.get("/anomalies", response_model=list[AnomalyOut])
async def get_anomalies(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=30),
    sigma: float = Query(default=anomaly.DEFAULT_SIGMA),
    benchmark: str = Query(default="BTCUSDT", max_length=32),
    symbol: str | None = Query(default=None, max_length=32),
    to_ms: int | None = Query(default=None),
) -> list[AnomalyOut]:
    """Rank unusual events across every tracked symbol.

    ``sigma`` is the z-score threshold (0.5-5), ``benchmark`` enables the
    spread detector, and ``symbol`` also scans that symbol's large prints.
    """
    hits = await _service(request).scan_anomalies(
        tenant.id, interval, days, sigma, benchmark, symbol, to_ms
    )
    return [_anomaly_out(hit) for hit in hits]


@router.get("/anomalies/stream")
async def stream_anomalies(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    interval: IntervalParam = "1h",
    days: int = Query(default=7, ge=1, le=30),
    sigma: float = Query(default=anomaly.DEFAULT_SIGMA),
    benchmark: str = Query(default="BTCUSDT", max_length=32),
    symbol: str | None = Query(default=None, max_length=32),
    to_ms: int | None = Query(default=None),
    once: bool = Query(default=False),
    every_seconds: float = Query(default=5.0, ge=0.1, le=60.0),
) -> StreamingResponse:
    """Live radar feed as server-sent events.

    Each frame carries one hit not yet sent on this connection; the ranked
    scan repeats every ``every_seconds``. ``once=true`` streams a single scan
    and closes, so the endpoint is testable without a timer.
    """
    service = _service(request)

    async def scan() -> list[anomaly.AnomalyHit]:
        return await service.scan_anomalies(
            tenant.id, interval, days, sigma, benchmark, symbol, to_ms
        )

    async def frames() -> AsyncIterator[str]:
        async for fresh in anomaly.stream_hits(
            scan, every_seconds=every_seconds, once=once
        ):
            if not fresh:
                yield ": keep-alive\n\n"
                continue
            for hit in fresh:
                yield f"event: anomaly\ndata: {json.dumps(asdict(hit))}\n\n"

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
