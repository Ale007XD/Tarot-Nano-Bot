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
        # Empty without a length cut: doubling the budget cannot help.
        return {"content": text, "model": "m", "finish_reason": None}

    client._make_request = fake  # type: ignore[method-assign]
    resp = await client.chat_with_fallback(messages=[{"role": "user", "content": "x"}])

    assert resp.content == "Готово"
    assert calls == ["openrouter", "groq"]  # no pointless same-model retries


async def test_empty_completion_at_length_doubles_budget_once() -> None:
    client = _client({"openrouter": "k1", "groq": "k2"})
    client.retry_delay = 0
    seen_budgets: list[int] = []

    async def fake(provider: Any, max_tokens: int, **_: Any) -> dict[str, Any]:
        seen_budgets.append(max_tokens)
        # Thinking model burns the default budget, then succeeds on the doubled one.
        if max_tokens < 4096:
            return {"content": "", "model": "m", "finish_reason": "length"}
        return {"content": "Готово", "model": "m", "finish_reason": "stop"}

    client._make_request = fake  # type: ignore[method-assign]
    resp = await client.chat_with_fallback(messages=[{"role": "user", "content": "x"}])

    assert resp.content == "Готово"
    assert seen_budgets == [2048, 4096]  # one doubled retry, then no more
    provider = client.get_provider("openrouter")
    assert provider is not None and provider.name == resp.provider


def test_empty_completion_is_a_runtime_error() -> None:
    assert issubclass(EmptyCompletionError, RuntimeError)


async def test_failover_switches_to_next_working_model_and_alerts() -> None:
    client = _client({"openrouter": "k"})
    sent: list[str] = []

    async def alert(text: str) -> None:
        sent.append(text)

    client.alert_callback = alert
    provider = client.get_provider("openrouter")
    assert provider is not None
    provider.models = ["m/dead", "m/also-dead", "m/alive", "m/later"]
    provider.active_model = "m/dead"
    tried: list[str] = []

    async def fake(provider: Any, provider_model: str, **_: Any) -> dict[str, Any]:
        tried.append(provider_model)
        if provider_model in ("m/dead", "m/also-dead"):
            raise RuntimeError(f"{provider_model} is no longer available: no provider serves")
        return {"content": "p"}

    client._make_request = fake  # type: ignore[method-assign]
    await client._probe_model(provider)

    assert provider.active_model == "m/alive"
    assert provider.status == ProviderStatus.HEALTHY and provider.dead_models >= {"m/dead"}
    assert tried == ["m/dead", "m/also-dead", "m/alive"]  # stops at the first working model
    assert len(sent) == 1 and "m/alive" in sent[0]

    # A dead model is not re-probed on the next failover.
    provider.active_model = "m/alive"
    tried.clear()
    assert await client._failover_model(provider) is True and tried == ["m/later"]


async def test_failover_disabled_or_exhausted_keeps_alerting_path() -> None:
    client = _client({"openrouter": "k"})
    provider = client.get_provider("openrouter")
    assert provider is not None

    async def dead(**_: Any) -> dict[str, Any]:
        raise RuntimeError("model not found")

    client._make_request = dead  # type: ignore[method-assign]
    client.auto_failover = False
    assert await client._failover_model(provider) is False

    client.auto_failover = True
    assert await client._failover_model(provider) is False  # nothing works anywhere
    await client._probe_model(provider)
    assert provider.status == ProviderStatus.DEGRADED and provider.model_invalid


async def test_failover_gives_up_on_auth_error() -> None:
    client = _client({"openrouter": "k"})
    provider = client.get_provider("openrouter")
    assert provider is not None
    before = provider.active_model

    async def bad_key(**_: Any) -> dict[str, Any]:
        raise RuntimeError("401 invalid api key")

    client._make_request = bad_key  # type: ignore[method-assign]
    assert await client._failover_model(provider) is False
    assert provider.active_model == before
