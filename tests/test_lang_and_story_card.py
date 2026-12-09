"""Tests for Sprint 13: /lang persistent manual switcher and 9:16 PNG Story Card."""

from __future__ import annotations

import datetime
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from aiogram.filters import CommandObject
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from PIL import Image

import bot.database as db_module
import bot.handlers as handlers_pkg
import bot.main as bot_main
from bot.database import (
    add_user,
    get_user,
    get_user_language,
    get_user_reminder,
    init_db,
    load_user_languages_from_db,
    save_card_of_day_cache,
    set_user_language,
    upsert_user_reminder,
)
from bot.handlers.lang import cmd_lang, handle_lang_callback
from bot.handlers.share import handle_story_card_of_day
from bot.i18n import (
    _TEXTS,
    clear_user_lang_cache,
    get_cached_user_lang,
    lang_from_user,
)
from bot.keyboards import (
    language_picker_kb,
    paywall_kb,
    set_bot_username,
    story_card_share_kb,
)
from bot.services.story_card import (
    STORY_HEIGHT,
    STORY_WIDTH,
    build_card_of_day_story_async,
    extract_daily_phrase,
    render_card_of_day_story,
)


def _make_lang_message(
    user_id: int,
    *,
    username: str = "lang_user",
    language_code: str = "en",
    text: str = "/lang",
) -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(id=user_id, username=username, language_code=language_code)
    msg.text = text
    msg.answer = AsyncMock()
    return msg


def _make_callback(
    user_id: int,
    data: str,
    *,
    username: str = "cb_user",
    language_code: str = "en",
) -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(id=user_id, username=username, language_code=language_code)
    cb.data = data
    cb.answer = AsyncMock()
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    cb.message.edit_text = AsyncMock()
    return cb


def test_i18n_texts_no_broken_bold_and_command_registration() -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    assert "lang" in [c.command for c in bot_main._USER_COMMANDS_RU]
    assert "lang" in [c.command for c in bot_main._USER_COMMANDS_EN]
    assert "lang" in handlers_pkg.__all__

    # Default paywall_kb keeps exact 2 rows unless show_story_cta=True
    default_kb = paywall_kb("ru", free_spreads=0)
    assert len(default_kb.inline_keyboard) == 2

    cotd_kb = paywall_kb("ru", free_spreads=0, show_story_cta=True)
    cbs = [btn.callback_data for row in cotd_kb.inline_keyboard for btn in row]
    assert "story:cotd" in cbs

    picker_ru = language_picker_kb("ru")
    assert "✓" in picker_ru.inline_keyboard[0][0].text
    assert "✓" not in picker_ru.inline_keyboard[0][1].text


