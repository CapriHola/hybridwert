"""Amtliche Monatswerte der Uebertragungsnetzbetreiber: Spotmarktpreis (MW-EPEX) und Marktwert Solar.

Quelle: WebAPI der Netztransparenz, Endpunkt data/marktpraemie/{MonatVon}/{JahrVon}/{MonatBis}/{JahrBis},
CSV mit Semikolon, Werte in ct/kWh. Gespeichert in content/marktwerte_amtlich.json in EUR/MWh.
Braucht NT_CLIENT_ID und NT_CLIENT_SECRET in der Umgebung; ohne sie bleibt die Datei, wie sie ist.
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import urllib.request

import rebap

API = "https://ds.netztransparenz.de/api/v1/data/marktpraemie"
PATH = pathlib.Path(__file__).resolve().parent / "content" / "marktwerte_amtlich.json"


def fetch_api(m_from: int, y_from: int, m_to: int, y_to: int) -> str:
    req = urllib.request.Request(f"{API}/{m_from}/{y_from}/{m_to}/{y_to}",
                                 headers={"Authorization": f"Bearer {rebap.token()}", "Accept": "text/csv"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")


def parse(text: str) -> dict[str, dict]:
    """CSV -> {"JJJJ-MM": {"spot": EUR/MWh | None, "solar": EUR/MWh | None}}."""
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return {}
    head = [h.strip().lower() for h in lines[0].split(";")]
    try:
        i_m = head.index("monat")
        i_spot = next(i for i, h in enumerate(head) if h.startswith("mw-epex") or h.startswith("spotmarktpreis"))
        i_sol = next(i for i, h in enumerate(head) if h.startswith("mw solar"))
    except (ValueError, StopIteration):
        return {}
    num = lambda x: round(float(x.replace(".", "").replace(",", ".")) * 10.0, 2) if x.strip() else None   # noqa: E731
    out = {}
    for line in lines[1:]:
        c = line.split(";")
        try:
            m, y = c[i_m].strip().split("/")
            spot, solar = num(c[i_spot]), num(c[i_sol])
        except (ValueError, IndexError):
            continue
        if spot is not None or solar is not None:
            out[f"{int(y)}-{int(m):02d}"] = {"spot": spot, "solar": solar}
    return out


def update(path: pathlib.Path | str = PATH, months_back: int = 15, fetch=fetch_api) -> list[str]:
    """Die letzten Monate neu holen und in die Datei einfuegen. Gibt die geaenderten Monate zurueck."""
    path = pathlib.Path(path)
    doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"unit": "EUR/MWh", "values": {}}
    today = datetime.date.today()
    y0, m0 = today.year, today.month - months_back
    while m0 <= 0:
        y0, m0 = y0 - 1, m0 + 12
    new = parse(fetch(m0, y0, today.month, today.year))
    changed = [k for k, v in sorted(new.items()) if doc["values"].get(k) != v]
    if changed:
        doc["values"].update({k: new[k] for k in changed})
        doc["values"] = dict(sorted(doc["values"].items()))
        doc["note"] = ("Amtliche Monatswerte der Uebertragungsnetzbetreiber von netztransparenz.de: Spotmarktpreis "
                       "(MW-EPEX) und Marktwert Solar, aus ct/kWh umgerechnet. Fortgeschrieben ueber die WebAPI, "
                       f"zuletzt geaendert am {today.isoformat()}.")
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    return changed


if __name__ == "__main__":
    if not (os.environ.get("NT_CLIENT_ID") and os.environ.get("NT_CLIENT_SECRET")):
        raise SystemExit("NT_CLIENT_ID / NT_CLIENT_SECRET fehlen")
    print("geaendert:", update())
