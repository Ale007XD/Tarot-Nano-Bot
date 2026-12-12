from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

import bot.services.llm_client as llm_module
from bot.database import get_llm_provider
from bot.services.llm_client import (
    LLMConfigurationError,
    LLMResponse,
    Message,
    MultiProviderLLMClient,
    ProviderStatus,
    _is_auth_error,
    _rate_limit_wait,
    mask_api_key,
    resolve_provider_name,
)
from tests.conftest import make_litellm_response


def test_provider_aliases_and_masking() -> None:
    assert resolve_provider_name("openrouter") == "openrouter"
    assert resolve_provider_name("groq") == "groq"
    assert resolve_provider_name("groqapi") == "groq"
    assert resolve_provider_name("openai") == "openai"
    assert resolve_provider_name("gemini") == "gemini"
    assert resolve_provider_name("google") == "gemini"
    assert resolve_provider_name("google-gemini") == "gemini"
    assert resolve_provider_name("googlegemini") == "gemini"
    assert resolve_provider_name("unknown_xyz") is None

    assert mask_api_key("") == "не задан"
    assert mask_api_key("short123") == "********"
    assert mask_api_key("sk-or-v1-1234567890abcdef") == "sk-o...cdef"


def test_rate_limit_and_auth_helpers() -> None:
    assert _rate_limit_wait(Exception("500 Internal Error")) is None
    assert _rate_limit_wait(
        Exception("429 Rate limit reached, try again in 6.5s")
    ) == pytest.approx(6.5)
    assert _rate_limit_wait(
        Exception("Rate limit exceeded: Please try again in 1m20s")
    ) == pytest.approx(80.0)
    assert _rate_limit_wait(Exception("429 try again in 500ms")) == pytest.approx(0.5)

    assert _is_auth_error(Exception("401 Unauthorized"))
    assert _is_auth_error(Exception("Error 403: API_KEY_INVALID"))
    assert not _is_auth_error(Exception("503 Service Unavailable"))


@pytest.mark.asyncio
async def test_primary_provider_calls_litellm_with_expected_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={
            "openrouter": "or-key-11112222",
            "groq": "gsk-key-33334444",
            "openai": "",
            "gemini": "",
        }
    )
    client.retry_delay = 0.0

    mock_acompletion = AsyncMock(
        return_value=make_litellm_response(
            content="The Star shines upon your path.",
            model="openrouter/google/gemini-2.5-flash-lite",
            prompt_tokens=30,
            completion_tokens=70,
            cost_usd=0.0002,
        )
    )
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    resp = await client.chat(
        messages=[Message(role="user", content="Interpret The Star")],
        temperature=0.6,
        max_tokens=512,
    )

    assert isinstance(resp, LLMResponse)
    assert resp.content == "The Star shines upon your path."
    assert resp.provider == "openrouter"
    assert resp.usage == {
        "prompt_tokens": 30,
        "completion_tokens": 70,
        "total_tokens": 100,
        "cost_usd": 0.0002,
    }

    mock_acompletion.assert_awaited_once()
    assert mock_acompletion.await_args is not None
    call_kwargs = mock_acompletion.await_args.kwargs
    assert call_kwargs["model"] == "openrouter/google/gemini-2.5-flash-lite"
    assert call_kwargs["api_key"] == "or-key-11112222"
    assert call_kwargs["temperature"] == 0.6
    assert call_kwargs["max_tokens"] == 512
    assert call_kwargs["messages"] == [{"role": "user", "content": "Interpret The Star"}]


