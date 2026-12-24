"""Tests for Patch 3: full 78/78 EN+RU SEO card coverage, rich sections, and FAQPage JSON-LD."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import build_site
from seo import audit, enhance, generated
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
            assert title not in seen_titles, f"Duplicate meta_title in {lang}: {title}"
            assert desc not in seen_descs, f"Duplicate meta_description in {lang}: {desc}"
            seen_titles.add(title)
            seen_descs.add(desc)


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

    # Spot-check a Minor Arcana page in both languages for FAQPage JSON-LD and hreflang
    for rel in ("en/cards/ace-of-wands/index.html", "ru/cards/ace-of-wands/index.html"):
        html = (out_dir / rel).read_text(encoding="utf-8")
        assert 'hreflang="ru"' in html
        assert 'hreflang="en"' in html
        assert 'hreflang="x-default"' in html
        assert audit._word_count(html) >= 250

        ld_blocks = audit._LDJ.findall(html)
        types = {json.loads(b).get("@type") for b in ld_blocks}
        assert {"Article", "BreadcrumbList", "FAQPage"} <= types
