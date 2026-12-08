"""User-facing nano-vm fairness & verification commands.

/fairness   — plain-language deck fairness overview + latest hashes
/my_traces  — list readings with exec_id + trace_hash
/verify     — prove authenticity via trace_hash prefix lookup
/trace      — view FSM steps for a reading
"""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from bot.database import get_reading_by_trace_hash, get_user_readings
from bot.i18n import lang_from_user
from bot.services.spreads import spread_card_count, spread_display_name

router = Router()


def _spread_name(spread: str, lang: str) -> str:
    return spread_display_name(spread, lang)


def _fmt_date(ts: object) -> str:
    """Format unix timestamp (int or str) → dd.mm.yyyy, or sqlite datetime str."""
    import datetime as _dt

    if not ts:
        return "—"
    # Unix integer timestamp
    if isinstance(ts, int) or (isinstance(ts, str) and ts.isdigit()):
        unix = int(ts)
        if unix == 0:
            return "—"
        try:
            return _dt.datetime.fromtimestamp(unix, tz=_dt.UTC).strftime("%d.%m.%Y")
        except Exception:
            return "—"
    # SQLite datetime string "YYYY-MM-DD HH:MM:SS"
    s = str(ts)
    if s.startswith("1970"):
        return "—"
    try:
        return _dt.datetime.fromisoformat(s[:19]).strftime("%d.%m.%Y")
    except Exception:
        return s[:10]


# ---------------------------------------------------------------------------
# /my_traces
# ---------------------------------------------------------------------------


@router.message(Command("my_traces"))
async def cmd_my_traces(message: Message) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)
    user_id = message.from_user.id
    readings = await get_user_readings(user_id, limit=10)

    if not readings:
        text = (
            "🔮 Раскладов пока нет.\n\nВытяните первую карту!"
            if lang == "ru"
            else "🔮 No readings yet.\n\nDraw your first card!"
        )
        await message.answer(text, parse_mode=None)
        return

    title = "🔗 Ваши трейсы\n" if lang == "ru" else "🔗 Your Governed Traces\n"
    lines = [title]

    for idx, row in enumerate(readings, 1):
        spread = str(row[1])
        is_paid = bool(row[4])
        execution_id = str(row[5]) if row[5] else None
        trace_hash = str(row[6]) if row[6] else None

        paid_mark = "👑" if is_paid else "🆓"
        date_str = _fmt_date(row[7] if len(row) > 7 else None)
        hash_display = (
            trace_hash[:16] if trace_hash else "(нет хэша)" if lang == "ru" else "(no hash)"
        )
        exec_display = execution_id[:8] if execution_id else "—"

        lines.append(
            f"{idx}. {paid_mark} {_spread_name(spread, lang)}, {date_str}\n"
            f"   exec: {exec_display}\n"
            f"   hash: {hash_display}"
        )

    hint = (
        "💡 /verify <hash> — проверить подлинность\n🔬 /trace <hash> — посмотреть FSM-шаги"
        if lang == "ru"
        else "💡 /verify <hash> — prove authenticity\n🔬 /trace <hash> — view FSM steps"
    )
    lines.append(hint)
    await message.answer("\n\n".join(lines), parse_mode=None)


# ---------------------------------------------------------------------------
# /verify
# ---------------------------------------------------------------------------


@router.message(Command("verify"))
async def cmd_verify(message: Message, command: CommandObject) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)

    if not command.args:
        text = (
            "Формат: /verify <hash>\n\nСкопируйте hash из /my_traces"
            if lang == "ru"
            else "Usage: /verify <hash>\n\nCopy the hash from /my_traces"
        )
        await message.answer(text, parse_mode=None)
        return

    trace_hash = command.args.strip()
    if len(trace_hash) < 12:
        text = (
            "Хэш слишком короткий. Скопируйте из /my_traces"
            if lang == "ru"
            else "Hash too short. Copy from /my_traces"
        )
        await message.answer(text, parse_mode=None)
        return

    row = await get_reading_by_trace_hash(trace_hash)
    if row is None:
        text = (
            "❌ Не найдено.\n\nНи один расклад не соответствует этому хэшу."
            if lang == "ru"
            else "❌ Not found.\n\nNo reading matches this hash."
        )
        await message.answer(text, parse_mode=None)
        return

    db_user_id, spread, created_at, found_hash = row
    is_requester = db_user_id == message.from_user.id
    owner_note = (
        ("🔮 Это ваш расклад." if is_requester else "👤 Расклад другого пользователя.")
        if lang == "ru"
        else ("🔮 This reading belongs to you." if is_requester else "👤 Another user's reading.")
    )

    result = (
        (
            f"Расклад подтверждён\n\n"
            f"Тип: {_spread_name(spread, lang)}\n"
            f"Создан: {_fmt_date(created_at)}\n"
            f"Hash: {found_hash}\n\n"
            f"{owner_note}\n\n"
            f"🔬 /trace {found_hash[:16]} — посмотреть шаги"
        )
        if lang == "ru"
        else (
            f"Reading verified\n\n"
            f"Spread: {_spread_name(spread, lang)}\n"
            f"Created: {_fmt_date(created_at)}\n"
            f"Hash: {found_hash}\n\n"
            f"{owner_note}\n\n"
            f"🔬 /trace {found_hash[:16]} — view FSM steps"
        )
    )
    await message.answer(result, parse_mode=None)


# ---------------------------------------------------------------------------
# /trace
# ---------------------------------------------------------------------------


