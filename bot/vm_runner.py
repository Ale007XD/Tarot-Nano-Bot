"""vm_runner.py — ExecutionVM factory and run/resume helpers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nano_vm import ExecutionVM, WebhookEvent
from nano_vm.analyzer import TraceAnalyzer
from nano_vm.models import Trace

from bot.programs.card_of_the_day import CARD_OF_THE_DAY
from bot.programs.full_reading import FULL_READING
from bot.programs.spread_reading import SPREAD_READING
from bot.services.llm_client import MultiProviderLLMAdapter
from bot.services.prompt_style import sections_block, system_prompt
from bot.services.spreads import SPREAD_CLASSIC, get_spread, spread_instructions
from bot.services.tarot_prompts import (
    language_instruction,
    normalize_lang,
    resolve_topic_and_question,
    sanitize_question,
)
from bot.tools.balance_tools import charge_free_spread, check_balance
from bot.tools.storage_tools import (
    build_card_of_day_save_params,
    build_full_reading_save_params,
    build_payment_required_params,
    build_spread_save_params,
)
from bot.tools.tarot_tools import (
    draw_custom_spread,
    draw_deterministic_card,
    draw_three_card_spread,
)


def _build_vm(model: str | None = None) -> ExecutionVM:
    llm = MultiProviderLLMAdapter(model=model)
    tools: dict[str, Callable[..., Any]] = {
        "draw_deterministic_card": draw_deterministic_card,
        "draw_three_card_spread": draw_three_card_spread,
        "draw_custom_spread": draw_custom_spread,
        "check_balance": check_balance,
        "charge_free_spread": charge_free_spread,
        "build_card_of_day_save_params": build_card_of_day_save_params,
        "build_full_reading_save_params": build_full_reading_save_params,
        "build_spread_save_params": build_spread_save_params,
        "build_payment_required_params": build_payment_required_params,
    }
    return ExecutionVM(llm=llm, tools=tools)


def get_trace_hash(trace: Trace) -> str | None:
    try:
        receipt = TraceAnalyzer(trace).receipt()
        return receipt.trace_hash
    except Exception:
        return None


async def run_card_of_day(
    user_id: int,
    execution_date: str,
    salt: str,
    model: str | None = None,
    language: str = "en",
) -> Trace:
    vm = _build_vm(model)
    context: dict[str, object] = {
        "user_id": user_id,
        "execution_date": execution_date,
        "salt": salt,
        "language": language_instruction(language),
        "system_prompt": system_prompt(language),
        "day_format": sections_block("card_of_the_day", language),
    }
    return await vm.run(CARD_OF_THE_DAY, context=context)


async def run_full_reading(
    user_id: int,
    free_spreads: int,
    model: str | None = None,
    language: str = "en",
    question: str | None = None,
    topic: str | None = None,
    spread_type: str | None = None,
) -> Trace:
    vm = _build_vm(model)
    if spread_type is None or spread_type == SPREAD_CLASSIC:
        _, resolved_topic_label, resolved_question = resolve_topic_and_question(
            topic=topic,
            question=question,
            language=language,
        )
        context: dict[str, object] = {
            "user_id": user_id,
            "free_spreads": free_spreads,
            "paid": 0,
            "language": language_instruction(language),
            "system_prompt": system_prompt(language),
            "spread_instructions": spread_instructions(SPREAD_CLASSIC, language),
            "topic_label": resolved_topic_label,
            "question": resolved_question,
        }
        return await vm.run(FULL_READING, context=context)

    spec = get_spread(spread_type)
    norm_lang = normalize_lang(language)
    cleaned_q = sanitize_question(question)
    resolved_q = cleaned_q or (
        spec.default_question_ru if norm_lang == "ru" else spec.default_question_en
    )
    spread_title = spec.title_ru if norm_lang == "ru" else spec.title_en
    context = {
        "user_id": user_id,
        "free_spreads": free_spreads,
        "paid": 0,
        "language": language_instruction(language),
        "spread_type": spec.key,
        "spread_title": spread_title,
        "spread_instructions": spread_instructions(spec.key, language),
        "system_prompt": system_prompt(language),
        "topic_label": spread_title,
        "question": resolved_q,
    }
    return await vm.run(SPREAD_READING, context=context)


async def resume_full_reading(
    trace: Trace,
    charge_id: str,
    model: str | None = None,
) -> Trace:
    vm = _build_vm(model)
    event = WebhookEvent(
        trace_id=trace.trace_id,
        payload={"charge_id": charge_id, "paid": 1},
        source="WEBHOOK",
    )
    return await vm.resume_with_program(event, FULL_READING)
