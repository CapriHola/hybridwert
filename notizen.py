"""Notizen: kurze Artikel aus content/notizen/*.md als eigene Seiten.

Jede Datei beginnt mit einem Kopf zwischen zwei Zeilen "---":

    ---
    title: Titel
    date: 2026-12-01        # Erscheinungsdatum; vorher bleibt die Notiz unsichtbar
    summary: ein Satz für die Liste auf der Startseite
    status: fertig          # "entwurf" wird nie veröffentlicht
    link: #vorreiter        # optional: statt eigener Seite auf eine Stelle der Startseite verweisen
    ---

Der tägliche Lauf veröffentlicht alle Notizen mit Datum bis heute. So lassen sich Artikel
im Voraus einplanen.
"""
from __future__ import annotations

import datetime as dt
import html
import os
import pathlib
import re

import markdown

import og

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "content" / "notizen"
TEMPLATE = HERE / "site" / "notiz.html"

# Besucherzählung ohne Cookies (GoatCounter). Mit HYBRIDWERT_STATS=0 abgeschaltet, etwa für Vorschauen.
STATS = ('<script data-goatcounter="https://hybridwert.goatcounter.com/count" '
         'async src="https://gc.zgo.at/count.js"></script>')


def with_stats(page: str) -> str:
    if os.environ.get("HYBRIDWERT_STATS", "1") == "0" or STATS in page:
        return page
    return page.replace("</body>", STATS + "\n</body>", 1)


def _parse(path: pathlib.Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        raise ValueError(f"{path.name}: Kopf zwischen --- fehlt")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.split("  #")[0].strip()
    for k in ("title", "date"):
        if not meta.get(k):
            raise ValueError(f"{path.name}: '{k}' fehlt im Kopf")
    meta["date"] = dt.date.fromisoformat(meta["date"])
    meta["slug"] = meta.get("slug") or path.stem
    meta["status"] = meta.get("status", "fertig")
    meta["body"] = m.group(2).strip()
    return meta


def load(today: dt.date | None = None, include_future: bool = False) -> list[dict]:
    """Alle veröffentlichten Notizen, neueste zuerst."""
    today = today or dt.date.today()
    out = []
    for p in sorted(SRC.glob("*.md")):
        n = _parse(p)
        if n["status"] == "entwurf":
            continue
        if n["date"] > today and not include_future:
            continue
        out.append(n)
    return sorted(out, key=lambda n: n["date"], reverse=True)


def render(n: dict, home_url: str) -> str:
    body = markdown.markdown(n["body"], extensions=["tables", "sane_lists"])
    tpl = TEMPLATE.read_text(encoding="utf-8")
    return (tpl.replace("__TITLE__", html.escape(n["title"]))
               .replace("__SUMMARY__", html.escape(n.get("summary", "")))
               .replace("__DATE__", n["date"].strftime("%d.%m.%Y"))
               .replace("__HOME__", home_url)
               .replace("__BODY__", body)
               .replace("<!--__OG__-->", og.meta(n["title"], n.get("summary", ""), f"/notizen/{n['slug']}.html",
                                                  f"/og/notizen/{n['slug']}.png", "article")))


def build(out_dir: pathlib.Path, home_url: str = "../index.html", today: dt.date | None = None) -> list[dict]:
    """Seiten schreiben und die Liste für die Startseite zurückgeben."""
    if today is None and os.environ.get("NOTIZEN_HEUTE"):      # Vorschau: Stichtag vorziehen
        today = dt.date.fromisoformat(os.environ["NOTIZEN_HEUTE"])
    notes = load(today)
    target = out_dir / "notizen"
    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("*.html"):
        old.unlink()
    items = []
    for n in notes:
        if n.get("link"):
            url = n["link"]
        else:
            (target / f"{n['slug']}.html").write_text(with_stats(render(n, home_url)), encoding="utf-8")
            og.card_text(out_dir / "og" / "notizen" / f"{n['slug']}.png", "Notiz · " + n["date"].strftime("%d.%m.%Y"),
                         n["title"], "Sebastian Glibic")
            url = f"notizen/{n['slug']}.html"
        items.append({"title": n["title"], "date": n["date"].isoformat(),
                      "summary": n.get("summary", ""), "url": url})
    return items


SEITEN = HERE / "content" / "seiten"
SEITE_TPL = HERE / "site" / "seite.html"


def build_pages(out_dir: pathlib.Path, home_url: str, contact: str) -> list[str]:
    """Feste Seiten (Impressum, Datenschutz) neben der Startseite ablegen."""
    tpl = SEITE_TPL.read_text(encoding="utf-8")
    made = []
    for p in sorted(SEITEN.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
        title = re.search(r"title:\s*(.+)", m.group(1)).group(1).strip()
        body = m.group(2).replace("__KONTAKT__", html.escape(contact))
        body = markdown.markdown(body, extensions=["tables", "sane_lists", "nl2br"])
        body = re.sub(r"(https://[^\s<]+)", r'<a href="\1">\1</a>', body)
        page = (tpl.replace("__TITLE__", html.escape(title)).replace("__SUMMARY__", html.escape(title))
                   .replace("__HOME__", home_url).replace("__BODY__", body)
                   .replace("<!--__OG__-->", og.meta(title + " · Hybridwert", title, f"/{p.stem}.html", "/og/allgemein.png")))
        (out_dir / f"{p.stem}.html").write_text(with_stats(page), encoding="utf-8")
        made.append(f"{p.stem}.html")
    return made
