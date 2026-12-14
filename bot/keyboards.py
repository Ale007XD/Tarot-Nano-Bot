from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.i18n import t
from bot.services.attribution import build_gift_link, build_pair_link, build_view_link
from bot.services.bundles import BUNDLE_ORDER, get_bundle, savings_percent
from bot.services.pricing import get_price_stars
from bot.services.spreads import SPREAD_ORDER, get_spread

_BOT_USERNAME: str = "tarotnanovmbot"


def set_bot_username(username: str) -> None:
    """Cache the live bot username discovered on startup."""
    global _BOT_USERNAME
    cleaned = username.strip().lstrip("@")
    if cleaned:
        _BOT_USERNAME = cleaned


def get_bot_username() -> str:
    return _BOT_USERNAME


def _share_url(
    text: str,
    bot_username: str | None = None,
    ref_user_id: int | None = None,
) -> str:
    """Telegram share URL with optional referral attribution — works without inline mode."""
    import urllib.parse

    uname = bot_username or _BOT_USERNAME
    link = (
        f"https://t.me/{uname}?start=ref_{ref_user_id}" if ref_user_id else f"https://t.me/{uname}"
    )
    return (
        f"https://t.me/share/url?url={urllib.parse.quote(link, safe='')}"
        f"&text={urllib.parse.quote(text)}"
    )


def _share_view_url(
    lang: str,
    view_hash: str | None,
    bot_username: str | None = None,
) -> str | None:
    """Telegram share URL for a privacy-safe verified reading proof (?start=view_<hash8>)."""
    import urllib.parse

    if not view_hash:
        return None
    link = build_view_link(bot_username or _BOT_USERNAME, view_hash)
    if link is None:
        return None
    is_ru = (lang or "").strip().lower().startswith("ru")
    seal = view_hash.strip()[:8].upper()
    text = (
        f"🔐 Печать честной колоды #{seal} в Destiny Oracle — посмотри выпавшие карты:"
        if is_ru
        else f"🔐 Verified Fair Deck Seal #{seal} in Destiny Oracle — view drawn cards:"
    )
    return (
        f"https://t.me/share/url?url={urllib.parse.quote(link, safe='')}"
        f"&text={urllib.parse.quote(text)}"
    )


def start_kb(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("btn_draw", lang), callback_data="draw")]]
    )


def feedback_buttons(
    reading_id: int,
    lang: str = "en",
    user_rating: int | None = None,
) -> list[InlineKeyboardButton]:
    """Inline 👍 / 👎 quality feedback row bound to a persisted reading_id."""
    up_label = f"{t('btn_fb_up', lang)} ✓" if user_rating == 1 else t("btn_fb_up", lang)
    down_label = f"{t('btn_fb_down', lang)} ✓" if user_rating == -1 else t("btn_fb_down", lang)
    return [
        InlineKeyboardButton(text=up_label, callback_data=f"fb:{reading_id}:1"),
        InlineKeyboardButton(text=down_label, callback_data=f"fb:{reading_id}:-1"),
    ]


def feedback_reason_rows(reading_id: int, lang: str = "en") -> list[list[InlineKeyboardButton]]:
    """One button per row so reason labels are not truncated on phones."""
    return [
        [
            InlineKeyboardButton(
                text=t(f"btn_fb_reason_{reason}", lang),
                callback_data=f"fbr:{reading_id}:{reason}",
            )
        ]
        for reason in ("generic", "offtopic", "other")
    ]


