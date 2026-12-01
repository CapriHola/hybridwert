"""Prueft den Zugang zur WebAPI der Netztransparenz: Token holen, zwei Tage reBAP abrufen, lesen.

Gibt nur aus, ob es geklappt hat, und nie die Zugangsdaten selbst. Aufruf: python check_rebap.py
"""
from __future__ import annotations

import os
import sys
import urllib.error

import rebap


def main() -> int:
    missing = [k for k in ("NT_CLIENT_ID", "NT_CLIENT_SECRET") if not os.environ.get(k)]
    if missing:
        print(f"FEHLT: {', '.join(missing)} ist nicht gesetzt (Settings > Secrets and variables > Actions).")
        return 2
    for k in ("NT_CLIENT_ID", "NT_CLIENT_SECRET"):
        v = os.environ[k]
        if v != v.strip() or "\n" in v.strip():
            print(f"HINWEIS: {k} enthaelt Leerzeichen oder Zeilenumbrueche am Rand oder im Wert (Laenge {len(v)}, bereinigt {len(v.strip())}).")
    try:
        text = rebap.fetch_api("2026-10-01", "2026-10-03")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
        print(f"FEHLER: HTTP {e.code} von {e.url.split('?')[0]}\n  Antwort: {body}")
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"FEHLER: {type(e).__name__}: {e}")
        return 1
    lines = [l for l in text.splitlines() if l.strip()]
    rows = rebap.parse_csv(text)
    print(f"Token erhalten, Abruf erfolgreich: {len(lines)} Zeilen Antwort.")
    print(f"Kopfzeile: {lines[0] if lines else '(leer)'}")
    print(f"Erste Datenzeile: {lines[1] if len(lines) > 1 else '(keine)'}")
    print(f"Gelesene Viertelstunden: {len(rows)} (erwartet 192)")
    if len(rows) < 150:
        print("WARNUNG: Die Antwort kam an, wurde aber nicht vollstaendig gelesen. Spaltenformat pruefen.")
        return 1
    print("OK: Zugang und Lesen funktionieren.")
    # Fortschreibung wie im Tageslauf, in eine Wegwerfdatei: reicht ueber den letzten veroeffentlichten Tag hinaus
    import tempfile
    import pandas as pd
    with tempfile.TemporaryDirectory() as tmp:
        start = (pd.Timestamp.now() - pd.Timedelta(days=40)).strftime("%Y-%m-%d")
        st = rebap.update(f"{tmp}/r.json.gz", start=start)
    if not st["t"]:
        print("FEHLER: Die Fortschreibung hat keine Werte geliefert.")
        return 1
    last = pd.Timestamp(st["t"][-1] * rebap.QH_MS, unit="ms", tz="UTC").tz_convert("Europe/Berlin")
    print(f"Fortschreibung ab {start}: {len(st['t'])} Viertelstunden, letzter Wert {last:%d.%m.%Y %H:%M}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
