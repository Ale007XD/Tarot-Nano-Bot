"""Multi-Provider LLM Client via LiteLLM with automatic fallback, health checks, and DB persistence.

Supports: OpenRouter, Google Gemini, Cerebras, Z.AI (GLM), Groq, OpenAI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

import httpx
import litellm
from litellm import acompletion

from bot import config as bot_config
from bot.database import get_llm_providers, upsert_llm_provider
from bot.services.prompt_style import clean_llm_output

litellm.suppress_debug_info = True

logger = logging.getLogger(__name__)


MAX_FAILOVER_PROBES = 5

# Upper bound for the doubled-budget retry when a thinking model burns the whole
# completion budget on hidden reasoning (finish_reason=length, empty content).
MAX_EMPTY_COMPLETION_TOKENS = 8192


class EmptyCompletionError(RuntimeError):
    """Provider answered successfully but returned no text (e.g. reasoning ate the budget)."""


class LLMConfigurationError(RuntimeError):
    """Raised when no active LLM provider has an API key configured."""


# Provider catalog: single source of truth for .env seed, runtime admin config, and LiteLLM routing.
PROVIDER_TEMPLATES: dict[str, dict[str, Any]] = {
    "openrouter": {
        "display_name": "OpenRouter",
        "litellm_prefix": "openrouter",
        "key_attr": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "health_url": "https://openrouter.ai/api/v1/auth/key",
        "health_auth": "bearer",
        "priority": 1,
        "default_model": "google/gemini-2.5-flash-lite",
        "models": [
            "google/gemini-2.5-flash-lite",
            "google/gemini-3.1-flash-lite",
            "qwen/qwen-2.5-72b-instruct",
            "openai/gpt-4o-mini",
            "qwen/qwen3.8-27b",
        ],
    },
    "gemini": {
        "display_name": "Google Gemini",
        "litellm_prefix": "gemini",
        "key_attr": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "health_url": "https://generativelanguage.googleapis.com/v1beta/models",
        "health_auth": "x-goog-api-key",
        "priority": 2,
        "default_model": "gemini-2.5-flash-lite",
        "models": [
            "gemini-2.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-2.5-flash",
            "gemini-3.5-flash",
        ],
    },
    "cerebras": {
        "display_name": "Cerebras",
        "litellm_prefix": "cerebras",
        "key_attr": "CEREBRAS_API_KEY",
        "base_url": "https://api.cerebras.ai/v1",
        "health_url": "https://api.cerebras.ai/v1/models",
        "health_auth": "bearer",
        "priority": 3,
        "default_model": "qwen-3.8-27b",
        "models": [
            "qwen-3.8-27b",
            "gpt-oss-120b",
            "inkling-2-small",
        ],
    },
    "zai": {
        "display_name": "Z.AI (GLM)",
        "litellm_prefix": "zai",
        "key_attr": "ZAI_API_KEY",
        "base_url": "https://api.z.ai/api/paas/v4",
        "health_url": "https://api.z.ai/api/paas/v4/models",
        "health_auth": "bearer",
        "priority": 4,
        "default_model": "glm-4.7-flash",
        "models": [
            "glm-4.7-flash",
            "glm-4.5-flash",
            "glm-5.3-flash",
            "glm-4.6",
        ],
    },
    "groq": {
        "display_name": "Groq",
        "litellm_prefix": "groq",
        "key_attr": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "health_url": "https://api.groq.com/openai/v1/models",
        "health_auth": "bearer",
        "priority": 5,
        "default_model": "openai/gpt-oss-20b",
        "models": [
            "openai/gpt-oss-20b",
            "openai/gpt-oss-120b",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
        ],
    },
    "openai": {
        "display_name": "OpenAI",
        "litellm_prefix": "openai",
        "key_attr": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1",
        "health_url": "https://api.openai.com/v1/models",
        "health_auth": "bearer",
        "priority": 6,
        "default_model": "gpt-4o-mini",
        "models": [
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1-mini",
            "gpt-3.5-turbo",
        ],
    },
}

PROVIDER_ALIASES: dict[str, str] = {
    "openrouter": "openrouter",
    "or": "openrouter",
    "groq": "groq",
    "groqapi": "groq",
    "groq_api": "groq",
    "openai": "openai",
    "oai": "openai",
    "gemini": "gemini",
    "google": "gemini",
    "googlegemini": "gemini",
    "google_gemini": "gemini",
    "cerebras": "cerebras",
    "cbs": "cerebras",
    "zai": "zai",
    "z.ai": "zai",
    "z_ai": "zai",
    "glm": "zai",
}


class ProviderStatus(Enum):
    """Provider runtime health status."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"


@dataclass
class Provider:
    """LLM Provider configuration and runtime telemetry."""

    name: str
    display_name: str
    litellm_prefix: str
    base_url: str
    api_key: str
    models: list[str]
    active_model: str
    priority: int = 0
    enabled: bool = True
    custom_models: list[str] = field(default_factory=list)
    status: ProviderStatus = ProviderStatus.HEALTHY
    model_invalid: bool = False
    last_error: str | None = None
    error_count: int = 0
    last_used: datetime | None = None
    response_time_ms: float = 0.0
    probe_failures: int = 0
    alerted: bool = False
    dead_models: set[str] = field(default_factory=set)