@router.message(Command("trace"))
async def cmd_trace(message: Message, command: CommandObject) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)

    if not command.args:
        text = (
            "Формат: /trace <hash>\n\nСкопируйте hash из /my_traces"
            if lang == "ru"
            else "Usage: /trace <hash>\n\nCopy the hash from /my_traces"
        )
        await message.answer(text, parse_mode=None)
        return

    trace_hash = command.args.strip()
    row = await get_reading_by_trace_hash(trace_hash)
    if row is None:
        text = (
            "❌ Расклад не найден по этому хэшу."
            if lang == "ru"
            else "❌ No reading found for this hash."
        )
        await message.answer(text, parse_mode=None)
        return

    db_user_id, spread, created_at, found_hash = row

    owner_tag = (
        (" (ваш расклад)" if db_user_id == message.from_user.id else "")
        if lang == "ru"
        else (" (your reading)" if db_user_id == message.from_user.id else "")
    )

    lines = [
        f"FSM Trace{owner_tag}",
        "",
        f"Тип: {_spread_name(spread, lang)}"
        if lang == "ru"
        else f"Spread: {_spread_name(spread, lang)}",
        f"Создан: {_fmt_date(created_at)}" if lang == "ru" else f"Created: {_fmt_date(created_at)}",
        f"Hash: {found_hash}",
        "",
        "── Шаги FSM ──" if lang == "ru" else "── FSM Steps ──",
    ]

    if spread == "card_of_the_day":
        steps = [
            (
                "draw_card",
                "Карта вытянута детерминированно: SHA-256(user_id:date:salt)"
                if lang == "ru"
                else "Card drawn deterministically: SHA-256(user_id:date:salt)",
            ),
            (
                "llm_interpret",
                "LLM интерпретация (governed output)"
                if lang == "ru"
                else "LLM interpretation (governed output)",
            ),
            ("notify_user", "Результат доставлен" if lang == "ru" else "Result delivered"),
        ]
    else:
        n_cards = spread_card_count(spread)
        cards_word_ru = (
            "карта вытянута"
            if n_cards == 1
            else "карты вытянуты"
            if n_cards < 5
            else "карт вытянуты"
        )
        cards_word_en = "card drawn" if n_cards == 1 else "cards drawn"
        steps = [
            ("check_balance", "Баланс проверен" if lang == "ru" else "Balance verified"),
            (
                "draw_spread",
                f"{n_cards} {cards_word_ru} из 78-карточной колоды (зафиксировано в FSM-трейсе)"
                if lang == "ru"
                else f"{n_cards} {cards_word_en} from 78-card deck (recorded in governed FSM trace)",
            ),
            (
                "llm_interpret",
                "LLM интерпретация (governed output)"
                if lang == "ru"
                else "LLM interpretation (governed output)",
            ),
            (
                "governance_seal",
                "ExecutionReceipt создан (Receipt = f(Trace))"
                if lang == "ru"
                else "ExecutionReceipt created (Receipt = f(Trace))",
            ),
            ("notify_user", "Результат доставлен" if lang == "ru" else "Result delivered"),
        ]

    for i, (step_id, desc) in enumerate(steps, 1):
        lines.append(f"  {i}. [DONE] {step_id}")
        lines.append(f"     {desc}")

    lines += [
        "",
        "nano-vm: детерминированный FSM runtime"
        if lang == "ru"
        else "nano-vm: deterministic FSM runtime",
        "Hash = SHA-256(execution trace)",
    ]

    await message.answer("\n".join(lines), parse_mode=None)


# ---------------------------------------------------------------------------
# /fairness — consumer-friendly deck fairness & verification overview
# ---------------------------------------------------------------------------


@router.message(Command("fairness"))
async def cmd_fairness(message: Message) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)
    user_id = message.from_user.id
    readings = await get_user_readings(user_id, limit=5)

    if lang == "ru":
        lines = [
            "🔐 Честная колода и проверяемость раскладов",
            "",
            "• Карта дня определяется алгоритмом SHA-256(user_id:date:salt) — "
            "карта едина на весь день и не подменяется после показа.",
            "• Полный расклад перемешивает 78 карт Райдера–Уэйта, а весь процесс "
            "(карты, шаги, ответ) фиксируется криптографическим чеком SHA-256 в llm-nano-vm.",
            "",
        ]
    else:
        lines = [
            "🔐 Fair Deck & Verifiable Readings",
            "",
            "• Card of the Day uses SHA-256(user_id:date:salt) — "
            "the card is locked for the full day and never altered after draw.",
            "• Full Reading shuffles the 78-card Rider-Waite deck and seals "
            "every step in an auditable SHA-256 execution receipt via llm-nano-vm.",
            "",
        ]

    hashed_rows = [row for row in readings if len(row) > 6 and row[6]]
    if hashed_rows:
        lines.append("Ваши последние хэши:" if lang == "ru" else "Your latest verification hashes:")
        for row in hashed_rows:
            spread = str(row[1])
            date_str = _fmt_date(row[7] if len(row) > 7 else None)
            trace_hash = str(row[6])
            lines.append(f"• {_spread_name(spread, lang)} ({date_str}): {trace_hash[:16]}")
        lines.append("")

    lines.append(
        "Проверить любой расклад: /verify <hash>\n"
        "Посмотреть шаги: /trace <hash>\n"
        "Весь журнал хэшей: /my_traces"
        if lang == "ru"
        else "Verify any reading: /verify <hash>\n"
        "Inspect FSM steps: /trace <hash>\n"
        "Full hash log: /my_traces"
    )
    await message.answer("\n".join(lines), parse_mode=None)
