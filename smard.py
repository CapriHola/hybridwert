"""Solarprofile der vier Regelzonen aus SMARD (Bundesnetzagentur), mit fortschreibbarer Datenbasis.

Je Regelzone zwei Reihen, viertelstuendlich:
  4068  realisierte Erzeugung Photovoltaik   (MWh je Viertelstunde)
  125   prognostizierte Erzeugung Photovoltaik, Day-Ahead
dazu 188, die installierte PV-Leistung der Zone und Deutschlands (ein Wert je Jahr, Stand Jahresbeginn).
Daraus macht `installed_monthly()` eine Monatsreihe (linear interpoliert, nach dem letzten Jahreswert mit
dem letzten Jahreszuwachs fortgeschrieben).

SMARD liefert Wochendateien:
  /app/chart_data/{filter}/{region}/index_quarterhour.json
  /app/chart_data/{filter}/{region}/{filter}_{region}_quarterhour_{timestamp}.json

Dazu der Day-Ahead-Preis der Gebotszone DE-LU (4169) und dieselben beiden Solarreihen fuer
Deutschland gesamt (fuer den Abgleich mit dem amtlichen Marktwert Solar).

Die Datenbasis liegt in data/smard.json.gz: je Reihe ein lueckenloses Viertelstundenraster
{"t0": Index der ersten Viertelstunde (Unixzeit / 900 s), "v": [Werte]}, ab 31.12.2018.
`update()` holt nur die Wochen ab der letzten gespeicherten und ueberschreibt deren Werte
(SMARD korrigiert juengere Werte nachtraeglich). Bis 30.09.2025 sind die Preise Stundenpreise,
auf vier Viertelstunden wiederholt; danach echte Viertelstundenpreise.
Lizenz: CC BY 4.0, Bundesnetzagentur | SMARD.de.
"""
from __future__ import annotations

import gzip
import json
import pathlib
import time
import urllib.request

import numpy as np
import pandas as pd

BASE = "https://www.smard.de/app/chart_data"
TZ = "Europe/Berlin"
UA = {"User-Agent": "solar-storage-capture-index (open source, contact via repo)"}
FILTER = {"act": 4068, "fc": 125}
PRICE = (4169, "DE-LU")
INSTALLED = 188
QH_MS = 900_000

# Reihenfolge = Reihenfolge auf der Seite. `kurz` ist die Himmelsrichtung, fuer die die Zone steht.
ZONES = {
    "50hertz": {"smard": "50Hertz", "name": "50Hertz", "kurz": "Nordost",
                "gebiet": "Brandenburg, Mecklenburg-Vorpommern, Sachsen, Sachsen-Anhalt, Thüringen, Berlin, Hamburg"},
    "amprion": {"smard": "Amprion", "name": "Amprion", "kurz": "West",
                "gebiet": "Nordrhein-Westfalen, Rheinland-Pfalz, Saarland, Teile von Hessen, Niedersachsen und Bayerisch-Schwaben"},
    "tennet": {"smard": "TenneT", "name": "TenneT", "kurz": "Süd",
               "gebiet": "Schleswig-Holstein, Niedersachsen, Hessen und Bayern; die Solarleistung der Zone steht zum größeren Teil in Bayern"},
    "transnetbw": {"smard": "TransnetBW", "name": "TransnetBW", "kurz": "Südwest",
                   "gebiet": "Baden-Württemberg"},
}


def _get(url: str, timeout: int = 60):
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"SMARD-Abruf fehlgeschlagen: {url} ({last})")


def series_plan() -> dict[str, tuple[int, str]]:
    """Alle Reihen der Datenbasis: Schluessel -> (Filter, Region)."""
    plan = {"price": PRICE, "de_act": (FILTER["act"], "DE"), "de_fc": (FILTER["fc"], "DE")}
    for z in ZONES.values():
        for key, flt in FILTER.items():
            plan[f"{z['smard']}_{key}"] = (flt, z["smard"])
    return plan


def load(path: str = "data/smard.json.gz") -> dict:
    p = pathlib.Path(path)
    if not p.exists():
        return {"series": {}, "installed": {}}
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def save(store: dict, path: str = "data/smard.json.gz") -> None:
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(store, f, separators=(",", ":"))


