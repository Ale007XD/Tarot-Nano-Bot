"""At-rest encryption helpers for secrets persisted in SQLite (e.g. LLM provider API keys).

Uses authenticated symmetric encryption (Fernet: AES-128-CBC + HMAC-SHA256) keyed by
``DB_ENCRYPTION_KEY`` from ``.env``.

Design goals:
- Transparent backward compatibility: legacy plaintext rows (without the ``enc:v1:``
  prefix) continue to read cleanly and are upgraded in-place on startup or next write.
- Zero-footgun key input: accepts either a canonical 32-byte urlsafe-base64 Fernet key
  or an arbitrary high-entropy passphrase/hex string (derived via SHA-256).
- Safe degradation: if ``DB_ENCRYPTION_KEY`` is unset, ``encrypt_secret`` returns
  plaintext unchanged (with a startup warning in ``bot.main``).
"""

from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from bot import config as bot_config

__all__ = [
    "ENC_PREFIX",
    "decrypt_secret",
    "encrypt_secret",
    "is_encrypted_secret",
]

ENC_PREFIX = "enc:v1:"

logger = logging.getLogger(__name__)


def is_encrypted_secret(value: str) -> bool:
    """Return True if ``value`` carries the versioned Fernet ciphertext prefix."""
    return value.startswith(ENC_PREFIX)


def _resolve_raw_key(explicit_key: str | None = None) -> str:
    if explicit_key is not None:
        return explicit_key.strip()
    return str(getattr(bot_config, "DB_ENCRYPTION_KEY", "") or "").strip()


def _build_fernet(raw_key: str) -> Fernet:
    """Build a ``Fernet`` instance from either a raw Fernet key or an arbitrary secret."""
    try:
        return Fernet(raw_key.encode("utf-8"))
    except (ValueError, TypeError):
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
        return Fernet(derived)


def encrypt_secret(plaintext: str, *, key: str | None = None) -> str:
    """Encrypt ``plaintext`` with ``DB_ENCRYPTION_KEY`` (idempotent; no-op if key unset)."""
    if not plaintext:
        return ""
    if is_encrypted_secret(plaintext):
        return plaintext
    raw_key = _resolve_raw_key(key)
    if not raw_key:
        return plaintext
    token = _build_fernet(raw_key).encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(stored: str, *, key: str | None = None) -> str:
    """Decrypt a stored ``enc:v1:...`` secret, or return legacy plaintext as-is.

    Returns ``""`` (and logs an error without leaking material) if an encrypted value
    cannot be decrypted because ``DB_ENCRYPTION_KEY`` is missing or mismatched.
    """
    if not stored:
        return ""
    if not is_encrypted_secret(stored):
        return stored
    raw_key = _resolve_raw_key(key)
    if not raw_key:
        logger.error(
            "Encrypted secret found in SQLite but DB_ENCRYPTION_KEY is not set; "
            "returning empty value."
        )
        return ""
    token = stored.removeprefix(ENC_PREFIX)
    try:
        return _build_fernet(raw_key).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        logger.error(
            "Failed to decrypt secret from SQLite (DB_ENCRYPTION_KEY mismatch or corrupted token)."
        )
        return ""