@dataclass
class Message:
    """LLM chat message."""

    role: str
    content: str


@dataclass
class LLMResponse:
    """Normalized LLM response."""

    content: str
    model: str
    provider: str
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None
    response_time_ms: float = 0.0


# Max seconds we are willing to sleep on a rate-limit hint before switching providers.
MAX_RATE_LIMIT_WAIT = 15.0

_HINT_RE = re.compile(r"try again in\s+([0-9hms.]+)", re.IGNORECASE)
_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)", re.IGNORECASE)
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


def _clean_llm_content(text: str) -> str:
    """Strip internal `<think>...</think>` reasoning blocks emitted by reasoning models."""
    lower = text.lower()
    if "<think>" in lower and "</think>" in lower:
        cleaned = _THINK_RE.sub("", text).strip()
        return cleaned if cleaned else text.strip()
    if lower.lstrip().startswith("<think>"):
        return re.sub(r"^\s*<think>\s*", "", text, flags=re.IGNORECASE).strip()
    return text


def _rate_limit_wait(exc: Exception) -> float | None:
    """Extract wait duration in seconds from a 429 error hint (e.g. 'try again in 6.84s')."""
    status_code = getattr(exc, "status_code", None)
    text = str(exc)
    if status_code != 429 and "429" not in text and "rate limit" not in text.lower():
        return None
    m = _HINT_RE.search(text)
    if not m:
        return None
    parts = _UNIT_RE.findall(m.group(1))
    if not parts:
        return None
    return sum(float(v) * _UNIT_SECONDS[u.lower()] for v, u in parts)


def _is_auth_error(exc: Exception) -> bool:
    """Return True if the error is an authentication/permission failure (401/403)."""
    status_code = getattr(exc, "status_code", None)
    if status_code in (401, 403):
        return True
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) in (401, 403):
        return True
    cls_name = type(exc).__name__.lower()
    if "authenticationerror" in cls_name or "permissiondenied" in cls_name:
        return True
    text = str(exc).lower()
    return (
        "401" in text
        or "403" in text
        or "invalid api key" in text
        or "api_key_invalid" in text
        or "incorrect api key" in text
    )


def _is_model_error(exc: Exception) -> bool:
    """Return True if the model does not exist or is retired (404 / model_not_found)."""
    status_code = getattr(exc, "status_code", None)
    if status_code == 404:
        return True
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) == 404:
        return True
    cls_name = type(exc).__name__.lower()
    if "notfounderror" in cls_name:
        return True
    text = str(exc).lower()
    return (
        "no longer available" in text
        or "no provider serves this model" in text
        or "model_not_found" in text
        or "model not found" in text
        or "does not exist" in text
        or "not a valid model" in text
    )


def mask_api_key(key: str) -> str:
    """Mask an API key for safe display in admin messages."""
    clean = key.strip()
    if not clean:
        return "не задан"
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def _is_thinking_model(model_id: str) -> bool:
    """Hybrid reasoning models that may spend the budget on hidden thinking."""
    lowered = model_id.lower()
    return (
        "gpt-oss" in lowered
        or "qwen3" in lowered
        or "qwen-3" in lowered
        or "thinking" in lowered
        or "-r1" in lowered
    )


def resolve_provider_name(name: str) -> str | None:
    """Resolve user-supplied provider alias to canonical provider name."""
    key = name.strip().lower().replace("-", "_")
    return PROVIDER_ALIASES.get(key)


