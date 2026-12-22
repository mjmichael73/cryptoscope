"""Strategy comparison: the pure ranking and the ranking route."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.strategy import StrategyResult
from app.domain.strategy_compare import bar_sharpe, rank_comparisons

TENANT = "11111111-1111-1111-1111-111111111111"
MINUTE = 60_000


def condition(comparator: str, threshold: float) -> dict[str, Any]:
    return {
        "type": "condition",
        "symbol": "BTCUSDT",
        "comparator": comparator,
        "threshold": threshold,
    }


def result(
    return_pct: float,
    *,
    drawdown: float = 1.0,
    curve: list[tuple[int, float]] | None = None,
) -> StrategyResult:
    return StrategyResult(
        fills=[],
        trades=[],
        equity_curve=curve
        or [(0, 10_000.0), (MINUTE, 10_000.0 * (1 + return_pct / 100))],
        final_equity=10_000.0 * (1 + return_pct / 100),
        total_return_pct=return_pct,
        win_rate_pct=None,
        max_drawdown_pct=drawdown,
    )


class TestBarSharpe:
    def test_short_or_flat_curves_have_no_ratio(self) -> None:
        assert bar_sharpe([]) is None
        assert bar_sharpe([(0, 100.0), (1, 101.0)]) is None
        assert bar_sharpe([(0, 100.0), (1, 100.0), (2, 100.0)]) is None

    def test_steady_growth_is_positive(self) -> None:
        assert bar_sharpe([(0, 100.0), (1, 101.0), (2, 102.0)]) > 0

    def test_noisy_curve_has_lower_sharpe_than_a_steady_one(self) -> None:
        steady = bar_sharpe([(0, 100.0), (1, 101.0), (2, 102.0), (3, 103.0)])
        noisy = bar_sharpe([(0, 100.0), (1, 110.0), (2, 100.0), (3, 110.0)])
        assert steady is not None and noisy is not None
        assert steady > noisy


class TestRankComparisons:
    def test_ranks_by_return_then_drawdown(self) -> None:
        rows = rank_comparisons(
            [
                ("b", "Beta", "BTCUSDT", "1m", result(5.0, drawdown=2.0)),
                ("a", "Alpha", "ETHUSDT", "5m", result(10.0, drawdown=4.0)),
                ("c", "Gamma", "BTCUSDT", "1m", result(5.0, drawdown=1.0)),
            ]
        )

        assert [row.strategy_id for row in rows] == ["a", "c", "b"]
        assert rows[0].name == "Alpha"
        assert rows[0].symbol == "ETHUSDT"

    def test_a_tie_on_return_and_drawdown_prefers_the_better_sharpe(self) -> None:
        steady = result(0.0, curve=[(0, 100.0), (1, 101.0), (2, 102.0), (3, 103.0)])
        noisy = result(0.0, curve=[(0, 100.0), (1, 110.0), (2, 100.0), (3, 110.0)])

        rows = rank_comparisons(
            [
                ("noisy", "Noisy", "BTCUSDT", "1m", noisy),
                ("steady", "Steady", "BTCUSDT", "1m", steady),
            ]
        )

        assert [row.strategy_id for row in rows] == ["steady", "noisy"]


class _FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._rows)


def _where_values(clause: Any) -> dict[str, Any]:
    """The column -> bound value pairs of a WHERE clause, best effort."""
    values: dict[str, Any] = {}
    if clause is None:
        return values
    clauses = getattr(clause, "clauses", None)
    if clauses is not None:
        for part in clauses:
            values.update(_where_values(part))
        return values
    left = getattr(clause, "left", None)
    right = getattr(clause, "right", None)
    name = getattr(left, "name", None)
    if name and hasattr(right, "value"):
        values[name] = right.value
    return values


class _FakeSession:
    def __init__(self, rows: list[Any], seen: dict[str, Any]) -> None:
        self._rows = rows
        self._seen = seen

    async def execute(self, query: Any) -> _FakeResult:
        self._seen.update(_where_values(query.whereclause))
        return _FakeResult(self._rows)

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _strategy(strategy_id: str, name: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=strategy_id,
        tenant_id=TENANT,
        name=name,
        symbol="BTCUSDT",
        interval="1m",
        entry_expression=condition("above", 100.0),
        exit_expression=condition("below", 1.0),
        position_size=1.0,
    )


def _app(rows: list[Any], seen: dict[str, Any]) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.settings = SimpleNamespace(
        query_service_url="http://query-service:8000",
        internal_auth_token="shared",
    )
    application.state.session_factory = lambda: _FakeSession(rows, seen)
    return application


async def _post(application: FastAPI, payload: dict[str, Any]) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT},
    ) as client:
        return await client.post("/v1/strategy-comparisons", json=payload)


class TestStrategyComparisonRoute:
    async def test_ranks_the_requested_strategies_with_one_read_per_series(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[dict[str, Any]] = []

        async def fake_fetch(
            client: Any, settings: Any, **kwargs: Any
        ) -> list[tuple[int, float]]:
            calls.append(kwargs)
            return [(0, 100.0), (MINUTE, 110.0)]

        monkeypatch.setattr("app.api.routes.fetch_closes", fake_fetch)
        seen: dict[str, Any] = {}
        application = _app([_strategy("s1", "One"), _strategy("s2", "Two")], seen)

        resp = await _post(
            application, {"strategy_ids": ["s1", "s2"], "days": 1}
        )

        assert resp.status_code == 200
        body = resp.json()
        assert [row["strategy_id"] for row in body["rows"]] == ["s1", "s2"]
        assert body["rows"][0]["name"] == "One"
        # Both strategies trade the same series, so it is read once.
        assert len(calls) == 1
        assert seen["tenant_id"] == TENANT
        assert seen["id"] == ["s1", "s2"]

    async def test_unknown_or_foreign_strategy_is_not_found(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def unexpected(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("must not fetch candles when a strategy is missing")

        monkeypatch.setattr("app.api.routes.fetch_closes", unexpected)
        application = _app([_strategy("s1", "One")], {})

        resp = await _post(application, {"strategy_ids": ["s1", "s2"], "days": 1})

        assert resp.status_code == 404

    async def test_empty_candle_range_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def empty_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
            return []

        monkeypatch.setattr("app.api.routes.fetch_closes", empty_fetch)
        application = _app([_strategy("s1", "One"), _strategy("s2", "Two")], {})

        resp = await _post(application, {"strategy_ids": ["s1", "s2"], "days": 1})

        assert resp.status_code == 422
        assert "no candles" in resp.json()["detail"]

    async def test_one_strategy_id_is_rejected(self) -> None:
        application = _app([_strategy("s1", "One")], {})

        resp = await _post(application, {"strategy_ids": ["s1"], "days": 7})

        assert resp.status_code == 422
