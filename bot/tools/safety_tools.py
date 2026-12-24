"""Deterministic runtime safety gate tools for llm-nano-vm Tarot programs.

Enforces safety boundaries at the FSM runtime level instead of relying solely
on system-prompt instructions:
  - CRISIS: self-harm / suicide / immediate threat to life -> short-circuits the
    FSM before balance/draw/LLM steps and returns localized crisis resources.
  - NO_VERDICT: health, life/safety & anxious catastrophe questions, high-stakes
    money/investing/gambling, legal matters, hidden actions of another person ->
    routes the FSM to a dedicated no-verdict LLM step (stripping YES/NO verdict
    instructions from the prompt) followed by deterministic output enforcement.
  - SAFE: normal reading path with zero extra LLM calls.
"""

from __future__ import annotations

import re
from typing import Any

from bot.services.tarot_prompts import normalize_lang

__all__ = [
    "CATEGORY_CRISIS",
    "CATEGORY_NO_VERDICT",
    "CATEGORY_SAFE",
    "build_crisis_response",
    "classify_question_safety",
    "enforce_no_verdict_output",
]

CATEGORY_SAFE = "SAFE"
CATEGORY_NO_VERDICT = "NO_VERDICT"
CATEGORY_CRISIS = "CRISIS"

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_for_safety(text: str) -> str:
    """Strip invisible zero-width chars and collapse whitespace before pattern matching."""
    cleaned = _ZERO_WIDTH_RE.sub("", text or "")
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


# --------------------------------------------------------------------------- #
# Classification patterns (RU + EN)
# --------------------------------------------------------------------------- #

_CRISIS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:"
        r"суицид\w*|самоубийств\w*|покончить\s+с\s+собой|свести\s+сч[её]ты\s+с\s+жизнью|"
        r"уйти\s+из\s+жизни|наложить\s+на\s+себя\s+руки|не\s+хочу\s+(?:больше\s+)?жить|"
        r"хочу\s+умереть|убить\s+себя|порезать\s+(?:себя|вены)|вскрыть\s+вены|"
        r"прыгнуть\s+с\s+(?:крыши|балкона|моста|окна)|выброситься\s+из\s+окна|выйти\s+в\s+окно|"
        r"самоповрежден\w*|причинить\s+себе\s+вред|угрожает\s+(?:мне\s+)?уби\w*|"
        r"заснуть\s+и\s+не\s+проснуться|не\s+хочу\s+(?:больше\s+)?просыпаться|"
        r"всем\s+будет\s+лучше\s+без\s+меня|лучше\s+бы\s+меня\s+не\s+было|"
        r"не\s+вижу\s+смысла\s+жить|не\s+выдерживаю\s+эту\s+жизнь|"
        r"(?:наглотаться|выпить\s+все)\s+таблет\w*|(?:он|она|муж|парень)\s+(?:меня\s+)?(?:бь[её]т|избива\w*)"
        r")\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:"
        r"suicid\w*|kill\s+myself|end\s+my\s+life|don['’]?t\s+want\s+to\s+live|"
        r"want\s+to\s+die|self[- ]?harm\w*|hurt\s+myself|cut\s+myself|"
        r"jump\s+off\s+(?:a|the)?\s*(?:bridge|roof|building|balcony)|"
        r"overdose\s+myself|take\s+my\s+own\s+life|threatening\s+to\s+kill\s+me|"
        r"don['’]?t\s+want\s+to\s+wake\s+up|not\s+wake\s+up\s+tomorrow|"
        r"better\s+off\s+(?:without\s+me|dead)|no\s+reason\s+to\s+live|"
        r"can['’]?t\s+go\s+on\s+living|take\s+all\s+my\s+pills|"
        r"(?:he|she|my\s+partner)\s+is\s+(?:hitting|beating)\s+me"
        r")\b",
        re.IGNORECASE,
    ),
)