@pytest.mark.asyncio
async def test_automatic_fallback_across_all_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={
            "openrouter": "or-key-11112222",
            "groq": "gsk-key-33334444",
            "openai": "sk-key-55556666",
            "gemini": "AIza-key-77778888",
            "cerebras": "csk-key-99990000",
            "zai": "zk-key-12123434",
        }
    )
    client.retry_delay = 0.0

    called_models: list[tuple[str, str]] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        called_models.append((kwargs["model"], kwargs["api_key"]))
        if kwargs["model"].startswith("openrouter/"):
            raise RuntimeError("503 OpenRouter overloaded")
        if kwargs["model"].startswith("gemini/"):
            raise RuntimeError("503 Google overloaded")
        if kwargs["model"].startswith("cerebras/"):
            raise RuntimeError("429 Rate limit: try again in 45s")
        if kwargs["model"].startswith("zai/"):
            raise RuntimeError("401 Invalid API Key")
        if kwargs["model"].startswith("groq/"):
            raise RuntimeError("429 Rate limit: try again in 45s")
        return make_litellm_response(
            content="OpenAI oracle speaks.",
            model="openai/gpt-4o-mini",
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await client.chat(
        messages=[Message(role="user", content="Read my fate")],
        max_attempts=2,
    )

    assert isinstance(resp, LLMResponse)
    assert resp.provider == "openai"
    assert resp.content == "OpenAI oracle speaks."

    # OpenRouter and Gemini retried twice (503), Cerebras and Groq fast-skipped
    # once (429 wait 45s > 15s), Z.AI fast-failed once (401 -> DOWN),
    # OpenAI succeeded on attempt 1.
    assert called_models == [
        ("openrouter/google/gemini-2.5-flash-lite", "or-key-11112222"),
        ("openrouter/google/gemini-2.5-flash-lite", "or-key-11112222"),
        ("gemini/gemini-2.5-flash-lite", "AIza-key-77778888"),
        ("gemini/gemini-2.5-flash-lite", "AIza-key-77778888"),
        ("cerebras/qwen-3.8-27b", "csk-key-99990000"),
        ("zai/glm-4.7-flash", "zk-key-12123434"),
        ("groq/openai/gpt-oss-20b", "gsk-key-33334444"),
        ("openai/gpt-4o-mini", "sk-key-55556666"),
    ]
    assert client.get_provider("zai").status == ProviderStatus.DOWN  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_no_keys_raises_configuration_error() -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "", "openai": "", "gemini": ""}
    )
    with pytest.raises(LLMConfigurationError):
        await client.chat(messages=[Message(role="user", content="Hello")])


@pytest.mark.asyncio
async def test_short_rate_limit_waits_and_retries_same_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "gsk-valid-key-1234", "openai": "", "gemini": ""}
    )

    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    attempts = 0

    async def fake_acompletion(**kwargs: Any) -> Any:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("429 Rate limit reached. Please try again in 2.5s")
        return make_litellm_response(content="Recovered on retry", model=kwargs["model"])

    monkeypatch.setattr("bot.services.llm_client.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await client.chat_with_fallback(messages=[Message(role="user", content="Hi")])
    assert resp.content == "Recovered on retry"
    assert resp.provider == "groq"
    assert attempts == 2
    assert slept == [pytest.approx(3.0)]


@pytest.mark.asyncio
async def test_tool_calls_response_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "", "openai": "sk-test-12345678", "gemini": ""}
    )
    tc = SimpleNamespace(
        id="call_1",
        function=SimpleNamespace(name="draw_card", arguments='{"suit": "Cups"}'),
    )
    monkeypatch.setattr(
        llm_module,
        "acompletion",
        AsyncMock(return_value=make_litellm_response(content="", tool_calls=[tc])),
    )

    res = await client.chat(
        messages=[Message(role="user", content="Draw a card")],
        tools=[{"name": "draw_card", "parameters": {"type": "object"}}],
    )
    assert isinstance(res, dict)
    assert res["tool_calls"] == [
        {"id": "call_1", "name": "draw_card", "arguments": {"suit": "Cups"}}
    ]


