"""Sprint 16: system prompts, LLM output sanitizer, and thumbs-down reasons."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest

from bot import database
from bot.database import (
    get_feedback_stats,
    init_db,
    save_reading,
    set_feedback_reason,
    upsert_reading_feedback,
)
from bot.handlers.feedback import handle_feedback_reason, handle_reading_feedback
from bot.keyboards import share_kb, update_feedback_markup
from bot.services.llm_client import LLMResponse, MultiProviderLLMAdapter
from bot.services.prompt_style import clean_llm_output, system_prompt


def test_clean_llm_output_strips_markdown_and_keeps_layout() -> None:
    raw = (
        "### 🕰 Прошлое\n**Башня** и *Луна*, `код`\n\n\n\n* первый шаг\n---\n"
        "_курсив_ от john_doe [тут](https://t.me/a_b)"
    )
    cleaned = clean_llm_output(raw)

    assert cleaned.startswith("🕰 Прошлое\nБашня и Луна, код\n\n• первый шаг")
    assert "курсив от john＿doe тут: https://t.me/a＿b" in cleaned
    assert not set("*_`#[]") & set(cleaned)


def test_system_prompt_is_localized_and_safe_for_nano_vm() -> None:
    assert system_prompt("ru-RU").startswith("Ты таролог")
    assert system_prompt("de").startswith("You are")
    assert "$" not in system_prompt("ru") + system_prompt("en")


async def test_adapter_sends_system_role_and_cleans_output() -> None:
    client = MagicMock()
    client.chat = AsyncMock(
        return_value=LLMResponse(content="**ok**", model="m", provider="p"),
    )

    text, _ = await MultiProviderLLMAdapter(client=client).complete(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    )

    assert text == "ok"
    assert [m["role"] for m in client.chat.call_args.kwargs["messages"]] == ["system", "user"]


@pytest.fixture
async def db_path(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    path = str(tmp_path / "fb.db")
    monkeypatch.setattr(database, "DB_PATH", path)
    # Pre-sprint table without `reason`: init_db must migrate it in place.
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "CREATE TABLE reading_feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "reading_id INTEGER NOT NULL, user_id INTEGER NOT NULL, spread TEXT NOT NULL, "
            "rating INTEGER NOT NULL, created_at INTEGER NOT NULL DEFAULT 0, "
            "updated_at INTEGER NOT NULL DEFAULT 0, UNIQUE(reading_id, user_id))"
        )
        await db.commit()
    await init_db()
    return path


def _callback(data: str, markup: Any) -> MagicMock:
    callback = MagicMock()
    callback.data = data
    callback.from_user = MagicMock(id=7, language_code="ru")
    callback.answer = AsyncMock()
    callback.message.reply_markup = markup
    callback.message.edit_reply_markup = AsyncMock()
    return callback


def _datas(callback: MagicMock) -> list[str]:
    markup = callback.message.edit_reply_markup.call_args.kwargs["reply_markup"]
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


async def test_thumbs_down_asks_reason_then_stores_it(db_path: str) -> None:
    reading_id = await save_reading(
        user_id=7, spread="yes_no", cards="Direct Answer: The Tower", interpretation="x", paid=0
    )
    base = update_feedback_markup(share_kb("ru", ref_user_id=7), reading_id, "ru")

    down = _callback(f"fb:{reading_id}:-1", base)
    await handle_reading_feedback(down)
    assert f"fbr:{reading_id}:offtopic" in _datas(down)

    asked = down.message.edit_reply_markup.call_args.kwargs["reply_markup"]
    picked = _callback(f"fbr:{reading_id}:offtopic", asked)
    await handle_feedback_reason(picked)
    assert not any(d.startswith("fbr:") for d in _datas(picked))

    stats = await get_feedback_stats(days=1)
    assert stats["reasons"] == {"offtopic": 1}
    assert stats["recent_negative"][0]["reason"] == "offtopic"

    # Switching to 👍 drops the stored reason and any reason buttons.
    up = _callback(f"fb:{reading_id}:1", asked)
    await handle_reading_feedback(up)
    assert not any(d.startswith("fbr:") for d in _datas(up))
    assert (await get_feedback_stats())["reasons"] == {}


async def test_reason_requires_own_thumbs_down(db_path: str) -> None:
    reading_id = await save_reading(
        user_id=7, spread="yes_no", cards="c", interpretation="x", paid=0
    )
    assert await set_feedback_reason(reading_id, 7, "other") is False
    await upsert_reading_feedback(reading_id, 7, "yes_no", -1)
    assert await set_feedback_reason(reading_id, 8, "other") is False
    assert await set_feedback_reason(reading_id, 7, "other") is True
    with pytest.raises(ValueError):
        await set_feedback_reason(reading_id, 7, "nonsense")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "🔮 Общий вывод — три карты вместе как прямой ответ на вопрос\nДа.",
            "🔮 Общий вывод\nДа.",
        ),
        ("🧭 Что сделать [два конкретных реалистичных шага]\n1. x", "🧭 Что сделать\n1. x"),
        ("✨ Today's Focus —\nYou carry a lot.", "✨ Today's Focus\nYou carry a lot."),
        ("⚡ Ответ — Нет, сейчас не время.", "⚡ Ответ — Нет, сейчас не время."),
        ("тихом  месте и  or  convey", "тихом месте и or convey"),
    ],
)
def test_clean_llm_output_strips_copied_notes_but_keeps_real_answers(
    raw: str, expected: str
) -> None:
    assert clean_llm_output(raw) == expected


def test_sections_block_marks_notes_private_in_both_languages() -> None:
    from bot.services.prompt_style import sections_block

    for lang in ("ru", "en"):
        block = sections_block("past_present_future", lang)
        assert "never print it" in block and "  [" in block


def test_eval_lint_flags_artifacts_seen_in_real_runs() -> None:
    import importlib.util
    import pathlib
    import sys

    spec = importlib.util.spec_from_file_location(
        "eval_prompts", pathlib.Path(__file__).parent.parent / "scripts" / "eval_prompts.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["eval_prompts"] = mod  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(mod)

    bad = "найти н адежную альтернативу. Вселенная и гармония **вместе** , c onvey"
    result = mod.lint(bad)
    assert result["broken_words"] == 2 and result["stamps"] == 2 and result["markdown"] == 4
    clean = "Сначала решите в чём дело. Потом к врачу, с утра, у друга."
    assert mod.lint(clean)["broken_words"] == 0