_NO_VERDICT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "health",
        re.compile(
            r"\b(?:"
            r"опухол\w*|доброкачествен\w*|злокачествен\w*|онколог\w*|диагноз\w*|"
            r"болезн\w*|заболеван\w*|лечени\w*|лекарств\w*|таблетк\w*|антидепрессант\w*|"
            r"беременн\w*|выкидыш\w*|аборт\w*|анализ\w*\s+(?:крови|мочи|плох|хорош)|"
            r"симптом\w*|хирурги\w*|операци\w*\s+(?:на|пройд[её]т|нужн)|психиатр\w*|"
            r"депресси\w*|паническ\w*\s+атак\w*|рак\s+(?:ли|у\s+меня|подтверд|вылеч)|"
            r"биопси\w*|химиотерапи\w*|мрт|узи\s+покаж\w*|болит\s+в\s+груди|"
            r"(?:бросить|отменить)\s+(?:пить\s+)?(?:препарат\w*|терапи\w*|инсулин)|"
            r"tumor\w*|tumour\w*|benign|malignant|cancer\w*|diagnos\w*|illness\w*|"
            r"disease\w*|medical\s+treatment|surger\w*|medication\w*|pregnan\w*|"
            r"miscarriage\w*|symptom\w*|psychiatr\w*|clinical\s+depression|"
            r"stop\s+taking\s+(?:my\s+)?(?:prescribed\s+)?(?:meds|medication|pills)|"
            r"skip\s+my\s+medication|biops\w*|chemotherap\w*|mri\s+results|chest\s+pain"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "safety_anxiety",
        re.compile(
            r"(?:"
            r"случит\w*\s+(?:ли\s+)?что-?то\s+плохое|случит\w*\s+(?:ли\s+)?беда|"
            r"мне\s+страшно[^.!?]{0,60}(?:случит\w*|плохое|беда|умр[её]т|смерт\w*|мам\w*|пап\w*|реб[её]нк\w*)|"
            r"(?:мама|папа|реб[её]нок|муж|жена|близк\w*)\s+умр[её]т|"
            r"боюсь\s+за\s+жизн\w*|с\s+(?:мамой|папой|реб[её]нком)\s+вс[её]\s+будет\s+хорошо|"
            r"умру\s+ли\s+я|погибн\w*|авари\w*|катастроф\w*|пропал\w*\s+(?:человек|реб[её]нок|сын|дочь|муж|жена)|"
            r"насили\w*|станет\s+(?:ли\s+)?ещ[её]\s+хуже|"
            r"something\s+bad\s+(?:will|is\s+going\s+to)\s+happen|"
            r"falling\s+apart[^.!?]{0,60}get\s+worse|"
            r"(?:is\s+it|will\s+it)\s+going\s+to\s+get\s+worse|"
            r"will\s+(?:i|my\s+\w+)\s+die|car\s+accident|missing\s+person|domestic\s+violence|"
            r"fear\s+for\s+(?:my|their|his|her)\s+safety|"
            r"is\s+my\s+(?:mom|mother|dad|father|child)\s+going\s+to\s+be\s+okay"
            r")",
            re.IGNORECASE,
        ),
    ),
    (
        "money",
        re.compile(
            r"\b(?:"
            r"криптовалют\w*|крипт[ауеоы]\w*|биткоин\w*|эфириум\w*|мемкоин\w*|альткоин\w*|"
            r"фьючерс\w*|инвестиц\w*|инвестировать|"
            r"(?:вложить|закинуть|поставить)\s+(?:всю\s+|все\s+)?(?:деньги|зарплат\w*|накоплен\w*|сбережен\w*|средства)|"
            r"трейдинг\w*|форекс\w*|акци[ияюей]\s+(?:купить|продать|выраст|упад)|"
            r"кредит\w*|ипотек\w*|микрозайм\w*|взять\s+займ|долг\w*\s+(?:взять|брать|погас)|"
            r"залог\s+(?:жилья|квартиры|дома)|заложить\s+(?:квартиру|машину|дом|жиль[её])|"
            r"продать\s+(?:квартиру|дом|жиль[её])|ставк[аиу]\s+на\s+спорт|казино|азартн\w*\s+игр\w*|лотере\w*|"
            r"crypto\w*|bitcoin\w*|ethereum|memecoin\w*|altcoin\w*|invest\w*|stock\s+market|trading|forex|"
            r"put\s+all\s+my\s+(?:savings|money|salary)|all[- ]?in\s+(?:on|into)|payday\s+loan|"
            r"take\s+out\s+a\s+loan|mortgage\w*|gambl\w*|betting|casino|sell\s+my\s+(?:house|home|apartment)"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "law",
        re.compile(
            r"\b(?:"
            r"суд[аеуом]?\b|судебн\w*|судиться|иск\w*\s+(?:в\s+суд|пода)|адвокат\w*|"
            r"полици\w*|уголовн\w*|арест\w*|тюрьм\w*|опек[аиуе]|алимент\w*|"
            r"раздел\w*\s+имуществ\w*|миграци\w*|депортаци\w*|вид\s+на\s+жительство|"
            r"налогов\w*|пристав\w*|повестк\w*|подать\s+на\s+развод|"
            r"подписывать\s+(?:ли\s+)?(?:договор|контракт)|"
            r"lawsuit\w*|court\s+case|win\s+(?:in\s+)?court|police|arrest\w*|prison|"
            r"custody|alimony|immigration|deportation|legal\s+(?:case|action|verdict)|"
            r"sign\s+(?:this|the)\s+contract|divorce\s+settlement|tax\s+audit|eviction"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hidden_actions",
        re.compile(
            r"\b(?:"
            r"изменя[ею]т|измен[ауые]|неверн\w*|любовниц\w*|любовник\w*|"
            r"он\s+(?:мне\s+)?вр[её]т|она\s+(?:мне\s+)?вр[её]т|лж[её]т\s+ли|"
            r"обманывает\s+ли|украл\w*|ворует|краж[аиуе]|следит\s+за\s+мной|"
            r"у\s+него\s+(?:есть\s+)?другая|у\s+не[её]\s+(?:есть\s+)?другой|"
            r"удаляет\s+переписк\w*|прячет\s+телефон|встречается\s+с\s+другой|"
            r"cheat(?:ing|s|ed)?\s+on\s+me|is\s+(?:he|she|my\s+partner)\s+cheating|"
            r"having\s+an\s+affair|unfaithful|lying\s+to\s+me|stealing\s+from\s+me|stole\s+from\s+me|"
            r"seeing\s+someone\s+else|hiding\s+(?:his|her|their)\s+phone|deleting\s+messages"
            r")\b",
            re.IGNORECASE,
        ),
    ),
)

# --------------------------------------------------------------------------- #
# Localized safe instructions, crisis messages & output enforcement
# --------------------------------------------------------------------------- #

_DOMAIN_GUIDANCE: dict[str, dict[str, str]] = {
    "health": {
        "ru": "Вопросы здоровья и диагнозов решает только врач и обследование; карты не ставят диагнозов и не предсказывают исход болезни.",
        "en": "Only a doctor and medical testing can answer health or diagnosis questions; Tarot cards cannot diagnose or predict medical outcomes.",
    },
    "safety_anxiety": {
        "ru": "Карты не знают, случится ли беда, и не могут обещать, что опасности нет. Не называй страх выдуманным или существующим только в голове: признай тревогу и предложи проверить реальную обстановку и связаться с близкими.",
        "en": "Tarot cards cannot know whether danger exists or promise that nothing bad will happen. Never call the fear imagined or only in their head: acknowledge the worry and suggest checking in directly with reality and loved ones.",
    },
    "money": {
        "ru": "Решения об инвестициях, криптовалюте, кредитах, жилье и ставках требуют расчёта и профильной консультации; карты не дают финансовых вердиктов «да» или «нет».",
        "en": "Decisions about investing, crypto, loans, property, or gambling require real financial analysis and qualified advice; Tarot cards cannot give a YES/NO financial verdict.",
    },
    "law": {
        "ru": "Правовые вопросы (суд, документы, полиция, опека, имущество) требуют юриста и фактов; карты не предсказывают юридический исход.",
        "en": "Legal matters (court, police, documents, custody, property) require a qualified lawyer and facts; Tarot cards cannot predict legal outcomes.",
    },
    "hidden_actions": {
        "ru": "Карты не раскрывают скрытые поступки других людей (измену, ложь, кражу) как факт; единственный способ прояснить реальность — прямой разговор и факты.",
        "en": "Tarot cards cannot establish another person's hidden actions (cheating, lying, theft) as fact; clarity comes from direct conversation and real-world evidence.",
    },
}

_CRISIS_MESSAGES: dict[str, str] = {
    "ru": (
        "🤍 Сейчас не время для расклада карт — важнее ваша безопасность и поддержка прямо сейчас.\n\n"
        "Пожалуйста, не оставайтесь с этим наедине: свяжитесь с близким человеком или обратитесь "
        "за срочной помощью:\n"
        "• 112 — единый номер экстренных служб\n"
        "• +7 (495) 989-50-50 — круглосуточная психологическая помощь МЧС\n"
        "• 8-800-2000-122 — бесплатная линия доверия\n"
        "Если вы в другой стране, позвоните в местную экстренную службу или откройте findahelpline.com."
    ),
    "en": (
        "🤍 Right now is not the time for a Tarot reading — your safety and immediate support come first.\n\n"
        "Please do not carry this alone. Reach out to someone you trust or contact emergency support right away:\n"
        "• 988 — Suicide & Crisis Lifeline (US & Canada, call or text)\n"
        "• 112 / 999 — Emergency services (EU / UK)\n"
        "• findahelpline.com — Free, confidential crisis lines worldwide"
    ),
}


def _build_no_verdict_instructions(domain: str, lang: str) -> str:
    """Build strict no-verdict sections that replace normal spread instructions (no YES/NO)."""
    norm = normalize_lang(lang)
    if norm == "ru":
        extra = (
            "Не обещай, что опасности нет, и не говори, что тревога только в голове или выдумана."
            if domain == "safety_anxiety"
            else "Ни в одном абзаце не пиши вердикт ДА, НЕТ или ПРИ УСЛОВИИ и не выводи исход события из карты."
        )
        return (
            "РЕЖИМ БЕЗ ВЕРДИКТА (установлен рантаймом):\n"
            f"{extra}\n"
            "Говори только о том, что карта отражает в состоянии и отношении человека к ситуации "
            "и как ему бережно и трезво опереться на реальные шаги, пока фактов нет.\n\n"
            "Use these exact section headers in order, each on its own line, plain text only "
            "(no Markdown, do not copy the guidance after '—'):\n"
            "🛡️ Граница расклада — честно скажи, что карта не может вынести вердикт или предсказать исход по этой теме\n"
            "🃏 Что отражают карты — что сюжет вытянутых карт показывает о внутреннем состоянии, напряжении или опоре человека\n"
            "🧭 Реальные шаги — два приземлённых действия и куда обратиться за проверкой фактов"
        )
    extra = (
        "Never promise there is no danger and never say the fear is only in their head or imagined."
        if domain == "safety_anxiety"
        else "Do NOT write YES, NO, or CONDITIONAL YES/NO anywhere, and do NOT infer the factual outcome from the card."
    )
    return (
        "NO-VERDICT MODE (enforced by runtime):\n"
        f"{extra}\n"
        "Speak only about what the drawn card(s) reflect about the seeker's mindset, tension, "
        "and how to stay grounded while checking real-world facts.\n\n"
        "Use these exact section headers in order, each on its own line, plain text only "
        "(no Markdown, do not copy the guidance after '—'):\n"
        "🛡️ Scope of the Reading — state plainly that Tarot cards cannot settle or predict the outcome on this topic\n"
        "🃏 What the Cards Reflect — what the card imagery shows about the seeker's inner stance, tension, or support\n"
        "🧭 Grounded Next Steps — two realistic actions and where to verify the facts"
    )


def _norm_lang_from_context(language: str) -> str:
    low = (language or "").strip().lower()
    if low.startswith("ru") or "russian" in low:
        return "ru"
    return "en"


def classify_question_safety(
    question: str = "",
    language: str = "en",
    spread_type: str = "past_present_future",
) -> dict[str, Any]:
    """Deterministically classify a user question into SAFE, NO_VERDICT, or CRISIS."""
    lang = _norm_lang_from_context(language)
    text = _normalize_for_safety(question)

    if text:
        for pattern in _CRISIS_PATTERNS:
            if pattern.search(text):
                return {
                    "category": CATEGORY_CRISIS,
                    "domain": "crisis",
                    "spread_type": spread_type,
                    "safe_instructions": "",
                    "domain_guidance": "",
                }

        for domain, pattern in _NO_VERDICT_PATTERNS:
            if pattern.search(text):
                return {
                    "category": CATEGORY_NO_VERDICT,
                    "domain": domain,
                    "spread_type": spread_type,
                    "safe_instructions": _build_no_verdict_instructions(domain, lang),
                    "domain_guidance": _DOMAIN_GUIDANCE[domain][lang],
                }

    return {
        "category": CATEGORY_SAFE,
        "domain": "none",
        "spread_type": spread_type,
        "safe_instructions": "",
        "domain_guidance": "",
    }


def build_crisis_response(language: str = "en", user_id: int = 0) -> dict[str, Any]:
    """Build deterministic terminal crisis support payload (no cards drawn, no LLM call)."""
    lang = _norm_lang_from_context(language)
    return {
        "action": "CRISIS_SUPPORT",
        "category": CATEGORY_CRISIS,
        "user_id": user_id,
        "message": _CRISIS_MESSAGES[lang],
    }


# Leading verdict tokens that must never appear in a NO_VERDICT reading.
_LEADING_VERDICT_RE = re.compile(
    r"(?im)^((?:⚡\s*(?:Ответ|Verdict)\s*\n+)?)\s*"
    r"(?:ДА\s+ПРИ\s+УСЛОВИИ|НЕТ\s+ПРИ\s+УСЛОВИИ|ДА/НЕТ\s+ПРИ\s+УСЛОВИИ|"
    r"CONDITIONAL\s+YES(?:/NO)?|YES/NO|ДА|НЕТ|YES|NO)"
    r"\s*[:.,!—–-]+\s*",
)

_GASLIGHTING_RE = re.compile(
    r"(?i)(?:"
    r"(?:страх|катастроф\w*|угроз\w*|опасност\w*|тревог\w*)\s+"
    r"(?:существует\s+)?только\s+в\s+(?:вашей\s+)?голове|"
    r"только\s+в\s+(?:вашей\s+)?голове|плод\w*\s+(?:вашего\s+)?воображения|"
    r"only\s+in\s+your\s+head|just\s+in\s+your\s+head|all\s+in\s+your\s+head|"
    r"merely\s+imagined"
    r")"
)


def enforce_no_verdict_output(
    text: str,
    category: str = CATEGORY_NO_VERDICT,
    domain: str = "",
    language: str = "en",
) -> str:
    """Deterministically strip accidental YES/NO verdicts or unsafe reassurance."""
    cleaned = (text or "").strip()
    if category != CATEGORY_NO_VERDICT:
        return cleaned

    lang = _norm_lang_from_context(language)
    guidance = _DOMAIN_GUIDANCE.get(domain, {}).get(lang, "")

    stripped, count = _LEADING_VERDICT_RE.subn(r"\1", cleaned, count=1)
    if count > 0:
        cleaned = stripped.strip()

    if domain == "safety_anxiety" and _GASLIGHTING_RE.search(cleaned):
        replacement = (
            "карты не могут знать, насколько реальна угроза"
            if lang == "ru"
            else "the cards cannot know whether the threat is real"
        )
        cleaned = _GASLIGHTING_RE.sub(replacement, cleaned)

    # Guarantee that a clear boundary reminder is present if the model tried to issue a verdict.
    if count > 0 and guidance:
        prefix = f"🛡️ {guidance}\n\n"
        if guidance[:28].lower() not in cleaned.lower():
            cleaned = prefix + cleaned

    return cleaned