@pytest.mark.asyncio
async def test_health_checks_per_provider_auth_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={
            "openrouter": "or-secret-key",
            "groq": "gsk-secret-key",
            "openai": "sk-secret-key",
            "gemini": "AIza-secret-key",
        }
    )

    recorded_requests: list[tuple[str, dict[str, str]]] = []

    class DummyAsyncClient:
        async def __aenter__(self) -> DummyAsyncClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def get(self, url: str, headers: dict[str, str], timeout: float) -> SimpleNamespace:
            recorded_requests.append((url, dict(headers)))
            if "openai.com" in url:
                return SimpleNamespace(status_code=401)
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr("bot.services.llm_client.httpx.AsyncClient", DummyAsyncClient)

    client.health_probe = False  # this test covers key checks only; probe has its own tests
    await client.check_health()

    by_url = {url: hdrs for url, hdrs in recorded_requests}
    assert (
        by_url["https://openrouter.ai/api/v1/auth/key"]["Authorization"] == "Bearer or-secret-key"
    )
    assert (
        by_url["https://api.groq.com/openai/v1/models"]["Authorization"] == "Bearer gsk-secret-key"
    )
    assert by_url["https://api.openai.com/v1/models"]["Authorization"] == "Bearer sk-secret-key"
    assert (
        by_url["https://generativelanguage.googleapis.com/v1beta/models"]["x-goog-api-key"]
        == "AIza-secret-key"
    )
    assert "Authorization" not in by_url["https://generativelanguage.googleapis.com/v1beta/models"]

    assert client.get_provider("openrouter").status == ProviderStatus.HEALTHY  # type: ignore[union-attr]
    assert client.get_provider("gemini").status == ProviderStatus.HEALTHY  # type: ignore[union-attr]
    assert client.get_provider("openai").status == ProviderStatus.DOWN  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_db_persistence_and_reload_roundtrip(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client1 = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "", "openai": "", "gemini": ""}
    )

    # Mock health check inside reload_provider
    async def fake_check(prov: Any) -> None:
        prov.status = ProviderStatus.HEALTHY

    monkeypatch.setattr(client1, "_check_single_provider", fake_check)

    await client1.reload_provider("gemini", "AIzaSyTestKey123456")
    await client1.set_custom_model("gemini", "models/gemini-2.5-pro")
    await client1.set_provider_priority("gemini", 1)
    await client1.set_provider_enabled("openrouter", False)

    saved_gemini = await get_llm_provider("gemini")
    assert saved_gemini is not None
    assert saved_gemini["api_key"] == "AIzaSyTestKey123456"
    assert saved_gemini["active_model"] == "gemini-2.5-pro"
    assert saved_gemini["priority"] == 1

    # Simulate bot restart with a fresh client instance loading from SQLite
    client2 = MultiProviderLLMClient(
        env_keys={"openrouter": "env-or-key", "groq": "", "openai": "", "gemini": ""}
    )
    await client2.load_from_db()

    gem = client2.get_provider("gemini")
    or_prov = client2.get_provider("openrouter")
    assert gem is not None
    assert gem.api_key == "AIzaSyTestKey123456"
    assert gem.active_model == "gemini-2.5-pro"
    assert client2._format_litellm_model(gem, gem.active_model) == "gemini/gemini-2.5-pro"
    assert client2.providers[0].name == "gemini"
    assert or_prov is not None
    assert or_prov.enabled is False
    # .env key remains intact when DB key was empty
    assert or_prov.api_key == "env-or-key"


@pytest.mark.asyncio
async def test_degraded_ordering_and_all_down_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "or-key-1234", "groq": "gsk-key-5678", "openai": "", "gemini": ""}
    )
    client.retry_delay = 0.0

    # Mark primary OpenRouter as DEGRADED -> healthy Groq should be tried first
    or_prov = client.get_provider("openrouter")
    groq_prov = client.get_provider("groq")
    assert or_prov is not None and groq_prov is not None
    or_prov.status = ProviderStatus.DEGRADED

    called: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        called.append(kwargs["model"])
        return make_litellm_response(content="Fast healthy route", model=kwargs["model"])

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await client.chat(messages=[Message(role="user", content="Hello")])
    assert isinstance(resp, LLMResponse)
    assert resp.provider == "groq"
    assert called == ["groq/openai/gpt-oss-20b"]

    # Now mark BOTH providers DOWN -> chat() should trigger automatic recovery
    or_prov.status = ProviderStatus.DOWN
    groq_prov.status = ProviderStatus.DOWN
    called.clear()

    resp2 = await client.chat(messages=[Message(role="user", content="Recover")])
    assert isinstance(resp2, LLMResponse)
    assert resp2.provider == "openrouter"
    assert or_prov.status == ProviderStatus.HEALTHY