@pytest.mark.asyncio
async def test_lang_command_callbacks_priority_and_persistence(isolated_db: str) -> None:
    # Default fallback uses Telegram client's language_code
    assert lang_from_user(SimpleNamespace(id=1301, language_code="en-US")) == "en"
    assert lang_from_user(SimpleNamespace(id=1301, language_code="ru-RU")) == "ru"

    await add_user(1301, "en_ui_user", language="en")
    await upsert_user_reminder(1301, enabled=True, language="en")

    # /lang opens RU / EN selector
    msg_open = _make_lang_message(1301, language_code="en", text="/lang")
    await cmd_lang(msg_open, CommandObject(prefix="/", command="lang", args=None))
    open_kb = msg_open.answer.call_args.kwargs["reply_markup"]
    assert isinstance(open_kb, InlineKeyboardMarkup)
    open_cbs = [btn.callback_data for row in open_kb.inline_keyboard for btn in row]
    assert open_cbs == ["lang:set:ru", "lang:set:en"]

    # Switching to RU sets manual override, syncs reminders, and logs analytics
    cb_ru = _make_callback(1301, "lang:set:ru", language_code="en")
    await handle_lang_callback(cb_ru)
    cb_ru.answer.assert_awaited_once()
    cb_ru.message.edit_text.assert_awaited_once()
    assert await get_user_language(1301) == ("ru", True)
    assert lang_from_user(SimpleNamespace(id=1301, language_code="en")) == "ru"

    rem = await get_user_reminder(1301)
    assert rem is not None and rem["language"] == "ru"

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT meta FROM analytics_events "
            "WHERE user_id = ? AND event_name = 'language_changed'",
            (1301,),
        )
        ev_rows = await cur.fetchall()
    assert [row[0] for row in ev_rows] == ["ru"]

    # Repeat /start with Telegram language_code='en' must NOT overwrite manual RU setting
    created = await add_user(1301, "en_ui_user_v2", language="en")
    assert created is False
    user_row = await get_user(1301)
    assert user_row is not None
    assert user_row[1] == "en_ui_user_v2"
    assert await get_user_language(1301) == ("ru", True)

    # Non-manual user keeps dynamic language refresh on repeat /start
    await add_user(1302, "auto_user", language="ru")
    await add_user(1302, "auto_user", language="en")
    auto_row = await get_user(1302)
    assert auto_row is not None and auto_row[1] == "auto_user"
    assert await get_user_language(1302) == ("en", False)

    # Simulate process restart: cache cleared, then hydrated from DB
    clear_user_lang_cache()
    assert get_cached_user_lang(1301) is None
    assert lang_from_user(SimpleNamespace(id=1301, language_code="en")) == "en"

    loaded_count = await load_user_languages_from_db()
    assert loaded_count == 1
    assert get_cached_user_lang(1301) == "ru"
    assert get_cached_user_lang(1302) is None
    assert lang_from_user(SimpleNamespace(id=1301, language_code="en")) == "ru"

    # Invalid callback option leaves stored preference intact
    cb_bad = _make_callback(1301, "lang:set:fr", language_code="en")
    await handle_lang_callback(cb_bad)
    cb_bad.answer.assert_awaited_once()
    assert cb_bad.answer.call_args.kwargs.get("show_alert") is True
    assert await get_user_language(1301) == ("ru", True)

    # Direct `/lang en` command switches immediately
    msg_direct = _make_lang_message(1301, language_code="ru", text="/lang en")
    await cmd_lang(msg_direct, CommandObject(prefix="/", command="lang", args="en"))
    assert await get_user_language(1301) == ("en", True)
    assert lang_from_user(SimpleNamespace(id=1301, language_code="ru")) == "en"


@pytest.mark.asyncio
async def test_language_manual_column_migration_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = str(tmp_path / "legacy_s12.db")
    async with aiosqlite.connect(db_file) as db:
        await db.execute("""
            CREATE TABLE users(
                user_id      INTEGER PRIMARY KEY,
                username     TEXT,
                referrer_id  INTEGER,
                free_spreads INTEGER DEFAULT 1,
                source       TEXT,
                language     TEXT,
                created_at   INTEGER NOT NULL DEFAULT 0,
                ref_source   TEXT DEFAULT NULL
            )
        """)
        await db.execute(
            "INSERT INTO users(user_id, username, language, created_at) VALUES(777, 'old', 'en', 100)"
        )
        await db.commit()

    monkeypatch.setattr(db_module, "DB_PATH", db_file)
    await init_db()
    await init_db()  # idempotent second run

    async with aiosqlite.connect(db_file) as db:
        cur = await db.execute("PRAGMA table_info(users)")
        cols = {row[1] for row in await cur.fetchall()}
    assert "language_manual" in cols
    assert await get_user_language(777) == ("en", False)

    await set_user_language(777, "ru", manual=True)
    assert await get_user_language(777) == ("ru", True)


