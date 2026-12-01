"""reBAP: der regelzonenuebergreifende einheitliche Bilanzausgleichsenergiepreis.

Quelle: netztransparenz.de (die vier Uebertragungsnetzbetreiber), qualitaetsgesicherte Werte,
viertelstuendlich in EUR/MWh. Mit dem reBAP wird jede Abweichung zwischen angemeldetem Fahrplan
und tatsaechlicher Einspeisung abgerechnet. Die qualitaetsgesicherten Werte erscheinen mit
rund zehn Tagen Verzug; fuer die juengsten Tage gibt es deshalb keinen Wert.

Datenbasis: data/rebap.json.gz, {"t": [Viertelstundenindex UTC], "v": [EUR/MWh]}, fortgeschrieben.
Abruf: ueber die offizielle WebAPI der Netztransparenz, wenn NT_CLIENT_ID und NT_CLIENT_SECRET
in der Umgebung gesetzt sind (Client im WebAPI-Portal anlegen), sonst ueber den CSV-Download
der Webseite. Beide Wege sind gegen die echte Quelle geprueft (check_rebap.py).
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import pathlib
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

TZ = "Europe/Berlin"
QH_MS = 900_000
HANDLER = "https://www.netztransparenz.de/DesktopModules/LotesCharts/CsvDownloadHandler.ashx"
SETTINGS = {"DataType": 20, "ProduktId": 10, "CultureName": "de-DE", "Title": "reBAP unterdeckt",
            "DiagramType": "line", "TimeInterval": 15, "DataUnit": "EUR/MWh",
            "CsvColumns": ["50Hertz", "Amprion", "TenneT TSO", "TransnetBW"], "TsoIds": [0],
            "NrvDirection": 0, "WebApiRoute": "NrvSaldo/rebap/qualitaetsgesichert",
            "WebApiBaseUri": "https://lotes-UNB-svc-netzt.corp.transmission-it.de/StatistikApi/"}


TOKEN_URL = "https://identity.netztransparenz.de/users/connect/token"
API = "https://ds.netztransparenz.de/api/v1/data/NrvSaldo/reBAP/Qualitaetsgesichert"


def token() -> str:
    """Zugangstoken der WebAPI (OAuth 2.0, Client Credentials). Zugangsdaten nur aus der Umgebung:
    NT_CLIENT_ID und NT_CLIENT_SECRET, im Betrieb als GitHub-Secrets hinterlegt, nie im Code."""
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "client_id": os.environ["NT_CLIENT_ID"].strip(),
                                   "client_secret": os.environ["NT_CLIENT_SECRET"].strip()}).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))["access_token"]


def fetch_api(start: str, end: str) -> str:
    """Offizielle WebAPI: reBAP qualitaetsgesichert, Zeitraum in UTC."""
    url = f"{API}/{start}T00:00:00/{end}T00:00:00"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token()}", "Accept": "text/csv"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")


def fetch_site(start: str, end: str) -> str:
    """CSV-Download der Webseite, ohne Anmeldung. Rueckfallweg, keine zugesicherte Schnittstelle."""
    req = {"LocalFrom": start, "LocalTo": end, "ResultTimeZone": "utc", "Settings": SETTINGS}
    b64 = base64.b64encode(json.dumps(req).encode("utf-8")).decode("ascii")
    url = HANDLER + "?request=" + urllib.parse.quote(b64, safe="")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as r:
        return r.read().decode("utf-8", "replace")


def fetch_csv(start: str, end: str) -> str:
    """WebAPI, wenn Zugangsdaten gesetzt sind; sonst der CSV-Download der Webseite."""
    if os.environ.get("NT_CLIENT_ID") and os.environ.get("NT_CLIENT_SECRET"):
        return fetch_api(start, end)
    return fetch_site(start, end)


def parse_csv(text: str) -> dict[int, float]:
    """reBAP-CSV -> {Viertelstundenindex (UTC): EUR/MWh}. Die Spalten werden ueber die Kopfzeile
    gefunden, damit Webseite ('Datum;Zeitzone;von;bis;Einheit;reBAP ...') und WebAPI
    ('Datum;von;Zeitzone von;bis;Zeitzone bis;...') beide gelesen werden. Zeiten in UTC."""
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return {}
    head = [h.strip().lower() for h in lines[0].split(";")]
    try:
        i_d, i_t = head.index("datum"), head.index("von")
        i_v = next(i for i, h in enumerate(head) if h.startswith("rebap") or h.startswith("unterdeckt"))
    except (ValueError, StopIteration):
        return {}
    out: dict[int, float] = {}
    for line in lines[1:]:
        c = line.split(";")
        if len(c) <= max(i_d, i_t, i_v) or not c[i_v].strip():
            continue
        try:
            d, m, y = c[i_d].strip().split(".")
            ts = pd.Timestamp(f"{y}-{m}-{d} {c[i_t].strip()}", tz="UTC")
            out[int(ts.value // 1_000_000 // QH_MS)] = float(c[i_v].replace(".", "").replace(",", "."))
        except (ValueError, IndexError):
            continue
    return out


def load(path: str = "data/rebap.json.gz") -> dict:
    p = pathlib.Path(path)
    if not p.exists():
        return {"t": [], "v": []}
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def save(store: dict, path: str = "data/rebap.json.gz") -> None:
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(store, f, separators=(",", ":"))


def update(path: str = "data/rebap.json.gz", start: str = "2025-11-01", fetch=fetch_csv) -> dict:
    """Fortschreiben: ab dem letzten gespeicherten Tag (minus 20 Tage, wegen Nachkorrekturen) monatsweise laden."""
    store = load(path)
    cur = {int(t): v for t, v in zip(store.get("t", []), store.get("v", [])) if v is not None}
    a = pd.Timestamp(start)
    if cur:
        a = max(a, pd.Timestamp(max(cur) * QH_MS, unit="ms").normalize() - pd.Timedelta(days=20))
    end = pd.Timestamp.now(tz=TZ).tz_localize(None).normalize() + pd.Timedelta(days=1)
    f = "%Y-%m-%d"
    while a < end:
        b = min(a + pd.Timedelta(days=31), end)
        try:
            cur.update(parse_csv(fetch(a.strftime(f), b.strftime(f))))
        except Exception:  # noqa: BLE001
            # Die Schnittstelle lehnt Zeitraeume ab, die ueber den letzten veroeffentlichten Tag
            # hinausreichen. Dann tageweise weiter und am ersten Tag ohne Daten aufhoeren.
            d = a
            while d < b:
                try:
                    got = parse_csv(fetch(d.strftime(f), (d + pd.Timedelta(days=1)).strftime(f)))
                except Exception:  # noqa: BLE001
                    got = {}
                if not got:
                    a = end
                    break
                cur.update(got)
                d += pd.Timedelta(days=1)
        a = max(a, b)
    ks = sorted(cur)
    store = {"source": "netztransparenz.de, reBAP qualitaetsgesichert", "unit": "EUR/MWh",
             "fetched": pd.Timestamp.now(tz=TZ).isoformat(timespec="seconds"), "t": ks, "v": [cur[k] for k in ks]}
    save(store, path)
    return store


def series(store: dict, index: pd.DatetimeIndex) -> pd.Series:
    """reBAP auf das Viertelstundenraster des Modells legen (NaN, wo kein Wert vorliegt)."""
    if not store.get("t"):
        return pd.Series(np.nan, index=index)
    v = np.array([np.nan if x is None else x for x in store["v"]], dtype=float)
    s = pd.Series(v, index=pd.to_datetime(np.array(store["t"], dtype="int64") * QH_MS, unit="ms", utc=True).tz_convert(TZ))
    return s[~s.index.duplicated(keep="last")].reindex(index)


if __name__ == "__main__":
    s = update()
    print(len(s["t"]), "Werte bis", pd.Timestamp(s["t"][-1] * QH_MS, unit="ms", tz="UTC"))
