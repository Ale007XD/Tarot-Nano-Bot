"""Background segmented admin broadcast runner with 429 backoff and blocked-user cleanup."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup

__all__ = [
    "BROADCAST_SEGMENTS",
    "SEGMENT_LABELS_RU",
    "BroadcastDraft",
    "BroadcastManager",
    "BroadcastResult",
    "broadcast_manager",
    "format_broadcast_report",
    "parse_broadcast_command",
    "run_broadcast",
]

BROADCAST_SEGMENTS: tuple[str, ...] = ("all", "ru", "en", "unpaid", "reminders")

SEGMENT_LABELS_RU: dict[str, str] = {
    "all": "Все пользователи",
    "ru": "Русскоязычные (RU)",
    "en": "Англоязычные (EN)",
    "unpaid": "Без оплат (Unpaid)",
    "reminders": "С напоминаниями (Reminders)",
}

_BLOCKED_BAD_REQUEST_TOKENS: tuple[str, ...] = (
    "chat not found",
    "user is deactivated",
    "bot was blocked",
    "chat_id is empty",
)
_DRAFT_TTL_SECONDS = 600.0


@dataclass(frozen=True)
class BroadcastDraft:
    """Pending admin broadcast awaiting inline confirmation."""

    job_id: str
    segment: str
    text: str
    admin_chat_id: int
    recipient_count: int
    created_at: float


@dataclass
class BroadcastResult:
    """Outcome summary of a completed or stopped broadcast job."""

    job_id: str
    segment: str
    total: int
    sent: int = 0
    blocked: int = 0
    failed: int = 0
    retries: int = 0
    cancelled: bool = False
    elapsed_seconds: float = 0.0


def parse_broadcast_command(args: str | None) -> tuple[str, str] | None:
    """Parse `/broadcast [<segment>] <text>`, defaulting segment to `all`."""
    if not isinstance(args, str):
        return None
    stripped = args.strip()
    if not stripped:
        return None

    parts = stripped.split(None, 1)
    first = parts[0].lower()
    if first in BROADCAST_SEGMENTS:
        if len(parts) < 2 or not parts[1].strip():
            return None
        return first, parts[1].strip()
    return "all", stripped


def format_broadcast_report(result: BroadcastResult) -> str:
    """Render concise Russian summary of a completed or stopped broadcast."""
    seg_label = SEGMENT_LABELS_RU.get(result.segment, result.segment)
    header = (
        "⚠️ Рассылка остановлена администратором" if result.cancelled else "📢 Рассылка завершена"
    )
    return (
        f"{header}\n\n"
        f"• Сегмент: {seg_label} ({result.segment})\n"
        f"• Доставлено: {result.sent} / {result.total}\n"
        f"• Заблокировали/недоступны: {result.blocked}\n"
        f"• Ошибок: {result.failed} · Повторов 429: {result.retries}\n"
        f"• Время: {result.elapsed_seconds:.1f} сек"
    )


async def _send_single_message(
    bot: Bot,
    user_id: int,
    text: str,
    *,
    max_retries: int = 3,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> tuple[str, int]:
    """Send one broadcast message with 429 retry-after backoff and Markdown fallback."""
    retries = 0
    parse_mode_none = False
    for _ in range(max_retries + 2):
        try:
            if parse_mode_none:
                await bot.send_message(user_id, text, parse_mode=None, reply_markup=reply_markup)
            else:
                await bot.send_message(user_id, text, reply_markup=reply_markup)
            return "sent", retries
        except TelegramRetryAfter as e:
            retries += 1
            if retries > max_retries:
                logging.warning("[broadcast] max 429 retries exceeded for uid=%s", user_id)
                return "failed", retries
            delay = max(0.0, float(e.retry_after))
            await asyncio.sleep(delay)
        except TelegramForbiddenError:
            return "blocked", retries
        except TelegramBadRequest as e:
            lower = str(e).lower()
            if "can't parse entities" in lower and not parse_mode_none:
                parse_mode_none = True
                continue
            if any(token in lower for token in _BLOCKED_BAD_REQUEST_TOKENS):
                return "blocked", retries
            logging.warning("[broadcast] BadRequest uid=%s: %s", user_id, e)
            return "failed", retries
        except Exception as e:
            logging.warning("[broadcast] Send failed uid=%s: %s", user_id, e)
            return "failed", retries
    return "failed", retries


async def run_broadcast(
    bot: Bot,
    recipients: Sequence[int],
    text: str,
    *,
    segment: str = "all",
    job_id: str = "",
    reply_markup: InlineKeyboardMarkup | None = None,
    send_delay: float = 0.05,
    cancel_event: asyncio.Event | None = None,
    on_blocked: Callable[[int], Awaitable[None]] | None = None,
) -> BroadcastResult:
    """Deliver broadcast text sequentially in background with throttling and 429 recovery."""
    started = time.monotonic()
    result = BroadcastResult(job_id=job_id, segment=segment, total=len(recipients))

    for raw_uid in recipients:
        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            break

        uid = int(raw_uid)
        outcome, retries = await _send_single_message(bot, uid, text, reply_markup=reply_markup)
        result.retries += retries
        if outcome == "sent":
            result.sent += 1
        elif outcome == "blocked":
            result.blocked += 1
            if on_blocked is not None:
                try:
                    await on_blocked(uid)
                except Exception as e:
                    logging.debug("[broadcast] on_blocked(%s) skipped: %s", uid, e)
        else:
            result.failed += 1

        if send_delay > 0:
            await asyncio.sleep(send_delay)

    result.elapsed_seconds = time.monotonic() - started
    return result


class BroadcastManager:
    """Single-flight manager for admin broadcast drafts and background execution."""

    def __init__(self) -> None:
        self._drafts: dict[str, BroadcastDraft] = {}
        self._active_task: asyncio.Task[BroadcastResult] | None = None
        self._active_job_id: str | None = None
        self._active_segment: str | None = None
        self._active_total: int = 0
        self._cancel_event: asyncio.Event | None = None
        self._last_result: BroadcastResult | None = None

    def is_running(self) -> bool:
        return self._active_task is not None and not self._active_task.done()

    def _prune_expired_drafts(self) -> None:
        now = time.monotonic()
        expired = [
            jid
            for jid, draft in self._drafts.items()
            if (now - draft.created_at) > _DRAFT_TTL_SECONDS
        ]
        for jid in expired:
            self._drafts.pop(jid, None)

    def create_draft(
        self,
        *,
        segment: str,
        text: str,
        admin_chat_id: int,
        recipient_count: int,
    ) -> BroadcastDraft:
        self._prune_expired_drafts()
        job_id = secrets.token_hex(4)
        draft = BroadcastDraft(
            job_id=job_id,
            segment=segment,
            text=text,
            admin_chat_id=admin_chat_id,
            recipient_count=recipient_count,
            created_at=time.monotonic(),
        )
        self._drafts[job_id] = draft
        return draft

    def pop_draft(self, job_id: str) -> BroadcastDraft | None:
        self._prune_expired_drafts()
        return self._drafts.pop(job_id, None)

    def discard_draft(self, job_id: str) -> bool:
        return self._drafts.pop(job_id, None) is not None

    def start_background(
        self,
        *,
        bot: Bot,
        draft: BroadcastDraft,
        recipients: Sequence[int],
        send_delay: float = 0.05,
        on_blocked: Callable[[int], Awaitable[None]] | None = None,
        on_complete: Callable[[BroadcastResult], Awaitable[None]] | None = None,
    ) -> asyncio.Task[BroadcastResult]:
        if self.is_running():
            raise RuntimeError("Broadcast is already running")

        cancel_event = asyncio.Event()
        self._cancel_event = cancel_event
        self._active_job_id = draft.job_id
        self._active_segment = draft.segment
        self._active_total = len(recipients)

        async def _runner() -> BroadcastResult:
            current = asyncio.current_task()
            try:
                result = await run_broadcast(
                    bot,
                    recipients,
                    draft.text,
                    segment=draft.segment,
                    job_id=draft.job_id,
                    send_delay=send_delay,
                    cancel_event=cancel_event,
                    on_blocked=on_blocked,
                )
                self._last_result = result
                if on_complete is not None:
                    try:
                        await on_complete(result)
                    except Exception as e:
                        logging.warning("[broadcast] on_complete callback failed: %s", e)
                return result
            except asyncio.CancelledError:
                cancelled_res = BroadcastResult(
                    job_id=draft.job_id,
                    segment=draft.segment,
                    total=len(recipients),
                    cancelled=True,
                )
                self._last_result = cancelled_res
                raise
            finally:
                if self._active_task is current:
                    self._active_task = None
                    self._active_job_id = None
                    self._active_segment = None
                    self._active_total = 0
                    self._cancel_event = None

        task = asyncio.create_task(_runner())
        self._active_task = task
        return task

    def request_cancel(self) -> bool:
        """Signal the running background broadcast loop to stop gracefully."""
        if not self.is_running() or self._cancel_event is None:
            return False
        self._cancel_event.set()
        return True

    async def shutdown(self) -> None:
        """Cancel and await any active broadcast task during bot shutdown."""
        task = self._active_task
        if task is None or task.done():
            return
        if self._cancel_event is not None:
            self._cancel_event.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    def status_text(self) -> str:
        """Return Russian human-readable status of active or last completed broadcast."""
        if self.is_running():
            seg = self._active_segment or "all"
            seg_label = SEGMENT_LABELS_RU.get(seg, seg)
            return (
                "⏳ Сейчас выполняется фоновая рассылка\n\n"
                f"• Сегмент: {seg_label} ({seg})\n"
                f"• Получателей в очереди: {self._active_total}\n"
                "Остановить: /broadcast cancel"
            )
        if self._last_result is not None:
            return f"ℹ️ Активных рассылок нет.\n\nПоследняя:\n{format_broadcast_report(self._last_result)}"
        return "ℹ️ Активных рассылок нет."

    def reset(self) -> None:
        """Clear all drafts and cached state cleanly (for tests)."""
        self._drafts.clear()
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
        self._active_task = None
        self._active_job_id = None
        self._active_segment = None
        self._active_total = 0
        self._cancel_event = None
        self._last_result = None


broadcast_manager = BroadcastManager()
