"""Tests for security hardening: Fernet DB key encryption, sanitized /getdb, CSPRNG, vm_runner cleanup, and site terms."""

from __future__ import annotations

import json
import secrets
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from aiogram.types import FSInputFile
from cryptography.fernet import Fernet

import bot.config as bot_config
import bot.handlers.admin as admin_mod
import bot.services.followup as followup_mod
import bot.services.seasonal_viral as seasonal_mod
import bot.services.social_viral as social_mod
import bot.services.tarot_engine as engine_mod
import bot.services.teaser as teaser_mod
import bot.tools.tarot_tools as tarot_tools_mod
import bot.vm_runner as vm_runner_mod
from bot.database import (
    get_llm_provider,
    get_llm_providers,
    migrate_plaintext_provider_keys,
    upsert_llm_provider,
)
from bot.handlers.admin import admin_getdb
from bot.services.llm_client import MultiProviderLLMClient
from bot.services.ops import create_sqlite_backup
from bot.services.secrets import (
    ENC_PREFIX,
    decrypt_secret,
    encrypt_secret,
    is_encrypted_secret,
)


def test_secrets_fernet_and_passphrase_roundtrip() -> None:
    fernet_key = Fernet.generate_key().decode("ascii")
    ct = encrypt_secret("sk-or-v1-supersecret", key=fernet_key)
    assert is_encrypted_secret(ct)
    assert ct.startswith(ENC_PREFIX)
    assert "supersecret" not in ct
    assert decrypt_secret(ct, key=fernet_key) == "sk-or-v1-supersecret"

    # Idempotent: encrypting an already encrypted value does not double-wrap it
    assert encrypt_secret(ct, key=fernet_key) == ct

    # Arbitrary passphrase derivation works seamlessly
    ct_pass = encrypt_secret("AIzaSySecretKey", key="my-strong-operator-passphrase")
    assert is_encrypted_secret(ct_pass)
    assert decrypt_secret(ct_pass, key="my-strong-operator-passphrase") == "AIzaSySecretKey"

    # Wrong key or missing key fails safely without raising or leaking
    assert decrypt_secret(ct_pass, key="wrong-passphrase") == ""
    assert decrypt_secret(ct_pass, key="") == ""

    # Legacy plaintext passes through decrypt_secret untouched; empty key leaves plaintext
    assert decrypt_secret("legacy-plain-key", key=fernet_key) == "legacy-plain-key"
    assert encrypt_secret("plain-when-unset", key="") == "plain-when-unset"
    assert encrypt_secret("", key=fernet_key) == ""
    assert decrypt_secret("", key=fernet_key) == ""


