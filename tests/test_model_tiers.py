"""Per-SKU LLM model tier routing: mapping, fallback semantics, and end-to-end pinning."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import bot.services.llm_client as llm_module
from bot import config as bot_config
from bot.services.llm_client import MultiProviderLLMClient
from bot.services.model_tiers import (
    TIER_LITE,
    TIER_PREMIUM,
    model_for_sku,
    model_for_tier,
    tier_for_sku,
)
from bot.services.spreads import (
    SPREAD_CARD_OF_DAY,
    SPREAD_CHOICE,
    SPREAD_CLASSIC,
    SPREAD_FOLLOWUP,
    SPREAD_LOVE_DEEP,
    SPREAD_PAIR,
    SPREAD_PAIR_DEEP,
    SPREAD_WEEKLY,
    SPREAD_YEAR_2027,
    SPREAD_YES_NO,
)


@pytest.fixture
def clean_tiers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset both tier pins (and LLM_MODEL default) for deterministic assertions."""
    monkeypatch.setattr(bot_config, "LLM_MODEL_LITE", "")
    monkeypatch.setattr(bot_config, "LLM_MODEL_PREMIUM", "")
    monkeypatch.setattr(bot_config, "LLM_MODEL", "openrouter/google/gemini-2.5-flash-lite")


def test_tier_mapping_covers_all_skus() -> None:
    """Free/cheap SKUs are LITE, paid deep readings are PREMIUM, unknown keys default safe."""
    lite = {
        SPREAD_CARD_OF_DAY,
        SPREAD_YES_NO,
        SPREAD_FOLLOWUP,
        SPREAD_WEEKLY,
        SPREAD_PAIR,
    }
    premium = {
        SPREAD_CLASSIC,
        SPREAD_CHOICE,
        SPREAD_LOVE_DEEP,
        SPREAD_PAIR_DEEP,
        SPREAD_YEAR_2027,
    }
    for key in lite:
        assert tier_for_sku(key) == TIER_LITE
    for key in premium:
        assert tier_for_sku(key) == TIER_PREMIUM
    assert tier_for_sku("unknown_skU") == TIER_PREMIUM
    assert tier_for_sku(None) == TIER_PREMIUM


def test_unpinned_tiers_fall_back_to_default(clean_tiers: None) -> None:
    """Empty tier pins keep legacy behavior: caller's default (LLM_MODEL) wins."""
    assert model_for_sku(SPREAD_CARD_OF_DAY, default="legacy-default") == "legacy-default"
    assert model_for_sku(SPREAD_LOVE_DEEP, default="legacy-default") == "legacy-default"
    assert model_for_sku(SPREAD_CARD_OF_DAY) == "openrouter/google/gemini-2.5-flash-lite"
    assert model_for_sku(SPREAD_FOLLOWUP) == "openrouter/google/gemini-2.5-flash-lite"


def test_pinned_tiers_override_sku_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pinned tier models override the default per SKU tier."""
    monkeypatch.setattr(bot_config, "LLM_MODEL_LITE", "openrouter/z-ai/glm-5.3-flash")
    monkeypatch.setattr(
        bot_config, "LLM_MODEL_PREMIUM", "openrouter/thinkingmachines/inkling-2-small"
    )
    monkeypatch.setattr(bot_config, "LLM_MODEL", "openrouter/google/gemini-2.5-flash-lite")

    assert model_for_sku(SPREAD_CARD_OF_DAY, default="legacy") == "openrouter/z-ai/glm-5.3-flash"
    assert model_for_sku(SPREAD_YES_NO, default="legacy") == "openrouter/z-ai/glm-5.3-flash"
    assert model_for_sku(SPREAD_FOLLOWUP) == "openrouter/z-ai/glm-5.3-flash"
    assert model_for_sku(SPREAD_WEEKLY) == "openrouter/z-ai/glm-5.3-flash"
    assert model_for_sku(SPREAD_PAIR) == "openrouter/z-ai/glm-5.3-flash"
    assert (
        model_for_sku(SPREAD_CLASSIC, default="legacy")
        == "openrouter/thinkingmachines/inkling-2-small"
    )
    assert model_for_sku(SPREAD_LOVE_DEEP) == "openrouter/thinkingmachines/inkling-2-small"
    assert model_for_sku(SPREAD_PAIR_DEEP) == "openrouter/thinkingmachines/inkling-2-small"
    assert model_for_sku(SPREAD_YEAR_2027) == "openrouter/thinkingmachines/inkling-2-small"
    assert model_for_tier(TIER_LITE, default="legacy") == "openrouter/z-ai/glm-5.3-flash"
    assert model_for_tier(TIER_PREMIUM, default="legacy") == (
        "openrouter/thinkingmachines/inkling-2-small"
    )


async def test_pinned_model_reaches_litellm(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end: a pinned premium model is the string sent to `litellm.acompletion`."""
    from bot.services.llm_client import Message

    monkeypatch.setattr(bot_config, "LLM_MODEL_PREMIUM", "openrouter/test/premium-model")
    await clean_global_llm_client.reload_provider(
        "openrouter", "or-key-tier-test", persist=False, check_health=False
    )

    async def fake_acompletion(**kwargs: object) -> SimpleNamespace:
        msg = SimpleNamespace(content="Pinned premium reading.", tool_calls=None)
        choice = SimpleNamespace(message=msg, finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
        return SimpleNamespace(
            choices=[choice], model=str(kwargs["model"]), usage=usage, _hidden_params={}
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    resp = await clean_global_llm_client.chat_with_fallback(
        messages=[Message(role="user", content="Deep love reading")],
        model=model_for_sku(SPREAD_LOVE_DEEP),
    )

    assert resp.model == "openrouter/test/premium-model"


async def test_unpinned_model_resolves_to_active_model(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy path: with tiers empty the client uses the runtime `/setmodel` active model."""
    from bot.services.llm_client import Message

    await clean_global_llm_client.reload_provider(
        "openrouter", "or-key-tier-test", persist=False, check_health=False
    )
    await clean_global_llm_client.set_custom_model(
        "openrouter", "deepseek/deepseek-v4.1-flash", persist=False
    )

    async def fake_acompletion(**kwargs: object) -> SimpleNamespace:
        msg = SimpleNamespace(content="Active model reading.", tool_calls=None)
        choice = SimpleNamespace(message=msg, finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
        return SimpleNamespace(
            choices=[choice], model=str(kwargs["model"]), usage=usage, _hidden_params={}
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    # model_for_sku falls back to bot_config.LLM_MODEL == default → active_model wins
    resp = await clean_global_llm_client.chat_with_fallback(
        messages=[Message(role="user", content="Yes/No reading")],
        model=model_for_sku(SPREAD_YES_NO),
    )

    assert resp.model == "openrouter/deepseek/deepseek-v4.1-flash"