def update_feedback_markup(
    markup: InlineKeyboardMarkup | None,
    reading_id: int,
    lang: str = "en",
    user_rating: int | None = None,
    show_reasons: bool = False,
) -> InlineKeyboardMarkup:
    """Update feedback row markers in place while keeping existing rows intact."""
    new_fb_row = feedback_buttons(reading_id, lang, user_rating=user_rating)
    block = [new_fb_row]
    if show_reasons:
        block += feedback_reason_rows(reading_id, lang)
    if markup is None:
        return InlineKeyboardMarkup(inline_keyboard=block)

    prefix = f"fb:{reading_id}:"
    reason_prefix = f"fbr:{reading_id}:"
    new_rows: list[list[InlineKeyboardButton]] = []
    replaced = False
    for row in markup.inline_keyboard:
        data = [btn.callback_data for btn in row if isinstance(btn.callback_data, str)]
        if any(value.startswith(reason_prefix) for value in data):
            continue
        if any(value.startswith(prefix) for value in data):
            new_rows.extend(block)
            replaced = True
        else:
            new_rows.append(list(row))
    if not replaced:
        return InlineKeyboardMarkup(inline_keyboard=block)
    return InlineKeyboardMarkup(inline_keyboard=new_rows)


def followup_question_kb(
    reading_id: int,
    lang: str = "en",
    price_stars: int | None = None,
    *,
    free_followups: int = 0,
) -> InlineKeyboardMarkup:
    """Prompt controls while awaiting an optional clarifying follow-up question."""
    if free_followups > 0:
        skip_text = t("btn_followup_free_skip", lang)
    else:
        price = (
            price_stars
            if (price_stars is not None and price_stars > 0)
            else get_price_stars("followup")
        )
        skip_text = t("btn_followup_skip", lang, price=str(price))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=skip_text,
                    callback_data=f"fu:go:{reading_id}",
                ),
                InlineKeyboardButton(
                    text=t("btn_topic_cancel", lang),
                    callback_data="fu:cancel",
                ),
            ]
        ]
    )


