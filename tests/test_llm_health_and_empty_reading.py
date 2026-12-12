"""Health probe of the active model, admin alerts, and empty-completion handling."""

from __future__ import annotations

from typing import Any

from bot.services.llm_client import (
    EmptyCompletionError,
    MultiProviderLLMClient,
    ProviderStatus,
)


def _client(keys: dict[str, str]) -> MultiProviderLLMClient:
    client = MultiProviderLLMClient(env_keys=keys)
    client.alert_callback = None
    return client


async def test_probe_detects_retired_model_and_alerts_once() -> None:
    client = _client({"openrouter": "k"})
    sent: list[str] = []

    async def alert(text: str) -> None:
        sent.append(text)

    client.alert_callback = alert
    provider = client.get_provider("openrouter")
    assert provider is not None

    async def dead(**_: Any) -> dict[str, Any]:
        raise RuntimeError("google/x is no longer available on OpenRouter: no provider serves")

    client._make_request = dead  # type: ignore[method-assign]
    await client._probe_model(provider)
    assert provider.model_invalid and provider.status == ProviderStatus.DEGRADED

    await client._evaluate_alerts()
    await client._evaluate_alerts()  # cooldown: no duplicate
    assert len(sent) == 1 and "/setmodel openrouter" in sent[0]

    async def alive(**_: Any) -> dict[str, Any]:
        return {"content": ""}

    client._make_request = alive  # type: ignore[method-assign]
    await client._probe_model(provider)
    await client._evaluate_alerts()
    assert provider.status == ProviderStatus.HEALTHY and not provider.model_invalid
    assert len(sent) == 2 and sent[1].startswith("✅")


async def test_probe_ignores_rate_limit() -> None:
    client = _client({"groq": "k"})
    provider = client.get_provider("groq")
    assert provider is not None

    async def throttled(**_: Any) -> dict[str, Any]:
        raise RuntimeError("429 Rate limit reached, Please try again in 5s")

    client._make_request = throttled  # type: ignore[method-assign]
    await client._probe_model(provider)
    assert provider.status == ProviderStatus.HEALTHY and provider.probe_failures == 0


async def test_empty_completion_falls_through_to_next_provider() -> None:
    client = _client({"openrouter": "k1", "groq": "k2"})
    client.retry_delay = 0
    calls: list[str] = []

    async def fake(provider: Any, **_: Any) -> dict[str, Any]:
        calls.append(provider.name)
        text = "" if provider.name == "openrouter" else "Готово"
        return {"content": text, "model": "m", "finish_reason": "length"}

    client._make_request = fake  # type: ignore[method-assign]
    resp = await client.chat_with_fallback(messages=[{"role": "user", "content": "x"}])

    assert resp.content == "Готово"
    assert calls == ["openrouter", "groq"]  # no pointless same-model retries


def test_empty_completion_is_a_runtime_error() -> None:
    assert issubclass(EmptyCompletionError, RuntimeError)
