from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

import bot.database as db_module
from bot.database import init_db
from bot.i18n import clear_user_lang_cache
from bot.services.llm_client import MultiProviderLLMClient, llm_client
from bot.services.rate_limit import llm_guard


def make_litellm_response(
    content: str = "Mocked tarot interpretation.",
    model: str = "openrouter/google/gemini-2.5-flash-lite",
    prompt_tokens: int = 25,
    completion_tokens: int = 50,
    cost_usd: float | None = 0.0001,
    finish_reason: str = "stop",
    tool_calls: list[Any] | None = None,
) -> SimpleNamespace:
    """Build a mock object matching `litellm.acompletion` ModelResponse structure."""
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(message=msg, finish_reason=finish_reason)
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )
    hidden = {"response_cost": cost_usd} if cost_usd is not None else {}
    return SimpleNamespace(
        choices=[choice],
        model=model,
        usage=usage,
        _hidden_params=hidden,
    )


@pytest.fixture(autouse=True)
def _reset_llm_guard() -> Iterator[None]:
    """Reset per-user in-flight lock and sliding-window rate limiter between tests."""
    llm_guard.reset()
    yield
    llm_guard.reset()


@pytest.fixture(autouse=True)
def _reset_user_lang_cache() -> Iterator[None]:
    """Ensure manual /lang in-memory cache does not leak between tests."""
    clear_user_lang_cache()
    yield
    clear_user_lang_cache()


@pytest_asyncio.fixture
async def isolated_db(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    """Point `bot.database.DB_PATH` to a fresh temporary SQLite database and initialize schema."""
    db_file = str(tmp_path / "test_tarot.db")
    monkeypatch.setattr(db_module, "DB_PATH", db_file)
    await init_db()
    return db_file


@pytest.fixture
def clean_global_llm_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[MultiProviderLLMClient]:
    """Reset the global `llm_client` singleton to clean empty-key state before & after test."""
    llm_client.stop_health_monitor()
    llm_client._setup_providers(env_keys={"openrouter": "", "groq": "", "openai": "", "gemini": ""})
    llm_client.retry_delay = 0.0
    yield llm_client
    llm_client.stop_health_monitor()
    llm_client._setup_providers(env_keys={"openrouter": "", "groq": "", "openai": "", "gemini": ""})


@pytest.fixture(autouse=True)
def _terms_accepted(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat the terms as accepted, except in tests marked `real_terms`."""
    if request.node.get_closest_marker("real_terms"):
        return

    async def _accepted(user_id: int) -> bool:
        return True

    monkeypatch.setattr("bot.services.terms.has_accepted_terms", _accepted)
