from __future__ import annotations

from nano_vm import OnError, Program, StepType
from nano_vm.models import Step

CARD_OF_THE_DAY: Program = Program(
    name="card_of_the_day",
    steps=[
        Step(
            id="draw_card",
            type=StepType.TOOL,
            tool="draw_deterministic_card",
            args={
                "user_id": "$user_id",
                "execution_date": "$execution_date",
                "salt": "$salt",
            },
            output_key="card_result",
        ),
        Step(
            id="llm_interpret",
            type=StepType.LLM,
            prompt=(
                "You are an insightful, grounded Rider-Waite Tarot reader.\n"
                "Card of the Day: $draw_card.output.card_name\n\n"
                "Write a vivid, specific daily reading for the seeker (~110-145 words) "
                "using plain text and clean emoji markers ONLY (never use ** or _ markdown).\n"
                "Structure:\n"
                "✨ Main energy of the day (2-3 concrete sentences tied to this card's symbolism)\n"
                "⚡ What to watch out for (1-2 grounded sentences)\n"
                "🧭 Practical step for today (1 realistic action)\n\n"
                "Rules: address the person directly; avoid vague horoscope clichés, fatalism, "
                "or medical/legal/financial guarantees.\n"
                "Respond strictly in $language."
            ),
            output_key="interpretation",
            max_retries=2,
            on_error=OnError.FAIL,
        ),
        Step(
            id="build_save_params",
            type=StepType.TOOL,
            tool="build_card_of_day_save_params",
            args={
                "user_id": "$user_id",
                "card_name": "$card_result.output.card_name",
                "card_index": "$card_result.output.card_index",
                "execution_date": "$card_result.output.execution_date",
                "trace_id": "$trace_id",
            },
            output_key="save_params",
            is_terminal=True,
        ),
    ],
)
