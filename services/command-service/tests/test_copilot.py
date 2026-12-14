"""Copilot: tool selection, context building, and the chat routes."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.domain import copilot
from app.domain.errors import ValidationError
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
    calls: list[tuple[str, dict[str, str] | None, dict[str, str] | None]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> FakeAsyncClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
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
