"""Branded visual design generator.

Produces ready-to-post PNGs (quote cards, announcements, carousel slides,
stories, stat cards) from a short brief and a brand kit.  Pure Pillow, so it
runs anywhere and is fully testable.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import Settings
from .models import Engagement, slugify

SIZES = {
    "square": (1080, 1080),
    "portrait": (1080, 1350),
    "story": (1080, 1920),
    "landscape": (1200, 628),
}

FONT_DIRS = [
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/liberation",
    "/System/Library/Fonts",
    "/Library/Fonts",
]
BOLD_NAMES = ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "Arial.ttf"]
REGULAR_NAMES = ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"]


def hex_rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    value = (value or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    try:
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:
        return fallback


def _font_path(bold: bool) -> str | None:
    names = BOLD_NAMES if bold else REGULAR_NAMES
    for directory in FONT_DIRS:
        for name in names:
            candidate = Path(directory) / name
            if candidate.exists():
                return str(candidate)
    return None


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _font_path(bold)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text or " ", font=font)
    return box[2] - box[0], box[3] - box[1]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if _text_size(draw, trial, font)[0] <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _fit(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_height: int,
    *,
    bold: bool = True,
    max_size: int = 150,
    min_size: int = 28,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, list[str], int]:
    size = max_size
    while size > min_size:
        font = _font(size, bold)
        lines = _wrap(draw, text, font, max_width)
        line_h = int(size * 1.18)
        if lines and len(lines) * line_h <= max_height and all(
            _text_size(draw, line, font)[0] <= max_width for line in lines
        ):
            return font, lines, line_h
        size -= 4
    font = _font(min_size, bold)
    return font, _wrap(draw, text, font, max_width), int(min_size * 1.18)


def _layout_block(
    draw: ImageDraw.ImageDraw,
    headline: str,
    subtext: str,
    width: int,
    height: int,
    *,
    max_size: int = 104,
    min_size: int = 36,
    sub_max: int = 42,
    sub_min: int = 22,
    gap: int = 24,
) -> tuple[Any, list[str], int, Any, list[str], int]:
    """Fit headline + subtext into ``height``, shrinking the headline first.

    Keeps the text block clear of a CTA pill drawn at a fixed position.
    """
    head_max = max_size
    while True:
        font, lines, line_h = _fit(
            draw, headline, width, height, max_size=head_max, min_size=min_size
        )
        head_h = len(lines) * line_h
        sub_font = sub_lines = None
        sub_lh = 0
        if subtext:
            remaining = max(height - head_h - gap, int(sub_min * 1.18))
            sub_font, sub_lines, sub_lh = _fit(
                draw, subtext, width, remaining, bold=False, max_size=sub_max, min_size=sub_min
            )
        total = head_h + (gap + len(sub_lines) * sub_lh if sub_lines else 0)
        if total <= height or head_max <= min_size:
            return font, lines, line_h, sub_font, sub_lines, sub_lh
        head_max -= 6


def _cta_box(
    draw: ImageDraw.ImageDraw,
    cta: str,
    w: int,
    h: int,
    margin: int,
    scale: float,
    *,
    pad_x: int = 34,
    pad_y: int = 20,
    reserve: int = 0,
) -> tuple[list[int], Any, str, int, int] | None:
    if not cta:
        return None
    font = _font(int(34 * scale), True)
    tw, th = _text_size(draw, cta, font)
    bottom = h - margin - reserve
    return [margin, bottom - th - pad_y * 2, margin + tw + pad_x * 2, bottom], font, cta, pad_x, pad_y


def _draw_cta(draw: ImageDraw.ImageDraw, spec: tuple | None, accent: tuple[int, int, int]) -> None:
    if not spec:
        return
    box, font, text, pad_x, pad_y = spec
    draw.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, fill=(*accent, 255))
    draw.text((box[0] + pad_x, box[1] + pad_y - 4), text, font=font, fill=(20, 20, 30))


def _gradient(size: tuple[int, int], c1: tuple[int, int, int], c2: tuple[int, int, int], angle: float = 115.0) -> Image.Image:
    """Linear gradient rendered by drawing perpendicular bands."""
    w, h = size
    base = Image.new("RGB", size, c1)
    draw = ImageDraw.Draw(base)
    rad = math.radians(angle)
    length = abs(w * math.cos(rad)) + abs(h * math.sin(rad))
    steps = max(2, int(length))
    for i in range(steps + 1):
        t = i / steps
        color = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))
        # A line perpendicular to the gradient direction, long enough to cover.
        cx, cy = w / 2, h / 2
        offset = (t - 0.5) * length
        dx, dy = math.cos(rad), math.sin(rad)
        px, py = cx + dx * offset, cy + dy * offset
        span = length
        draw.line([(px - dy * span, py + dx * span), (px + dy * span, py - dx * span)], fill=color, width=2)
    return base


def _glow(size: tuple[int, int], center: tuple[int, int], radius: int, color: tuple[int, int, int], alpha: int = 90) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse(
        [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
        fill=(*color, alpha),
    )
    return layer.filter(ImageFilter.GaussianBlur(radius // 3))


def _grain(image: Image.Image, strength: int = 10) -> Image.Image:
    rng = random.Random(7)
    w, h = image.size
    noise = Image.new("L", (w // 3, h // 3))
    noise.putdata([128 + rng.randint(-strength, strength) for _ in range(noise.width * noise.height)])
    noise = noise.resize((w, h), Image.BILINEAR)
    overlay = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(image, overlay, 0.045)


@dataclass
class BrandKit:
    primary: str = "#6C5CE7"
    secondary: str = "#00D2FF"
    accent: str = "#FFE66D"
    text: str = "#FFFFFF"
    muted: str = "#E6E6F0"
    handle: str = ""
    logo_path: str = ""
    font_scale: float = 1.0
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_engagement(cls, engagement: Engagement | None) -> "BrandKit":
        if engagement is None:
            return cls()
        brand = engagement.brand or {}
        return cls(
            primary=brand.get("primary", "#6C5CE7"),
            secondary=brand.get("secondary", "#00D2FF"),
            accent=brand.get("accent", "#FFE66D"),
            text=brand.get("text", "#FFFFFF"),
            muted=brand.get("muted", "#E6E6F0"),
            handle=brand.get("handle", "") or engagement.company,
            logo_path=brand.get("logo_path", ""),
            font_scale=float(brand.get("font_scale", 1.0) or 1.0),
        )


def _display_handle(value: str) -> str:
    text = (value or "").strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.rstrip("/")


def _paste_logo(canvas: Image.Image, logo_path: str, xy: tuple[int, int], max_w: int = 150) -> None:
    if not logo_path or not Path(logo_path).exists():
        return
    try:
        logo = Image.open(logo_path).convert("RGBA")
        ratio = max_w / logo.width
        logo = logo.resize((max_w, max(1, int(logo.height * ratio))), Image.LANCZOS)
        canvas.alpha_composite(logo, xy)
    except Exception:
        pass


def render_design(
    headline: str,
    subtext: str = "",
    *,
    template: str = "announcement",
    size: str = "square",
    brand: BrandKit | None = None,
    eyebrow: str = "",
    cta: str = "",
    slide: tuple[int, int] | None = None,
) -> Image.Image:
    brand = brand or BrandKit()
    w, h = SIZES.get(size, SIZES["square"])
    c1 = hex_rgb(brand.primary, (108, 92, 231))
    c2 = hex_rgb(brand.secondary, (0, 210, 255))
    accent = hex_rgb(brand.accent, (255, 230, 109))
    text_color = hex_rgb(brand.text, (255, 255, 255))
    muted = hex_rgb(brand.muted, (230, 230, 240))

    canvas = _gradient((w, h), c1, c2, angle=120).convert("RGBA")
    canvas.alpha_composite(_glow((w, h), (int(w * 0.85), int(h * 0.15)), int(w * 0.5), accent, 70))
    canvas.alpha_composite(_glow((w, h), (int(w * 0.1), int(h * 0.9)), int(w * 0.55), (255, 255, 255), 35))

    draw = ImageDraw.Draw(canvas)
    margin = int(w * 0.09)
    scale = brand.font_scale or 1.0

    # Decorative ring / dot motif.
    ring_r = int(w * 0.22)
    draw.ellipse(
        [w - margin - ring_r, h - margin - ring_r, w - margin + ring_r // 3, h - margin + ring_r // 3],
        outline=(*accent, 90), width=3,
    )
    for i in range(3):
        cx = margin + 10 + i * 22
        cy = h - margin - 10
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(*accent, 150))

    _paste_logo(canvas, brand.logo_path, (margin, margin), max_w=int(w * 0.13))

    if template == "story":
        top = int(h * 0.24)
        cta_spec = _cta_box(draw, cta, w, h, margin, scale, pad_x=34, pad_y=20)
        bottom_limit = cta_spec[0][1] - 28 if cta_spec else h - margin - 40
        if eyebrow:
            f = _font(int(30 * scale), True)
            draw.text((margin, top - 70), eyebrow.upper(), font=f, fill=accent)
        font, lines, line_h, f2, lines2, lh2 = _layout_block(
            draw, headline, subtext, w - margin * 2, max(bottom_limit - top, 160),
            max_size=int(110 * scale), sub_max=int(44 * scale), sub_min=24,
        )
        y = top
        for line in lines:
            draw.text((margin, y), line, font=font, fill=text_color)
            y += line_h
        if lines2:
            y += 24
            for line in lines2:
                draw.text((margin, y), line, font=f2, fill=muted)
                y += lh2
        _draw_cta(draw, cta_spec, accent)
    elif template == "quote":
        draw.text((margin - 10, int(h * 0.16)), "“", font=_font(int(220 * scale), True), fill=(*accent, 160))
        font, lines, line_h = _fit(draw, headline, w - margin * 2, int(h * 0.5), max_size=int(92 * scale))
        total = len(lines) * line_h
        y = (h - total) // 2 + int(h * 0.02)
        for line in lines:
            draw.text((margin, y), line, font=font, fill=text_color)
            y += line_h
        if subtext:
            f2 = _font(int(36 * scale), False)
            tw, _ = _text_size(draw, subtext, f2)
            draw.text((margin, y + 30), subtext, font=f2, fill=muted)
        draw.rectangle([margin, y + 90, margin + 90, y + 98], fill=(*accent, 255))
    elif template == "carousel":
        top = int(h * 0.28)
        cta_spec = _cta_box(draw, cta, w, h, margin, scale, pad_x=34, pad_y=20, reserve=92)
        bottom_limit = cta_spec[0][1] - 28 if cta_spec else h - margin - 92
        if eyebrow:
            f = _font(int(30 * scale), True)
            draw.text((margin, top - 70), eyebrow.upper(), font=f, fill=accent)
        if slide:
            idx, total = slide
            f = _font(int(34 * scale), True)
            draw.text((margin, margin), f"{idx:02d}", font=f, fill=accent)
            draw.text((margin + 70, margin + 4), f"/ {total:02d}", font=_font(int(24 * scale), False), fill=muted)
        font, lines, line_h, f2, lines2, lh2 = _layout_block(
            draw, headline, subtext, w - margin * 2, max(bottom_limit - top, 200),
            max_size=int(104 * scale), sub_max=int(42 * scale), sub_min=22,
        )
        y = top
        for line in lines:
            draw.text((margin, y), line, font=font, fill=text_color)
            y += line_h
        if lines2:
            y += 26
            for line in lines2:
                draw.text((margin, y), line, font=f2, fill=muted)
                y += lh2
        _draw_cta(draw, cta_spec, accent)
        if slide:
            idx, total = slide
            bar_y = h - margin - 62  # sits above the handle/dot footer row
            draw.rounded_rectangle([margin, bar_y - 8, w - margin, bar_y], radius=4, fill=(255, 255, 255, 60))
            draw.rounded_rectangle(
                [margin, bar_y - 8, margin + int((w - margin * 2) * idx / max(total, 1)), bar_y],
                radius=4, fill=(*accent, 255),
            )
    elif template == "stat":
        font, lines, line_h = _fit(draw, headline, w - margin * 2, int(h * 0.4), max_size=int(240 * scale))
        total = len(lines) * line_h
        y = (h - total) // 2 - int(h * 0.04)
        for line in lines:
            draw.text((margin, y), line, font=font, fill=accent)
            y += line_h
        if subtext:
            f2, lines2, lh2 = _fit(draw, subtext, w - margin * 2, int(h * 0.2), max_size=int(46 * scale), min_size=24)
            y += 10
            for line in lines2:
                draw.text((margin, y), line, font=f2, fill=text_color)
                y += lh2
    else:  # announcement
        y = int(h * 0.22)
        cta_spec = _cta_box(draw, cta, w, h, margin, scale, pad_x=36, pad_y=20)
        bottom_limit = cta_spec[0][1] - 28 if cta_spec else h - margin - 20
        if eyebrow:
            draw.text((margin, y - 56), eyebrow.upper(), font=_font(int(28 * scale), True), fill=accent)
        font, lines, line_h, f2, lines2, lh2 = _layout_block(
            draw, headline, subtext, w - margin * 2, max(bottom_limit - y, 200),
            max_size=int(112 * scale), sub_max=int(42 * scale), sub_min=22,
        )
        for line in lines:
            draw.text((margin, y), line, font=font, fill=text_color)
            y += line_h
        if lines2:
            y += 22
            for line in lines2:
                draw.text((margin, y), line, font=f2, fill=muted)
                y += lh2
        _draw_cta(draw, cta_spec, accent)

    if brand.handle:
        handle = _display_handle(brand.handle)
        size = int(28 * scale)
        f = _font(size, False)
        tw, _ = _text_size(draw, handle, f)
        while tw > w - 2 * margin and size > 16:
            size -= 2
            f = _font(size, False)
            tw, _ = _text_size(draw, handle, f)
        draw.text((w - margin - tw, h - margin - 34), handle, font=f, fill=(*muted, 220))

    return _grain(canvas.convert("RGB"))


def save_design(
    settings: Settings,
    *,
    headline: str,
    subtext: str = "",
    template: str = "announcement",
    size: str = "square",
    brand: BrandKit | None = None,
    eyebrow: str = "",
    cta: str = "",
    slide: tuple[int, int] | None = None,
) -> dict[str, Any]:
    settings.ensure_dirs()
    image = render_design(
        headline, subtext, template=template, size=size,
        brand=brand, eyebrow=eyebrow, cta=cta, slide=slide,
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"{slugify(headline, 40)}-{template}-{stamp}.png"
    path = settings.designs_dir / name
    image.save(path, "PNG", optimize=True)
    meta = {
        "filename": name,
        "path": str(path),
        "url": f"/media/designs/{name}",
        "width": image.width,
        "height": image.height,
        "template": template,
        "size": size,
        "headline": headline,
    }
    (settings.designs_dir / f"{name}.json").write_text(__import__("json").dumps(meta))
    return meta
