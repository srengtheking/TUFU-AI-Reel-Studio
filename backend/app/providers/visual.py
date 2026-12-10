"""Local procedural visual templates (Pillow). These are designed backgrounds, NOT AI-generated imagery."""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

TEMPLATES = ["aurora", "sunset", "ocean", "midnight", "forest", "brand"]

PALETTES: dict[str, list[str]] = {
    "aurora": ["#0F172A", "#1E3A8A", "#10B981", "#A5B4FC"],
    "sunset": ["#2A0845", "#C02425", "#F0CB35", "#FF7E5F"],
    "ocean": ["#03045E", "#0077B6", "#00B4D8", "#CAF0F8"],
    "midnight": ["#020617", "#111827", "#4338CA", "#818CF8"],
    "forest": ["#052E16", "#166534", "#65A30D", "#FDE68A"],
}

TEMPLATE_INFO = {
    "aurora": "Deep blue to green gradient with soft light",
    "sunset": "Warm purple-red-gold gradient",
    "ocean": "Blue ocean gradient",
    "midnight": "Dark indigo, high caption contrast",
    "forest": "Green gradient",
    "brand": "Uses your brand primary/accent colours",
}


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _mix(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def render_template(
    name: str,
    size: tuple[int, int],
    out: Path,
    seed: int = 0,
    brand: tuple[str, str] = ("#14283F", "#A5B4FC"),
) -> Path:
    """Render a background slightly larger than ``size`` (room for pan/zoom)."""
    w, h = int(size[0] * 1.2), int(size[1] * 1.2)
    if name == "brand":
        p, a = brand
        palette = [p, p, a, a]
    else:
        palette = PALETTES.get(name, PALETTES["midnight"])
    cols = [_rgb(c) for c in palette]
    # vertical gradient through the first three colours (computed at low res, then upscaled smoothly)
    sw, sh = max(8, w // 8), max(8, h // 8)
    small = Image.new("RGB", (sw, sh))
    px = small.load()
    for y in range(sh):
        t = y / (sh - 1)
        c = (
            _mix(cols[0], cols[1], t * 2)
            if t < 0.5
            else _mix(cols[1], cols[2], (t - 0.5) * 2)
        )
        for x in range(sw):
            shade = 1 - 0.18 * abs(x / (sw - 1) - 0.5)
            px[x, y] = tuple(int(v * shade) for v in c)  # type: ignore[index]
    img = small.resize((w, h), Image.BICUBIC)
    # soft light blobs
    rnd = random.Random(seed * 7919 + len(name))
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(glow)
    for _ in range(5):
        r = int(min(w, h) * rnd.uniform(0.15, 0.35))
        cx, cy = int(w * rnd.uniform(0.1, 0.9)), int(h * rnd.uniform(0.1, 0.9))
        col = _mix(cols[3], (255, 255, 255), 0.1)
        d.ellipse(
            (cx - r, cy - r, cx + r, cy + r), fill=tuple(int(c * 0.55) for c in col)
        )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=min(w, h) // 10))
    img = Image.blend(img, Image.composite(glow, img, glow.convert("L")), 0.5)
    # subtle diagonal lines for texture
    d2 = ImageDraw.Draw(img)
    step = max(40, w // 14)
    for i in range(-h, w, step):
        d2.line(
            [(i, 0), (i + h * math.tan(0.35), h)],
            fill=_mix(cols[0], cols[3], 0.18),
            width=1,
        )
    img = img.filter(ImageFilter.GaussianBlur(radius=1))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=92)
    return out