class MultiProviderLLMClient:
    """Multi-provider LiteLLM client with automatic fallback, hot reload, and health monitoring."""

    def __init__(self, env_keys: dict[str, str] | None = None) -> None:
        self.providers: list[Provider] = []
        self.retry_delay: float = 2.0
        self.timeout: float = float(getattr(bot_config, "LLM_TIMEOUT", 45.0))
        self.health_check_interval: float = float(getattr(bot_config, "LLM_HEALTH_INTERVAL", 600))
        self.health_probe: bool = bool(getattr(bot_config, "LLM_HEALTH_PROBE", True))
        self.alert_threshold: int = int(getattr(bot_config, "LLM_HEALTH_FAIL_THRESHOLD", 2))
        self.alert_cooldown: float = float(getattr(bot_config, "LLM_HEALTH_ALERT_COOLDOWN", 3600))
        self.auto_failover: bool = bool(getattr(bot_config, "LLM_AUTO_MODEL_FAILOVER", True))
        self._failover_locks: dict[str, asyncio.Lock] = {}
        self.alert_callback: Callable[[str], Awaitable[None]] | None = None
        self._last_alert_at: dict[str, float] = {}
        self._health_monitor_started: bool = False
        self._health_monitor_task: asyncio.Task[None] | None = None
        self._setup_providers(env_keys=env_keys)

    def _setup_providers(self, env_keys: dict[str, str] | None = None) -> None:
        """Initialize all supported providers from templates and .env configuration."""
        self.providers.clear()
        configured_llm_model = str(getattr(bot_config, "LLM_MODEL", "") or "").strip()

        for name, tpl in PROVIDER_TEMPLATES.items():
            if env_keys is not None:
                key = env_keys.get(name, "").strip()
            else:
                key = str(getattr(bot_config, tpl["key_attr"], "") or "").strip()

            provider = self._provider_from_template(name, key)

            # Respect initial LLM_MODEL env setting if it targets this provider
            prefix = f"{provider.litellm_prefix}/"
            if configured_llm_model.startswith(prefix):
                env_model = self._normalize_model_id(provider, configured_llm_model)
                if env_model:
                    if env_model not in provider.models:
                        provider.models.insert(0, env_model)
                    provider.active_model = env_model

            self.providers.append(provider)

        self._sort_providers()
        active_names = [p.name for p in self.providers if p.api_key]
        logger.info(
            "Initialized %d LLM providers (keys present for: %s)",
            len(self.providers),
            active_names,
        )

    @staticmethod
    def _provider_from_template(name: str, api_key: str) -> Provider:
        tpl = PROVIDER_TEMPLATES[name]
        return Provider(
            name=name,
            display_name=tpl["display_name"],
            litellm_prefix=tpl["litellm_prefix"],
            base_url=tpl["base_url"],
            api_key=api_key,
            models=list(tpl["models"]),
            active_model=tpl["default_model"],
            priority=int(tpl["priority"]),
            enabled=True,
        )

    def _sort_providers(self) -> None:
        order_index = {name: idx for idx, name in enumerate(PROVIDER_TEMPLATES)}
        self.providers.sort(key=lambda p: (p.priority, order_index.get(p.name, 99)))

    @staticmethod
    def _normalize_model_id(provider: Provider, model_id: str) -> str:
        """Strip redundant provider prefix so stored model IDs stay clean and uniform."""
        cleaned = model_id.strip()
        prefix = f"{provider.litellm_prefix}/"
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
        if provider.name == "gemini" and cleaned.startswith("models/"):
            cleaned = cleaned[len("models/") :]
        return cleaned.strip()

    @staticmethod
    def _format_litellm_model(provider: Provider, model_id: str) -> str:
        """Format canonical `<litellm_prefix>/<model_id>` string for `litellm.acompletion`."""
        cleaned = model_id.strip()
        prefix = f"{provider.litellm_prefix}/"
        if cleaned.startswith(prefix):
            return cleaned
        if provider.name == "gemini" and cleaned.startswith("models/"):
            cleaned = cleaned[len("models/") :]
        return f"{prefix}{cleaned}"

    def get_provider(self, name: str) -> Provider | None:
        canonical = resolve_provider_name(name) or name
        for p in self.providers:
            if p.name == canonical:
                return p
        return None

    # ------------------------------------------------------------------ #
    #  DATABASE PERSISTENCE                                               #
    # ------------------------------------------------------------------ #

    async def load_from_db(self) -> None:
        """Load persisted API keys, active models, priorities, and enabled states from SQLite."""
        try:
            rows = await get_llm_providers()
        except Exception as e:
            logger.warning("Could not load LLM providers from DB: %s", e)
            return

        for row in rows:
            name = str(row.get("name", ""))
            provider = self.get_provider(name)
            if provider is None:
                continue

            db_key = str(row.get("api_key", "") or "").strip()
            if db_key:
                provider.api_key = db_key

            raw_custom = row.get("custom_models", [])
            if isinstance(raw_custom, list):
                for cm in raw_custom:
                    norm_cm = self._normalize_model_id(provider, str(cm))
                    if norm_cm:
                        if norm_cm not in provider.custom_models:
                            provider.custom_models.append(norm_cm)
                        if norm_cm not in provider.models:
                            provider.models.append(norm_cm)

            db_model = self._normalize_model_id(provider, str(row.get("active_model", "") or ""))
            if db_model:
                if db_model not in provider.models:
                    provider.models.append(db_model)
                provider.active_model = db_model

            db_priority = int(row.get("priority", 0) or 0)
            if db_priority > 0:
                provider.priority = db_priority

            provider.enabled = bool(row.get("enabled", True))
            provider.status = ProviderStatus.HEALTHY
            provider.error_count = 0
            provider.last_error = None

        self._sort_providers()
        logger.info(
            "Loaded LLM provider overrides from DB: %s",
            [
                (p.name, p.active_model, p.priority, p.enabled, bool(p.api_key))
                for p in self.providers
            ],
        )

    async def _persist_provider(self, provider: Provider) -> None:
        """Save a provider's configuration to SQLite (safe no-op if DB is uninitialized)."""
        try:
            await upsert_llm_provider(
                provider.name,
                api_key=provider.api_key,
                active_model=provider.active_model,
                priority=provider.priority,
                enabled=provider.enabled,
                custom_models=provider.custom_models,
            )
        except Exception as e:
            logger.debug("Skipping DB persistence for provider %s: %s", provider.name, e)

    # ------------------------------------------------------------------ #
    #  HOT RELOAD & ADMIN CONTROLS                                        #
    # ------------------------------------------------------------------ #

    async def reload_provider(
        self,
        name: str,
        new_key: str,
        *,
        persist: bool = True,
        check_health: bool = True,
    ) -> bool:
        """Hot-swap API key for a provider without restarting the bot."""
        provider = self.get_provider(name)
        if provider is None:
            return False

        provider.api_key = new_key.strip()
        provider.enabled = True
        provider.error_count = 0
        provider.last_error = None
        provider.status = ProviderStatus.HEALTHY

        if check_health and provider.api_key:
            logger.info("Provider %s: key updated, running health check...", provider.name)
            await self._check_single_provider(provider)
            logger.info("Provider %s post-reload status: %s", provider.name, provider.status.value)

        if persist:
            await self._persist_provider(provider)

        return True

    async def set_provider_priority(
        self,
        name: str,
        priority: int,
        *,
        persist: bool = True,
    ) -> bool:
        """Move provider to target priority rank (1 = primary) and re-sequence 1..N."""
        self._sort_providers()
        provider = self.get_provider(name)
        if provider is None or priority < 1:
            return False

        self.providers.remove(provider)
        insert_idx = min(priority - 1, len(self.providers))
        self.providers.insert(insert_idx, provider)

        for idx, p in enumerate(self.providers, start=1):
            p.priority = idx
        if priority > len(self.providers):
            provider.priority = priority

        self._sort_providers()
        logger.info("Provider %s priority set to %d", provider.name, provider.priority)

        if persist:
            for p in self.providers:
                await self._persist_provider(p)
        return True

    async def move_provider_priority(
        self,
        name: str,
        direction: str,
        *,
        persist: bool = True,
    ) -> bool:
        """Move a provider up (higher priority) or down (lower priority) in fallback order."""
        self._sort_providers()
        provider = self.get_provider(name)
        if provider is None:
            return False

        idx = self.providers.index(provider)
        target_idx = idx - 1 if direction == "up" else idx + 1
        if target_idx < 0 or target_idx >= len(self.providers):
            return False

        # Normalize sequential priorities 1..N and swap adjacent entries
        for i, p in enumerate(self.providers, start=1):
            p.priority = i
        other = self.providers[target_idx]
        provider.priority, other.priority = other.priority, provider.priority
        self._sort_providers()

        if persist:
            for p in self.providers:
                await self._persist_provider(p)
        return True

    async def set_provider_enabled(
        self,
        name: str,
        enabled: bool,
        *,
        persist: bool = True,
    ) -> bool:
        """Enable or disable a provider without deleting its key."""
        provider = self.get_provider(name)
        if provider is None:
            return False

        provider.enabled = enabled
        if enabled:
            provider.status = ProviderStatus.HEALTHY
            provider.error_count = 0
            provider.last_error = None
        logger.info("Provider %s %s", provider.name, "enabled" if enabled else "disabled")

        if persist:
            await self._persist_provider(provider)
        return True

    async def set_model(
        self,
        provider_name: str,
        model_idx: int,
        *,
        persist: bool = True,
    ) -> bool:
        """Select active model for a provider by index into `provider.models`."""
        provider = self.get_provider(provider_name)
        if provider is None:
            return False
        if model_idx < 0 or model_idx >= len(provider.models):
            logger.warning(
                "set_model: invalid idx %d for %s (len=%d)",
                model_idx,
                provider.name,
                len(provider.models),
            )
            return False

        provider.active_model = provider.models[model_idx]
        provider.dead_models.discard(provider.active_model)
        provider.model_invalid = False
        provider.status = ProviderStatus.HEALTHY
        provider.error_count = 0
        provider.last_error = None
        logger.info("set_model: %s -> %s", provider.name, provider.active_model)
        if persist:
            await self._persist_provider(provider)
        return True

    async def set_custom_model(
        self,
        provider_name: str,
        model_id: str,
        *,
        persist: bool = True,
    ) -> bool:
        """Set any arbitrary model ID as active for a provider (adding to presets if new)."""
        provider = self.get_provider(provider_name)
        if provider is None:
            return False

        norm = self._normalize_model_id(provider, model_id)
        if not norm:
            return False

        if norm not in provider.models:
            provider.models.append(norm)
        if (
            norm not in PROVIDER_TEMPLATES[provider.name]["models"]
            and norm not in provider.custom_models
        ):
            provider.custom_models.append(norm)

        provider.active_model = norm
        provider.dead_models.discard(norm)
        provider.model_invalid = False
        provider.status = ProviderStatus.HEALTHY
        provider.error_count = 0
        provider.last_error = None
        logger.info("set_custom_model: %s -> %s", provider.name, provider.active_model)
        if persist:
            await self._persist_provider(provider)
        return True

    def get_models_info(self) -> list[dict[str, Any]]:
        """Return provider catalog with models and active selections for admin menus."""
        self._sort_providers()
        return [
            {
                "name": p.name,
                "display_name": p.display_name,
                "status": p.status.value,
                "enabled": p.enabled,
                "has_key": bool(p.api_key),
                "masked_key": mask_api_key(p.api_key),
                "priority": p.priority,
                "active_model": p.active_model,
                "litellm_model": self._format_litellm_model(p, p.active_model),
                "models": list(p.models),
            }
            for p in self.providers
        ]

    def get_provider_stats(self) -> list[dict[str, Any]]:
        """Return runtime statistics for all providers."""
        self._sort_providers()
        return [
            {
                "name": p.name,
                "display_name": p.display_name,
                "status": p.status.value,
                "enabled": p.enabled,
                "has_key": bool(p.api_key),
                "masked_key": mask_api_key(p.api_key),
                "priority": p.priority,
                "active_model": p.active_model,
                "models": len(p.models),
                "error_count": p.error_count,
                "last_error": p.last_error,
                "last_used": p.last_used.isoformat() if p.last_used else None,
                "response_time_ms": round(p.response_time_ms, 1),
            }
            for p in self.providers
        ]

    # ------------------------------------------------------------------ #
    #  HEALTH MONITORING                                                  #
    # ------------------------------------------------------------------ #

    def _start_health_monitor(self, *, force: bool = False) -> None:
        """Start background health monitoring lazily when running in production."""
        if self._health_monitor_started:
            return
        if not force and ("pytest" in sys.modules or self.health_check_interval <= 0):
            return

        async def health_check_loop() -> None:
            while True:
                try:
                    await self._check_providers_health()
                except Exception as exc:  # the monitor must never die silently
                    logger.error("Health monitor cycle failed: %s", exc)
                await asyncio.sleep(self.health_check_interval)

        try:
            loop = asyncio.get_running_loop()
            self._health_monitor_task = loop.create_task(health_check_loop())
            self._health_monitor_started = True
            logger.info("LLM health monitoring started")
        except RuntimeError:
            logger.debug("Health monitor: no event loop yet, deferring")

    def stop_health_monitor(self) -> None:
        """Cancel background health check task if running."""
        if self._health_monitor_task is not None and not self._health_monitor_task.done():
            self._health_monitor_task.cancel()
        self._health_monitor_task = None
        self._health_monitor_started = False

    async def _check_single_provider(self, provider: Provider) -> None:
        """Verify provider connectivity and API key validity."""
        if not provider.api_key:
            provider.status = ProviderStatus.DOWN
            provider.last_error = "API key is not set"
            return

        tpl = PROVIDER_TEMPLATES.get(provider.name, {})
        url = str(tpl.get("health_url") or f"{provider.base_url}/models")
        auth_style = str(tpl.get("health_auth", "bearer"))

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if auth_style == "x-goog-api-key":
            headers["x-goog-api-key"] = provider.api_key
        else:
            headers["Authorization"] = f"Bearer {provider.api_key}"

        try:
            start_time = time.monotonic()
            async with httpx.AsyncClient() as client:
                response = await client.get(url, headers=headers, timeout=10.0)
            provider.response_time_ms = (time.monotonic() - start_time) * 1000.0

            if response.status_code == 200:
                if self.health_probe:
                    await self._probe_model(provider)
                elif provider.model_invalid:
                    provider.status = ProviderStatus.DEGRADED
                else:
                    provider.status = ProviderStatus.HEALTHY
                    provider.error_count = 0
                    provider.last_error = None
            elif response.status_code in (401, 403):
                provider.status = ProviderStatus.DOWN
                provider.last_error = f"Auth failed (HTTP {response.status_code})"
            else:
                provider.status = ProviderStatus.DEGRADED
                provider.last_error = f"HTTP {response.status_code}"
        except Exception as e:
            provider.status = ProviderStatus.DEGRADED
            provider.last_error = str(e)
            logger.warning("Health check failed for %s: %s", provider.name, e)

    async def _probe_call(self, provider: Provider, model: str) -> None:
        await asyncio.wait_for(
            self._make_request(
                provider=provider,
                messages=[{"role": "user", "content": "ping"}],
                litellm_model=self._format_litellm_model(provider, model),
                provider_model=model,
                temperature=0.0,
                max_tokens=1,
            ),
            timeout=20.0,
        )

    async def _failover_model(self, provider: Provider) -> bool:
        """Retired active model: switch to the first working model from the provider's list."""
        if not self.auto_failover:
            return False
        lock = self._failover_locks.setdefault(provider.name, asyncio.Lock())
        if lock.locked():
            return False
        async with lock:
            retired = provider.active_model
            provider.dead_models.add(retired)
            probed = 0
            for cand in list(provider.models):
                if cand in provider.dead_models:
                    continue
                if probed >= MAX_FAILOVER_PROBES:
                    break
                probed += 1
                try:
                    await self._probe_call(provider, cand)
                except Exception as e:
                    if _is_auth_error(e):
                        return False
                    throttled = _rate_limit_wait(e) is not None or "429" in str(e)
                    if not throttled:
                        if _is_model_error(e):
                            provider.dead_models.add(cand)
                        continue  # throttled models are alive and fall through to the switch
                provider.active_model = cand
                provider.model_invalid = False
                provider.status = ProviderStatus.HEALTHY
                provider.error_count = 0
                provider.probe_failures = 0
                provider.last_error = None
                logger.warning("Auto-failover %s: %s -> %s", provider.name, retired, cand)
                try:
                    await self._persist_provider(provider)
                except Exception as exc:
                    logger.error("Failover persist failed: %s", exc)
                await self._notify_admin(
                    f"failover:{provider.name}:{retired}",
                    f"🔁 LLM: {provider.display_name} / {retired} снята с обслуживания. "
                    f"Автоматически переключено на {cand}.\n"
                    f"Выбрать другую: /setmodel {provider.name} <model>",
                )
                return True
        logger.error("Auto-failover %s: no working model found after %s", provider.name, retired)
        return False

    async def _probe_model(self, provider: Provider) -> None:
        """Send a real 1-token completion to the ACTIVE model: key checks cannot see retired models."""
        try:
            await self._probe_call(provider, provider.active_model)
        except Exception as e:
            if _rate_limit_wait(e) is not None or "429" in str(e):
                return  # throttled means alive; do not flap status on quota noise
            provider.last_error = f"probe: {str(e)[:300]}"
            if _is_auth_error(e):
                provider.status = ProviderStatus.DOWN
            elif _is_model_error(e):
                provider.model_invalid = True
                provider.status = ProviderStatus.DEGRADED
            else:
                provider.status = ProviderStatus.DEGRADED
            # Dead model / bad key will not heal by itself: alert on the first probe.
            definite = _is_auth_error(e) or _is_model_error(e)
            provider.probe_failures += self.alert_threshold if definite else 1
            if _is_model_error(e) and await self._failover_model(provider):
                return
            logger.warning("Probe failed for %s/%s: %s", provider.name, provider.active_model, e)
            return
        provider.model_invalid = False
        provider.status = ProviderStatus.HEALTHY
        provider.error_count = 0
        provider.last_error = None
        provider.probe_failures = 0

    async def _notify_admin(self, key: str, text: str) -> None:
        """Send an alert at most once per cooldown per key; failures never propagate."""
        callback = self.alert_callback
        now = time.monotonic()
        if callback is None or now - self._last_alert_at.get(key, -1e9) < self.alert_cooldown:
            return
        self._last_alert_at[key] = now
        try:
            await callback(text)
        except Exception as exc:
            logger.error("LLM alert delivery failed: %s", exc)

    async def _evaluate_alerts(self) -> None:
        for p in self.providers:
            if not (p.enabled and p.api_key):
                continue
            if p.status != ProviderStatus.HEALTHY and p.probe_failures >= self.alert_threshold:
                p.alerted = True
                await self._notify_admin(
                    f"down:{p.name}",
                    f"🚨 LLM: {p.display_name} / {p.active_model} недоступен "
                    f"({p.status.value}, подряд проверок: {p.probe_failures}).\n"
                    f"{p.last_error or ''}\nСмена модели: /setmodel {p.name} <model>",
                )
            elif p.status == ProviderStatus.HEALTHY and p.alerted:
                p.alerted = False
                self._last_alert_at.pop(f"down:{p.name}", None)
                await self._notify_admin(
                    f"up:{p.name}", f"✅ LLM: {p.display_name} / {p.active_model} снова работает."
                )

    async def _check_providers_health(self) -> None:
        """Check health of all enabled providers that have an API key."""
        for provider in self.providers:
            if provider.enabled and provider.api_key:
                await self._check_single_provider(provider)
        await self._evaluate_alerts()
        usable = [p for p in self.providers if p.enabled and p.api_key]
        if usable and all(p.status != ProviderStatus.HEALTHY for p in usable):
            await self._notify_admin(
                "all_down", "🔥 LLM: НИ ОДИН провайдер не здоров — расклады не работают."
            )

    async def check_health(self) -> None:
        """Public API: trigger immediate health check for all configured providers."""
        await self._check_providers_health()

    def _get_healthy_providers(self) -> list[Provider]:
        """Return enabled providers with keys that are not DOWN, ordered by health then priority."""
        order_index = {name: idx for idx, name in enumerate(PROVIDER_TEMPLATES)}
        candidates = [
            p
            for p in self.providers
            if p.enabled and bool(p.api_key) and p.status != ProviderStatus.DOWN
        ]
        return sorted(
            candidates,
            key=lambda p: (
                0 if p.status == ProviderStatus.HEALTHY else 1,
                p.priority,
                order_index.get(p.name, 99),
            ),
        )

    # ------------------------------------------------------------------ #
    #  MODEL RESOLUTION                                                   #
    # ------------------------------------------------------------------ #

    def _resolve_model_for_provider(
        self,
        requested_model: str | None,
        provider: Provider,
    ) -> str:
        """Resolve requested model to a provider-compatible model ID.

        When `requested_model` is None or 'default', returns `provider.active_model`.
        If `requested_model` explicitly targets another provider (e.g. 'openrouter/...'
        when falling back to 'gemini'), falls back to `provider.active_model`.
        """
        if not requested_model or requested_model == "default":
            return provider.active_model

        cleaned = requested_model.strip()
        default_cfg_model = str(getattr(bot_config, "LLM_MODEL", "") or "").strip()
        if default_cfg_model and cleaned == default_cfg_model:
            return provider.active_model

        own_prefix = f"{provider.litellm_prefix}/"
        if cleaned.startswith(own_prefix):
            return self._normalize_model_id(provider, cleaned) or provider.active_model

        if cleaned in provider.models:
            return cleaned

        # Check if string carries a foreign provider prefix
        for other_name, tpl in PROVIDER_TEMPLATES.items():
            if other_name != provider.name and cleaned.startswith(f"{tpl['litellm_prefix']}/"):
                return provider.active_model

        return provider.active_model

    # ------------------------------------------------------------------ #
    #  CHAT & FALLBACK                                                    #
    # ------------------------------------------------------------------ #

    async def chat(
        self,
        messages: Sequence[Message | dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream: bool = False,
        max_attempts: int = 3,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
    ) -> LLMResponse | dict[str, Any]:
        """Send chat completion via LiteLLM with automatic multi-provider fallback."""
        self._start_health_monitor()

        resolved_temp = (
            temperature
            if temperature is not None
            else float(getattr(bot_config, "LLM_TEMPERATURE", 0.7))
        )
        resolved_max_tokens = (
            max_tokens
            if max_tokens is not None
            else int(getattr(bot_config, "LLM_MAX_TOKENS", 2048))
        )

        configured_providers = [p for p in self.providers if p.enabled and bool(p.api_key)]
        if not configured_providers:
            raise LLMConfigurationError(
                "No active LLM providers with API keys configured. "
                "Add an API key via /llm or /setkey."
            )

        healthy_providers = self._get_healthy_providers()
        if not healthy_providers:
            logger.warning("No healthy providers available, attempting recovery...")
            for p in configured_providers:
                p.status = ProviderStatus.HEALTHY
                p.error_count = 0
            healthy_providers = self._get_healthy_providers()

        last_error: Exception | None = None
        json_failed = False
        budget_doubled = False

        for provider in healthy_providers:
            for attempt in range(max_attempts):
                try:
                    start_time = time.monotonic()
                    provider_model = self._resolve_model_for_provider(model, provider)
                    litellm_model = self._format_litellm_model(provider, provider_model)

                    logger.info(
                        "Trying %s via LiteLLM model=%s (attempt %d/%d)",
                        provider.name,
                        litellm_model,
                        attempt + 1,
                        max_attempts,
                    )

                    response = await self._make_request(
                        provider=provider,
                        messages=messages,
                        litellm_model=litellm_model,
                        provider_model=provider_model,
                        temperature=resolved_temp,
                        max_tokens=resolved_max_tokens,
                        stream=stream,
                        tools=tools,
                        response_format=response_format,
                        reasoning_effort=reasoning_effort,
                    )

                    if not tools and not str(response.get("content") or "").strip():
                        raise EmptyCompletionError(
                            f"empty completion (finish_reason={response.get('finish_reason')})"
                        )

                    response_time = (time.monotonic() - start_time) * 1000.0
                    provider.last_used = datetime.now()
                    provider.response_time_ms = response_time
                    provider.status = ProviderStatus.HEALTHY
                    provider.model_invalid = False
                    provider.error_count = 0
                    provider.last_error = None

                    logger.info("Success with %s in %.0fms", provider.name, response_time)

                    content = _clean_llm_content(str(response.get("content") or ""))
                    tool_calls = response.get("tool_calls")

                    if tools:
                        result: dict[str, Any] = {"text": content}
                        if tool_calls:
                            result["tool_calls"] = tool_calls
                        return result

                    return LLMResponse(
                        content=content,
                        model=str(response.get("model") or litellm_model),
                        provider=provider.name,
                        usage=response.get("usage"),
                        finish_reason=response.get("finish_reason"),
                        response_time_ms=response_time,
                    )

                except Exception as e:
                    last_error = e
                    provider.last_error = str(e)
                    logger.warning("%s attempt %d failed: %s", provider.name, attempt + 1, e)

                    if "json_validate_failed" in str(e):
                        json_failed = True
                        break

                    if isinstance(e, EmptyCompletionError):
                        provider.error_count += 1
                        # A thinking model can burn the whole completion budget on
                        # hidden reasoning and return no text (finish_reason=length).
                        # One retry with a doubled budget often rescues the reading.
                        if (
                            "finish_reason=length" in str(e)
                            and not budget_doubled
                            and resolved_max_tokens < MAX_EMPTY_COMPLETION_TOKENS
                        ):
                            budget_doubled = True
                            resolved_max_tokens = min(
                                resolved_max_tokens * 2, MAX_EMPTY_COMPLETION_TOKENS
                            )
                            logger.warning(
                                "%s: empty completion at token limit — "
                                "retrying with max_tokens=%d",
                                provider.name,
                                resolved_max_tokens,
                            )
                            continue
                        break  # retrying the same model will not help; try the next provider

                    if _is_auth_error(e):
                        provider.error_count += 1
                        provider.status = ProviderStatus.DOWN
                        logger.error(
                            "Provider %s authentication failed — switching to next provider",
                            provider.name,
                        )
                        break

                    if _is_model_error(e):
                        provider.error_count += 1
                        provider.status = ProviderStatus.DEGRADED
                        provider.model_invalid = True
                        logger.error(
                            "Provider %s model '%s' not found/unavailable — "
                            "switching provider immediately "
                            "(change model via /llm or /setmodel %s <model>)",
                            provider.name,
                            provider_model,
                            provider.name,
                        )
                        if provider_model == provider.active_model:
                            asyncio.ensure_future(self._failover_model(provider))
                        break

                    wait = _rate_limit_wait(e)
                    if wait is not None and wait > MAX_RATE_LIMIT_WAIT:
                        logger.warning(
                            "%s rate limit wait %.1fs exceeds max %.1fs — switching provider",
                            provider.name,
                            wait,
                            MAX_RATE_LIMIT_WAIT,
                        )
                        provider.error_count += 1
                        if provider.error_count >= 3:
                            provider.status = ProviderStatus.DEGRADED
                        break

                    if attempt < max_attempts - 1:
                        if wait is not None:
                            await asyncio.sleep(wait + 0.5)
                        else:
                            await asyncio.sleep(self.retry_delay * (attempt + 1))
                    else:
                        provider.error_count += 1
                        if provider.error_count >= 3:
                            provider.status = ProviderStatus.DEGRADED
                            logger.error(
                                "Provider %s degraded after %d errors",
                                provider.name,
                                provider.error_count,
                            )

        asyncio.ensure_future(
            self._notify_admin(
                "chat_failed", f"🔥 LLM: все провайдеры упали на запросе: {last_error}"
            )
        )
        error_msg = f"All providers failed. Last error: {last_error}"
        if json_failed and "json_validate_failed" not in error_msg:
            error_msg += " [json_validate_failed]"
        logger.error(error_msg)
        raise RuntimeError(error_msg)

    async def chat_with_fallback(
        self,
        messages: Sequence[Message | dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> LLMResponse:
        """Semantic alias for `chat()` returning `LLMResponse`."""
        resp = await self.chat(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )
        assert isinstance(resp, LLMResponse)  # noqa: S101
        return resp

    async def _make_request(
        self,
        provider: Provider,
        messages: Sequence[Message | dict[str, str]],
        litellm_model: str,
        provider_model: str,
        temperature: float,
        max_tokens: int,
        stream: bool = False,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        """Execute completion via `litellm.acompletion`."""
        formatted_messages = [
            {"role": m.role, "content": m.content}
            if isinstance(m, Message)
            else {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
            for m in messages
        ]

        params: dict[str, Any] = {
            "model": litellm_model,
            "messages": formatted_messages,
            "api_key": provider.api_key,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": self.timeout,
            "num_retries": 0,
            "stream": stream,
        }

        if tools:
            params["tools"] = [
                tool_schema
                if "type" in tool_schema
                else {"type": "function", "function": tool_schema}
                for tool_schema in tools
            ]
            params["tool_choice"] = "auto"

        if response_format and provider.name in ("groq", "openai", "gemini", "openrouter"):
            params["response_format"] = response_format

        if reasoning_effort is None and _is_thinking_model(provider_model):
            reasoning_effort = "low"
        if (
            reasoning_effort
            and provider.name in ("groq", "openrouter")
            and _is_thinking_model(provider_model)
        ):
            params["reasoning_effort"] = reasoning_effort

        response = await acompletion(**params)

        choice = response.choices[0]
        msg = choice.message
        content = getattr(msg, "content", None)

        usage_dict: dict[str, Any] | None = None
        raw_usage = getattr(response, "usage", None)
        if raw_usage is not None:
            prompt_tokens = int(getattr(raw_usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(raw_usage, "completion_tokens", 0) or 0)
            total_tokens = int(
                getattr(raw_usage, "total_tokens", 0) or (prompt_tokens + completion_tokens)
            )
            cost_usd: float | None = None
            hidden = getattr(response, "_hidden_params", None) or {}
            if isinstance(hidden, dict) and hidden.get("response_cost") is not None:
                cost_usd = float(hidden["response_cost"])
            usage_dict = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "cost_usd": cost_usd,
            }

        result: dict[str, Any] = {
            "content": content or "",
            "model": getattr(response, "model", None) or litellm_model,
            "usage": usage_dict,
            "finish_reason": getattr(choice, "finish_reason", None),
        }

        raw_tool_calls = getattr(msg, "tool_calls", None)
        if raw_tool_calls:
            parsed_tool_calls = []
            for tc in raw_tool_calls:
                fn = getattr(tc, "function", None)
                raw_args = getattr(fn, "arguments", "{}") if fn else "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                parsed_tool_calls.append(
                    {
                        "id": getattr(tc, "id", ""),
                        "name": getattr(fn, "name", "") if fn else "",
                        "arguments": args,
                    }
                )
            result["tool_calls"] = parsed_tool_calls

        return result


class MultiProviderLLMAdapter:
    """`nano_vm` LLMAdapter backed by `MultiProviderLLMClient`."""

    def __init__(
        self,
        client: MultiProviderLLMClient | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        self.client = client or llm_client
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens

    async def complete(
        self,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> tuple[str, dict[str, Any] | None]:
        resp = await self.client.chat(
            messages=messages,
            model=kwargs.pop("model", self.model),
            temperature=kwargs.pop("temperature", self.temperature),
            max_tokens=kwargs.pop("max_tokens", self.max_tokens),
            **kwargs,
        )
        if isinstance(resp, dict):
            return str(resp.get("text", "")), None
        return clean_llm_output(resp.content), resp.usage

    def __repr__(self) -> str:
        return f"MultiProviderLLMAdapter(model={self.model!r})"


# Singleton instance used across vm_runner, services, and admin handlers.
llm_client = MultiProviderLLMClient()
