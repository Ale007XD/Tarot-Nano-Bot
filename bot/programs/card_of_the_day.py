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
            system="$system_prompt",
            prompt=(
                "Card of the Day: $draw_card.output.card_name\n"
                "$draw_card.output.card_notes\n"
                "Write a vivid, specific daily reading for the seeker (~110-145 words).\n"
                "$day_format\n\n"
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