def paywall_kb(
    lang: str = "en",
    free_spreads: int = 0,
    price_stars: int | None = None,
    *,
    show_reminder_cta: bool = False,
    show_story_cta: bool = False,
    show_weekly_cta: bool = False,
    reading_id: int | None = None,
    user_rating: int | None = None,
) -> InlineKeyboardMarkup:
    if free_spreads > 0:
        label = t("btn_free_reading", lang, count=str(free_spreads))
    else:
        price = price_stars if (price_stars is not None and price_stars > 0) else get_price_stars()
        label = t("btn_buy_price", lang, price=str(price))
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=label, callback_data="buy")],
        [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")],
    ]
    if show_story_cta:
        rows.append(
            [InlineKeyboardButton(text=t("btn_story_card", lang), callback_data="story:cotd")]
        )
    if show_weekly_cta:
        rows.append(
            [InlineKeyboardButton(text=t("btn_weekly_wrapped", lang), callback_data="weekly:open")]
        )
    if show_reminder_cta:
        rows.append(
            [InlineKeyboardButton(text=t("btn_reminder_cta", lang), callback_data="rem:menu")]
        )
    if reading_id is not None and reading_id > 0:
        rows.append(feedback_buttons(reading_id, lang, user_rating=user_rating))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def reminder_settings_kb(
    lang: str = "en",
    *,
    enabled: bool = False,
    hour_local: int = 9,
    minute_local: int = 0,
    tz_offset_min: int = 0,
) -> InlineKeyboardMarkup:
    """Inline controls for daily Card of the Day reminder time, timezone, and opt-in toggle."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    time_row = [
        InlineKeyboardButton(
            text=(
                f"✓ {hour:02d}:00"
                if (enabled and hour_local == hour and minute_local == 0)
                else f"{hour:02d}:00"
            ),
            callback_data=f"rem:time:{hour}",
        )
        for hour in (8, 9, 12, 20)
    ]

    tz_presets = (
        [("UTC", 0), ("МСК +3", 180), ("+5", 300), ("+7", 420)]
        if is_ru
        else [("UTC", 0), ("UTC+1", 60), ("UTC+3", 180), ("UTC-5", -300)]
    )
    tz_row = [
        InlineKeyboardButton(
            text=f"✓ {lbl}" if tz_offset_min == offset else lbl,
            callback_data=f"rem:tz:{offset}",
        )
        for lbl, offset in tz_presets
    ]

    toggle_row = [
        InlineKeyboardButton(
            text=t("btn_reminder_disable" if enabled else "btn_reminder_enable", lang),
            callback_data="rem:off" if enabled else "rem:on",
        )
    ]
    return InlineKeyboardMarkup(inline_keyboard=[time_row, tz_row, toggle_row])


def reminder_push_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Inline action buttons attached to daily reminder push messages."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_reminder_draw_now", lang), callback_data="draw")],
            [InlineKeyboardButton(text=t("btn_reminder_settings", lang), callback_data="rem:menu")],
        ]
    )


def spread_picker_kb(lang: str = "en", free_spreads: int = 0) -> InlineKeyboardMarkup:
    """Menu keyboard displaying all available Tarot spread formats and live pricing."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    rows: list[list[InlineKeyboardButton]] = []
    for spread_key in SPREAD_ORDER:
        spec = get_spread(spread_key)
        title = spec.title_ru if is_ru else spec.title_en
        if spec.allow_free and free_spreads > 0:
            price_tag = "🎁 Бесплатно" if is_ru else "🎁 Free"
        else:
            price = get_price_stars(spec.sku)
            price_tag = f"⭐ {price}★"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{spec.emoji} {title} — {price_tag}",
                    callback_data=f"spread:{spec.key}",
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text=t("btn_arcana_2027", lang), callback_data="arcana2027:start")]
    )
    rows.append([InlineKeyboardButton(text=t("btn_pair_menu", lang), callback_data="pair:start")])
    rows.append([InlineKeyboardButton(text=t("btn_gift_menu", lang), callback_data="gift:start")])
    rows.append([InlineKeyboardButton(text=t("btn_packs_menu", lang), callback_data="shop:packs")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def packs_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Menu keyboard displaying Stars reading credit packs and savings badges."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    single_price = get_price_stars("full_reading")
    rows: list[list[InlineKeyboardButton]] = []
    for sku in BUNDLE_ORDER:
        spec = get_bundle(sku)
        if spec is None:
            continue
        price = get_price_stars(spec.sku)
        title = spec.title_ru if is_ru else spec.title_en
        disc = savings_percent(price, spec.credits, single_price)
        badge = f" (-{disc}%)" if disc >= 5 else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{spec.emoji} {title} — {price}★{badge}",
                    callback_data=f"buy_pack:{spec.sku}",
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text=t("btn_use_spreads", lang), callback_data="spread:menu")]
    )
    rows.append(
        [InlineKeyboardButton(text=t("btn_stars_guide", lang), callback_data="shop:stars_guide")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bundle_after_purchase_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Action keyboard shown right after bundle credit purchase or promo activation."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_use_spreads", lang), callback_data="spread:menu")],
            [InlineKeyboardButton(text=t("btn_start_classic", lang), callback_data="buy")],
        ]
    )


