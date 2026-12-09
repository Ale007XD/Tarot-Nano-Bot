"""Pillow-powered vertical 9:16 Card of the Day story image generator."""

from __future__ import annotations

import asyncio
import datetime
import io
import random
import re
from pathlib import Path
from typing import TypeAlias

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from bot.tools.tarot_tools import CARDS_DIR

__all__ = [
    "STORY_HEIGHT",
    "STORY_WIDTH",
    "build_arcana_2027_story_async",
    "build_card_of_day_story_async",
    "build_weekly_wrapped_story_async",
    "extract_daily_phrase",
    "render_arcana_2027_story",
    "render_card_of_day_story",
    "render_weekly_wrapped_story",
]

STORY_WIDTH = 1080
STORY_HEIGHT = 1920

_PilFont: TypeAlias = ImageFont.FreeTypeFont | ImageFont.ImageFont

_FONT_CANDIDATES: dict[tuple[bool, bool], tuple[str, ...]] = {
    (True, True): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    (True, False): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
    (False, True): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
    (False, False): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ),
}

_MARKDOWN_RE = re.compile(r"[*_`~>#]+")
_LEADING_SYMBOL_RE = re.compile(r"^[\W_]+", flags=re.UNICODE)


def _load_font(size: int, *, serif: bool = False, bold: bool = False) -> _PilFont:
    for candidate in _FONT_CANDIDATES.get((serif, bold), ()):
        p = Path(candidate)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def extract_daily_phrase(
    interpretation: str | None,
    *,
    lang: str = "en",
    max_chars: int = 145,
) -> str:
    """Extract a clean one-sentence daily quote/takeaway for the story image."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    fallback = (
        "Доверьтесь интуиции — сегодняшний шаг откроет нужную дверь."
        if is_ru
        else "Trust your intuition — today's small step opens the right door."
    )
    if not isinstance(interpretation, str) or not interpretation.strip():
        return fallback

    paragraphs = [line.strip() for line in interpretation.splitlines() if line.strip()]
    cleaned_chunks: list[str] = []
    for raw_line in paragraphs:
        line = _MARKDOWN_RE.sub("", raw_line)
        line = _LEADING_SYMBOL_RE.sub("", line).strip()
        if line:
            cleaned_chunks.append(line)

    merged = " ".join(cleaned_chunks)
    merged = " ".join(merged.split())
    if not merged:
        return fallback

    # Pick first meaningful sentence if it finishes cleanly within max_chars
    sentence_match = re.search(r"(.{24,}?[.!?…])(?:\s|$)", merged)
    candidate = sentence_match.group(1).strip() if sentence_match else merged
    if len(candidate) > max_chars:
        trimmed = candidate[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(trimmed) < 16:
            trimmed = candidate[: max_chars - 1].rstrip()
        return f"{trimmed}…"
    return candidate


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: _PilFont,
    max_width: int,
    *,
    max_lines: int = 4,
) -> list[str]:
    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = words[0]
    for idx, word in enumerate(words[1:], start=1):
        trial = f"{current} {word}"
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
            continue
        lines.append(current)
        if len(lines) >= max_lines - 1:
            remaining = " ".join([word, *words[idx + 1 :]])
            while remaining and draw.textlength(f"{remaining}…", font=font) > max_width:
                if " " in remaining:
                    remaining = remaining.rsplit(" ", 1)[0].rstrip(" ,;:-")
                else:
                    remaining = remaining[:-1]
            if len(words) > idx + 1 or draw.textlength(remaining, font=font) > max_width:
                lines.append(f"{remaining}…".strip())
            else:
                lines.append(remaining)
            return lines
        current = word
    lines.append(current)
    return lines


def _format_story_date(execution_date: str | None, *, is_ru: bool) -> str:
    raw = (execution_date or "").strip() or datetime.date.today().isoformat()
    try:
        parsed = datetime.date.fromisoformat(raw)
        return parsed.strftime("%d.%m.%Y") if is_ru else parsed.strftime("%b %d, %Y")
    except ValueError:
        return raw[:20]


def _draw_gradient_background() -> Image.Image:
    base = Image.new("RGB", (1, STORY_HEIGHT))
    top = (12, 9, 28)
    mid = (30, 21, 60)
    bot = (9, 7, 20)
    pixels: list[tuple[int, int, int]] = []
    half = STORY_HEIGHT // 2
    for y in range(STORY_HEIGHT):
        if y < half:
            ratio = y / max(1, half)
            c0, c1 = top, mid
        else:
            ratio = (y - half) / max(1, STORY_HEIGHT - half)
            c0, c1 = mid, bot
        r = int(c0[0] + (c1[0] - c0[0]) * ratio)
        g = int(c0[1] + (c1[1] - c0[1]) * ratio)
        b = int(c0[2] + (c1[2] - c0[2]) * ratio)
        pixels.append((r, g, b))
    base.putdata(pixels)
    return base.resize((STORY_WIDTH, STORY_HEIGHT), Image.Resampling.BILINEAR)


def _rounded_mask(width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    return mask


def render_card_of_day_story(
    *,
    card_name: str,
    interpretation: str | None = None,
    card_file: str | None = None,
    lang: str = "en",
    execution_date: str | None = None,
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
    seal_code: str | None = None,
) -> bytes:
    """Render a vertical 1080x1920 PNG Card of the Day story graphic."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    canvas = _draw_gradient_background().convert("RGBA")

    # Warm gold glow behind central card area
    glow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((150, 260, 930, 1080), fill=(196, 152, 68, 82))
    gdraw.ellipse((270, 380, 810, 960), fill=(240, 206, 128, 64))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=65))
    canvas = Image.alpha_composite(canvas, glow)

    draw = ImageDraw.Draw(canvas)

    # Deterministic starfield outside text & card focus zone
    rng = random.Random(f"{card_name}:{execution_date or ''}")
    for _ in range(70):
        sx = rng.randint(70, STORY_WIDTH - 70)
        sy = rng.randint(70, STORY_HEIGHT - 70)
        if 220 <= sx <= 860 and 230 <= sy <= 1520:
            continue
        rad = rng.choice((1, 1, 2, 2, 3))
        alpha = rng.randint(85, 195)
        color = (236, 212, 150, alpha) if rng.random() < 0.65 else (235, 232, 250, alpha)
        draw.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=color)

    # Double celestial border with corner diamonds
    draw.rounded_rectangle(
        (36, 36, STORY_WIDTH - 37, STORY_HEIGHT - 37),
        radius=36,
        outline=(122, 96, 46, 175),
        width=2,
    )
    draw.rounded_rectangle(
        (52, 52, STORY_WIDTH - 53, STORY_HEIGHT - 53),
        radius=28,
        outline=(212, 174, 92, 225),
        width=3,
    )
    for cx, cy in (
        (52, 52),
        (STORY_WIDTH - 53, 52),
        (52, STORY_HEIGHT - 53),
        (STORY_WIDTH - 53, STORY_HEIGHT - 53),
    ):
        draw.polygon(
            [(cx, cy - 10), (cx + 10, cy), (cx, cy + 10), (cx - 10, cy)],
            fill=(228, 190, 106, 240),
        )

    # Top header
    kicker_font = _load_font(28, serif=False, bold=True)
    date_font = _load_font(24, serif=False, bold=False)
    kicker_text = "✦   КАРТА ДНЯ   ✦" if is_ru else "✦   CARD OF THE DAY   ✦"
    date_text = _format_story_date(execution_date, is_ru=is_ru)
    draw.text(
        (STORY_WIDTH // 2, 118), kicker_text, font=kicker_font, fill=(224, 188, 104), anchor="mm"
    )
    draw.text((STORY_WIDTH // 2, 166), date_text, font=date_font, fill=(176, 166, 208), anchor="mm")

    # Hero card container (540x810 preserves 2:3 Rider-Waite ratio)
    card_w, card_h = 540, 810
    card_x = (STORY_WIDTH - card_w) // 2
    card_y = 225

    shadow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle(
        (card_x + 4, card_y + 16, card_x + card_w + 4, card_y + card_h + 16),
        radius=30,
        fill=(0, 0, 0, 165),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    base_cards_dir = cards_dir if cards_dir is not None else CARDS_DIR
    asset_path = base_cards_dir / card_file if card_file else None
    card_surface: Image.Image | None = None
    if asset_path is not None and asset_path.exists() and asset_path.is_file():
        try:
            with Image.open(asset_path) as loaded:
                rgb_card = loaded.convert("RGB")
                if "(reversed)" in card_name.lower():
                    rgb_card = rgb_card.rotate(180)
                card_surface = ImageOps.fit(
                    rgb_card,
                    (card_w, card_h),
                    method=Image.Resampling.LANCZOS,
                ).convert("RGBA")
        except OSError:
            card_surface = None

    if card_surface is None:
        card_surface = Image.new("RGBA", (card_w, card_h), (28, 21, 56, 255))
        pdraw = ImageDraw.Draw(card_surface)
        pdraw.rounded_rectangle(
            (24, 24, card_w - 25, card_h - 25), radius=20, outline=(204, 166, 86, 220), width=3
        )
        emblem_font = _load_font(84, serif=True, bold=True)
        pdraw.text(
            (card_w // 2, card_h // 2), "✦", font=emblem_font, fill=(224, 188, 104), anchor="mm"
        )

    mask = _rounded_mask(card_w, card_h, radius=28)
    canvas.paste(card_surface, (card_x, card_y), mask)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=28,
        outline=(226, 190, 108, 255),
        width=4,
    )

    # Card title (auto-scaled serif)
    title_size = 54
    title_font = _load_font(title_size, serif=True, bold=True)
    while title_size > 32 and draw.textlength(card_name, font=title_font) > 900:
        title_size -= 4
        title_font = _load_font(title_size, serif=True, bold=True)
    draw.text(
        (STORY_WIDTH // 2, 1110), card_name, font=title_font, fill=(248, 236, 204), anchor="mm"
    )

    # Small ornamental divider below title
    draw.line((340, 1168, STORY_WIDTH - 340, 1168), fill=(182, 148, 76, 185), width=2)
    draw.ellipse((534, 1162, 546, 1174), fill=(224, 188, 104, 240))

    # Daily phrase block
    phrase = extract_daily_phrase(interpretation, lang=lang)
    quoted = f"«{phrase}»" if is_ru else f'"{phrase}"'
    phrase_font = _load_font(34, serif=False, bold=False)
    wrapped = _wrap_text(draw, quoted, phrase_font, max_width=860, max_lines=4)
    line_height = 50
    block_top = 1230 + max(0, (4 - len(wrapped)) * line_height) // 4
    for idx, line in enumerate(wrapped):
        draw.text(
            (STORY_WIDTH // 2, block_top + idx * line_height),
            line,
            font=phrase_font,
            fill=(232, 228, 245),
            anchor="mm",
        )

    # Footer watermark & CTA
    draw.line((220, 1620, STORY_WIDTH - 220, 1620), fill=(140, 112, 56, 150), width=2)
    cta_font = _load_font(30, serif=False, bold=True)
    watermark_font = _load_font(26, serif=False, bold=False)
    seal_font = _load_font(22, serif=False, bold=False)
    clean_username = bot_username.strip().lstrip("@") or "tarotnanovmbot"
    cta_text = "Вытяни свою карту дня" if is_ru else "Draw your Card of the Day"
    draw.text((STORY_WIDTH // 2, 1676), cta_text, font=cta_font, fill=(228, 192, 110), anchor="mm")
    draw.text(
        (STORY_WIDTH // 2, 1730),
        f"@{clean_username}  ·  Destiny Oracle",
        font=watermark_font,
        fill=(182, 174, 212),
        anchor="mm",
    )
    clean_seal = (seal_code or "").strip()[:12].upper()
    if clean_seal:
        seal_label = f"✦ Код дня: #{clean_seal} ✦" if is_ru else f"✦ Deck Seal: #{clean_seal} ✦"
        draw.text(
            (STORY_WIDTH // 2, 1782),
            seal_label,
            font=seal_font,
            fill=(164, 146, 108),
            anchor="mm",
        )

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()


async def build_card_of_day_story_async(
    *,
    card_name: str,
    interpretation: str | None = None,
    card_file: str | None = None,
    lang: str = "en",
    execution_date: str | None = None,
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
    seal_code: str | None = None,
) -> bytes:
    """Offload CPU-bound Pillow story rendering to a worker thread."""
    return await asyncio.to_thread(
        render_card_of_day_story,
        card_name=card_name,
        interpretation=interpretation,
        card_file=card_file,
        lang=lang,
        execution_date=execution_date,
        bot_username=bot_username,
        cards_dir=cards_dir,
        seal_code=seal_code,
    )


def render_arcana_2027_story(
    *,
    card_name: str,
    teaser: str | None = None,
    card_file: str | None = None,
    dob_mmdd: str = "",
    seal_code: str | None = None,
    lang: str = "ru",
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
) -> bytes:
    """Render a vertical 1080x1920 PNG poster for personal 'My 2027 Arcana' teaser."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    canvas = _draw_gradient_background().convert("RGBA")

    glow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((150, 260, 930, 1080), fill=(196, 152, 68, 86))
    gdraw.ellipse((270, 380, 810, 960), fill=(244, 212, 134, 68))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=65))
    canvas = Image.alpha_composite(canvas, glow)

    draw = ImageDraw.Draw(canvas)
    rng = random.Random(f"2027:{card_name}:{dob_mmdd}")
    for _ in range(70):
        sx = rng.randint(70, STORY_WIDTH - 70)
        sy = rng.randint(70, STORY_HEIGHT - 70)
        if 220 <= sx <= 860 and 230 <= sy <= 1520:
            continue
        rad = rng.choice((1, 1, 2, 2, 3))
        alpha = rng.randint(85, 195)
        color = (236, 212, 150, alpha) if rng.random() < 0.65 else (235, 232, 250, alpha)
        draw.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=color)

    draw.rounded_rectangle(
        (36, 36, STORY_WIDTH - 37, STORY_HEIGHT - 37),
        radius=36,
        outline=(122, 96, 46, 175),
        width=2,
    )
    draw.rounded_rectangle(
        (52, 52, STORY_WIDTH - 53, STORY_HEIGHT - 53),
        radius=28,
        outline=(212, 174, 92, 225),
        width=3,
    )
    for cx, cy in (
        (52, 52),
        (STORY_WIDTH - 53, 52),
        (52, STORY_HEIGHT - 53),
        (STORY_WIDTH - 53, STORY_HEIGHT - 53),
    ):
        draw.polygon(
            [(cx, cy - 10), (cx + 10, cy), (cx, cy + 10), (cx - 10, cy)],
            fill=(228, 190, 106, 240),
        )

    kicker_font = _load_font(28, serif=False, bold=True)
    sub_font = _load_font(24, serif=False, bold=False)
    kicker_text = "✦   МОЙ АРКАН 2027   ✦" if is_ru else "✦   MY 2027 ARCANA   ✦"
    clean_dob = dob_mmdd.strip()
    sub_text = f"{clean_dob}  ·  2027" if clean_dob else "2027"
    draw.text(
        (STORY_WIDTH // 2, 118), kicker_text, font=kicker_font, fill=(224, 188, 104), anchor="mm"
    )
    draw.text((STORY_WIDTH // 2, 166), sub_text, font=sub_font, fill=(176, 166, 208), anchor="mm")

    card_w, card_h = 540, 810
    card_x = (STORY_WIDTH - card_w) // 2
    card_y = 225

    shadow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle(
        (card_x + 4, card_y + 16, card_x + card_w + 4, card_y + card_h + 16),
        radius=30,
        fill=(0, 0, 0, 165),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    base_cards_dir = cards_dir if cards_dir is not None else CARDS_DIR
    asset_path = base_cards_dir / card_file if card_file else None
    card_surface: Image.Image | None = None
    if asset_path is not None and asset_path.exists() and asset_path.is_file():
        try:
            with Image.open(asset_path) as loaded:
                card_surface = ImageOps.fit(
                    loaded.convert("RGB"),
                    (card_w, card_h),
                    method=Image.Resampling.LANCZOS,
                ).convert("RGBA")
        except OSError:
            card_surface = None

    if card_surface is None:
        card_surface = Image.new("RGBA", (card_w, card_h), (28, 21, 56, 255))
        pdraw = ImageDraw.Draw(card_surface)
        pdraw.rounded_rectangle(
            (24, 24, card_w - 25, card_h - 25), radius=20, outline=(204, 166, 86, 220), width=3
        )
        emblem_font = _load_font(84, serif=True, bold=True)
        pdraw.text(
            (card_w // 2, card_h // 2), "✦", font=emblem_font, fill=(224, 188, 104), anchor="mm"
        )

    mask = _rounded_mask(card_w, card_h, radius=28)
    canvas.paste(card_surface, (card_x, card_y), mask)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=28,
        outline=(226, 190, 108, 255),
        width=4,
    )

    title_size = 54
    title_font = _load_font(title_size, serif=True, bold=True)
    while title_size > 32 and draw.textlength(card_name, font=title_font) > 900:
        title_size -= 4
        title_font = _load_font(title_size, serif=True, bold=True)
    draw.text(
        (STORY_WIDTH // 2, 1110), card_name, font=title_font, fill=(248, 236, 204), anchor="mm"
    )

    draw.line((340, 1168, STORY_WIDTH - 340, 1168), fill=(182, 148, 76, 185), width=2)
    draw.ellipse((534, 1162, 546, 1174), fill=(224, 188, 104, 240))

    phrase = extract_daily_phrase(teaser, lang=lang)
    quoted = f"«{phrase}»" if is_ru else f'"{phrase}"'
    phrase_font = _load_font(34, serif=False, bold=False)
    wrapped = _wrap_text(draw, quoted, phrase_font, max_width=860, max_lines=4)
    line_height = 50
    block_top = 1230 + max(0, (4 - len(wrapped)) * line_height) // 4
    for idx, line in enumerate(wrapped):
        draw.text(
            (STORY_WIDTH // 2, block_top + idx * line_height),
            line,
            font=phrase_font,
            fill=(232, 228, 245),
            anchor="mm",
        )

    draw.line((220, 1620, STORY_WIDTH - 220, 1620), fill=(140, 112, 56, 150), width=2)
    cta_font = _load_font(30, serif=False, bold=True)
    watermark_font = _load_font(26, serif=False, bold=False)
    seal_font = _load_font(22, serif=False, bold=False)
    clean_username = bot_username.strip().lstrip("@") or "tarotnanovmbot"
    cta_text = "Узнай свой Аркан 2027" if is_ru else "Reveal your 2027 Arcana"
    draw.text((STORY_WIDTH // 2, 1676), cta_text, font=cta_font, fill=(228, 192, 110), anchor="mm")
    draw.text(
        (STORY_WIDTH // 2, 1730),
        f"@{clean_username}  ·  Destiny Oracle",
        font=watermark_font,
        fill=(182, 174, 212),
        anchor="mm",
    )
    clean_seal = (seal_code or "").strip()[:12].upper()
    if clean_seal:
        draw.text(
            (STORY_WIDTH // 2, 1782),
            f"SHA-256  ·  #{clean_seal}",
            font=seal_font,
            fill=(164, 146, 108),
            anchor="mm",
        )

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()


async def build_arcana_2027_story_async(
    *,
    card_name: str,
    teaser: str | None = None,
    card_file: str | None = None,
    dob_mmdd: str = "",
    seal_code: str | None = None,
    lang: str = "ru",
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
) -> bytes:
    """Offload CPU-bound 2027 Arcana poster rendering to a worker thread."""
    return await asyncio.to_thread(
        render_arcana_2027_story,
        card_name=card_name,
        teaser=teaser,
        card_file=card_file,
        dob_mmdd=dob_mmdd,
        seal_code=seal_code,
        lang=lang,
        bot_username=bot_username,
        cards_dir=cards_dir,
    )


def render_weekly_wrapped_story(
    *,
    archetype_name: str,
    summary: str | None = None,
    card_count: int = 7,
    card_file: str | None = None,
    week_label: str = "",
    lang: str = "ru",
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
) -> bytes:
    """Render a vertical 1080x1920 PNG poster for '7-Day Tarot Wrapped'."""
    is_ru = (lang or "").strip().lower().startswith("ru")
    canvas = _draw_gradient_background().convert("RGBA")

    glow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((140, 260, 940, 1080), fill=(120, 148, 224, 78))
    gdraw.ellipse((280, 380, 800, 960), fill=(230, 194, 118, 66))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=65))
    canvas = Image.alpha_composite(canvas, glow)

    draw = ImageDraw.Draw(canvas)
    rng = random.Random(f"weekly:{archetype_name}:{week_label}")
    for _ in range(70):
        sx = rng.randint(70, STORY_WIDTH - 70)
        sy = rng.randint(70, STORY_HEIGHT - 70)
        if 220 <= sx <= 860 and 230 <= sy <= 1520:
            continue
        rad = rng.choice((1, 1, 2, 2, 3))
        alpha = rng.randint(85, 195)
        color = (236, 212, 150, alpha) if rng.random() < 0.65 else (235, 232, 250, alpha)
        draw.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=color)

    draw.rounded_rectangle(
        (36, 36, STORY_WIDTH - 37, STORY_HEIGHT - 37),
        radius=36,
        outline=(122, 96, 46, 175),
        width=2,
    )
    draw.rounded_rectangle(
        (52, 52, STORY_WIDTH - 53, STORY_HEIGHT - 53),
        radius=28,
        outline=(212, 174, 92, 225),
        width=3,
    )
    for cx, cy in (
        (52, 52),
        (STORY_WIDTH - 53, 52),
        (52, STORY_HEIGHT - 53),
        (STORY_WIDTH - 53, STORY_HEIGHT - 53),
    ):
        draw.polygon(
            [(cx, cy - 10), (cx + 10, cy), (cx, cy + 10), (cx - 10, cy)],
            fill=(228, 190, 106, 240),
        )

    kicker_font = _load_font(28, serif=False, bold=True)
    sub_font = _load_font(24, serif=False, bold=False)
    kicker_text = "✦   МОЯ НЕДЕЛЯ В ТАРО   ✦" if is_ru else "✦   MY TAROT WRAPPED   ✦"
    clean_week = week_label.strip() or datetime.date.today().isoformat()
    cards_label = f"{card_count} карт" if is_ru else f"{card_count} cards"
    sub_text = f"{clean_week}  ·  {cards_label}"
    draw.text(
        (STORY_WIDTH // 2, 118), kicker_text, font=kicker_font, fill=(224, 188, 104), anchor="mm"
    )
    draw.text((STORY_WIDTH // 2, 166), sub_text, font=sub_font, fill=(176, 166, 208), anchor="mm")

    card_w, card_h = 540, 810
    card_x = (STORY_WIDTH - card_w) // 2
    card_y = 225

    shadow = Image.new("RGBA", (STORY_WIDTH, STORY_HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle(
        (card_x + 4, card_y + 16, card_x + card_w + 4, card_y + card_h + 16),
        radius=30,
        fill=(0, 0, 0, 165),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    base_cards_dir = cards_dir if cards_dir is not None else CARDS_DIR
    asset_path = base_cards_dir / card_file if card_file else None
    card_surface: Image.Image | None = None
    if asset_path is not None and asset_path.exists() and asset_path.is_file():
        try:
            with Image.open(asset_path) as loaded:
                card_surface = ImageOps.fit(
                    loaded.convert("RGB"),
                    (card_w, card_h),
                    method=Image.Resampling.LANCZOS,
                ).convert("RGBA")
        except OSError:
            card_surface = None

    if card_surface is None:
        card_surface = Image.new("RGBA", (card_w, card_h), (28, 21, 56, 255))
        pdraw = ImageDraw.Draw(card_surface)
        pdraw.rounded_rectangle(
            (24, 24, card_w - 25, card_h - 25), radius=20, outline=(204, 166, 86, 220), width=3
        )
        emblem_font = _load_font(84, serif=True, bold=True)
        pdraw.text(
            (card_w // 2, card_h // 2), "✦", font=emblem_font, fill=(224, 188, 104), anchor="mm"
        )

    mask = _rounded_mask(card_w, card_h, radius=28)
    canvas.paste(card_surface, (card_x, card_y), mask)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=28,
        outline=(226, 190, 108, 255),
        width=4,
    )

    title_size = 54
    title_font = _load_font(title_size, serif=True, bold=True)
    while title_size > 32 and draw.textlength(archetype_name, font=title_font) > 900:
        title_size -= 4
        title_font = _load_font(title_size, serif=True, bold=True)
    draw.text(
        (STORY_WIDTH // 2, 1110),
        archetype_name,
        font=title_font,
        fill=(248, 236, 204),
        anchor="mm",
    )

    draw.line((340, 1168, STORY_WIDTH - 340, 1168), fill=(182, 148, 76, 185), width=2)
    draw.ellipse((534, 1162, 546, 1174), fill=(224, 188, 104, 240))

    phrase = extract_daily_phrase(summary, lang=lang)
    quoted = f"«{phrase}»" if is_ru else f'"{phrase}"'
    phrase_font = _load_font(34, serif=False, bold=False)
    wrapped = _wrap_text(draw, quoted, phrase_font, max_width=860, max_lines=4)
    line_height = 50
    block_top = 1230 + max(0, (4 - len(wrapped)) * line_height) // 4
    for idx, line in enumerate(wrapped):
        draw.text(
            (STORY_WIDTH // 2, block_top + idx * line_height),
            line,
            font=phrase_font,
            fill=(232, 228, 245),
            anchor="mm",
        )

    draw.line((220, 1620, STORY_WIDTH - 220, 1620), fill=(140, 112, 56, 150), width=2)
    cta_font = _load_font(30, serif=False, bold=True)
    watermark_font = _load_font(26, serif=False, bold=False)
    clean_username = bot_username.strip().lstrip("@") or "tarotnanovmbot"
    cta_text = "Собери свой итог недели" if is_ru else "Unlock your 7-Day Tarot Wrapped"
    draw.text((STORY_WIDTH // 2, 1676), cta_text, font=cta_font, fill=(228, 192, 110), anchor="mm")
    draw.text(
        (STORY_WIDTH // 2, 1734),
        f"@{clean_username}  ·  Destiny Oracle",
        font=watermark_font,
        fill=(182, 174, 212),
        anchor="mm",
    )

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()


async def build_weekly_wrapped_story_async(
    *,
    archetype_name: str,
    summary: str | None = None,
    card_count: int = 7,
    card_file: str | None = None,
    week_label: str = "",
    lang: str = "ru",
    bot_username: str = "tarotnanovmbot",
    cards_dir: Path | None = None,
) -> bytes:
    """Offload CPU-bound 7-Day Weekly Wrapped poster rendering to a worker thread."""
    return await asyncio.to_thread(
        render_weekly_wrapped_story,
        archetype_name=archetype_name,
        summary=summary,
        card_count=card_count,
        card_file=card_file,
        week_label=week_label,
        lang=lang,
        bot_username=bot_username,
        cards_dir=cards_dir,
    )
