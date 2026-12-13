"""Inline mode: `@<bot>` in any chat → fate-card articles with attribution deep links.

Design notes:
- No LLM calls here — inline answers must return in well under a second or Telegram
  drops them, so the articles are pure links; the card reveal happens in the private
  chat via the existing `pick_<slot>_<campaign>` deep-link flow (LLM insight is cached
  per campaign/slot/day, so the first user per day pays one call, everyone else hits
  the cache).
- Group vs private queries get separate campaigns (`inline_group` / `inline`) so
  `/sources` splits group virality from PM usage.
- Inline queries are public — any chat can summon the bot — so they run through
  their own throttle pool (`inline_guard`), independent of the LLM rate limits.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import (
    ChosenInlineResult,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultsButton,
    InlineQueryResultUnion,
    InputTextMessageContent,
)

from bot.database import log_analytics_event
from bot.i18n import lang_from_user, t
from bot.keyboards import get_bot_username
from bot.services.attribution import build_pick_links
from bot.services.rate_limit import inline_guard

router = Router(name="inline")

# Answered queries are cached by Telegram for this many seconds (results are the
# same for every user of a language, but is_personal=True keeps the per-user
# throttle meaningful instead of letting the server cache mask a flood).
INLINE_CACHE_TIME = 300

_GROUP_CHAT_TYPES = frozenset({"group", "supergroup"})

# Articles only depend on (lang, campaign) + bot username, so build once and reuse.
_article_cache: dict[str, list[InlineQueryResultUnion]] = {}


def _campaign_for_chat_type(chat_type: str | None) -> str:
    """Pick the attribution campaign: group taps are tracked separately from PM ones."""
    if (chat_type or "").strip().lower() in _GROUP_CHAT_TYPES:
        return "inline_group"
    return "inline"


def _clear_article_cache() -> None:
    """Drop cached articles (bot username is set at startup; tests reset it)."""
    _article_cache.clear()


def _build_articles(lang: str, campaign: str) -> list[InlineQueryResultUnion]:
    """Build the fate-card articles with `pick_` deep links for the given campaign."""
    cache_key = f"{lang}:{campaign}"
    cached = _article_cache.get(cache_key)
    if cached is not None:
        return cached

    uname = (get_bot_username() or "").strip().lstrip("@")
    if not uname:
        return []

    built = build_pick_links(uname, campaign)
    if built is None:
        return []
    safe_campaign, links = built

    articles: list[InlineQueryResultUnion] = []
    for slot, url in links:
        articles.append(
            InlineQueryResultArticle(
                id=f"pick_{slot}_{safe_campaign}",
                title=t("inline_pick_title", lang, slot=str(slot)),
                description=t("inline_pick_description", lang),
                input_message_content=InputTextMessageContent(
                    message_text=t("inline_msg", lang, url=url),
                    parse_mode="HTML",
                ),
            )
        )
    articles.append(
        InlineQueryResultArticle(
            id="arcana2027",
            title=t("inline_arcana_title", lang),
            description=t("inline_arcana_description", lang),
            input_message_content=InputTextMessageContent(
                message_text=t(
                    "inline_arcana_msg", lang, url=f"https://t.me/{uname}?start=src_inline"
                ),
                parse_mode="HTML",
            ),
        )
    )
    _article_cache[cache_key] = articles
    return articles


@router.inline_query()
async def inline_cards(query: InlineQuery) -> None:
    """Answer `@<bot>` with fate-card articles; throttled beyond the inline pool."""
    lang = lang_from_user(query.from_user)
    campaign = _campaign_for_chat_type(query.chat_type)
    articles = _build_articles(lang, campaign)

    if not inline_guard.consume_rate_limit(query.from_user.id).allowed:
        # Telegram expects every inline query to be answered; an empty result set
        # quietly closes the popup for a flooding user without any API cost.
        await query.answer(results=[], cache_time=0, is_personal=True)
        return

    button = InlineQueryResultsButton(
        text=t("inline_switch_pm", lang),
        start_parameter="src_inline",
    )
    await query.answer(
        results=articles,
        cache_time=INLINE_CACHE_TIME,
        is_personal=True,
        button=button,
    )


@router.chosen_inline_result()
async def track_chosen_card(chosen: ChosenInlineResult) -> None:
    """Log which article the user actually picked (the funnel step after the popup)."""
    try:
        await log_analytics_event(
            chosen.from_user.id,
            "inline_card_chosen",
            meta=str(chosen.result_id),
        )
    except Exception as exc:
        logging.debug(f"[inline] inline_card_chosen log skipped: {exc}")
