"""Tests for SEO card coverage, rich content, anti-boilerplate audit, and per-card LLM generator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from scripts import build_site
from seo import audit, enhance, generate, generated, llm, prompts
from seo.config import load as load_seo_config


def test_all_78_en_and_ru_cards_present_valid_and_enriched() -> None:
    cfg = load_seo_config()
    assert len(cfg.cards) == 78

    for lang in ("en", "ru"):
        seen_titles: set[str] = set()
        seen_descs: set[str] = set()
        for card in cfg.cards:
            data = generated.load("cards", lang, card.slug)
            assert data is not None, f"Missing or invalid cache: cards/{lang}/{card.slug}.json"
            assert generated.validate("cards", data) == []

            for field in (
                "scene",
                "upright",
                "reversed",
                "love",
                "career",
                "advice",
                "combinations",
            ):
                val = data.get(field)
                assert isinstance(val, str) and len(val.strip()) >= 20, (
                    f"{lang}/{card.slug}: field '{field}' is missing or too short"
                )

            faq = data.get("faq")
            assert isinstance(faq, list) and len(faq) >= 3, (
                f"{lang}/{card.slug}: expected at least 3 FAQ items"
            )
            for item in faq:
                assert isinstance(item.get("q"), str) and item["q"].strip()
                assert isinstance(item.get("a"), str) and len(item["a"].strip()) >= 30

            title = str(data["meta_title"])
            desc = str(data["meta_description"])
            assert 10 <= len(title) <= 65, f"{lang}/{card.slug}: meta_title len={len(title)}"
            assert 70 <= len(desc) <= 175, f"{lang}/{card.slug}: meta_description len={len(desc)}"
            assert not desc.endswith(" "), f"{lang}/{card.slug}: trailing space in meta_description"
            last_word = desc.rstrip(".,;:!?—- ").rsplit(" ", 1)[-1].lower()
            assert last_word not in generate._TRAILING_STOPWORDS, (
                f"{lang}/{card.slug}: dangling stopword '{last_word}' in meta_description"
            )
            assert title not in seen_titles, f"Duplicate meta_title in {lang}: {title}"
            assert desc not in seen_descs, f"Duplicate meta_description in {lang}: {desc}"
            seen_titles.add(title)
            seen_descs.add(desc)


def test_trim_meta_strips_dangling_stopwords() -> None:
    ru = "Карта Таро Туз Кубков: эмоциональная усталость или закрытость сердца"
    trimmed_ru = generate._trim_meta(ru, 52)
    assert not trimmed_ru.endswith("или.")
    assert trimmed_ru.endswith("усталость.")

    en = "Ace of Wands meaning: doubts or delay at the start of a venture"
    trimmed_en = generate._trim_meta(en, 42)
    assert not trimmed_en.endswith("at.")
    assert trimmed_en.endswith("delay.")


def test_prompts_card_check_validates_rich_schema_and_blocks_copypaste() -> None:
    good = {
        "scene": "Обнажённый ребёнок с раскрытыми руками едет на белом коне, позади каменная стена с подсолнухами и большое солнце с лицом.",
        "upright": "ясность, тепло, простая радость и жизненная сила",
        "reversed": "радость приглушена или отложена; натужный оптимизм",
        "love": "В паре карта говорит о прямых разговорах без недомолвок и тёплом принятии друг друга. Перевёрнутое положение просит не притворяться, что всё идеально, если накопилась усталость.",
        "career": "Хорошее время показать результаты своей работы открыто и закрепить понятные договорённости. В тени карта предупреждает о выгорании из-за попытки всё время держать бодрый фасад.",
        "advice": "Выйдите из тумана предположений и назовите вещи своими именами — один честный разговор даст больше, чем неделя догадок.",
        "combinations": "Солнце + Башня показывает правду, которая сначала встряхивает, но быстро очищает воздух. Солнце + Луна выводит скрытые страхи на свет. Солнце + Звезда закрепляет спокойное восстановление.",
        "faq": [
            {
                "q": "Что означает Солнце в раскладе на отношения?",
                "a": "Оно указывает на искренность, взаимный интерес и готовность строить близость без игр и скрытых условий.",
            },
            {
                "q": "Плохо ли, если Солнце выпало перевёрнутым?",
                "a": "Нет, перевёрнутая карта не несёт беды: она лишь показывает временную усталость или попытку казаться бодрее, чем есть на самом деле.",
            },
            {
                "q": "Как читать Солнце в раскладе Да или Нет?",
                "a": "В бытовых и творческих вопросах карта склоняется к открытому шагу вперёд; по темам здоровья, права и крупных финансов карты вердикт не выносят.",
            },
        ],
        "meta_title": "Солнце Таро — значение карты в любви и работе",
        "meta_description": "Разбор карты Таро Солнце по колоде Райдера—Уэйта: прямое и перевёрнутое значения, любовь, карьера, сочетания и частые вопросы.",
    }
    assert prompts.card_check(good) == []

    # Copy-pasting upright verbatim into 3+ sections must be rejected
    bad = dict(good)
    u = good["upright"]
    bad["love"] = (
        f"В любви карта показывает {u} и ещё немного текста для прохождения порога длины в сто двадцать знаков."
    )
    bad["career"] = (
        f"В работе карта показывает {u} и ещё немного текста для прохождения порога длины в сто двадцать знаков."
    )
    bad["advice"] = (
        f"В совете карта показывает {u} и ещё немного текста для прохождения порога длины."
    )
    errs = prompts.card_check(bad)
    assert any("анти-копипаст" in e for e in errs)


def test_generate_run_uses_llm_for_both_langs_and_major_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_seo_config()
    monkeypatch.setattr(generated, "GENERATED_DIR", tmp_path)
    monkeypatch.setattr(llm, "client", lambda: MagicMock())

    calls: list[tuple[str, str]] = []

    def fake_complete_json(
        cl: Any, system: str, user: str, check: Any, **kw: Any
    ) -> dict[str, Any]:
        calls.append((system, user))
        return {
            "scene": "Detailed Rider-Waite scene description faithful to the card artwork with concrete visual elements and figures.",
            "upright": "clear direction and grounded confidence",
            "reversed": "hesitation or energy pulled in two directions",
            "love": "In relationships this card calls for honest dialogue and visible commitment without hiding behind assumptions or mixed signals.",
            "career": "At work focus on steady execution and clear ownership of deliverables instead of juggling competing priorities without a plan.",
            "advice": "Pick one concrete conversation or task today and see it through to a clear finish before starting anything else.",
            "combinations": "Paired with neighboring cards it sharpens the main theme into a practical choice with clear boundaries and next steps.",
            "faq": [
                {
                    "q": "What does this card highlight in love?",
                    "a": "It emphasizes directness, mutual respect, and taking tangible responsibility for how the relationship grows.",
                },
                {
                    "q": "Is the reversed card a bad omen?",
                    "a": "No — reversed simply highlights a pause, friction, or habit that benefits from a calm reset.",
                },
                {
                    "q": "How to read it for Yes or No?",
                    "a": "It points to clarity on everyday choices, while medical, legal, and major financial decisions require real-world facts.",
                },
            ],
            "meta_title": "Tarot Card Meaning: Upright & Reversed Guide",
            "meta_description": "Rider-Waite tarot card meaning with upright and reversed interpretations, love, career, combinations, and frequently asked questions.",
        }

    monkeypatch.setattr(llm, "complete_json", fake_complete_json)

    # 1) Both RU and EN go through LLM when client is available
    made = generate.run(cfg, ["the-sun"], ["ru", "en"], force=True, use_llm=True)
    assert made == 2
    assert len(calls) == 2
    assert (tmp_path / "cards" / "ru" / "the-sun.json").is_file()
    assert (tmp_path / "cards" / "en" / "the-sun.json").is_file()

    # 2) --major-only targets only the 22 Major Arcana (and respects batch)
    calls.clear()
    made_batch = generate.run(cfg, None, ["en"], force=True, use_llm=True, major_only=True, batch=3)
    assert made_batch == 3
    assert len(calls) == 3


def test_audit_card_uniqueness_detects_boilerplate_vs_unique() -> None:
    boilerplate = (
        "<article><h1>Card</h1><p>In love and relationship readings this card highlights "
        "a very specific repeated sentence that appears verbatim across many pages of the site.</p></article>"
    )
    rep_dup = audit.Report()
    dup_pages = [
        audit.Page(f"en/cards/card-{i}/index.html", f"https://x/en/cards/card-{i}/", boilerplate)
        for i in range(5)
    ]
    audit._check_card_uniqueness(rep_dup, dup_pages)
    assert any(item.check == "content-uniqueness" for item in rep_dup.items)

    rep_uniq = audit.Report()
    unique_texts = (
        "<article><h1>Sun</h1><p>Bright sunflowers grow behind a stone wall while a cheerful child rides a white horse across open meadows.</p></article>",
        "<article><h1>Tower</h1><p>Sudden lightning cracks a lofty stone spire perched on jagged coastal rocks as sparks scatter through storm clouds.</p></article>",
        "<article><h1>Hermit</h1><p>An elderly lantern bearer pauses alone atop a snowy ridge weighing quiet wisdom beneath a pale winter star.</p></article>",
        "<article><h1>Empress</h1><p>Golden wheat fields surround a velvet cushion beside a rushing forest waterfall under warm summer breezes.</p></article>",
        "<article><h1>Chariot</h1><p>Twin sphinxes rest before an armoured driver holding a carved wand outside distant fortified city gates.</p></article>",
    )
    uniq_pages = [
        audit.Page(f"en/cards/card-{i}/index.html", f"https://x/en/cards/card-{i}/", html)
        for i, html in enumerate(unique_texts)
    ]
    audit._check_card_uniqueness(rep_uniq, uniq_pages)
    assert not any(item.check == "content-uniqueness" for item in rep_uniq.items)


def test_full_site_build_enhance_and_audit_zero_warnings(tmp_path: Path) -> None:
    out_dir = tmp_path / "_site"
    cfg_dict = build_site.load_config()
    written = build_site.build(out_dir, cfg_dict)
    assert len(written) >= 200

    seo_cfg = load_seo_config()
    counts = enhance.run(seo_cfg, out_dir, today="2026-12-24")
    assert counts["cards"] == 156

    report = audit.audit_dir(seo_cfg, out_dir)
    assert report.counts[audit.CRITICAL] == 0, [
        i.line for i in report.items if i.severity == audit.CRITICAL
    ]
    assert report.counts[audit.WARN] == 0, [
        i.line for i in report.items if i.severity == audit.WARN
    ]

    # Spot-check card, spread, guide, and seasonal pages in both languages for FAQPage JSON-LD
    for rel in (
        "en/cards/ace-of-wands/index.html",
        "ru/cards/ace-of-wands/index.html",
        "en/spreads/yes-no/index.html",
        "ru/spreads/love-deep/index.html",
        "en/guides/how-to-ask/index.html",
        "ru/guides/upright-vs-reversed/index.html",
        "en/arcana-2027/index.html",
        "ru/arcana-2027/index.html",
    ):
        html = (out_dir / rel).read_text(encoding="utf-8")
        assert 'hreflang="ru"' in html
        assert 'hreflang="en"' in html
        assert 'hreflang="x-default"' in html
        assert audit._word_count(html) >= 250

        ld_blocks = audit._LDJ.findall(html)
        types = {json.loads(b).get("@type") for b in ld_blocks}
        assert {"Article", "BreadcrumbList", "FAQPage"} <= types


def test_gemini_client_discovers_live_models_on_404() -> None:
    import httpx

    from scripts.ai.llm import GeminiClient

    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-embedding-001",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                        {
                            "name": "models/gemini-3.1-flash-lite",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-2.5-flash-tts",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        if "gemini-2.5-flash" in request.url.path:
            return httpx.Response(
                404,
                json={"error": {"message": "This model is no longer available to new users."}},
            )
        if "gemini-3.1-flash-lite" in request.url.path:
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
            )
        return httpx.Response(500)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = GeminiClient(api_key="test-key", http=http, sleep=lambda _: None)
    out = client.complete([{"role": "user", "content": "hi"}], json_mode=True)
    assert out == '{"ok": true}'
    assert client.models == ["gemini-3.1-flash-lite"]
    assert any(u.endswith("/models") for u in seen_urls)