def merge(old: dict | None, rows: list) -> dict:
    """Neue Werte [[ms, wert], ...] in eine gespeicherte Reihe {t0, v} einfuegen.

    Das Raster bleibt lueckenlos (fehlende Viertelstunden sind None). Neue Werte ueberschreiben
    alte am selben Zeitstempel; ein neues None ueberschreibt einen vorhandenen Wert nicht.
    """
    cur: dict[int, float | None] = {}
    if old and old.get("v"):
        t0 = int(old["t0"])
        cur = {t0 + i: v for i, v in enumerate(old["v"])}
    for ms, v in rows:
        k = int(ms // QH_MS)
        if v is not None or k not in cur:
            cur[k] = v
    if not cur:
        return {"t0": 0, "v": []}
    a, b = min(cur), max(cur)
    return {"t0": a, "v": [cur.get(k) for k in range(a, b + 1)]}


def last_known(s: dict | None) -> int | None:
    if not s or not s.get("v"):
        return None
    for i in range(len(s["v"]) - 1, -1, -1):
        if s["v"][i] is not None:
            return int(s["t0"]) + i
    return None


def update(path: str = "data/smard.json.gz", start: str = "2019-01-01", fetch=_get) -> dict:
    """Datenbasis fortschreiben: je Reihe alle Wochen ab der letzten gespeicherten holen."""
    store = load(path)
    store.setdefault("series", {})
    store.setdefault("installed", {})
    first_ms = int(pd.Timestamp(start, tz=TZ).timestamp() * 1000) - 7 * 86_400_000
    for key, (flt, reg) in series_plan().items():
        old = store["series"].get(key)
        lk = last_known(old)
        since = (lk * QH_MS - 8 * 86_400_000) if lk is not None else first_ms     # letzte Woche neu holen
        idx = fetch(f"{BASE}/{flt}/{reg}/index_quarterhour.json")["timestamps"]
        rows = []
        for ts in (t for t in idx if t >= since):
            rows += fetch(f"{BASE}/{flt}/{reg}/{flt}_{reg}_quarterhour_{ts}.json")["series"]
        store["series"][key] = merge(old, rows)
    for reg in [z["smard"] for z in ZONES.values()] + ["DE"]:
        inst = []
        for ts in fetch(f"{BASE}/{INSTALLED}/{reg}/index_year.json")["timestamps"]:
            inst += [s for s in fetch(f"{BASE}/{INSTALLED}/{reg}/{INSTALLED}_{reg}_year_{ts}.json")["series"]
                     if s[1] is not None]
        store["installed"][reg] = inst
    store["source"] = "Bundesnetzagentur | SMARD.de, CC BY 4.0"
    store["fetched"] = pd.Timestamp.now(tz=TZ).isoformat(timespec="seconds")
    save(store, path)
    return store


def _series(store: dict, key: str) -> pd.Series:
    s = store["series"][key]
    v = np.array([np.nan if x is None else x for x in s["v"]], dtype=float)
    idx = pd.date_range(pd.Timestamp(int(s["t0"]) * QH_MS, unit="ms", tz="UTC"), periods=len(v), freq="15min").tz_convert(TZ)
    return pd.Series(v, index=idx)


def installed_monthly(store: dict, region: str = "DE", until: str | None = None) -> dict[str, float]:
    """Installierte PV-Leistung je Monat in MW, aus den SMARD-Jahreswerten (Filter 188).

    SMARD weist einen Wert je Jahr aus, datiert auf den 1. Januar. Zwischen zwei Jahreswerten wird
    linear auf den Monatsanfang interpoliert, nach dem letzten Jahreswert mit dem Zuwachs des letzten
    Jahres fortgeschrieben. Fuer den Index zaehlt nur der Verlauf innerhalb eines Jahres: Das Profil
    wird je Kalenderjahr auf den spezifischen Ertrag normiert, und innerhalb eines Monats kuerzt sich
    die Hoehe der installierten Leistung im Marktwert heraus.
    """
    pts = sorted((int(ms), float(v)) for ms, v in store.get("installed", {}).get(region, []) if v is not None)
    if not pts:
        return {}
    first = pd.Timestamp(pts[0][0], unit="ms", tz="UTC").tz_convert(TZ).tz_localize(None).to_period("M")
    last = pd.Period(until, freq="M") if until else pd.Timestamp.now(tz=TZ).tz_localize(None).to_period("M")
    months = pd.period_range(first, max(first, last), freq="M")
    t = np.array([pd.Timestamp(m.to_timestamp(), tz=TZ).value // 1_000_000 for m in months], dtype=float)
    x = np.array([p[0] for p in pts], dtype=float)
    y = np.array([p[1] for p in pts], dtype=float)
    v = np.interp(t, x, y)
    if len(pts) >= 2:
        slope = (y[-1] - y[-2]) / (x[-1] - x[-2])
        after = t > x[-1]
        v[after] = y[-1] + max(slope, 0.0) * (t[after] - x[-1])
    return {str(m): round(float(a), 1) for m, a in zip(months, v)}


def national_frame(store: dict, installed_monthly: dict, start: str = "2019-01-01") -> pd.DataFrame:
    """Raster mit Preis (DE-LU), nationaler PV-Prognose und -Ist in MW und installierter Leistung je Monat."""
    price = _series(store, "price")
    df = pd.DataFrame({"price": price, "pv_fc": _series(store, "de_fc").reindex(price.index) * 4.0,
                       "pv_act": _series(store, "de_act").reindex(price.index) * 4.0})
    df = df[df.index >= pd.Timestamp(start, tz=TZ)]
    keep = df["price"].notna()
    df = df.loc[:df.index[keep.to_numpy()][-1]] if keep.any() else df
    inst = pd.Series(installed_monthly, dtype=float)
    inst.index = pd.PeriodIndex(inst.index, freq="M")
    m = df.index.tz_localize(None).to_period("M")
    df["installed_mw"] = pd.Series(m.map(inst.sort_index().to_dict()), index=df.index).ffill().bfill()
    return df


def zone_share(store: dict, zone: str, index: pd.DatetimeIndex) -> pd.Series:
    """Anteil der Zone an der installierten PV-Leistung, aus den Jahreswerten linear interpoliert."""
    regs = [z["smard"] for z in ZONES.values()]
    tab = {}
    for r in regs:
        for ms, v in store.get("installed", {}).get(r, []):
            tab.setdefault(int(ms), {})[r] = v
    rows = sorted((ms, d) for ms, d in tab.items() if len(d) == len(regs))
    if not rows:
        return pd.Series(1.0 / len(regs), index=index)
    reg = ZONES[zone]["smard"]
    x = np.array([ms for ms, _ in rows], dtype=float)
    y = np.array([d[reg] / sum(d.values()) for _, d in rows], dtype=float)
    t = index.as_unit("ms").asi8.astype(float)
    return pd.Series(np.interp(t, x, y), index=index)


def zone_frame(nat: pd.DataFrame, store: dict, zone: str) -> pd.DataFrame:
    """Raster wie national_frame, aber mit dem Solarprofil einer Regelzone.

    Preis: Gebotszone DE-LU, fuer alle Zonen gleich. pv_fc / pv_act: Zone, in MW.
    installed_mw: nationale Monatsreihe mal Anteil der Zone (Jahreswerte SMARD, interpoliert).
    Die absolute Hoehe ist ohne Belang, weil das Profil danach normiert wird; es zaehlt der Verlauf.
    """
    reg = ZONES[zone]["smard"]
    out = pd.DataFrame({"price": nat["price"]}, index=nat.index)
    out["pv_fc"] = _series(store, f"{reg}_fc").reindex(nat.index) * 4.0
    out["pv_act"] = _series(store, f"{reg}_act").reindex(nat.index) * 4.0
    share = zone_share(store, zone, nat.index)
    out["installed_mw"] = nat["installed_mw"] * share
    out.attrs["share"] = float(share.iloc[-1])
    return out


if __name__ == "__main__":
    s = update()
    for key, v in s["series"].items():
        print(key, len(v["v"]))
