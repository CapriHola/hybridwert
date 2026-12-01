"""Das Abendband: Was ein Solarpark mit Speicher abends liefern kann, wie viel die Form kostet und
was der Prognosefehler kostet, wenn die Menge am Vortag festgelegt wird.

Bewusst einfache, offen gelegte Naeherung, nicht der Optimierer des Index:
  - Der Speicher laedt nur im Ladefenster (Standard 10 bis 15 Uhr), aus der Anlage, hoechstens mit
    seiner Leistung, bis er voll ist. Abends gibt er das Geladene nach Verlusten ab.
  - Gleichmaessig: dieselbe Leistung in jeder Viertelstunde des Bandes (Standard 17 bis 22 Uhr).
  - Teuerste Viertelstunden: dieselbe Energie, mit voller Leistung in die teuersten Viertelstunden
    ab 16 Uhr. Bewertet zum Day-Ahead-Preis, also mit dem Wissen nach der Auktion.
  - Prognosefehler: Die Abendmenge wird am Vortag aus der Day-Ahead-Prognose angemeldet. Liefert
    die tatsaechliche Erzeugung weniger, wird die Fehlmenge im Band zum reBAP nachgekauft.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DT = 0.25


def daily(df: pd.DataFrame, pw: float, cap: float, eta_c: float, eta_d: float,
          charge=(10, 15), band=(17, 22), peak_from=16) -> pd.DataFrame:
    """Eine Zeile je Liefertag. df braucht price, pv_fc_mw, pv_act_mw und optional rebap."""
    h = df.index.hour
    day = df.index.tz_localize(None).normalize()
    full = cap * eta_d

    def energy(col: str) -> pd.Series:
        e = df[col].clip(lower=0, upper=pw).where((h >= charge[0]) & (h < charge[1]))
        e = e.groupby(day).sum(min_count=1) * DT
        return np.minimum(e * eta_c, cap) * eta_d

    out = pd.DataFrame({"e_fc": energy("pv_fc_mw"), "e_act": energy("pv_act_mw")})
    inband = (h >= band[0]) & (h < band[1])
    out["even"] = df["price"].where(inband).groupby(day).mean()
    nq = int((band[1] - band[0]) / DT)
    out["band_n"] = df["price"].where(inband).groupby(day).count()
    rb = df["rebap"] if "rebap" in df.columns else pd.Series(np.nan, index=df.index)
    out["rebap_band"] = rb.where(inband).groupby(day).mean()
    out["rebap_n"] = rb.where(inband).groupby(day).count()

    ev = df["price"].where(h >= peak_from)
    top, hmax = {}, {}
    per_q = pw * DT
    for d_, p in ev.groupby(day):
        p = p.dropna()
        e = out.at[d_, "e_fc"]
        if p.empty or not (e > 0):
            continue
        hmax[d_] = int(p.idxmax().hour)
        v = np.sort(p.to_numpy())[::-1]
        n = int(np.ceil(e / per_q - 1e-9))
        n = max(1, min(n, len(v)))
        w = np.full(n, per_q)
        w[-1] = e - per_q * (n - 1)
        top[d_] = float((v[:n] * w).sum() / w.sum())
    out["top"] = pd.Series(top)
    out["hmax"] = pd.Series(hmax)
    out.loc[out["band_n"] < nq * 0.9, ["even", "top"]] = np.nan
    out["full"] = out["e_fc"] >= full - 0.05
    out["short"] = (out["e_fc"] - out["e_act"]).clip(lower=0)
    out["full_mwh"] = full
    out["band_q"] = nq
    return out


def aggregate(d: pd.DataFrame, nq_band: int | None = None) -> dict | None:
    """Kennzahlen eines Zeitraums aus den Tageszeilen."""
    d = d[d["e_fc"].notna()]
    if not len(d):
        return None
    if nq_band is None:
        nq_band = int(d["band_q"].iloc[0]) if "band_q" in d.columns else 20
    e = d["e_fc"]
    pr = d[d["even"].notna() & d["top"].notna() & (e > 0)]
    w = pr["e_fc"]
    even = float((pr["even"] * w).sum() / w.sum()) if w.sum() else None
    top = float((pr["top"] * w).sum() / w.sum()) if w.sum() else None
    sd = d["short"] > 0.5
    rb = d[d["rebap_n"] >= nq_band * 0.9]
    cost = float((rb["short"] * rb["rebap_band"]).sum() / rb["e_fc"].sum()) if len(rb) and rb["e_fc"].sum() else None
    r = lambda x, n=1: None if x is None or x != x else round(float(x), n)   # noqa: E731
    return {"days": int(len(d)), "e_med": r(e.median()), "e_p10": r(e.quantile(0.1)), "e_p90": r(e.quantile(0.9)),
            "e_mean": r(e.mean()), "full_pct": r(d["full"].mean() * 100, 0),
            "even": r(even), "top": r(top), "form": r(None if top is None else top - even),
            "short_pct": r(sd.mean() * 100, 0), "short_mean": r(d.loc[sd, "short"].mean() if sd.any() else 0.0),
            "short_max": r(d["short"].max()), "cost_rebap": r(cost, 2),
            "rebap_cov": r(len(rb) / len(d) * 100, 0)}


def hour_histogram(d: pd.DataFrame, hours=range(16, 24)) -> list[float]:
    s = d["hmax"].dropna().astype(int)
    if not len(s):
        return [0.0 for _ in hours]
    vc = s.value_counts(normalize=True)
    return [round(float(vc.get(h, 0.0)) * 100, 1) for h in hours]


def evening_prices(price: pd.Series, hours=range(16, 23)) -> dict:
    """Mittlerer Day-Ahead-Preis je Stunde (Beginn) nach Jahr und Monat, dazu das Mittel aller Stunden.

    v[Jahr][m][i]: m = 0 ganzes Jahr, 1 bis 12 Monat; i laeuft ueber hours. mean[Jahr][m]: Baseload."""
    p = price.dropna()
    t = p.index
    hrs = list(hours)
    r = lambda x: None if x is None or x != x else round(float(x), 1)   # noqa: E731
    v, mean = {}, {}
    for y in sorted(set(t.year)):
        py = p[t.year == y]
        rows, ms = [], []
        for m in range(0, 13):
            q = py if m == 0 else py[py.index.month == m]
            if not len(q):
                rows.append([None] * len(hrs)); ms.append(None)
                continue
            g = q.groupby(q.index.hour).mean()
            rows.append([r(g.get(h)) for h in hrs]); ms.append(r(q.mean()))
        v[str(y)], mean[str(y)] = rows, ms
    return {"hours": hrs, "v": v, "mean": mean, "last": t[-1].strftime("%Y-%m-%d")}
