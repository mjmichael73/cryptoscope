"""LLM provider request shapes, header assembly, and error mapping."""

from __future__ import annotations

import json
import urllib.error
from typing import Any, Self

import pytest
from fastapi import HTTPException

from app.infra import llm
from app.settings import Settings


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload).encode()


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {"llm_api_key": "secret", "llm_auth_required": True}
    base.update(overrides)
    return Settings(**base)


def capture(monkeypatch, payload: Any) -> list[tuple[Any, int]]:
    captured: list[tuple[Any, int]] = []

    def fake_open(request, timeout):
        captured.append((request, timeout))
        return FakeResponse(payload)

    monkeypatch.setattr(llm, "_open", fake_open)
    return captured


def request_for(monkeypatch, settings: Settings, payload: Any) -> Any:
    captured = capture(monkeypatch, payload)
    llm.analyze(settings, "chart data")
    request, timeout = captured[0]
    assert timeout == 60
    return request


def headers_of(request) -> dict[str, str]:
    return {key.lower(): value for key, value in request.header_items()}


def body_of(request) -> dict[str, Any]:
    return json.loads(request.data)


OPENAI_PAYLOAD = {"choices": [{"message": {"content": "analysis"}}]}


def test_openai_request_shape(monkeypatch):
    request = request_for(monkeypatch, make_settings(), OPENAI_PAYLOAD)

    assert request.full_url == "https://api.openai.com/v1/chat/completions"
    body = body_of(request)
    assert body["model"] == "gpt-4o-mini"
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "chart data"
    assert body["max_tokens"] == 1200
    assert headers_of(request)["authorization"] == "Bearer secret"


def test_openai_url_keeps_a_full_path(monkeypatch):
    settings = make_settings(llm_base_url="https://proxy/v1/chat/completions")

    request = request_for(monkeypatch, settings, OPENAI_PAYLOAD)

    assert request.full_url == "https://proxy/v1/chat/completions"


def test_anthropic_request_shape(monkeypatch):
    settings = make_settings(llm_api_format="anthropic", llm_model="claude-x")
    payload = {"content": [{"type": "text", "text": "analysis"}]}

    request = request_for(monkeypatch, settings, payload)

    assert request.full_url == "https://api.openai.com/v1/messages"
    body = body_of(request)
    assert body["model"] == "claude-x"
    assert "system" in body
    assert body["messages"] == [{"role": "user", "content": "chart data"}]
    headers = headers_of(request)
    assert headers["x-api-key"] == "secret"
    assert headers["anthropic-version"] == "2023-06-01"


def test_anthropic_url_keeps_a_full_path(monkeypatch):
    settings = make_settings(
        llm_api_format="anthropic", llm_base_url="https://proxy/v1/messages"
    )

    request = request_for(monkeypatch, settings, {"content": [{"type": "text", "text": "a"}]})

    assert request.full_url == "https://proxy/v1/messages"


def test_google_request_shape(monkeypatch):
    settings = make_settings(
        llm_api_format="google",
        llm_model="models/gemini-pro",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    payload = {"candidates": [{"content": {"parts": [{"text": "analysis"}]}}]}

    request = request_for(monkeypatch, settings, payload)

    assert request.full_url == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-pro:generateContent"
    )
    body = body_of(request)
    assert body["contents"][0]["parts"][0]["text"] == "chart data"
    assert "systemInstruction" in body
    assert headers_of(request)["x-goog-api-key"] == "secret"


def test_google_url_keeps_a_generate_content_path(monkeypatch):
    settings = make_settings(
        llm_api_format="google",
        llm_base_url="https://generative.example/models/x:generateContent",
    )

    request = request_for(
        monkeypatch, settings, {"candidates": [{"content": {"parts": [{"text": "a"}]}}]}
    )

    assert request.full_url == "https://generative.example/models/x:generateContent"