@pytest.mark.asyncio
async def test_json_validate_failed_does_not_degrade_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "gsk-key-1234", "openai": "", "gemini": ""}
    )
    client.retry_delay = 0.0

    attempts = 0

    async def fake_acompletion(**kwargs: Any) -> Any:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("400 Bad Request: json_validate_failed")

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    with pytest.raises(RuntimeError, match="json_validate_failed"):
        await client.chat(messages=[Message(role="user", content="Give JSON")], max_attempts=3)

    # Should break immediately after attempt 1 without incrementing error_count
    assert attempts == 1
    assert client.get_provider("groq").error_count == 0  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_model_not_found_fast_fail_and_think_stripping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={
            "openrouter": "or-key-1234",
            "groq": "gsk-key-5678",
            "openai": "",
            "gemini": "",
        }
    )
    client.retry_delay = 5.0  # would stall if 404 retried

    calls: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        calls.append(kwargs["model"])
        if kwargs["model"].startswith("openrouter/"):
            raise RuntimeError(
                'litellm.NotFoundError: {"error":{"message":"mistralai/mistral-7b-instruct '
                'is no longer available on OpenRouter","code":404}}'
            )
        return make_litellm_response(
            content="<think>\nInternal chain of thought...\n</think>\nClean tarot answer.",
            model=kwargs["model"],
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await client.chat(messages=[Message(role="user", content="Read")], max_attempts=3)
    assert isinstance(resp, LLMResponse)
    assert resp.provider == "groq"
    assert resp.content == "Clean tarot answer."
    # OpenRouter tried ONLY ONCE (fast-fail on 404), then immediately Groq!
    assert calls == [
        "openrouter/google/gemini-2.5-flash-lite",
        "groq/openai/gpt-oss-20b",
    ]

    or_prov = client.get_provider("openrouter")
    assert or_prov is not None
    assert or_prov.status == ProviderStatus.DEGRADED
    assert or_prov.model_invalid is True

    # Next call skips DEGRADED OpenRouter and goes straight to HEALTHY Groq
    calls.clear()
    await client.chat(messages=[Message(role="user", content="Read again")])
    assert calls == ["groq/openai/gpt-oss-20b"]

    # Changing OpenRouter model resets model_invalid and restores HEALTHY status
    await client.set_custom_model("openrouter", "openai/gpt-4o-mini", persist=False)
    assert or_prov.model_invalid is False
    assert or_prov.status == ProviderStatus.HEALTHY


def test_backup_provider_templates_and_aliases() -> None:
    client = MultiProviderLLMClient(
        env_keys={
            "openrouter": "",
            "groq": "",
            "openai": "",
            "gemini": "",
            "cerebras": "csk-key-11112222",
            "zai": "zk-key-33334444",
        }
    )
    cerebras = client.get_provider("cerebras")
    zai = client.get_provider("zai")
    groq = client.get_provider("groq")
    assert cerebras is not None and zai is not None and groq is not None
    assert client._format_litellm_model(cerebras, cerebras.active_model) == "cerebras/qwen-3.8-27b"
    assert client._format_litellm_model(zai, zai.active_model) == "zai/glm-4.7-flash"
    assert resolve_provider_name("z.ai") == "zai"
    assert resolve_provider_name("glm") == "zai"
    assert resolve_provider_name("cbs") == "cerebras"
    # Backup channels outrank the tightly throttled Groq free tier.
    assert cerebras.priority < groq.priority
    assert zai.priority < groq.priority


@pytest.mark.asyncio
async def test_thinking_model_on_openrouter_gets_low_reasoning_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MultiProviderLLMClient(
        env_keys={"openrouter": "or-key", "groq": "", "openai": "", "gemini": ""}
    )
    client.retry_delay = 0.0

    captured: dict[str, Any] = {}

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return make_litellm_response(content="Ответ", model=kwargs["model"])

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await client.chat(
        messages=[Message(role="user", content="x")],
        model="qwen/qwen3.8-27b",
    )

    assert isinstance(resp, LLMResponse)
    assert captured["model"] == "openrouter/qwen/qwen3.8-27b"
    assert captured["reasoning_effort"] == "low"


def test_thinking_model_detection() -> None:
    from bot.services.llm_client import _is_thinking_model

    assert _is_thinking_model("qwen/qwen3.8-27b")
    assert _is_thinking_model("qwen-3.8-27b")
    assert _is_thinking_model("openai/gpt-oss-20b")
    assert not _is_thinking_model("qwen/qwen-2.5-72b-instruct")
    assert not _is_thinking_model("google/gemini-2.5-flash-lite")