@pytest.mark.asyncio
async def test_db_provider_keys_encrypted_at_rest_and_migrated(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Simulate legacy deployment without DB_ENCRYPTION_KEY (plaintext stored in SQLite)
    monkeypatch.setattr(bot_config, "DB_ENCRYPTION_KEY", "")
    await upsert_llm_provider(
        "openrouter", api_key="sk-or-legacy-plain", active_model="m1", priority=1
    )

    async with aiosqlite.connect(isolated_db) as db:
        row = await (
            await db.execute("SELECT api_key FROM llm_providers WHERE name = 'openrouter'")
        ).fetchone()
        assert row is not None
        assert row[0] == "sk-or-legacy-plain"

    # 2) Operator enables DB_ENCRYPTION_KEY -> startup migration upgrades plaintext in-place
    fernet_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr(bot_config, "DB_ENCRYPTION_KEY", fernet_key)

    migrated = await migrate_plaintext_provider_keys()
    assert migrated == 1
    # Second run is a no-op
    assert await migrate_plaintext_provider_keys() == 0

    # Raw SQLite column now holds enc:v1:... ciphertext, never plaintext
    async with aiosqlite.connect(isolated_db) as db:
        row2 = await (
            await db.execute("SELECT api_key FROM llm_providers WHERE name = 'openrouter'")
        ).fetchone()
        assert row2 is not None
        assert is_encrypted_secret(str(row2[0]))
        assert "sk-or-legacy-plain" not in str(row2[0])

    # New writes are encrypted immediately
    await upsert_llm_provider("groq", api_key="gsk-fresh-secret", active_model="m2", priority=2)
    async with aiosqlite.connect(isolated_db) as db:
        row_groq = await (
            await db.execute("SELECT api_key FROM llm_providers WHERE name = 'groq'")
        ).fetchone()
        assert row_groq is not None
        assert is_encrypted_secret(str(row_groq[0]))

    # High-level DB readers & MultiProviderLLMClient transparently decrypt
    prov = await get_llm_provider("openrouter")
    assert prov is not None and prov["api_key"] == "sk-or-legacy-plain"
    all_provs = {p["name"]: p["api_key"] for p in await get_llm_providers()}
    assert all_provs["openrouter"] == "sk-or-legacy-plain"
    assert all_provs["groq"] == "gsk-fresh-secret"

    client = MultiProviderLLMClient(
        env_keys={"openrouter": "", "groq": "", "openai": "", "gemini": ""}
    )
    await client.load_from_db()
    or_p = client.get_provider("openrouter")
    groq_p = client.get_provider("groq")
    assert or_p is not None and or_p.api_key == "sk-or-legacy-plain"
    assert groq_p is not None and groq_p.api_key == "gsk-fresh-secret"


@pytest.mark.asyncio
async def test_getdb_sanitizes_llm_api_keys_while_preserving_live_db(
    isolated_db: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fernet_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr(bot_config, "DB_ENCRYPTION_KEY", fernet_key)
    monkeypatch.setattr(admin_mod, "DB_PATH", isolated_db)

    await upsert_llm_provider(
        "openrouter", api_key="sk-or-live-secret", active_model="m1", priority=1
    )
    await upsert_llm_provider("gemini", api_key="AIza-live-secret", active_model="m2", priority=2)

    # 1) Direct create_sqlite_backup strips api_key by default
    snap_out = tmp_path / "direct_snap.db"
    create_sqlite_backup(isolated_db, snap_out)
    with sqlite3.connect(str(snap_out)) as snap_conn:
        keys = snap_conn.execute("SELECT name, api_key FROM llm_providers ORDER BY name").fetchall()
    assert keys == [("gemini", ""), ("openrouter", "")]

    # 2) /getdb handler sends sanitized snapshot & cleans up temp file
    captured_keys: list[tuple[str, str]] = []
    captured_caption: list[str] = []

    async def inspect_doc(doc: FSInputFile, **kwargs: Any) -> None:
        captured_caption.append(str(kwargs.get("caption", "")))
        with sqlite3.connect(str(doc.path)) as snap_db:
            rows = snap_db.execute(
                "SELECT name, api_key FROM llm_providers ORDER BY name"
            ).fetchall()
            captured_keys.extend((str(r[0]), str(r[1])) for r in rows)

    msg = MagicMock()
    msg.from_user = MagicMock(id=1, username="admin", language_code="ru")
    msg.answer = AsyncMock()
    msg.answer_document = AsyncMock(side_effect=inspect_doc)

    await admin_getdb(msg)

    assert captured_keys == [("gemini", ""), ("openrouter", "")]
    assert "ключи LLM очищены" in captured_caption[0]

    # Live DB still retains intact keys!
    live_or = await get_llm_provider("openrouter")
    assert live_or is not None and live_or["api_key"] == "sk-or-live-secret"


def test_card_draws_use_csprng_and_dead_resume_removed() -> None:
    for mod in (
        tarot_tools_mod,
        teaser_mod,
        social_mod,
        seasonal_mod,
        followup_mod,
        engine_mod,
    ):
        assert isinstance(mod._RNG, secrets.SystemRandom)

    spread = tarot_tools_mod.draw_three_card_spread()
    indices = spread["card_indices"]
    assert isinstance(indices, list) and len(indices) == 3 and len(set(indices)) == 3

    assert not hasattr(vm_runner_mod, "resume_full_reading")


def test_site_terms_cover_age_stars_and_refund_policy() -> None:
    for lang, expected_tokens in (
        ("ru", ("18+", "Telegram Stars", "24", "/paysupport")),
        ("en", ("18+", "Telegram Stars", "24", "/paysupport")),
    ):
        data = json.loads(Path(f"site/content/{lang}.json").read_text(encoding="utf-8"))
        terms_text = " ".join(para for sec in data["terms"]["sections"] for para in sec["p"])
        for token in expected_tokens:
            assert token in terms_text, f"{token!r} missing from {lang} terms"
