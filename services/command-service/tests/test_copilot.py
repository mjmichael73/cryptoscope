"""Copilot: tool selection, context building, and the chat routes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, ClassVar, Self

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.domain import copilot
from app.domain.errors import RateLimitedError, ValidationError
from app.domain.models import AlertRule, LlmUsage
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestToolSelection:
    def test_parses_a_json_request_wrapped_in_prose(self) -> None:
        call = copilot.parse_tool_request(
            'Sure: {"tool": "indicator", "symbol": "ethusdt", "interval": "1h", "indicator": "rsi"} done'
        )
        assert call == copilot.ToolCall(
            tool="indicator", symbol="ETHUSDT", interval="1h", indicator="rsi"
        )

    def test_rejects_unknown_tools_and_malformed_json(self) -> None:
        assert copilot.parse_tool_request('{"tool": "delete_everything"}') is None
        assert copilot.parse_tool_request("not json at all") is None
        assert copilot.parse_tool_request('{"tool": ' ) is None

    def test_drops_unusable_optional_fields(self) -> None:
        call = copilot.parse_tool_request(
            '{"tool": "indicator", "symbol": "hello", "interval": "7m", "indicator": "banana"}'
        )
        assert call == copilot.ToolCall(tool="indicator")

    def test_fallback_reads_intent_from_the_question(self) -> None:
        assert copilot.fallback_tool("What is the RSI on btcusdt 1h?").tool == "indicator"
        assert copilot.fallback_tool("Show the screener").tool == "screener"
        assert copilot.fallback_tool("Any whale prints?").tool == "large_prints"
        assert copilot.fallback_tool("How deep is the book?").tool == "depth"
        assert copilot.fallback_tool("What is the delta?").tool == "orderflow"
        assert copilot.fallback_tool("ETHUSDT price?").tool == "candles"
        assert copilot.fallback_tool("Which symbols are tracked?").tool == "symbols"
        assert copilot.fallback_tool("hello there") is None

    def test_tool_paths_carry_only_relevant_parameters(self) -> None:
        path, params = copilot.tool_path(
            copilot.ToolCall(tool="depth", symbol="BTCUSDT", interval="1h")
        )
        assert path == "/v1/depth"
        assert params == {"symbol": "BTCUSDT", "limit": "60"}

        path, params = copilot.tool_path(
            copilot.ToolCall(tool="indicator", symbol="BTCUSDT", interval="1m")
        )
        assert path == "/v1/indicators"
        assert params == {"symbol": "BTCUSDT", "interval": "1m", "type": "rsi"}

        path, params = copilot.tool_path(copilot.ToolCall(tool="screener"))
        assert (path, params) == ("/v1/screener", {})

    def test_summarizes_each_payload_shape(self) -> None:
        candles = [
            {"open_time_ms": i, "open": 1, "high": 2, "low": 1, "close": 2, "volume": 3, "buy_volume": 2}
            for i in range(30)
        ]
        assert "30 candles" in copilot.summarize("candles", candles)
        assert "No candles" in copilot.summarize("candles", [])
        assert "42" in copilot.summarize("orderflow", {
            "total_delta": 42, "buy_volume": 1, "sell_volume": 1,
            "bullish_divergences": 0, "bearish_divergences": 0, "rows": [],
        })
        assert copilot.summarize("depth", {"snapshots": []}) == "No depth captured for this symbol."
        # A shape mismatch degrades to a friendly line instead of raising.
        assert "No candles" in copilot.summarize("candles", {"nope": True})


class TestCopilotService:
    async def test_conversation_is_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        conversation_id = await service.create_copilot_conversation(TENANT_ID, "BTC")
        with pytest.raises(Exception, match="not found"):
            await service.get_copilot_conversation(OTHER_TENANT, conversation_id)

    async def test_conversation_has_a_message_cap(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        conversation_id = await service.create_copilot_conversation(TENANT_ID)
        for i in range(copilot.MAX_CONVERSATION_MESSAGES):
            await service.append_copilot_message(
                TENANT_ID, conversation_id, "user", f"message {i}"
            )
        with pytest.raises(ValidationError, match="full"):
            await service.append_copilot_message(
                TENANT_ID, conversation_id, "user", "one too many"
            )


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self) -> Any:
        return self._payload


class FakeAsyncClient:
    calls: ClassVar[list[tuple[str, dict[str, str] | None, dict[str, str] | None]]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> FakeResponse:
        FakeAsyncClient.calls.append((url, params, headers))
        return FakeResponse({"points": [{"time_ms": 1, "value": 42.0}]})


@pytest.fixture
def llm_fake(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    replies = {
        "plan": '{"tool": "indicator", "symbol": "BTCUSDT", "interval": "1m", "indicator": "rsi"}',
        "answer": "RSI is 42.",
    }

    def fake_analyze(settings: Any, prompt: str, *, system: str | None = None) -> str:
        if system == copilot.PLANNING_SYSTEM:
            return replies["plan"]
        return replies["answer"]

    monkeypatch.setattr("app.api.routes.llm.analyze", fake_analyze)
    monkeypatch.setattr("app.api.routes.httpx.AsyncClient", FakeAsyncClient)
    FakeAsyncClient.calls = []
    return replies


class TestCopilotRoutes:
    async def _conversation(self, client: AsyncClient) -> str:
        resp = await client.post(
            "/v1/copilot/conversations", headers=HEADERS, json={"title": "BTC chat"}
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    async def test_chat_turn_runs_a_tool_and_persists_both_messages(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        conversation_id = await self._conversation(client)

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "What is RSI on BTCUSDT?"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["message"]["role"] == "assistant"
        assert body["message"]["content"] == "RSI is 42."
        assert body["tool"]["tool"] == "indicator"
        assert body["tool"]["path"] == "/v1/indicators"
        assert FakeAsyncClient.calls[0][0] == "http://query-service:8001/v1/indicators"
        assert FakeAsyncClient.calls[0][2]["X-Tenant-Id"] == TENANT_ID

        history = await client.get(
            f"/v1/copilot/conversations/{conversation_id}/messages", headers=HEADERS
        )
        assert [m["role"] for m in history.json()] == ["user", "assistant"]

    async def test_malformed_plan_falls_back_to_the_question(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        llm_fake["plan"] = "I cannot make JSON today"
        conversation_id = await self._conversation(client)

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "Show me BTCUSDT"},
        )

        assert resp.status_code == 200
        assert resp.json()["tool"]["tool"] == "candles"

    async def test_a_question_without_a_tool_still_answers(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        llm_fake["plan"] = '{"tool": "nope"}'
        conversation_id = await self._conversation(client)

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "hello"},
        )

        assert resp.status_code == 200
        assert resp.json()["tool"] is None
        assert FakeAsyncClient.calls == []

    async def test_conversation_reads_are_tenant_scoped(
        self, client: AsyncClient
    ) -> None:
        conversation_id = await self._conversation(client)
        other = await client.get(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers={"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"},
        )
        assert other.status_code == 404

    async def test_message_requires_a_tenant(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/v1/copilot/conversations/missing/messages", json={"content": "hi"}
        )
        assert resp.status_code == 401


class TestCopilotBudgetService:
    async def test_usage_accumulates_per_tenant_and_the_cap_refuses_overspend(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        await service.record_llm_usage(TENANT_ID, tokens=100, cost_usd=0.01)
        await service.record_llm_usage(TENANT_ID, tokens=50, cost_usd=0.005)

        usage = await repo.get_llm_usage(TENANT_ID, datetime.now(UTC).date())
        assert usage.tokens == 150
        assert usage.cost_usd == 0.015
        # Another tenant has its own ledger row.
        assert await repo.get_llm_usage(OTHER_TENANT, datetime.now(UTC).date()) is None

        await service.check_llm_budget(
            TENANT_ID,
            projected_tokens=50,
            projected_cost_usd=0.0,
            token_limit=200,
            cost_limit_usd=0.0,
        )
        with pytest.raises(RateLimitedError, match="token budget"):
            await service.check_llm_budget(
                TENANT_ID,
                projected_tokens=51,
                projected_cost_usd=0.0,
                token_limit=200,
                cost_limit_usd=0.0,
            )
        with pytest.raises(RateLimitedError, match="cost budget"):
            await service.check_llm_budget(
                TENANT_ID,
                projected_tokens=1,
                projected_cost_usd=0.05,
                token_limit=0,
                cost_limit_usd=0.02,
            )


class TestCopilotDrafts:
    async def _conversation(self, client: AsyncClient) -> str:
        resp = await client.post(
            "/v1/copilot/conversations", headers=HEADERS, json={"title": "drafts"}
        )
        return resp.json()["id"]

    async def _draft_turn(
        self, client: AsyncClient, llm_fake: dict[str, str], plan: dict[str, Any]
    ) -> dict[str, Any]:
        llm_fake["plan"] = json.dumps(plan)
        conversation_id = await self._conversation(client)
        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "please prepare that change"},
        )
        assert resp.status_code == 200
        body = resp.json()
        body["conversation_id"] = conversation_id
        return body

    async def test_a_draft_turn_persists_a_proposal_and_lists_it(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        body = await self._draft_turn(
            client,
            llm_fake,
            {
                "tool": "draft_alert_rule",
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 100000,
                "interval": "1h",
            },
        )
        draft = body["draft"]
        assert draft["status"] == "pending"
        assert draft["kind"] == "draft_alert_rule"
        assert draft["summary"].startswith("Create alert rule: BTCUSDT above")
        assert body["message"]["tool"]["draft_id"] == draft["id"]
        assert "Nothing is written" in body["message"]["content"]

        listed = await client.get(
            f"/v1/copilot/conversations/{body['conversation_id']}/drafts",
            headers=HEADERS,
        )
        assert [d["id"] for d in listed.json()] == [draft["id"]]

    async def test_confirming_a_watchlist_draft_adds_the_symbol_once(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        created = await client.post(
            "/v1/watchlists",
            headers={**HEADERS, "Idempotency-Key": "copilot-watchlist"},
            json={"name": "main", "symbols": ["BTCUSDT"]},
        )
        watchlist_id = created.json()["id"]
        body = await self._draft_turn(
            client,
            llm_fake,
            {
                "tool": "draft_watchlist_item",
                "watchlist_id": watchlist_id,
                "symbol": "ETHUSDT",
            },
        )
        draft_id = body["draft"]["id"]
        path = (
            f"/v1/copilot/conversations/{body['conversation_id']}"
            f"/drafts/{draft_id}"
        )

        confirm = await client.post(f"{path}/confirm", headers=HEADERS)
        assert confirm.status_code == 200
        assert confirm.json()["status"] == "confirmed"
        assert confirm.json()["resource_id"] == watchlist_id

        watchlist = await client.get(f"/v1/watchlists/{watchlist_id}", headers=HEADERS)
        assert watchlist.json()["symbols"] == ["BTCUSDT", "ETHUSDT"]

        again = await client.post(f"{path}/confirm", headers=HEADERS)
        assert again.status_code == 422
        # The rejected second click changed nothing.
        watchlist = await client.get(f"/v1/watchlists/{watchlist_id}", headers=HEADERS)
        assert watchlist.json()["symbols"] == ["BTCUSDT", "ETHUSDT"]

    async def test_confirming_an_alert_rule_draft_creates_the_rule(
        self, client: AsyncClient, app, llm_fake: dict[str, str]
    ) -> None:
        body = await self._draft_turn(
            client,
            llm_fake,
            {
                "tool": "draft_alert_rule",
                "symbol": "ETHUSDT",
                "comparator": "below",
                "threshold": 1000,
            },
        )
        confirm = await client.post(
            f"/v1/copilot/conversations/{body['conversation_id']}"
            f"/drafts/{body['draft']['id']}/confirm",
            headers=HEADERS,
        )
        assert confirm.status_code == 200
        resource_id = confirm.json()["resource_id"]

        async with app.state.session_factory() as session:
            rules = (await session.execute(select(AlertRule))).scalars().all()
        assert [rule.id for rule in rules] == [resource_id]
        assert rules[0].symbol == "ETHUSDT"

    async def test_cancelling_a_draft_blocks_a_later_confirm(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        body = await self._draft_turn(
            client,
            llm_fake,
            {
                "tool": "draft_alert_rule",
                "symbol": "ETHUSDT",
                "comparator": "below",
                "threshold": 1000,
            },
        )
        path = (
            f"/v1/copilot/conversations/{body['conversation_id']}"
            f"/drafts/{body['draft']['id']}"
        )
        cancel = await client.post(f"{path}/cancel", headers=HEADERS)
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"

        confirm = await client.post(f"{path}/confirm", headers=HEADERS)
        assert confirm.status_code == 422

    async def test_another_tenant_cannot_see_or_confirm_a_draft(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        body = await self._draft_turn(
            client,
            llm_fake,
            {
                "tool": "draft_alert_rule",
                "symbol": "ETHUSDT",
                "comparator": "below",
                "threshold": 1000,
            },
        )
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
        path = (
            f"/v1/copilot/conversations/{body['conversation_id']}"
            f"/drafts/{body['draft']['id']}"
        )
        listed = await client.get(
            f"/v1/copilot/conversations/{body['conversation_id']}/drafts",
            headers=other,
        )
        assert listed.status_code == 404
        confirm = await client.post(f"{path}/confirm", headers=other)
        assert confirm.status_code == 404


class TestCopilotStreaming:
    async def test_sse_transport_emits_the_turn_events(
        self, client: AsyncClient, llm_fake: dict[str, str]
    ) -> None:
        conversation_id = (
            await client.post(
                "/v1/copilot/conversations", headers=HEADERS, json={"title": "stream"}
            )
        ).json()["id"]

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers={**HEADERS, "Accept": "text/event-stream"},
            json={"content": "What is RSI on BTCUSDT?"},
        )

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        frames = [
            json.loads(line.removeprefix("data:").strip())
            for line in resp.text.splitlines()
            if line.startswith("data:")
        ]
        types = [frame["type"] for frame in frames]
        assert types[0] == "status"
        assert "tool" in types
        assert types[-1] == "done"
        assert frames[-1]["message"]["content"] == "RSI is 42."

    async def test_sse_transport_reports_a_budget_error_as_a_frame(
        self, client: AsyncClient, app, llm_fake: dict[str, str]
    ) -> None:
        app.state.settings.llm_daily_token_limit = 10
        conversation_id = (
            await client.post(
                "/v1/copilot/conversations", headers=HEADERS, json={"title": "stream"}
            )
        ).json()["id"]

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers={**HEADERS, "Accept": "text/event-stream"},
            json={"content": "What is RSI on BTCUSDT?"},
        )

        frames = [
            json.loads(line.removeprefix("data:").strip())
            for line in resp.text.splitlines()
            if line.startswith("data:")
        ]
        assert frames[-1]["type"] == "error"
        assert "budget" in frames[-1]["detail"]

    async def test_json_transport_returns_429_over_the_cap(
        self, client: AsyncClient, app, llm_fake: dict[str, str]
    ) -> None:
        app.state.settings.llm_daily_token_limit = 10
        conversation_id = (
            await client.post(
                "/v1/copilot/conversations", headers=HEADERS, json={"title": "cap"}
            )
        ).json()["id"]

        resp = await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "What is RSI on BTCUSDT?"},
        )
        assert resp.status_code == 429
        assert "budget" in resp.json()["detail"]

    async def test_a_turn_records_usage_in_the_ledger(
        self, client: AsyncClient, app, llm_fake: dict[str, str]
    ) -> None:
        conversation_id = (
            await client.post(
                "/v1/copilot/conversations", headers=HEADERS, json={"title": "ledger"}
            )
        ).json()["id"]
        await client.post(
            f"/v1/copilot/conversations/{conversation_id}/messages",
            headers=HEADERS,
            json={"content": "What is RSI on BTCUSDT?"},
        )

        async with app.state.session_factory() as session:
            rows = (await session.execute(select(LlmUsage))).scalars().all()
        assert len(rows) == 1
        assert rows[0].tokens > 0
        assert rows[0].tenant_id == TENANT_ID