def spread_question_kb(spread_type: str, lang: str = "en") -> InlineKeyboardMarkup:
    """Prompt controls while awaiting an optional question for a chosen spread format."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_spread_skip", lang),
                    callback_data=f"spread_go:{spread_type}",
                ),
                InlineKeyboardButton(
                    text=t("btn_topic_cancel", lang),
                    callback_data="topic:cancel",
                ),
            ]
        ]
    )


def share_after_payment_kb(
    lang: str = "en",
    trace_hash: str = "",
    ref_user_id: int | None = None,
    *,
    reading_id: int | None = None,
    allow_followup: bool = False,
    user_rating: int | None = None,
    view_hash: str | None = None,
) -> InlineKeyboardMarkup:
    """Share (+ optional clarifier, feedback & public seal) buttons after a paid reading."""
    del trace_hash  # kept for backward compatibility
    share_text = (
        "Я только что получил таро-расклад в Destiny Oracle 🔮 Попробуй свою карту дня:"
        if lang == "ru"
        else "I just got my tarot reading in Destiny Oracle 🔮 Draw your card of the day:"
    )
    btn_label = (
        "🎁 Поделиться (+1 расклад за друга)"
        if lang == "ru"
        else "🎁 Share (+1 reading when friend draws)"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=btn_label,
                url=_share_url(share_text, ref_user_id=ref_user_id),
            )
        ]
    ]
    if reading_id is not None and reading_id > 0:
        if allow_followup:
            fu_price = get_price_stars("followup")
            rows.append(
                [
                    InlineKeyboardButton(
                        text=t("btn_followup_cta", lang, price=str(fu_price)),
                        callback_data=f"fu:ask:{reading_id}",
                    )
                ]
            )
        rows.append(feedback_buttons(reading_id, lang, user_rating=user_rating))
    view_url = _share_view_url(lang, view_hash)
    if view_url is not None:
        rows.append([InlineKeyboardButton(text=t("btn_share_view", lang), url=view_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def share_kb(
    lang: str = "en",
    ref_user_id: int | None = None,
    *,
    reading_id: int | None = None,
    allow_followup: bool = False,
    user_rating: int | None = None,
    view_hash: str | None = None,
) -> InlineKeyboardMarkup:
    """Share keyboard (+ optional clarifier, feedback & public seal) for free readings."""
    share_text = (
        "Я только что получил таро-расклад в Destiny Oracle 🔮 Попробуй свою карту дня:"
        if lang == "ru"
        else "I just got my tarot reading in Destiny Oracle 🔮 Draw your card of the day:"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=t("btn_share", lang),
                url=_share_url(share_text, ref_user_id=ref_user_id),
            )
        ]
    ]
    if reading_id is not None and reading_id > 0:
        if allow_followup:
            fu_price = get_price_stars("followup")
            rows.append(
                [
                    InlineKeyboardButton(
                        text=t("btn_followup_cta", lang, price=str(fu_price)),
                        callback_data=f"fu:ask:{reading_id}",
                    )
                ]
            )
        rows.append(feedback_buttons(reading_id, lang, user_rating=user_rating))
    view_url = _share_view_url(lang, view_hash)
    if view_url is not None:
        rows.append([InlineKeyboardButton(text=t("btn_share_view", lang), url=view_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def topic_picker_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """1-step topic or custom question selector before a full reading."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_topic_love", lang), callback_data="topic:love"),
                InlineKeyboardButton(
                    text=t("btn_topic_career", lang), callback_data="topic:career"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_topic_choice", lang), callback_data="topic:choice"
                ),
                InlineKeyboardButton(
                    text=t("btn_topic_general", lang), callback_data="topic:general"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_topic_custom", lang), callback_data="topic:custom"
                ),
            ],
            [
                InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu"),
            ],
        ]
    )


def topic_custom_cancel_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Prompt controls while waiting for custom question text."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_topic_skip", lang), callback_data="topic:general"),
                InlineKeyboardButton(
                    text=t("btn_topic_cancel", lang), callback_data="topic:cancel"
                ),
            ]
        ]
    )


# ---------------------------------------------------------------------------
# Admin Multi-Provider LLM Keyboards
# ---------------------------------------------------------------------------


def provider_status_icon(info: dict[str, object]) -> str:
    if not info.get("enabled", True):
        return "⏸"
    if not info.get("has_key", False):
        return "⚪️"
    status = str(info.get("status", ""))
    if status == "healthy":
        return "🟢"
    if status == "degraded":
        return "🟡"
    return "🔴"


def admin_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🤖 Управление LLM и ключами",
                    callback_data="adm_llm:home",
                )
            ]
        ]
    )


