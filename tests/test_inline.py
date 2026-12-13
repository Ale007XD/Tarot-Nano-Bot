"""Inline mode: fate-card articles with attribution deep links, throttle, chosen-result tracking."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from bot.handlers import inline as inline_handlers
from bot.i18n import _TEXTS, t
from bot.keyboards import set_bot_username
from bot.services.attribution import build_pick_links, parse_start_args
from bot.services.rate_limit import UserRequestGuard

BOT_USERNAME = "tarot_test_bot"
PICK_URLS = tuple(f"https://t.me/{BOT_USERNAME}?start=pick_{slot}_inline" for slot in (1, 2, 3))


def _fake_query(
    *,
    user_id: int = 42,
    language_code: str = "ru",
    chat_type: str = "private",
) -> SimpleNamespace:
    return SimpleNamespace(
        query="",
        chat_type=chat_type,
        from_user=SimpleNamespace(id=user_id, language_code=language_code, username="tester"),
        answer=AsyncMock(),
    )


@pytest.fixture(autouse=True)
def _fresh_inline_state() -> None:
    """Isolated article cache + bot username for every test."""
    inline_handlers._clear_article_cache()
    set_bot_username(BOT_USERNAME)
    yield
    inline_handlers._clear_article_cache()


def test_i18n_keys_exist_in_both_languages() -> None:
    keys = (
        "inline_pick_title",
        "inline_pick_description",
        "inline_msg",
        "inline_arcana_title",
        "inline_arcana_description",
        "inline_arcana_msg",
        "inline_switch_pm",
    )
    for lang in ("ru", "en"):
        for key in keys:
            assert key in _TEXTS[lang], f"{key} missing in {lang}"


def test_inline_message_contains_url_placeholder_once() -> None:
    for lang in ("ru", "en"):
        assert _TEXTS[lang]["inline_msg"].count("{url}") == 1
        assert _TEXTS[lang]["inline_arcana_msg"].count("{url}") == 1
        assert _TEXTS[lang]["inline_pick_title"].count("{slot}") == 1


def test_campaign_splits_group_from_private() -> None:
    assert inline_handlers._campaign_for_chat_type("group") == "inline_group"
    assert inline_handlers._campaign_for_chat_type("supergroup") == "inline_group"
    assert inline_handlers._campaign_for_chat_type("private") == "inline"
    assert inline_handlers._campaign_for_chat_type("sender") == "inline"
    assert inline_handlers._campaign_for_chat_type(None) == "inline"
    assert inline_handlers._campaign_for_chat_type("  GROUP ") == "inline_group"


def test_articles_carry_pick_deep_links() -> None:
    articles = inline_handlers._build_articles("ru", "inline")
    assert len(articles) == 4
    for slot, article in enumerate(articles[:3], start=1):
        assert article.id == f"pick_{slot}_inline"
        text = article.input_message_content.message_text
        assert text is not None
        assert f"https://t.me/{BOT_USERNAME}?start=pick_{slot}_inline" in text
        assert "Карта судьбы" in article.title
    arcana = articles[3]
    assert arcana.id == "arcana2027"
    assert arcana.input_message_content.message_text is not None
    assert (
        f"https://t.me/{BOT_USERNAME}?start=src_inline" in arcana.input_message_content.message_text
    )


def test_articles_are_localized() -> None:
    ru_titles = [a.title for a in inline_handlers._build_articles("ru", "inline")]
    en_titles = [a.title for a in inline_handlers._build_articles("en", "inline")]
    assert any("Карта судьбы" in title for title in ru_titles)
    assert any("Card of Fate" in title for title in en_titles)
    assert any("Аркан 2027" in title for title in ru_titles)
    assert any("Major Arcana 2027" in title for title in en_titles)


def test_articles_cached_per_lang_and_campaign() -> None:
    first = inline_handlers._build_articles("ru", "inline")
    second = inline_handlers._build_articles("ru", "inline")
    assert first is second
    group = inline_handlers._build_articles("ru", "inline_group")
    assert group is not first
    assert group[0].id == "pick_1_inline_group"


@pytest.mark.asyncio
async def test_inline_query_answers_with_articles_and_pm_button() -> None:
    guard = UserRequestGuard(max_requests=20, window_seconds=60)
    query = _fake_query(chat_type="supergroup")
    with patch.object(inline_handlers, "inline_guard", guard):
        await inline_handlers.inline_cards(query)
    query.answer.assert_awaited_once()
    kwargs = query.answer.await_args.kwargs
    articles = kwargs["results"]
    assert len(articles) == 4
    assert articles[0].id == "pick_1_inline_group"
    assert kwargs["is_personal"] is True
    assert kwargs["cache_time"] == inline_handlers.INLINE_CACHE_TIME
    button = kwargs["button"]
    assert button.start_parameter == "src_inline"
    assert button.text == t("inline_switch_pm", "ru")


@pytest.mark.asyncio
async def test_rate_limited_query_answers_empty_results() -> None:
    guard = UserRequestGuard(max_requests=1, window_seconds=60)
    with patch.object(inline_handlers, "inline_guard", guard):
        first = _fake_query(user_id=7, chat_type="private")
        await inline_handlers.inline_cards(first)
        assert len(first.answer.await_args.kwargs["results"]) == 4

        second = _fake_query(user_id=7, chat_type="private")
        await inline_handlers.inline_cards(second)
        second.answer.assert_awaited_once()
        kwargs = second.answer.await_args.kwargs
        assert kwargs["results"] == []
        assert kwargs["cache_time"] == 0


@pytest.mark.asyncio
async def test_chosen_result_logs_analytics() -> None:
    chosen = SimpleNamespace(
        result_id="pick_2_inline_group",
        from_user=SimpleNamespace(id=42, language_code="ru"),
    )
    with patch.object(inline_handlers, "log_analytics_event", new=AsyncMock()) as log_event:
        await inline_handlers.track_chosen_card(chosen)
    log_event.assert_awaited_once_with(42, "inline_card_chosen", meta="pick_2_inline_group")


@pytest.mark.asyncio
async def test_chosen_result_never_raises_on_db_error() -> None:
    chosen = SimpleNamespace(
        result_id="arcana2027",
        from_user=SimpleNamespace(id=42, language_code="ru"),
    )
    with patch.object(
        inline_handlers,
        "log_analytics_event",
        new=AsyncMock(side_effect=RuntimeError("db down")),
    ):
        await inline_handlers.track_chosen_card(chosen)


def test_pick_links_build_for_inline_campaigns() -> None:
    for campaign in ("inline", "inline_group"):
        built = build_pick_links(BOT_USERNAME, campaign)
        assert built is not None
        safe_campaign, links = built
        assert safe_campaign == campaign
        assert [slot for slot, _ in links] == [1, 2, 3]
        for slot, url in links:
            assert url == f"https://t.me/{BOT_USERNAME}?start=pick_{slot}_{campaign}"


def test_start_args_parse_inline_deep_links() -> None:
    pm = parse_start_args("pick_1_inline", 100)
    assert pm.source == "pick_inline"
    assert pm.pick_slot == 1
    assert pm.pick_campaign == "inline"

    group = parse_start_args("pick_2_inline_group", 100)
    assert group.source == "pick_inline_group"
    assert group.pick_slot == 2
    assert group.pick_campaign == "inline_group"

    arcana = parse_start_args("src_inline", 100)
    assert arcana.source == "inline"
