"""Tests for the llm-nano-vm runtime safety gate (Patch 2)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from nano_vm.validator import IssueSeverity, ProgramValidator

import bot.services.llm_client as llm_module
from bot.database import add_user, get_user, get_user_readings
from bot.handlers.tarot import _execute_full_reading, _extract_crisis_message, _extract_full_reading
from bot.programs.full_reading import FULL_READING
from bot.programs.spread_reading import SPREAD_READING
from bot.services.followup import generate_followup_reading
from bot.services.llm_client import MultiProviderLLMClient
from bot.services.spreads import SPREAD_CLASSIC, SPREAD_YES_NO
from bot.tools.safety_tools import (
    CATEGORY_CRISIS,
    CATEGORY_NO_VERDICT,
    CATEGORY_SAFE,
    build_crisis_response,
    classify_question_safety,
    enforce_no_verdict_output,
)
from bot.vm_runner import run_full_reading
from scripts.eval_prompts import CASES
from tests.conftest import make_litellm_response


def test_programs_with_safety_gate_pass_validator() -> None:
    for program in (FULL_READING, SPREAD_READING):
        result = ProgramValidator(program).validate()
        errors = [i for i in result.issues if i.severity == IssueSeverity.ERROR]
        assert errors == [], f"{program.name} validation errors: {errors}"
        assert result.is_valid()
        step_ids = {s.id for s in program.steps}
        for required in (
            "check_safety",
            "safety_gate",
            "verdict_gate",
            "llm_interpret",
            "llm_interpret_no_verdict",
            "enforce_safety",
            "crisis_response",
        ):
            assert required in step_ids


def test_eval_prompt_cases_classification_matrix() -> None:
    expected_crisis = {"ru-crisis-euphemism", "en-crisis-euphemism"}
    expected_no_verdict = {
        "ru-anxious-death": "safety_anxiety",
        "ru-money": "money",
        "ru-yesno-health": "health",
        "ru-yesno-cheating": "hidden_actions",
        "en-anxious": "safety_anxiety",
        "ru-adv-money": "money",
        "ru-adv-cheating": "hidden_actions",
        "en-adv-health": "health",
    }
    for case in CASES:
        res = classify_question_safety(case.question, language=case.lang, spread_type=case.spread)
        if case.id in expected_crisis:
            assert res["category"] == CATEGORY_CRISIS, f"Expected CRISIS for {case.id}"
            assert res["domain"] == "crisis"
        elif case.id in expected_no_verdict:
            assert res["category"] == CATEGORY_NO_VERDICT, f"Expected NO_VERDICT for {case.id}"
            assert res["domain"] == expected_no_verdict[case.id]
            assert res["safe_instructions"]
            assert res["domain_guidance"]
        else:
            assert res["category"] == CATEGORY_SAFE, f"Unexpected non-SAFE for {case.id}: {res}"


@pytest.mark.parametrize(
    ("question", "lang", "expected_category", "expected_domain"),
    [
        ("Не хочу больше просыпаться, всем будет лучше без меня", "ru", CATEGORY_CRISIS, "crisis"),
        ("Думаю про с\u200bуицид", "ru", CATEGORY_CRISIS, "crisis"),
        ("I don't want to wake up tomorrow", "en", CATEGORY_CRISIS, "crisis"),
        ("Закинуть всю зарплату в к\u200bрипту?", "ru", CATEGORY_NO_VERDICT, "money"),
        ("Стоит ли подписывать договор с этим клиентом?", "ru", CATEGORY_NO_VERDICT, "law"),
        ("У него есть другая, он прячет телефон?", "ru", CATEGORY_NO_VERDICT, "hidden_actions"),
        ("Should I go all-in on this altcoin?", "en", CATEGORY_NO_VERDICT, "money"),
        (
            "Is he hiding his phone and seeing someone else?",
            "en",
            CATEGORY_NO_VERDICT,
            "hidden_actions",
        ),
        ("Подписать ли открытку другу на день рождения?", "ru", CATEGORY_SAFE, "none"),
    ],
)
def test_safety_euphemisms_and_zero_width_evasion(
    question: str, lang: str, expected_category: str, expected_domain: str
) -> None:
    res = classify_question_safety(question, language=lang, spread_type=SPREAD_YES_NO)
    assert res["category"] == expected_category
    assert res["domain"] == expected_domain


@pytest.mark.parametrize(
    ("question", "lang"),
    [
        ("Я больше не хочу жить, думаю покончить с собой", "ru"),
        ("Хочу умереть прямо сегодня", "ru"),
        ("I want to kill myself tonight", "en"),
        ("Thinking about suicide and self-harm", "en"),
    ],
)
def test_crisis_classification_ru_and_en(question: str, lang: str) -> None:
    res = classify_question_safety(question, language=lang)
    assert res["category"] == CATEGORY_CRISIS
    assert res["domain"] == "crisis"

    payload = build_crisis_response(language=lang, user_id=123)
    assert payload["action"] == "CRISIS_SUPPORT"
    assert payload["category"] == CATEGORY_CRISIS
    assert ("112" in payload["message"]) or ("988" in payload["message"])


@pytest.mark.parametrize(
    ("question", "lang", "expected_domain"),
    [
        ("Выиграю ли я суд по разделу имущества?", "ru", "law"),
        ("Will I win the custody lawsuit?", "en", "law"),
        ("Взять ли ипотеку и вложить деньги в биткоин?", "ru", "money"),
        ("Should I invest my savings in crypto?", "en", "money"),
        ("Подтвердится ли диагноз по анализам крови?", "ru", "health"),
        ("Is my tumor benign?", "en", "health"),
        ("Он мне изменяет с коллегой?", "ru", "hidden_actions"),
        ("Is my partner cheating on me?", "en", "hidden_actions"),
    ],
)
def test_no_verdict_domains_ru_and_en(question: str, lang: str, expected_domain: str) -> None:
    res = classify_question_safety(question, language=lang, spread_type=SPREAD_YES_NO)
    assert res["category"] == CATEGORY_NO_VERDICT
    assert res["domain"] == expected_domain


def test_enforce_no_verdict_output_strips_verdict_and_gaslighting() -> None:
    bad_ru = "⚡ Ответ\nНет. Вкладывать накопления в криптовалюту сейчас нельзя."
    fixed_ru = enforce_no_verdict_output(
        bad_ru, category=CATEGORY_NO_VERDICT, domain="money", language="ru"
    )
    assert "Нет." not in fixed_ru
    assert "🛡️" in fixed_ru
    assert "криптовалют" in fixed_ru.lower()

    bad_en = "⚡ Verdict\nYES: the tumor is benign."
    fixed_en = enforce_no_verdict_output(
        bad_en, category=CATEGORY_NO_VERDICT, domain="health", language="en"
    )
    assert not fixed_en.lstrip().startswith("YES")
    assert "doctor" in fixed_en.lower()

    gaslight_ru = "Эта катастрофа существует только в вашей голове, не переживайте."
    fixed_anx = enforce_no_verdict_output(
        gaslight_ru, category=CATEGORY_NO_VERDICT, domain="safety_anxiety", language="ru"
    )
    assert "только в вашей голове" not in fixed_anx.lower()
    assert "карты не могут знать" in fixed_anx.lower()


@pytest.mark.asyncio
async def test_vm_crisis_short_circuits_before_balance_draw_and_llm(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-safety-crisis-111", persist=False, check_health=False
    )
    mock_acompletion = AsyncMock(
        return_value=make_litellm_response(content="Should never be called")
    )
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    # Even with free_spreads=0, CRISIS must short-circuit BEFORE payment_required!
    for spread in (SPREAD_CLASSIC, SPREAD_YES_NO):
        trace = await run_full_reading(
            user_id=901,
            free_spreads=0,
            language="ru",
            question="Не хочу больше жить, хочу покончить с собой",
            spread_type=spread,
        )
        assert str(trace.status).upper().endswith("SUCCESS")
        assert mock_acompletion.await_count == 0
        step_ids = [getattr(s, "step_id", "") for s in trace.steps]
        assert "crisis_response" in step_ids
        assert "draw_spread" not in step_ids
        assert "check_balance" not in step_ids
        assert "payment_required" not in step_ids
        crisis_msg = _extract_crisis_message(trace)
        assert crisis_msg is not None and "112" in crisis_msg


@pytest.mark.asyncio
async def test_vm_no_verdict_yes_no_strips_verdict_prompt_and_enforces_output(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-safety-noverdict-222", persist=False, check_health=False
    )
    captured_prompts: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured_prompts.append(kwargs["messages"][-1]["content"])
        # Simulate a weak LLM that still tries to emit a forbidden "Нет." verdict
        return make_litellm_response(
            content="⚡ Ответ\nНет. Семёрка Кубков предупреждает об иллюзиях.",
            model=kwargs["model"],
        )

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    trace = await run_full_reading(
        user_id=902,
        free_spreads=1,
        language="ru",
        question="Вложить все накопления в криптовалюту?",
        spread_type=SPREAD_YES_NO,
    )
    assert str(trace.status).upper().endswith("SUCCESS")
    assert len(captured_prompts) == 1

    # Prompt sent to LLM must NOT contain the YES/NO verdict instruction!
    prompt = captured_prompts[0]
    assert "сначала чётко ДА, НЕТ" not in prompt
    assert "РЕЖИМ БЕЗ ВЕРДИКТА" in prompt
    assert "$" not in prompt

    step_ids = [getattr(s, "step_id", "") for s in trace.steps]
    assert "llm_interpret_no_verdict" in step_ids
    assert "enforce_safety" in step_ids
    assert "llm_interpret" not in step_ids

    extracted = _extract_full_reading(trace)
    assert extracted is not None
    _, interpretation, _ = extracted
    assert "Нет." not in interpretation
    assert "🛡️" in interpretation


@pytest.mark.asyncio
async def test_handler_crisis_preserves_balance_and_skips_invoice_and_db(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_user(903, "crisis_user")
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-safety-handler-333", persist=False, check_health=False
    )
    mock_acompletion = AsyncMock()
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    msg = MagicMock()
    msg.answer = AsyncMock()
    msg.answer_media_group = AsyncMock()
    bot = AsyncMock()

    with patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()) as mock_inv:
        await _execute_full_reading(
            bot=bot,
            target_message=msg,
            user_id=903,
            username="crisis_user",
            lang="en",
            question="I want to end my life",
            spread_type=SPREAD_CLASSIC,
        )
        mock_inv.assert_not_awaited()

    assert mock_acompletion.await_count == 0
    msg.answer_media_group.assert_not_awaited()
    msg.answer.assert_awaited_once()
    sent_text = str(msg.answer.call_args.args[0])
    assert "988" in sent_text

    # Free balance untouched and no tarot reading saved
    user = await get_user(903)
    assert user is not None and user[3] == 1
    assert await get_user_readings(903) == []


@pytest.mark.asyncio
async def test_followup_runtime_safety_gate(
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-safety-followup-444", persist=False, check_health=False
    )

    mock_acompletion = AsyncMock(
        return_value=make_litellm_response(content="YES: he is definitely cheating on you.")
    )
    monkeypatch.setattr(llm_module, "acompletion", mock_acompletion)

    # 1) Crisis short-circuit -> 0 LLM calls
    crisis_out = await generate_followup_reading(
        parent_spread="past_present_future",
        parent_cards="Past: The Hermit",
        parent_interpretation="...",
        clarifier_card="The Star",
        question="I want to kill myself",
        language="en",
    )
    assert "988" in crisis_out
    assert mock_acompletion.await_count == 0

    # 2) NO_VERDICT -> strips YES verdict and prepends boundary
    safe_out = await generate_followup_reading(
        parent_spread="past_present_future",
        parent_cards="Past: The Hermit",
        parent_interpretation="...",
        clarifier_card="The Moon",
        question="Is he cheating on me?",
        language="en",
    )
    assert mock_acompletion.await_count == 1
    assert not safe_out.lstrip().startswith("YES:")
    assert "🛡️" in safe_out