def test_openai_responses_request_shape(monkeypatch):
    settings = make_settings(llm_api_format="openai_responses")

    request = request_for(monkeypatch, settings, {"output_text": "analysis"})

    assert request.full_url == "https://api.openai.com/v1/responses"
    body = body_of(request)
    assert body["input"] == "chart data"
    assert "instructions" in body
    assert body["max_output_tokens"] == 1200


def test_openai_responses_url_keeps_a_full_path(monkeypatch):
    settings = make_settings(
        llm_api_format="openai_responses", llm_base_url="https://proxy/v1/responses"
    )

    request = request_for(monkeypatch, settings, {"output_text": "a"})

    assert request.full_url == "https://proxy/v1/responses"


def test_custom_auth_header_and_scheme_override_the_defaults(monkeypatch):
    settings = make_settings(llm_auth_header="X-My-Key", llm_auth_scheme="Token")

    request = request_for(monkeypatch, settings, OPENAI_PAYLOAD)

    assert headers_of(request)["x-my-key"] == "Token secret"


def test_extra_headers_are_merged(monkeypatch):
    settings = make_settings(llm_extra_headers='{"X-Trace": "on"}')

    request = request_for(monkeypatch, settings, OPENAI_PAYLOAD)

    assert headers_of(request)["x-trace"] == "on"


@pytest.mark.parametrize("extra", ['{"X": 1}', "{nope"])
def test_invalid_extra_headers_raise_503(monkeypatch, extra):
    capture(monkeypatch, OPENAI_PAYLOAD)

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(llm_extra_headers=extra), "chart")

    assert raised.value.status_code == 503


def test_unknown_api_format_raises_503(monkeypatch):
    capture(monkeypatch, OPENAI_PAYLOAD)

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(llm_api_format="weird"), "chart")

    assert raised.value.status_code == 503
    assert "LLM_API_FORMAT" in raised.value.detail


def test_missing_key_with_auth_required_raises_503(monkeypatch):
    capture(monkeypatch, OPENAI_PAYLOAD)

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(llm_api_key=""), "chart")

    assert raised.value.status_code == 503
    assert "LLM_API_KEY" in raised.value.detail


def test_missing_key_is_allowed_when_auth_is_not_required(monkeypatch):
    captured = capture(monkeypatch, OPENAI_PAYLOAD)

    assert (
        llm.analyze(make_settings(llm_api_key="", llm_auth_required=False), "chart")
        == "analysis"
    )
    assert len(captured) == 1


@pytest.mark.parametrize(
    ("api_format", "payload", "expected"),
    [
        ("openai", {"choices": [{"message": {"content": "analysis"}}]}, "analysis"),
        (
            "anthropic",
            {"content": [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "x"}]},
            "a",
        ),
        (
            "google",
            {"candidates": [{"content": {"parts": [{"text": "a"}, {"text": "b"}]}}]},
            "a\nb",
        ),
        ("openai_responses", {"output_text": "analysis"}, "analysis"),
        (
            "openai_responses",
            {"output": [{"content": [{"text": "a"}, {"text": "b"}]}]},
            "a\nb",
        ),
    ],
)
def test_content_extraction_per_format(monkeypatch, api_format, payload, expected):
    capture(monkeypatch, payload)

    assert llm.analyze(make_settings(llm_api_format=api_format), "chart") == expected


def test_empty_content_raises_502(monkeypatch):
    capture(monkeypatch, {"choices": [{"message": {"content": "   "}}]})

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(), "chart")

    assert raised.value.status_code == 502


def test_transport_error_raises_502(monkeypatch):
    def failing_open(request, timeout):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(llm, "_open", failing_open)

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(), "chart")

    assert raised.value.status_code == 502
    assert raised.value.detail == "LLM request failed"


def test_missing_result_key_raises_502(monkeypatch):
    capture(monkeypatch, {})

    with pytest.raises(HTTPException) as raised:
        llm.analyze(make_settings(), "chart")

    assert raised.value.status_code == 502