def admin_llm_home_kb(providers_info: list[dict[str, object]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for p in providers_info:
        icon = provider_status_icon(p)
        name = str(p["name"])
        display = str(p.get("display_name", name))
        prio = p.get("priority", 0)
        active_model = str(p.get("active_model", ""))
        short_model = active_model.split("/")[-1][:22]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{icon} #{prio} {display} · {short_model}",
                    callback_data=f"adm_llm:prov:{name}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔄 Проверить здоровье всех провайдеров",
                callback_data="adm_llm:health",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_provider_detail_kb(provider_info: dict[str, object]) -> InlineKeyboardMarkup:
    name = str(provider_info["name"])
    enabled = bool(provider_info.get("enabled", True))
    toggle_label = "⏸ Выключить провайдер" if enabled else "▶️ Включить провайдер"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔑 Загрузить / сменить API-ключ",
                    callback_data=f"adm_llm:key:{name}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧠 Выбрать модель",
                    callback_data=f"adm_llm:models:{name}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬆️ Приоритет выше",
                    callback_data=f"adm_llm:prio:{name}:up",
                ),
                InlineKeyboardButton(
                    text="⬇️ Приоритет ниже",
                    callback_data=f"adm_llm:prio:{name}:down",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=toggle_label,
                    callback_data=f"adm_llm:toggle:{name}",
                ),
                InlineKeyboardButton(
                    text="🩺 Проверить",
                    callback_data=f"adm_llm:check:{name}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ К списку провайдеров",
                    callback_data="adm_llm:home",
                )
            ],
        ]
    )


def admin_provider_models_kb(provider_info: dict[str, object]) -> InlineKeyboardMarkup:
    name = str(provider_info["name"])
    active_model = str(provider_info.get("active_model", ""))
    models = provider_info.get("models", [])
    rows: list[list[InlineKeyboardButton]] = []
    if isinstance(models, list):
        for idx, m in enumerate(models):
            model_str = str(m)
            marker = "✅ " if model_str == active_model else "▫️ "
            label = f"{marker}{model_str}"
            if len(label) > 60:
                label = label[:57] + "..."
            rows.append(
                [
                    InlineKeyboardButton(
                        text=label,
                        callback_data=f"adm_llm:pick:{name}:{idx}",
                    )
                ]
            )
    rows.append(
        [
            InlineKeyboardButton(
                text="✏️ Ввести свою модель вручную",
                callback_data=f"adm_llm:custom:{name}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Назад к провайдеру",
                callback_data=f"adm_llm:prov:{name}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_cancel_input_kb(provider_name: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=f"adm_llm:cancel:{provider_name}",
                )
            ]
        ]
    )


def admin_broadcast_confirm_kb(job_id: str, recipient_count: int) -> InlineKeyboardMarkup:
    """Confirm or cancel a drafted segmented admin broadcast."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✅ Отправить ({recipient_count})",
                    callback_data=f"adm_bc:confirm:{job_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=f"adm_bc:cancel:{job_id}",
                ),
            ]
        ]
    )


def admin_broadcast_cancel_active_kb() -> InlineKeyboardMarkup:
    """Stop button displayed while a background broadcast is running."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛑 Остановить рассылку",
                    callback_data="adm_bc:abort",
                )
            ]
        ]
    )


def migration_announce_confirm_kb(recipient_count: int) -> InlineKeyboardMarkup:
    """Confirm or cancel the migration announcement broadcast."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✅ Отправить ({recipient_count})",
                    callback_data="migm_bc:confirm",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="migm_bc:cancel",
                ),
            ]
        ]
    )


def language_picker_kb(current_lang: str = "en") -> InlineKeyboardMarkup:
    """Inline RU / EN language selector with checkmark on the active language."""
    norm = "ru" if (current_lang or "").strip().lower().startswith("ru") else "en"
    ru_label = f"✓ {t('btn_lang_ru', norm)}" if norm == "ru" else t("btn_lang_ru", norm)
    en_label = f"✓ {t('btn_lang_en', norm)}" if norm == "en" else t("btn_lang_en", norm)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=ru_label, callback_data="lang:set:ru"),
                InlineKeyboardButton(text=en_label, callback_data="lang:set:en"),
            ]
        ]
    )


def story_card_share_kb(
    lang: str = "en",
    *,
    ref_user_id: int | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Referral share button attached below the generated 9:16 Card of the Day Story PNG."""
    norm = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    share_text = (
        "Моя Карта дня из Destiny Oracle 🔮 Вытяни свою карту:"
        if norm == "ru"
        else "My Card of the Day from Destiny Oracle 🔮 Draw yours:"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_story_share", norm),
                    url=_share_url(
                        share_text,
                        bot_username=bot_username,
                        ref_user_id=ref_user_id,
                    ),
                )
            ]
        ]
    )


