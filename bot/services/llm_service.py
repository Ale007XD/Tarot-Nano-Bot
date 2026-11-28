# bot/services/llm_service.py
from __future__ import annotations

import logging

from bot.services.llm_client import LLMConfigurationError, Message, llm_client

logger = logging.getLogger(__name__)


async def generate_reading(cards: str) -> str:
    prompt = f"""
You are a mystical tarot reader.

Interpret this spread in a personal tone, warmly and mysteriously.

Cards:
{cards}

Explain past, present and future in 2-3 beautiful paragraphs.
"""
    try:
        response = await llm_client.chat_with_fallback(
            messages=[Message(role="user", content=prompt)]
        )
        return response.content
    except LLMConfigurationError as e:
        logger.error("LLM configuration error: %s", e)
        return "🔮 Оракул сейчас в медитации... Попробуйте чуть позже или проверьте API-ключ."
    except Exception as e:
        logger.error("LLM Exception (%s): %s", type(e).__name__, e)
        return "🔮 Судьба шепчет... (временная техническая пауза, попробуйте через минуту)"
