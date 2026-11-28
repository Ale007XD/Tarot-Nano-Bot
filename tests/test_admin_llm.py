from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message

import bot.handlers.admin as admin_module
from bot.database import get_llm_provider
from bot.services.llm_client import MultiProviderLLMClient, ProviderStatus

ADMIN_UID = 999001
NON_ADMIN_UID = 111222


def _make_mock_message(user_id: int = ADMIN_UID, text: str = "") -> MagicMock:
    msg = MagicMock(spec=Message)
    msg.from_user = MagicMock()
    msg.from_user.id = user_id
    msg.text = text
    msg.answer = AsyncMock()
    msg.edit_text = AsyncMock()
    msg.delete = AsyncMock()
    return msg


def _make_mock_callback(
    data: str,
    user_id: int = ADMIN_UID,
    message: MagicMock | None = None,
) -> MagicMock:
    cb = MagicMock(spec=CallbackQuery)
    cb.from_user = MagicMock()
    cb.from_user.id = user_id
    cb.data = data
    cb.message = message or _make_mock_message(user_id=user_id)
    cb.answer = AsyncMock()
    return cb


def _make_fsm_context(storage: MemoryStorage, user_id: int = ADMIN_UID) -> FSMContext:
    return FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=user_id, user_id=user_id),
    )


@pytest.mark.asyncio
async def test_admin_filter_blocks_non_admin_users(
    monkeypatch: pytest.MonkeyPatch,
    clean_global_llm_client: MultiProviderLLMClient,
) -> None:
    monkeypatch.setattr(admin_module, "ADMIN_ID", ADMIN_UID)

    assert admin_module._is_admin(_make_mock_message(user_id=ADMIN_UID)) is True
    assert admin_module._is_admin(_make_mock_message(user_id=NON_ADMIN_UID)) is False
    assert admin_module._is_admin(_make_mock_callback("adm_llm:home", user_id=ADMIN_UID)) is True
    assert (
        admin_module._is_admin(_make_mock_callback("adm_llm:home", user_id=NON_ADMIN_UID))
        is False
    )