def arcana_2027_cancel_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Cancel prompt while awaiting birth day & month (DD.MM) for 2027 Arcana."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_topic_cancel", lang), callback_data="arcana2027:cancel"
                )
            ]
        ]
    )


def arcana_2027_result_kb(
    lang: str = "en",
    dob_mmdd: str = "",
    *,
    ref_user_id: int | None = None,
    price_stars: int | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Action keyboard below 'My 2027 Arcana' poster: buy full 2027 forecast or share."""
    norm = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    price = (
        price_stars
        if (price_stars is not None and price_stars > 0)
        else get_price_stars("year_2027")
    )
    clean_dob = (dob_mmdd or "").strip()[:10] or "01.01"
    share_text = (
        "Мой личный Аркан 2027 года в Destiny Oracle ✨ Проверь свой по дате рождения:"
        if norm == "ru"
        else "My 2027 Major Arcana from Destiny Oracle ✨ Reveal yours by birth day:"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_arcana_2027_buy", norm, price=str(price)),
                    callback_data=f"arcana2027:buy:{clean_dob}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_arcana_2027_share", norm),
                    url=_share_url(
                        share_text,
                        bot_username=bot_username,
                        ref_user_id=ref_user_id,
                    ),
                )
            ],
        ]
    )


def pick_result_kb(lang: str = "en", free_spreads: int = 0) -> InlineKeyboardMarkup:
    """Conversion CTA keyboard under interactive channel Pick-a-Card (1-2-3) answer."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    if free_spreads > 0:
        label = f"🎁 Бесплатно ({free_spreads} шт.)" if is_ru else f"🎁 Free ({free_spreads} left)"
    else:
        price = get_price_stars("full_reading")
        label = f"{price}★"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_pick_full", lang, label=label),
                    callback_data="buy",
                )
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_arcana_2027", lang),
                    callback_data="arcana2027:start",
                )
            ],
            [InlineKeyboardButton(text=t("btn_draw", lang), callback_data="draw")],
        ]
    )


def public_view_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """CTA keyboard under public verified reading receipt (/start view_<hash8>)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_draw", lang), callback_data="draw")],
            [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")],
            [
                InlineKeyboardButton(
                    text=t("btn_arcana_2027", lang), callback_data="arcana2027:start"
                )
            ],
        ]
    )


def _direct_share_url(text: str, target_url: str) -> str:
    import urllib.parse

    return (
        f"https://t.me/share/url?url={urllib.parse.quote(target_url, safe='')}"
        f"&text={urllib.parse.quote(text)}"
    )


def pair_mode_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Mode selector for Dual-Player Pair Reading ('Mirror of Bond')."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_pair_love", lang), callback_data="pair:mode:love")],
            [
                InlineKeyboardButton(
                    text=t("btn_pair_friends", lang), callback_data="pair:mode:friends"
                )
            ],
            [InlineKeyboardButton(text=t("btn_pair_work", lang), callback_data="pair:mode:work")],
            [InlineKeyboardButton(text=t("btn_topic_cancel", lang), callback_data="pair:cancel")],
        ]
    )


def pair_topic_kb(mode: str, lang: str = "en") -> InlineKeyboardMarkup:
    """Prompt controls while waiting for creator's optional shared question/context."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_pair_skip", lang), callback_data=f"pair:go:{mode}"
                ),
                InlineKeyboardButton(text=t("btn_topic_cancel", lang), callback_data="pair:cancel"),
            ]
        ]
    )


