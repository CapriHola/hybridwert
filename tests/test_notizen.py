import datetime as dt

import notizen


def test_alle_notizen_lesbar():
    alle = notizen.load(include_future=True)
    assert alle, "keine Notizen gefunden"
    for n in alle:
        assert n["title"] and n["date"]


def test_zukunft_und_entwurf_bleiben_verborgen():
    stichtag = dt.date(2026, 11, 22)
    sichtbar = notizen.load(stichtag)
    assert all(n["date"] <= stichtag for n in sichtbar)
    assert all(n["status"] != "entwurf" for n in notizen.load(dt.date(2030, 1, 1)))


def test_seite_wird_gebaut(tmp_path):
    items = notizen.build(tmp_path, today=dt.date(2026, 12, 31))
    seiten = [i for i in items if i["url"].startswith("notizen/")]
    assert seiten
    for i in seiten:
        html = (tmp_path / i["url"]).read_text(encoding="utf-8")
        assert "<h2>" in html and "__BODY__" not in html
