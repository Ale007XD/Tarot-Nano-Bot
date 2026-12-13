from __future__ import annotations

import pytest

from bot.services.prompt_style import sections_block, system_prompt


@pytest.mark.parametrize(
    ("language", "topics"),
    [
        ("ru", ("здоровье", "безопасность", "деньги", "право", "измена", "опасности нет")),
        ("en", ("health", "safety", "money", "law", "cheating", "no danger")),
    ],
)
def test_system_prompt_lists_no_verdict_topics(language: str, topics: tuple[str, ...]) -> None:
    prompt = system_prompt(language)
    assert all(topic in prompt for topic in topics)
    assert "$" not in prompt


@pytest.mark.parametrize(("language", "marker"), [("ru", "без вердикта"), ("en", "no-verdict")])
def test_yes_no_format_carries_the_exception(language: str, marker: str) -> None:
    assert marker in sections_block("yes_no", language)