def pair_invite_kb(
    lang: str = "en",
    token: str = "",
    *,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Share button sending Partner 2 a Telegram deep link (?start=pair_<token>)."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    uname = bot_username or _BOT_USERNAME
    link = build_pair_link(uname, token) or f"https://t.me/{uname}"
    share_text = (
        "Я вытянул(а) свою половину парного Таро-расклада в Destiny Oracle 💞 "
        "Вытяни свои 2 карты и посмотри общий разбор:"
        if is_ru
        else (
            "I drew my half of a Dual-Player Tarot Reading in Destiny Oracle 💞 "
            "Draw your 2 cards to reveal our shared mirror:"
        )
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_pair_share", lang),
                    url=_direct_share_url(share_text, link),
                )
            ]
        ]
    )


def pair_join_kb(lang: str = "en", token: str = "") -> InlineKeyboardMarkup:
    """Join button shown to Partner 2 opening ?start=pair_<token>."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_pair_join", lang), callback_data=f"pair:join:{token}"
                )
            ]
        ]
    )


def pair_result_kb(
    lang: str = "en",
    token: str = "",
    *,
    deep_unlocked: bool = False,
    price_stars: int | None = None,
) -> InlineKeyboardMarkup:
    """Keyboard under completed Dual-Player Pair Reading (upsell deep 99★ unlock)."""
    rows: list[list[InlineKeyboardButton]] = []
    if not deep_unlocked:
        price = (
            price_stars
            if (price_stars is not None and price_stars > 0)
            else get_price_stars("pair_deep")
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("btn_pair_deep_buy", lang, price=str(price)),
                    callback_data=f"pair:deep:{token}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text=t("btn_draw", lang), callback_data="draw")])
    rows.append(
        [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def gift_occasion_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Occasion picker for sending a Tarot support card or certificate to a friend."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_gift_support", lang), callback_data="gift:occ:support"
                )
            ],
            [InlineKeyboardButton(text=t("btn_gift_exam", lang), callback_data="gift:occ:exam")],
            [
                InlineKeyboardButton(
                    text=t("btn_gift_new_year", lang), callback_data="gift:occ:new_year"
                )
            ],
            [InlineKeyboardButton(text=t("btn_gift_smile", lang), callback_data="gift:occ:smile")],
            [InlineKeyboardButton(text=t("btn_topic_cancel", lang), callback_data="gift:cancel")],
        ]
    )


def gift_recipient_kb(occasion: str, lang: str = "en") -> InlineKeyboardMarkup:
    """Controls while waiting for friend's name."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_gift_skip_name", lang), callback_data=f"gift:skip:{occasion}"
                ),
                InlineKeyboardButton(text=t("btn_topic_cancel", lang), callback_data="gift:cancel"),
            ]
        ]
    )


def gift_share_kb(
    lang: str = "en",
    token: str = "",
    *,
    occasion: str = "support",
    is_paid: bool = False,
    price_stars: int | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Share button (?start=gift_<token>) + optional 69★ full-reading certificate upsell."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    uname = bot_username or _BOT_USERNAME
    link = build_gift_link(uname, token) or f"https://t.me/{uname}"
    share_text = (
        "🎁 Тебе пришла персональная Таро-открытка с тёплым посланием в Destiny Oracle — открой:"
        if is_ru
        else "🎁 Someone drew a personal Tarot support card for you in Destiny Oracle — open it:"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=t("btn_gift_share", lang),
                url=_direct_share_url(share_text, link),
            )
        ]
    ]
    if not is_paid:
        price = (
            price_stars
            if (price_stars is not None and price_stars > 0)
            else get_price_stars("gift_spread")
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("btn_gift_buy_cert", lang, price=str(price)),
                    callback_data=f"gift:buy:{occasion}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def gift_received_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Action keyboard shown after recipient opens a friend's gifted Tarot card."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_draw", lang), callback_data="draw")],
            [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")],
            [InlineKeyboardButton(text=t("btn_gift_menu", lang), callback_data="gift:start")],
        ]
    )


