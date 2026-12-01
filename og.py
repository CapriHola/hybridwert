"""Vorschaukarten für soziale Netzwerke (Open Graph), 1200 x 627 Pixel.

Erzeugt beim täglichen Lauf je ein Bild für Startseite, Unterseiten und Notizen und liefert die
passenden <meta>-Angaben. Schriften kommen aus site/fonts (woff2) und werden einmal in TTF gewandelt.
"""
from __future__ import annotations

import html
import pathlib
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
FONTS = HERE / "site" / "fonts"
SITE_URL = "https://hybridwert.de"
W, H = 1200, 627
PAGE, INK, MUTED, ACCENT, RULE = "#fbfaf6", "#1f1e1b", "#87837a", "#2d6a4a", "#e6e1d6"
SOLAR, STORAGE = "#d4a200", "#1f7a3a"
_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
_ttf: dict[str, str] = {}


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    if name not in _ttf:
        from fontTools.ttLib import TTFont
        f = TTFont(str(FONTS / name))
        f.flavor = None
        out = pathlib.Path(tempfile.gettempdir()) / (name.replace(".woff2", ".ttf"))
        f.save(str(out))
        _ttf[name] = str(out)
    key = (name, size)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(_ttf[name], size)
    return _cache[key]


SERIF = "source-serif-4-latin-600-normal.woff2"
SERIF_R = "source-serif-4-latin-400-normal.woff2"
SANS = "source-sans-3-latin-400-normal.woff2"
SANS_B = "source-sans-3-latin-600-normal.woff2"


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: int, max_lines: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while d.textlength(lines[-1] + " …", font=font) > width and " " in lines[-1]:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] += " …"
    return lines


def _frame(kicker: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    im = Image.new("RGB", (W, H), PAGE)
    d = ImageDraw.Draw(im)
    x, y = 72, 64
    d.ellipse([x, y + 4, x + 26, y + 30], fill=SOLAR)                          # Sonne
    d.rounded_rectangle([x + 38, y, x + 74, y + 34], radius=6, outline=STORAGE, width=4)   # Speicher
    d.rectangle([x + 48, y + 13, x + 64, y + 27], fill=STORAGE)
    d.text((x + 92, y - 4), "Hybridwert", font=_font(SERIF, 38), fill=ACCENT)
    if kicker:
        d.text((x, 150), kicker.upper(), font=_font(SANS_B, 22), fill=MUTED)
    d.line([72, H - 92, W - 72, H - 92], fill=RULE, width=2)
    d.text((72, H - 72), "hybridwert.de", font=_font(SANS, 26), fill=MUTED)
    d.text((W - 72, H - 72), "Marktwert von Solar mit Speicher", font=_font(SANS, 26), fill=MUTED, anchor="ra")
    return im, d


def card_text(path: pathlib.Path, kicker: str, title: str, sub: str = "") -> None:
    im, d = _frame(kicker)
    for size in (62, 54, 48, 42):                     # so groß wie möglich, ohne den Titel zu kürzen
        f = _font(SERIF, size)
        lines = _wrap(d, title, f, W - 144, 99)
        if len(lines) <= 3:
            break
    lines = _wrap(d, title, f, W - 144, 3)
    y = 196
    for line in lines:
        d.text((72, y), line, font=f, fill=INK)
        y += int(f.size * 1.22)
    if sub:
        for line in _wrap(d, sub, _font(SANS, 30), W - 144, 2):
            d.text((72, y + 14), line, font=_font(SANS, 30), fill=MUTED)
            y += 40
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "PNG", optimize=True)


def card_number(path: pathlib.Path, value: str, unit: str, label: str, compare: list[tuple[str, str, str]]) -> None:
    im, d = _frame("Marktwert, täglich nachgerechnet")
    fv = _font(SERIF_R, 150)
    d.text((66, 178), value, font=fv, fill=ACCENT)
    wv = d.textlength(value, font=fv)
    d.text((66 + wv + 18, 268), unit, font=_font(SANS, 40), fill=MUTED)
    d.text((72, 362), label, font=_font(SANS, 30), fill=INK)
    y = 420
    for name, val, col in compare:
        d.rectangle([72, y + 9, 96, y + 21], fill=col)
        d.text((110, y), f"{name}  {val}", font=_font(SANS, 28), fill=INK)
        y += 40
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "PNG", optimize=True)


def meta(title: str, desc: str, url_path: str, image_path: str, kind: str = "website") -> str:
    e = html.escape
    url, img = SITE_URL + url_path, SITE_URL + image_path
    return "\n".join([
        f'<link rel="canonical" href="{e(url)}">',
        f'<meta property="og:type" content="{kind}">',
        '<meta property="og:site_name" content="Hybridwert">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(desc)}">',
        f'<meta property="og:url" content="{e(url)}">',
        f'<meta property="og:image" content="{e(img)}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="627">',
        '<meta property="og:locale" content="de_DE">',
        '<meta name="twitter:card" content="summary_large_image">',
    ])