@pytest.mark.asyncio
async def test_slash_commands_setkey_setmodel_setpriority(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_module, "ADMIN_ID", ADMIN_UID)

    async def fake_check(prov: Any) -> None:
        prov.status = ProviderStatus.HEALTHY
        prov.response_time_ms = 42.0

    monkeypatch.setattr(clean_global_llm_client, "_check_single_provider", fake_check)

    # 1) /setkey with provider alias ("google" -> "gemini"): deletes secret message & persists key
    secret = "AIzaSySuperSecretKey987654"
    msg_key = _make_mock_message(text=f"/setkey google {secret}")
    await admin_module.cmd_setkey(
        msg_key,
        CommandObject(prefix="/", command="setkey", args=f"google {secret}"),
    )

    msg_key.delete.assert_awaited_once()
    msg_key.answer.assert_awaited_once()
    reply_text = msg_key.answer.await_args.args[0]
    assert secret not in reply_text
    assert "AIza...7654" in reply_text

    saved = await get_llm_provider("gemini")
    assert saved is not None
    assert saved["api_key"] == secret

    # 2) /setmodel with custom model on openrouter
    msg_model = _make_mock_message(text="/setmodel openrouter deepseek/deepseek-r1:free")
    await admin_module.cmd_setmodel(
        msg_model,
        CommandObject(
            prefix="/", command="setmodel", args="openrouter deepseek/deepseek-r1:free"
        ),
    )
    assert (
        clean_global_llm_client.get_provider("openrouter").active_model  # type: ignore[union-attr]
        == "deepseek/deepseek-r1:free"
    )
    saved_or = await get_llm_provider("openrouter")
    assert saved_or is not None
    assert saved_or["active_model"] == "deepseek/deepseek-r1:free"

    # 3) /setpriority moves groqapi ("groq") to #1
    msg_prio = _make_mock_message(text="/setpriority groqapi 1")
    await admin_module.cmd_setpriority(
        msg_prio,
        CommandObject(prefix="/", command="setpriority", args="groqapi 1"),
    )
    assert clean_global_llm_client.get_provider("groq").priority == 1  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_interactive_inline_menu_and_fsm_flows(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_module, "ADMIN_ID", ADMIN_UID)

    async def fake_check(prov: Any) -> None:
        prov.status = ProviderStatus.HEALTHY

    monkeypatch.setattr(clean_global_llm_client, "_check_single_provider", fake_check)

    storage = MemoryStorage()
    state = _make_fsm_context(storage)

    # 1) Open /llm dashboard
    msg_home = _make_mock_message(text="/llm")
    await admin_module.cmd_llm(msg_home, state=state)
    dashboard_text = msg_home.answer.await_args.args[0]
    for title in ("OpenRouter", "Groq", "OpenAI", "Google Gemini"):
        assert title in dashboard_text

    # 2) Tap "adm_llm:key:groq" -> enters waiting_for_api_key FSM state -> send key
    panel_msg = _make_mock_message()
    cb_key = _make_mock_callback("adm_llm:key:groq", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_key, state=state)
    assert await state.get_state() == admin_module.AdminLLMStates.waiting_for_api_key.state

    groq_secret = "gsk_LiveGroqSecretKey12345"
    key_input_msg = _make_mock_message(text=groq_secret)
    await admin_module.handle_api_key_input(key_input_msg, state=state)

    key_input_msg.delete.assert_awaited_once()
    assert await state.get_state() is None
    assert clean_global_llm_client.get_provider("groq").api_key == groq_secret  # type: ignore[union-attr]
    reply_after_key = key_input_msg.answer.await_args.args[0]
    assert groq_secret not in reply_after_key
    assert "gsk_...2345" in reply_after_key

    # 3) Tap "adm_llm:models:groq" then pick model index 2 ("llama-3.3-70b-versatile")
    cb_models = _make_mock_callback("adm_llm:models:groq", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_models, state=state)

    cb_pick = _make_mock_callback("adm_llm:pick:groq:2", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_pick, state=state)
    assert (
        clean_global_llm_client.get_provider("groq").active_model  # type: ignore[union-attr]
        == "llama-3.3-70b-versatile"
    )

    # 4) Tap "adm_llm:custom:openai" -> enters waiting_for_custom_model -> send custom model ID
    cb_custom = _make_mock_callback("adm_llm:custom:openai", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_custom, state=state)
    assert await state.get_state() == admin_module.AdminLLMStates.waiting_for_custom_model.state

    model_input_msg = _make_mock_message(text="openai/gpt-4.1")
    await admin_module.handle_custom_model_input(model_input_msg, state=state)
    assert await state.get_state() is None
    oai = clean_global_llm_client.get_provider("openai")
    assert oai is not None
    assert oai.active_model == "gpt-4.1"
    assert "gpt-4.1" in oai.models

    # 5) Toggle provider enabled/disabled and move priority via inline callbacks
    cb_toggle = _make_mock_callback("adm_llm:toggle:openai", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_toggle, state=state)
    assert oai.enabled is False

    cb_prio = _make_mock_callback("adm_llm:prio:gemini:up", message=panel_msg)
    await admin_module.handle_admin_llm_callback(cb_prio, state=state)
    assert clean_global_llm_client.get_provider("gemini").priority == 3  # type: ignore[union-attr]

    # Verify Dispatcher end-to-end blocks non-admin update cleanly
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin_module.router)
    fake_bot = MagicMock(spec=Bot)
    fake_bot.id = 777
    from aiogram.types import Update

    non_admin_update = Update.model_validate(
        {
            "update_id": 100,
            "message": {
                "message_id": 10,
                "date": 1700000000,
                "chat": {"id": NON_ADMIN_UID, "type": "private"},
                "from": {"id": NON_ADMIN_UID, "is_bot": False, "first_name": "Mallory"},
                "text": "/setkey openai sk-hacked-key-123456",
            },
        }
    )
    await dp.feed_update(bot=fake_bot, update=non_admin_update)
    assert clean_global_llm_client.get_provider("openai").api_key == ""  # type: ignore[union-attr]