def evening_checkin_kb(lang: str = "en", execution_date: str = "") -> InlineKeyboardMarkup:
    """1-tap evening check-in buttons (Spot On / Partly / Off Track)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_checkin_hit", lang),
                    callback_data=f"checkin:{execution_date}:hit",
                ),
                InlineKeyboardButton(
                    text=t("btn_checkin_partial", lang),
                    callback_data=f"checkin:{execution_date}:partial",
                ),
                InlineKeyboardButton(
                    text=t("btn_checkin_miss", lang),
                    callback_data=f"checkin:{execution_date}:miss",
                ),
            ]
        ]
    )


def checkin_after_kb(lang: str = "en", *, show_story: bool = False) -> InlineKeyboardMarkup:
    """Next-step CTA after submitting evening check-in reflection."""
    rows: list[list[InlineKeyboardButton]] = []
    if show_story:
        rows.append(
            [InlineKeyboardButton(text=t("btn_story_card", lang), callback_data="story:cotd")]
        )
    rows.append(
        [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def reengage_push_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """CTA keyboard under 48h re-engagement message."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_reengage_open", lang), callback_data="draw")],
            [InlineKeyboardButton(text=t("btn_weekly_wrapped", lang), callback_data="weekly:open")],
        ]
    )


def weekly_wrapped_kb(
    lang: str = "en",
    *,
    ref_user_id: int | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Share + next-step CTA below 7-Day Weekly Tarot Wrapped PNG poster."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    share_text = (
        "Мой Таро-итог недели (7 карт) в Destiny Oracle 🌀 Проверь свой архетип недели:"
        if is_ru
        else "My 7-Day Tarot Wrapped archetype in Destiny Oracle 🌀 Reveal yours:"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_weekly_share", lang),
                    url=_share_url(
                        share_text,
                        bot_username=bot_username,
                        ref_user_id=ref_user_id,
                    ),
                )
            ],
            [InlineKeyboardButton(text=t("btn_all_spreads", lang), callback_data="spread:menu")],
        ]
    )


def teaser_paywall_kb(
    lang: str = "en",
    *,
    ref_user_id: int | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    """Referral & Stars guide CTAs below Value-First 3-card preview above the Stars invoice."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    invite_text = (
        "Вытяни свою бесплатную Карту дня в Destiny Oracle — честная колода и точные разборы 🔮"
        if is_ru
        else "Draw your free Card of the Day in Destiny Oracle — fair deck & clear spreads 🔮"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_teaser_invite", lang),
                    url=_share_url(
                        invite_text,
                        bot_username=bot_username,
                        ref_user_id=ref_user_id,
                    ),
                )
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_stars_guide", lang),
                    callback_data="shop:stars_guide",
                )
            ],
        ]
    )


def stars_guide_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """Action keyboard under the 30-second Telegram Stars top-up mini-guide."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_stars_guide_packs", lang),
                    callback_data="shop:packs",
                )
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_use_spreads", lang),
                    callback_data="spread:menu",
                )
            ],
        ]
    )


def post_purchase_upsell_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """1-tap discounted bundle upsell keyboard shown after a single-spread Stars purchase."""
    single_price = get_price_stars("full_reading")
    price3 = get_price_stars("pack_3")
    price10 = get_price_stars("pack_10")
    disc3 = savings_percent(price3, 3, single_price)
    disc10 = savings_percent(price10, 10, single_price)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_upsell_pack_3", lang, price=str(price3), disc=str(disc3)),
                    callback_data="buy_pack:pack_3",
                )
            ],
            [
                InlineKeyboardButton(
                    text=t("btn_upsell_pack_10", lang, price=str(price10), disc=str(disc10)),
                    callback_data="buy_pack:pack_10",
                )
            ],
        ]
    )
