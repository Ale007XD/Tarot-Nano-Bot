from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from nano_vm.adapters.base import LLMAdapter

import bot.services.llm_client as llm_module
from bot.services.llm_client import MultiProviderLLMAdapter, MultiProviderLLMClient
from bot.services.llm_service import generate_reading
from bot.vm_runner import get_trace_hash, run_card_of_day, run_full_reading
from tests.conftest import make_litellm_response


def test_adapter_implements_nano_vm_protocol() -> None:
    adapter = MultiProviderLLMAdapter()
    assert isinstance(adapter, LLMAdapter)


@pytest.mark.asyncio
async def test_vm_card_of_day_with_provider_fallback(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "openrouter", "or-key-11111111", persist=False, check_health=False
    )
    await clean_global_llm_client.reload_provider(
        "gemini", "AIza-key-22222222", persist=False, check_health=False
    )

    attempted_models: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        attempted_models.append(kwargs["model"])
        if kwargs["model"].startswith("openrouter/"):
            raise RuntimeError("401 Unauthorized OpenRouter key")
        return make_litellm_response(
            content="Your Card of the Day reveals quiet inner strength.",
            model=kwargs["model"],
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    trace = await run_card_of_day(
        user_id=42,
        execution_date="2026-11-28",
        salt="TEST_SALT",
        language="en",
    )

    assert str(trace.status).upper().endswith("SUCCESS")
    assert attempted_models == [
        "openrouter/mistralai/mistral-7b-instruct",
        "gemini/gemini-2.5-flash",
    ]
    trace_hash = get_trace_hash(trace)
    assert trace_hash is not None and len(trace_hash) >= 16

    llm_steps = [s for s in trace.steps if getattr(s, "step_id", "") == "llm_interpret"]
    assert len(llm_steps) == 1
    assert "quiet inner strength" in str(llm_steps[0].output)


@pytest.mark.asyncio
async def test_vm_full_reading_free_and_paywall_flows(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-key-99998888", persist=False, check_health=False
    )
    await clean_global_llm_client.set_custom_model("groq", "llama-3.3-70b-versatile", persist=False)

    mock_acompletion = AsyncMock(
        return_value=make_litellm_response(
            content="Past, Present, and Future align in harmony.",
            model="groq/llama-3.3-70b-versatile",
        )
    )
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    # 1) Paywall gate when free_spreads == 0 (should NOT invoke LLM)
    gated_trace = await run_full_reading(user_id=7, free_spreads=0, language="ru")
    assert mock_acompletion.await_count == 0
    actions = [
        s.output.get("action")
        for s in gated_trace.steps
        if isinstance(getattr(s, "output", None), dict)
    ]
    assert "REQUIRES_ACTION" in actions

    # 2) Full reading execution when free_spreads == 1 (invokes Groq with admin-selected model)
    ok_trace = await run_full_reading(user_id=7, free_spreads=1, language="ru")
    assert str(ok_trace.status).upper().endswith("SUCCESS")
    mock_acompletion.assert_awaited_once()
    assert mock_acompletion.await_args is not None
    assert mock_acompletion.await_args.kwargs["model"] == "groq/llama-3.3-70b-versatile"
    assert mock_acompletion.await_args.kwargs["api_key"] == "gsk-key-99998888"


@pytest.mark.asyncio
async def test_llm_service_generate_reading(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without keys -> returns friendly configuration fallback text
    msg_no_key = await generate_reading("The Fool, The Magician, The World")
    assert "Оракул" in msg_no_key

    # With OpenAI key configured -> returns mocked LiteLLM reading
    await clean_global_llm_client.reload_provider(
        "openai", "sk-proj-1234567890", persist=False, check_health=False
    )
    monkeypatch.setattr(
        llm_module,
        "acompletion",
        AsyncMock(return_value=make_litellm_response(content="Three cards of destiny.")),
    )
    text = await generate_reading("The Fool, The Magician, The World")
    assert text == "Three cards of destiny."


@pytest.mark.asyncio
async def test_tarot_and_payment_handlers_end_to_end(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    from unittest.mock import MagicMock

    from bot.database import add_user, get_user_readings
    from bot.handlers.payment import process_successful_payment
    from bot.handlers.tarot import draw

    await add_user(555, "seeker")
    await clean_global_llm_client.reload_provider(
        "gemini", "AIza-handler-test-key", persist=True, check_health=False
    )

    monkeypatch.setattr(
        llm_module,
        "acompletion",
        AsyncMock(
            return_value=make_litellm_response(
                content="Mystical guidance from mocked Gemini.",
                model="gemini/gemini-2.5-flash",
            )
        ),
    )

    # 1) Card of the day callback handler (`draw`)
    cb = MagicMock()
    cb.from_user = MagicMock(id=555, language_code="en")
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    cb.answer = AsyncMock()

    await draw(cb)
    cb.answer.assert_awaited_once()

    readings = await get_user_readings(555)
    assert len(readings) == 1
    assert readings[0][1] == "card_of_the_day"
    assert "Mystical guidance from mocked Gemini." in str(readings[0][3])

    # 2) Successful Stars payment handler (`process_successful_payment`)
    pay_msg = MagicMock()
    pay_msg.from_user = MagicMock(id=555, language_code="ru")
    pay_msg.successful_payment = MagicMock(
        invoice_payload=json.dumps({"user_id": 555, "execution_id": "exec-1", "amount": 69})
    )
    pay_msg.answer = AsyncMock()

    await process_successful_payment(pay_msg)
    pay_msg.answer.assert_awaited_once()

    readings_after = await get_user_readings(555)
    assert len(readings_after) == 2
    assert readings_after[0][1] == "past_present_future"
    assert readings_after[0][4] == 1  # paid=1


@pytest.mark.asyncio
async def test_legacy_llm_model_patch_compat_and_admin_override(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock, patch

    from bot.handlers.tarot import draw

    # 1) Legacy test compatibility: `patch("bot.handlers.tarot.LLM_MODEL", ...)` and
    # `patch("bot.handlers.payment.LLM_MODEL", ...)` must work without AttributeError.
    with (
        patch("bot.handlers.tarot.LLM_MODEL", "test-model"),
        patch("bot.handlers.payment.LLM_MODEL", "test-model"),
        patch("bot.handlers.tarot.run_card_of_day", new=AsyncMock()) as mock_run,
    ):
        mock_run.return_value = MagicMock(status="FAILED", steps=[])
        cb = MagicMock()
        cb.from_user = MagicMock(id=101, language_code="en")
        cb.message = MagicMock(answer=AsyncMock())
        cb.answer = AsyncMock()
        await draw(cb)
        assert mock_run.await_args is not None
        assert mock_run.await_args.kwargs["model"] == "test-model"

    # 2) Runtime admin override: even when tarot.py passes global LLM_MODEL
    # ("openrouter/mistralai/mistral-7b-instruct"), an admin model change on OpenRouter wins!
    await clean_global_llm_client.reload_provider(
        "openrouter", "or-live-key-1234", persist=False, check_health=False
    )
    await clean_global_llm_client.set_custom_model(
        "openrouter", "deepseek/deepseek-r1:free", persist=False
    )

    mock_acompletion = AsyncMock(
        return_value=make_litellm_response(
            content="Admin override model used.",
            model="openrouter/deepseek/deepseek-r1:free",
        )
    )
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    cb2 = MagicMock()
    cb2.from_user = MagicMock(id=101, language_code="en")
    cb2.message = MagicMock(answer=AsyncMock(), answer_photo=AsyncMock())
    cb2.answer = AsyncMock()
    await draw(cb2)

    mock_acompletion.assert_awaited_once()
    assert mock_acompletion.await_args is not None
    assert mock_acompletion.await_args.kwargs["model"] == "openrouter/deepseek/deepseek-r1:free"