@pytest.mark.asyncio
async def test_extract_daily_phrase_and_story_card_pillow_rendering(tmp_path: Path) -> None:
    phrase_clean = extract_daily_phrase(
        "✨ *Энергия дня:*\nСегодня отличный момент для смелого шага. Вечер принесёт покой.",
        lang="ru",
    )
    assert "*" not in phrase_clean
    assert "Сегодня" in phrase_clean or "Энергия дня" in phrase_clean

    long_text = " ".join(["trust your inner compass when clouds gather"] * 8)
    phrase_trimmed = extract_daily_phrase(long_text, lang="en", max_chars=70)
    assert len(phrase_trimmed) <= 70
    assert phrase_trimmed.endswith("…")

    assert extract_daily_phrase(None, lang="ru")
    assert extract_daily_phrase("   ", lang="en")

    ru_png = render_card_of_day_story(
        card_name="Туз Кубков",
        interpretation="День открытого сердца и искреннего вдохновения. Доверяйте чувствам.",
        card_file="cups01.jpg",
        lang="ru",
        execution_date="2026-12-08",
        bot_username="@destiny_oracle_bot",
    )
    assert ru_png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(ru_png)) as im_ru:
        assert im_ru.size == (STORY_WIDTH, STORY_HEIGHT)
        assert im_ru.mode == "RGB"

    en_rev_png = render_card_of_day_story(
        card_name="Ace of Cups (Reversed)",
        interpretation="Pause and tend to your emotional boundaries before giving more energy.",
        card_file="cups01.jpg",
        lang="en",
        execution_date="2026-12-08",
        bot_username="destiny_oracle_bot",
    )
    assert en_rev_png != ru_png
    with Image.open(io.BytesIO(en_rev_png)) as im_rev:
        assert im_rev.size == (STORY_WIDTH, STORY_HEIGHT)

    fallback_png = await build_card_of_day_story_async(
        card_name="The Star",
        interpretation="Hope lights up the horizon.",
        card_file="missing_card.jpg",
        lang="en",
        execution_date="2026-12-08",
        cards_dir=tmp_path,
    )
    assert fallback_png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(fallback_png)) as im_fb:
        assert im_fb.size == (STORY_WIDTH, STORY_HEIGHT)


@pytest.mark.asyncio
async def test_story_card_callback_handler_and_cache_fallback(isolated_db: str) -> None:
    set_bot_username("tarot_test_bot")
    await add_user(1305, "story_user", language="en")

    # Without a drawn Card of the Day today, prompt user to run /draw
    cb_missing = _make_callback(1305, "story:cotd", language_code="en")
    await handle_story_card_of_day(cb_missing)
    cb_missing.answer.assert_awaited_once()
    assert cb_missing.answer.call_args.kwargs.get("show_alert") is True
    assert "/draw" in cb_missing.answer.call_args.args[0]
    cb_missing.message.answer_photo.assert_not_awaited()

    # Save EN Card of the Day, then switch manual language to RU before requesting Story Card
    today = datetime.date.today().isoformat()
    await save_card_of_day_cache(
        user_id=1305,
        execution_date=today,
        language="en",
        card_name="Ace of Cups",
        interpretation="Open your heart today. Let calm intuition guide your next step.",
        card_file="cups01.jpg",
    )
    await set_user_language(1305, "ru", manual=True)

    cb_ok = _make_callback(1305, "story:cotd", language_code="en")
    await handle_story_card_of_day(cb_ok)
    cb_ok.answer.assert_awaited_once()
    cb_ok.message.answer_photo.assert_awaited_once()

    photo_kwargs = cb_ok.message.answer_photo.call_args.kwargs
    sent_photo = photo_kwargs["photo"]
    assert isinstance(sent_photo, BufferedInputFile)
    assert sent_photo.filename == f"story_{today}.png"
    with Image.open(io.BytesIO(sent_photo.data)) as img:
        assert img.size == (STORY_WIDTH, STORY_HEIGHT)

    share_markup = photo_kwargs["reply_markup"]
    assert isinstance(share_markup, InlineKeyboardMarkup)
    share_url = share_markup.inline_keyboard[0][0].url or ""
    assert "t.me/share/url" in share_url
    assert "ref_1305" in share_url
    assert "tarot_test_bot" in share_url

    # Direct helper check matches handler markup structure
    direct_share = story_card_share_kb("ru", ref_user_id=1305, bot_username="tarot_test_bot")
    assert direct_share.inline_keyboard[0][0].url == share_url

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name, meta FROM analytics_events "
            "WHERE user_id = ? AND event_name = 'story_card_generated'",
            (1305,),
        )
        rows = await cur.fetchall()
    assert [(row[0], row[1]) for row in rows] == [("story_card_generated", "cups01.jpg:ru")]
