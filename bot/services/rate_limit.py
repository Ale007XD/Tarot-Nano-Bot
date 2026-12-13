"""Per-user concurrency lock and sliding-window rate limiter for expensive LLM flows."""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from bot import config as bot_config

__all__ = ["GuardDecision", "UserRequestGuard", "llm_guard", "inline_guard"]


@dataclass(frozen=True)
class GuardDecision:
    """Result of checking rate-limit / lock eligibility for a user request."""

    allowed: bool
    reason: str | None = None
    retry_after_seconds: int = 0


class UserRequestGuard:
    """In-memory per-user in-flight mutex and sliding-window rate limiter."""

    def __init__(
        self,
        *,
        max_requests: int | None = None,
        window_seconds: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        max_tracked_users: int = 4096,
    ) -> None:
        self._in_flight: set[int] = set()
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._clock = clock
        self._max_requests_override = max_requests
        self._window_seconds_override = window_seconds
        self._max_tracked_users = max(64, int(max_tracked_users))

    def _effective_limits(self) -> tuple[int, int]:
        max_req = (
            self._max_requests_override
            if self._max_requests_override is not None
            else int(getattr(bot_config, "LLM_RATE_LIMIT_MAX", 5))
        )
        window = (
            self._window_seconds_override
            if self._window_seconds_override is not None
            else int(getattr(bot_config, "LLM_RATE_LIMIT_WINDOW_SECONDS", 60))
        )
        return max(1, max_req), max(1, window)

    def try_acquire_lock(self, user_id: int) -> bool:
        """Acquire an exclusive per-user execution lock; returns False if already in-flight."""
        if user_id in self._in_flight:
            return False
        self._in_flight.add(user_id)
        return True

    def release_lock(self, user_id: int) -> None:
        """Release per-user in-flight execution lock cleanly."""
        self._in_flight.discard(user_id)

    def is_in_flight(self, user_id: int) -> bool:
        """Return True if an LLM reading flow is currently active for user_id."""
        return user_id in self._in_flight

    def _prune_stale_users(self, cutoff: float) -> None:
        stale_keys: list[int] = []
        for uid, dq in self._hits.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(uid)
        for uid in stale_keys:
            self._hits.pop(uid, None)

    def consume_rate_limit(self, user_id: int) -> GuardDecision:
        """Check and record one sliding-window LLM request for user_id."""
        max_req, window = self._effective_limits()
        now = float(self._clock())
        cutoff = now - float(window)

        if len(self._hits) > self._max_tracked_users:
            self._prune_stale_users(cutoff)

        dq = self._hits[user_id]
        while dq and dq[0] <= cutoff:
            dq.popleft()

        if len(dq) >= max_req:
            oldest = dq[0]
            retry_after = max(1, math.ceil((oldest + float(window)) - now))
            return GuardDecision(
                allowed=False,
                reason="rate_limited",
                retry_after_seconds=retry_after,
            )

        dq.append(now)
        return GuardDecision(allowed=True)

    def reset(self) -> None:
        """Clear all tracked locks and timestamps (primarily for tests)."""
        self._in_flight.clear()
        self._hits.clear()


llm_guard = UserRequestGuard()

# Public inline queries (any chat can summon the bot via @<username>): cheap to answer
# (no LLM call) but must be throttled separately so a flood of group taps cannot
# crowd the Telegram API or be used as a probing vector.
inline_guard = UserRequestGuard(
    max_requests=max(1, int(getattr(bot_config, "INLINE_RATE_LIMIT_MAX", 20))),
    window_seconds=max(1, int(getattr(bot_config, "INLINE_RATE_LIMIT_WINDOW_SECONDS", 60))),
)
