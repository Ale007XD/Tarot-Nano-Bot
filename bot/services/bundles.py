"""Bundle packs catalog and savings calculations for Stars credit packages."""

from __future__ import annotations

from dataclasses import dataclass

BUNDLE_PACK_3 = "pack_3"
BUNDLE_PACK_10 = "pack_10"

BUNDLE_ORDER: tuple[str, ...] = (BUNDLE_PACK_3, BUNDLE_PACK_10)


@dataclass(frozen=True)
class BundleSpec:
    """Definition of a Stars reading pack that credits free_spreads on purchase."""

    sku: str
    credits: int
    emoji: str
    title_en: str
    title_ru: str
    invoice_title_en: str
    invoice_title_ru: str
    desc_en: str
    desc_ru: str


_BUNDLES: dict[str, BundleSpec] = {
    BUNDLE_PACK_3: BundleSpec(
        sku=BUNDLE_PACK_3,
        credits=3,
        emoji="📦",
        title_en="3 Readings Pack",
        title_ru="Пакет: 3 расклада",
        invoice_title_en="📦 Pack: 3 Readings",
        invoice_title_ru="📦 Пакет: 3 расклада",
        desc_en=(
            "Credits +3 readings to your balance "
            "(Yes/No, Past-Present-Future, Choice A vs B). Never expire."
        ),
        desc_ru=(
            "Начисляет +3 расклада на баланс "
            "(Да/Нет, Прошлое•Настоящее•Будущее, Выбор А/Б). Не сгорают."
        ),
    ),
    BUNDLE_PACK_10: BundleSpec(
        sku=BUNDLE_PACK_10,
        credits=10,
        emoji="💎",
        title_en="10 Readings Pack",
        title_ru="Пакет: 10 раскладов",
        invoice_title_en="💎 Pack: 10 Readings",
        invoice_title_ru="💎 Пакет: 10 раскладов",
        desc_en=(
            "Credits +10 readings to your balance "
            "(Yes/No, Past-Present-Future, Choice A vs B). Best value, never expire."
        ),
        desc_ru=(
            "Начисляет +10 раскладов на баланс "
            "(Да/Нет, Прошлое•Настоящее•Будущее, Выбор А/Б). Максимальная выгода, не сгорают."
        ),
    ),
}


def is_bundle_sku(sku: str | None) -> bool:
    """Return True if sku corresponds to a defined Stars reading bundle."""
    return isinstance(sku, str) and sku in _BUNDLES


def get_bundle(sku: str | None) -> BundleSpec | None:
    """Return BundleSpec for sku, or None if sku is not a bundle."""
    if isinstance(sku, str) and sku in _BUNDLES:
        return _BUNDLES[sku]
    return None


def savings_percent(bundle_price: int, credits: int, single_price: int) -> int:
    """Calculate rounded percentage discount versus buying single classic readings."""
    if credits <= 0 or single_price <= 0 or bundle_price <= 0:
        return 0
    return max(0, round((1 - bundle_price / (credits * single_price)) * 100))
