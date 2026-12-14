"""LLM provider client for chart analysis.

Builds one request per supported provider format from settings, sends it with
``urllib``, and extracts the assistant text from the provider's response shape.
The transport is a module-level seam (``_open``) so tests exercise every format
without a network call. Configuration problems are 503; a failed request is 502.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from fastapi import HTTPException, status

from app.settings import Settings

_SYSTEM_PROMPT = (
    "Analyze the supplied cryptocurrency chart data. Explain observed trend, "
    "momentum, volatility, and notable indicator signals. Be factual, cite the "
    "data, avoid certainty or personalized financial advice."
)
_SUPPORTED_FORMATS = {"openai", "openai_responses", "anthropic", "google"}
_DEFAULT_AUTH_HEADERS = {
    "openai": "Authorization",
    "openai_responses": "Authorization",
    "anthropic": "x-api-key",
    "google": "x-goog-api-key",
}
_BEARER_FORMATS = {"openai", "openai_responses"}


def analyze(settings: Settings, prompt: str, *, system: str | None = None) -> str:
    """Send one prompt and return the assistant's text.

    ``system`` overrides the chart-analysis system prompt; the copilot uses it
    for its planning and answering steps.
    """
    url, body, headers = _request_spec(settings, prompt, system or _SYSTEM_PROMPT)
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers=headers
    )
    try:
        with _open(request, 60) as response:
            result = json.loads(response.read())
        content = _content(settings.llm_api_format.strip().lower(), result)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty response")
        return content.strip()
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        KeyError,
        IndexError,
        ValueError,
    ) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "LLM request failed") from exc


def _open(request: urllib.request.Request, timeout: int):
    """The transport seam; tests replace it with a fake response."""
    return urllib.request.urlopen(request, timeout=timeout)


def _request_spec(
    settings: Settings, prompt: str, system: str = _SYSTEM_PROMPT
) -> tuple[str, dict[str, Any], dict[str, str]]:
    """The URL, JSON body, and headers for one provider format."""
    api_format = settings.llm_api_format.strip().lower()
    if api_format not in _SUPPORTED_FORMATS:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "LLM_API_FORMAT must be 'openai', 'openai_responses', 'anthropic', or 'google'",
        )
    if settings.llm_auth_required and not settings.llm_api_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "LLM_API_KEY is not configured"
        )
    base_url = settings.llm_base_url.rstrip("/")
    body: dict[str, Any]
    if api_format == "google":
        url = _google_url(base_url, settings.llm_model)
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": settings.llm_max_tokens,
            },
        }
    elif api_format == "anthropic":
        url = _anthropic_url(base_url)
        body = {
            "model": settings.llm_model,
            "max_tokens": settings.llm_max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        }
    elif api_format == "openai_responses":
        url = _openai_responses_url(base_url)
        body = {
            "model": settings.llm_model,
            "instructions": system,
            "input": prompt,
            "max_output_tokens": settings.llm_max_tokens,
        }
    else:
        url = _openai_url(base_url)
        body = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
            "max_tokens": settings.llm_max_tokens,
        }
    return url, body, _headers(settings, api_format)


def _google_url(base_url: str, model: str) -> str:
    if base_url.endswith(":generateContent"):
        return base_url
    model = urllib.parse.quote(model.removeprefix("models/"), safe="")
    prefix = base_url + "/models/" if base_url.endswith("/v1beta") else (
        base_url + "/v1beta/models/"
    )
    return prefix + model + ":generateContent"


def _anthropic_url(base_url: str) -> str:
    if base_url.endswith("/messages"):
        return base_url
    return base_url + "/messages" if base_url.endswith("/v1") else base_url + "/v1/messages"


def _openai_responses_url(base_url: str) -> str:
    if base_url.endswith("/responses"):
        return base_url
    return base_url + "/responses" if base_url.endswith("/v1") else base_url + "/v1/responses"


def _openai_url(base_url: str) -> str:
    if base_url.endswith("/chat/completions"):
        return base_url
    return (
        base_url + "/chat/completions"
        if base_url.endswith("/v1")
        else base_url + "/v1/chat/completions"
    )


def _headers(settings: Settings, api_format: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    auth_header = settings.llm_auth_header or _DEFAULT_AUTH_HEADERS[api_format]
    auth_scheme = settings.llm_auth_scheme or (
        "Bearer" if api_format in _BEARER_FORMATS else ""
    )
    if settings.llm_api_key:
        headers[auth_header] = (
            f"{auth_scheme} {settings.llm_api_key}".strip()
            if auth_scheme
            else settings.llm_api_key
        )
    if api_format == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    try:
        extra_headers = json.loads(settings.llm_extra_headers or "{}")
        if not isinstance(extra_headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in extra_headers.items()
        ):
            raise ValueError("LLM_EXTRA_HEADERS must be a JSON object of string values")
        headers.update(extra_headers)
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "LLM_EXTRA_HEADERS must be a JSON object of string values",
        ) from exc
    return headers


def _content(api_format: str, result: dict[str, Any]) -> Any:
    """The assistant text from a provider's response shape."""
    if api_format == "google":
        parts = result["candidates"][0]["content"]["parts"]
        return "\n".join(
            part["text"] for part in parts if isinstance(part.get("text"), str)
        )
    if api_format == "anthropic":
        blocks = result["content"]
        return "\n".join(
            block["text"]
            for block in blocks
            if block.get("type") == "text" and isinstance(block.get("text"), str)
        )
    if api_format == "openai_responses":
        content = result.get("output_text")
        if not isinstance(content, str):
            content = "\n".join(
                text
                for item in result.get("output", [])
                for part in item.get("content", [])
                if (text := part.get("text")) and isinstance(text, str)
            )
        return content
    return result["choices"][0]["message"]["content"]
