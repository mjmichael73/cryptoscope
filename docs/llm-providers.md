# LLM providers

The command service sends Market Data chart data and copilot turns to one configured LLM endpoint. Provider credentials stay on the server. Set the variables in the root `.env` for local Compose, or provide equivalent environment values/secrets to the command service in another deployment.

## Supported API formats

`LLM_API_FORMAT` selects the request and response protocol. It is not a vendor name. Choose the protocol implemented by the endpoint and model:

| Format | API protocol | Typical endpoints |
| --- | --- | --- |
| `openai` | OpenAI Chat Completions | OpenAI-compatible services, including OpenRouter, Ollama Cloud, local Ollama, vLLM, and compatible gateways |
| `openai_responses` | OpenAI Responses | OpenAI Responses-compatible endpoints, including OpenCode Zen models that use `/responses` |
| `anthropic` | Anthropic Messages | Anthropic-compatible services, including Anthropic and compatible OpenCode Zen models |
| `google` | Gemini `generateContent` | Google Gemini API |

The service appends the selected protocol path to `LLM_BASE_URL`: `/chat/completions`, `/responses`, `/v1/messages`, or `/v1beta/models/{model}:generateContent`. Supply the base URL without that final endpoint path. Compatible products may support only some formats or model families; check the provider's model/API documentation when selecting a format.

## Provider examples

Use one configuration at a time. Replace the model IDs and keys with values from the provider account.

OpenRouter:

```dotenv
LLM_API_FORMAT=openai
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=provider/model
LLM_API_KEY=your-openrouter-key
LLM_EXTRA_HEADERS={"HTTP-Referer":"https://your-app.example","X-Title":"Cryptoscope"}
```

Ollama Cloud:

```dotenv
LLM_API_FORMAT=openai
LLM_BASE_URL=https://ollama.com/v1
LLM_MODEL=your-cloud-model
LLM_API_KEY=your-ollama-cloud-key
```

OpenCode Zen uses model-specific API endpoints. For a model served at the Responses endpoint, use:

```dotenv
LLM_API_FORMAT=openai_responses
LLM_BASE_URL=https://opencode.ai/zen/v1
LLM_MODEL=your-zen-model-id
LLM_API_KEY=your-opencode-key
```

For an OpenCode model served through Anthropic Messages, use `LLM_API_FORMAT=anthropic` with the same base URL and the matching model ID. For a model served through Chat Completions, use `LLM_API_FORMAT=openai`. OpenCode's [Zen endpoint list](https://opencode.ai/docs/zen) identifies the endpoint protocol for each model.

Anthropic:

```dotenv
LLM_API_FORMAT=anthropic
LLM_BASE_URL=https://api.anthropic.com
LLM_MODEL=your-claude-model
LLM_API_KEY=your-anthropic-key
```

Gemini API:

```dotenv
LLM_API_FORMAT=google
LLM_BASE_URL=https://generativelanguage.googleapis.com
LLM_MODEL=your-gemini-model
LLM_API_KEY=your-google-api-key
```

An unauthenticated local OpenAI-compatible server can use `LLM_AUTH_REQUIRED=false` and an internal base URL reachable from the command-service container, such as `http://ollama:11434/v1`. Do not use `localhost` for a separate Compose container; it points back to the command-service container itself.

## Authentication and limits

The default auth header is `Authorization: Bearer <key>` for OpenAI formats, `x-api-key: <key>` for Anthropic, and `x-goog-api-key: <key>` for Gemini. Set `LLM_AUTH_HEADER` and `LLM_AUTH_SCHEME` to override these defaults. For example, an Anthropic-compatible endpoint that requires bearer auth uses:

```dotenv
LLM_AUTH_HEADER=Authorization
LLM_AUTH_SCHEME=Bearer
```

`LLM_EXTRA_HEADERS` is a JSON object of extra string headers; these can carry provider-specific metadata or override an auth header. `LLM_MAX_TOKENS` sets the output limit (default `1200`). `LLM_API_KEY_FILE` can point to a mounted secret file when the deployment's secret configuration supports it. Never put a production key in the frontend or commit it to `.env`.

## Where the configuration is used

**Chart analysis** (`POST /v1/chart-analyses`) stores successful responses by tenant, chart, symbol, and interval; `GET /v1/chart-analyses` returns the saved history. See the [API reference](api.md#market-data).

**Market copilot** (`POST /v1/copilot/conversations/{id}/messages`, see the [API reference](api.md#market-copilot)) uses the same `LLM_*` provider configuration in a two-step loop: the first call plans a tool request and the second answers from the tool result. Read tools run immediately; draft tools only persist a proposal that the user must confirm through the draft routes, so model output never performs a write. An `Accept: text/event-stream` client receives the same turn as SSE frames. `QUERY_SERVICE_URL` tells command-service where to run tools, and it presents `INTERNAL_AUTH_TOKEN` just like the gateway does. Both steps use the configured model and `LLM_MAX_TOKENS`; there is no separate copilot model setting yet.

Each model call is metered in the per-tenant daily `llm_usage` ledger. `LLM_DAILY_TOKEN_LIMIT` and `LLM_DAILY_COST_LIMIT_USD` (0 disables a cap) refuse a call with `429` once the next turn would cross them, with cost estimated at `LLM_COST_PER_1K_TOKENS`. Set the token price to the model's real blended rate if you rely on the cost cap.
