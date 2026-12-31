"""Cross-symbol correlation and relative strength over one window.

Every symbol's candles come from the same tenant-scoped read the screener uses.
Two symbols are correlated on the open times they share: closes are aligned by
bar, converted to log returns, and compared with Pearson's coefficient. A pair
with too few shared bars, or with a flat price on either side, reports no
correlation instead of a number built from noise. Relative strength compares
each symbol's window return with a benchmark's.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.models import Candle

MIN_BARS = 5
MAX_BARS = 500
DEFAULT_MIN_BARS = 20
# Pairs at or above this coefficient are joined into one cluster. It is a
# presentation grouping, not a statistical threshold: a cluster says "these
# tend to move together in this window", not that the link is significant.
CLUSTER_THRESHOLD = 0.7


@dataclass(frozen=True)
class CorrelationPair:
    """One pair of symbols; the matrix is the upper triangle including ``a == b``."""

    a: str
    b: str
    correlation: float | None
    # Number of aligned log returns behind the coefficient.
    overlap: int


@dataclass(frozen=True)
class RelativeStrength:
    """A symbol's window return against the benchmark, in percentage points."""

    symbol: str
    return_pct: float | None
    benchmark_return_pct: float | None
    excess_pct: float | None


@dataclass(frozen=True)
class CorrelationMatrix:
    symbols: tuple[str, ...]
    pairs: tuple[CorrelationPair, ...]
    relative_strength: tuple[RelativeStrength, ...]
    # Connected groups at or above CLUSTER_THRESHOLD: members alphabetical,
    # groups by size then first member. Singletons are included.
    clusters: tuple[tuple[str, ...], ...]


def checked_min_bars(min_bars: int) -> int:
    if min_bars < MIN_BARS or min_bars > MAX_BARS:
        raise ValueError(f"min_bars must be between {MIN_BARS} and {MAX_BARS}")
    return min_bars


def compute(
    series: dict[str, list[Candle]],
    benchmark: str,
    min_bars: int = DEFAULT_MIN_BARS,
) -> CorrelationMatrix:
    """Correlate every symbol pair and rank relative strength.

    Symbols without candles are left out. The pair list is the upper triangle
    (``a <= b``), so a client mirrors it into a square matrix.
    """
    closes = {
        symbol: {candle.open_time_ms: candle.close for candle in candles if candle.close > 0}
        for symbol, candles in series.items()
        if candles
    }
    symbols = tuple(sorted(closes))
    pairs = tuple(
        _pair(a, b, closes[a], closes[b], min_bars)
        for i, a in enumerate(symbols)
        for b in symbols[i:]
    )
    benchmark_return = _window_return(closes.get(benchmark, {}))
    relative = tuple(
        _relative(symbol, closes[symbol], benchmark_return) for symbol in symbols
    )
    return CorrelationMatrix(
        symbols=symbols,
        pairs=pairs,
        relative_strength=relative,
        clusters=_clusters(symbols, pairs),
    )


def _clusters(
    symbols: tuple[str, ...],
    pairs: tuple[CorrelationPair, ...],
    threshold: float = CLUSTER_THRESHOLD,
) -> tuple[tuple[str, ...], ...]:
    """Group symbols connected by strongly correlated pairs.

    A union-find over the reported coefficients: two symbols share a group
    when the coefficient between them is at least ``threshold``. A null
    coefficient never joins anything, and the ordering is fixed (members
    alphabetically, groups by size then first member), so the same matrix always
    produces the same grouping regardless of input order.
    """
    parent = {symbol: symbol for symbol in symbols}

    def find(symbol: str) -> str:
        while parent[symbol] != symbol:
            parent[symbol] = parent[parent[symbol]]
            symbol = parent[symbol]
        return symbol

    for pair in pairs:
        if pair.a == pair.b or pair.correlation is None:
            continue
        if pair.correlation < threshold:
            continue
        root_a, root_b = find(pair.a), find(pair.b)
        if root_a != root_b:
            # Smaller name becomes the root so the structure is deterministic.
            if root_a < root_b:
                parent[root_b] = root_a
            else:
                parent[root_a] = root_b

    groups: dict[str, list[str]] = {}
    for symbol in symbols:
        groups.setdefault(find(symbol), []).append(symbol)
    return tuple(
        sorted(
            (tuple(sorted(members)) for members in groups.values()),
            key=lambda members: (-len(members), members[0]),
        )
    )


def _pair(
    a: str,
    b: str,
    closes_a: dict[int, float],
    closes_b: dict[int, float],
    min_bars: int,
) -> CorrelationPair:
    correlation, overlap = _correlation(closes_a, closes_b, min_bars)
    return CorrelationPair(a=a, b=b, correlation=correlation, overlap=overlap)


def _correlation(
    closes_a: dict[int, float], closes_b: dict[int, float], min_bars: int
) -> tuple[float | None, int]:
    times = sorted(set(closes_a) & set(closes_b))
    returns_a = [math.log(closes_a[t] / closes_a[p]) for p, t in itertools.pairwise(times)]
    returns_b = [math.log(closes_b[t] / closes_b[p]) for p, t in itertools.pairwise(times)]
    overlap = len(returns_a)
    if overlap < min_bars:
        return None, overlap

    mean_a = math.fsum(returns_a) / overlap
    mean_b = math.fsum(returns_b) / overlap
    cov = math.fsum((x - mean_a) * (y - mean_b) for x, y in zip(returns_a, returns_b))
    var_a = math.fsum((x - mean_a) ** 2 for x in returns_a)
    var_b = math.fsum((y - mean_b) ** 2 for y in returns_b)
    if var_a <= 0 or var_b <= 0:
        return None, overlap
    # Clamp floating error so a perfectly matched pair reads exactly 1.
    return max(-1.0, min(1.0, cov / math.sqrt(var_a * var_b))), overlap


def _window_return(closes: dict[int, float]) -> float | None:
    """Percentage change from the first to the last close in the window."""
    if len(closes) < 2:
        return None
    times = sorted(closes)
    first = closes[times[0]]
    last = closes[times[-1]]
    if first <= 0:
        return None
    return (last / first - 1.0) * 100.0


def _relative(
    symbol: str, closes: dict[int, float], benchmark_return: float | None
) -> RelativeStrength:
    return_pct = _window_return(closes)
    excess = (
        return_pct - benchmark_return
        if return_pct is not None and benchmark_return is not None
        else None
    )
    return RelativeStrength(
        symbol=symbol,
        return_pct=return_pct,
        benchmark_return_pct=benchmark_return,
        excess_pct=excess,
    )
