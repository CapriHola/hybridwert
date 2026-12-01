"""Taeglicher Lauf: Datenbasis lesen (oder fortschreiben) -> rechnen -> output/.

  python run.py --fetch      # Datenbasis fortschreiben (SMARD, netztransparenz) und rechnen
  python run.py              # aus data/smard.json.gz und data/rebap.json.gz rechnen
  python run.py --quick      # nur die Standardkonfiguration je Standort
"""
from __future__ import annotations

import argparse
import calendar
import dataclasses
import json
import re
import math
import multiprocessing as mp
import os
import shutil
import pathlib
import pickle
import sys
import time

import numpy as np
import pandas as pd

import abendband
import marktwerte
import model
import rebap
import smard
import notizen
import og

HERE = pathlib.Path(__file__).resolve().parent
MON = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
       "Oktober", "November", "Dezember"]


def clean(v, nd=2):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(f) or math.isinf(f)) else round(f, nd)


def arr(s, nd=2):
    return [clean(v, nd) for v in s]


def load_content(name: str):
    p = HERE / "content" / f"{name}.json"
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def periods(index: pd.DatetimeIndex) -> list[dict]:
    """Auswaehlbare Zeitraeume: jeder Monat und jedes Kalenderjahr mit Daten."""
    days = pd.DatetimeIndex(index).tz_localize(None)
    out = []
    for y in sorted(set(days.year)):
        n = int((days.year == y).sum())
        full = 366 if calendar.isleap(y) else 365
        out.append({"key": str(y), "year": int(y), "month": None, "days": n, "partial": n < full,
                    "label": f"Jahr {y}"})
        for m in sorted(set(days.month[days.year == y])):
            n = int(((days.year == y) & (days.month == m)).sum())
            out.append({"key": f"{y}-{m:02d}", "year": int(y), "month": int(m), "days": n,
                        "partial": n < calendar.monthrange(y, m)[1], "label": f"{MON[m - 1]} {y}"})
    return out


def pmask(index, key: str) -> np.ndarray:
    t = pd.DatetimeIndex(index).tz_localize(None)
    if len(key) == 4:
        return np.asarray(t.year == int(key))
    return np.asarray((t.year == int(key[:4])) & (t.month == int(key[5:])))


def agg(d: pd.DataFrame, base: pd.Series, pw: float, cfg: model.Config) -> dict | None:
    """Kennzahlen eines Zeitraums als Quotient der Summen."""
    d = d[d["rev"].notna()]
    if not len(d):
        return None
    pot, rev, ref = d["pv_potential"].sum(), d["rev"].sum(), d["ref_rev"].sum()
    b = float(base.reindex(d.index).mean())
    n = len(d)
    up = float(d["uplift"].sum())
    return {
        "days": n, "base": clean(b),
        "mv_pv": clean(ref / pot), "mv_hyb": clean(rev / pot),
        "cr_pv": clean(ref / pot / b * 100, 1), "cr_hyb": clean(rev / pot / b * 100, 1),
        "cp_pv": clean(ref / d["ref_exp"].sum()), "cp_hyb": clean(rev / d["exp"].sum()),
        "rev_pv": clean(ref / cfg.pv_mwp / 1000.0, 2), "rev_hyb": clean(rev / cfg.pv_mwp / 1000.0, 2),   # T EUR je MWp
        "uplift": clean(up / pw / 1000.0, 2),                       # T EUR je MW Speicher im Zeitraum
        "uplift_a": clean(up / n * 365 / pw / 1000.0, 1),           # aufs Jahr hochgerechnet
        "e_pot": clean(pot, 0), "e_del": clean(d["exp"].sum(), 0), "e_curt": clean(d["curtailed"].sum(), 0),
        "cycles": clean(d["cycles"].mean(), 2),
    }


def dev_stats(b: pd.DataFrame) -> dict | None:
    b = b[b["e_fc"].notna() & (b["e_fc"] > 0)]
    if not len(b):
        return None
    return {"days": len(b),
            "bias": clean((b["e_act"].sum() / b["e_fc"].sum() - 1) * 100, 1),       # Summe Ist gegen Summe Prognose
            "mae_day": clean(b["dev_vol_pct"].abs().mean(), 1),                     # mittlere abs. Tagesabweichung
            "mae_qh": clean(b["absdev"].sum() / b["e_fc"].sum() * 100, 1),          # Viertelstundenfehler, mengengewichtet
            "over": int((b["dev_vol_pct"] > 0).sum()), "under": int((b["dev_vol_pct"] < 0).sum())}


# Profile: Deutschland (nationale Flotte) als Hauptansicht, dazu die vier Regelzonen als Bandbreite.
NATIONAL = "deutschland"
PROFILES = {NATIONAL: {"name": "Deutschland", "kurz": "Deutschland",
                       "gebiet": "alle vier Regelzonen, nationale Prognose und Hochrechnung"},
            **smard.ZONES}


def site_payload(site: str, res: dict, cfg: model.Config, index, P: list[dict], frame_attrs: dict) -> dict:
    base, df = res["base"].reindex(index), res["df"]
    z = PROFILES[site]
    out = {"name": z["name"], "kurz": z["kurz"], "gebiet": z["gebiet"], "meta": res["meta"],
           "share_pct": clean((frame_attrs.get("share") or 0) * 100, 1),
           "dev_vol_pct": arr(base["dev_vol_pct"], 1), "dev_profile_pct": arr(base["dev_profile_pct"], 1),
           "dev": {}, "variants": {}, "pap": None, "bridge": {}, "detail": {}, "shape": {}}
    for p in P:
        st = dev_stats(base[pmask(index, p["key"])])
        if st:
            out["dev"][p["key"]] = st
    for key, v in res["variants"].items():
        vkey, basis = key.split("|")
        ckey = vkey.split("_", 1)[1]                      # "50_2h_100"
        d = v["daily"].reindex(index)
        r = v["rates"].reindex(index)
        pw, cap, grid = v["sizes"]
        pl = v["plant"]
        block = {"ratio": pl.ratio_pct, "duration": pl.duration_h, "grid": pl.grid_pct,
                 "mw": round(pw, 2), "mwh": round(cap, 2), "grid_mw": round(grid, 2),
                 "daily": {"mv_pv": arr(r["mv_pv"], 1), "mv_hyb": arr(r["mv_hyb"], 1),
                           "uplift_mw": arr(r["uplift_mw"], 0)},
                 "periods": {}}
        for p in P:
            a = agg(d[pmask(index, p["key"])], base["baseload"], pw, cfg)
            if a:
                block["periods"][p["key"]] = a
        if basis == "pap":
            block["daily"] = {"mv_pv": block["daily"]["mv_pv"], "mv_hyb": block["daily"]["mv_hyb"]}
            out["pap"] = block
        else:
            block["daily"]["cycles"] = arr(d["cycles"], 2)
            # Anteil des Tageserloeses, der erst an einem Folgetag verkauft wurde (Speicher ueber Nacht)
            block["daily"]["later_pct"] = arr((d["rev_later"] / d["rev_day"] * 100).where(d["rev_day"] > 0), 0)
            block["daily"]["provisional"] = arr(d["provisional"], 0)
            out["variants"][ckey] = block

    key = f"{cfg.default_variant}|pan"
    dv = res["variants"].get(key)
    if dv is not None and dv["disp"] is not None:
        for p in P:
            b = model.settlement_bridge(res, cfg, key, mask=pmask(df.index, p["key"]))
            if b:
                out["bridge"][p["key"]] = b
        disp = dv["disp"].copy()
        disp.index = df.index
        dn = df.index.normalize()
        for day in index[-cfg.detail_days:]:
            m = dn == day
            s, q = disp[m], df[m]
            if s["g"].isna().all():
                continue
            out["detail"][day.strftime("%Y-%m-%d")] = {
                "t": [t.strftime("%H:%M") for t in q.index], "price": arr(q["price"]),
                "pv_fc": arr(q["pv_fc_mw"], 2), "pv_act": arr(q["pv_act_mw"], 2),
                "exp": arr(s["g"] + s["d"], 2), "soc": arr(s["s"], 2)}
    # Abendband: lieferbare Abendmenge, Preis der Form, Prognosefehler; je Speicherdauer und Ladefenster
    tix = pd.DatetimeIndex(index).tz_localize(None)
    cases = {}
    for dur, band in ((2, (17, 22)), (4, (18, 22))):
        vk = re.sub(r"_\d+h_", f"_{dur}h_", cfg.default_variant)
        dvx = res["variants"].get(f"{vk}|pan")
        if dvx is None:
            continue
        pwx, capx, _ = dvx["sizes"]
        for charge in ((10, 15), (9, 16)):
            ab = abendband.daily(df, pwx, capx, cfg.eta_charge, cfg.eta_discharge, charge=charge, band=band)
            ab = ab[ab.index.isin(tix)]
            t = ab.index
            c = {"h": dur, "full_mwh": round(float(capx * cfg.eta_discharge), 2), "mw": round(float(pwx), 2),
                 "mwh": round(float(capx), 2), "band": list(band), "charge": list(charge), "periods": {}}
            for p in P:
                m = (t.year == p["year"]) & ((t.month == p["month"]) if p["month"] else True)
                a_ = abendband.aggregate(ab[m])
                if a_:
                    c["periods"][p["key"]] = a_
            if dur == 2 and charge == (10, 15):
                out["abend_hours"] = {p["key"]: abendband.hour_histogram(
                    ab[(t.year == p["year"])]) for p in P if p["month"] is None}
            cases[f"{dur}h|{charge[0]}-{charge[1]}"] = c
    if cases:
        out["abend"] = {"cases": cases, "hours": out.pop("abend_hours", {})}
    # mittlerer Tagesgang der Referenzanlage je Kalendermonat (fuer die Beispiele zum geformten Profil)
    t = df.index.tz_localize(None)
    ok = df["pv_fc_mw"].notna()
    for mth in range(1, 13):
        m = ok & (t.month == mth)
        if m.sum() > 20 * 96:
            hh = df["pv_fc_mw"][m].groupby(t[m].hour).mean()
            out["shape"][f"{mth:02d}"] = arr(hh.reindex(range(24)).fillna(0.0), 2)
    return out


def columnar(d: dict, keys: list[str]) -> dict:
    """{Zeitraum: {Feld: Wert}} -> {Feld: [Wert je Zeitraum]}; spart die wiederholten Feldnamen."""
    if not d:
        return {}
    fields = list(next(iter(d.values())).keys())
    return {f: [(d[k].get(f) if k in d else None) for k in keys] for f in fields}


def split_site(sp: dict, keys: list[str]) -> tuple[dict, dict, list]:
    """Standortdaten in Kern (bleibt in der Seite) und Tagesdaten (eigene Datei, wird nachgeladen) teilen."""
    daily = {"dev_vol_pct": sp.pop("dev_vol_pct"), "detail": sp.pop("detail"), "variants": {}, "pap_mv_pv": None}
    sp.pop("dev_profile_pct", None)
    for ck, v in sp["variants"].items():
        daily["variants"][ck] = v.pop("daily")
        v["periods"] = columnar(v["periods"], keys)
    if sp["pap"]:
        daily["pap_mv_pv"] = sp["pap"].pop("daily")["mv_pv"]
        sp["pap"]["periods"] = columnar(sp["pap"]["periods"], keys)
    sp["dev"] = columnar(sp["dev"], keys)
    if sp.get("abend"):
        for c in sp["abend"]["cases"].values():
            c["periods"] = columnar(c["periods"], keys)
    names, addons = {}, []
    for b in sp["bridge"].values():
        b.pop("deductions", None)
        b.pop("fair_price", None)
        for st in b["steps"]:
            names[st["short"]] = st.pop("name")
        addons = [x["name"] for x in b["addons"]]
        b["addons"] = [x["value"] for x in b["addons"]]
    return daily, names, addons


def home_payload(sites: dict, cfg: model.Config, P: list[dict], dates: list[str], deals: dict) -> dict:
    """Alles, was die Startseite zeigt: Kennzahlen, Monatsreihe, Wertbruecke, Vertragszeilen."""
    site = next(iter(sites))
    sp = sites[site]
    ckey = cfg.default_variant.split("_", 1)[1]
    v = sp["variants"][ckey]
    year = [p for p in P if p["month"] is None][-1]
    months = [p for p in P if p["month"] is not None][-13:]
    dl = deals.get("deals", []) if isinstance(deals, dict) else []
    rows = sorted(dl, key=lambda d: d.get("date") or "", reverse=True)
    pick = rows[:4]                                                      # neueste zuerst
    slim = lambda d: {"seller": d["seller"], "buyer": d["buyer"], "project": d["project"], "pv_mwp": d.get("pv_mwp"),   # noqa: E731
                      "bess_mw": d.get("bess_mw"), "bess_mwh": d.get("bess_mwh"), "term_years": d.get("term_years"),
                      "start": d.get("start"), "settlement": d.get("settlement"), "date": d.get("date"),
                      "pioneer": bool(d.get("pioneer"))}
    b = sp["bridge"].get(year["key"], {})
    return {"last_day": dates[-1], "site": sp["kurz"], "zone": sp["name"], "year": year,
            "pv_mwp": cfg.pv_mwp, "mw": v["mw"], "mwh": v["mwh"],
            "fig": v["periods"].get(year["key"]),
            "months": [{"key": p["key"], "label": p["label"], "partial": p["partial"],
                        **{k: (v["periods"].get(p["key"]) or {}).get(k) for k in ("mv_hyb", "mv_pv", "base")}} for p in months],
            "bridge": [{"short": s["short"], "name": s["name"], "value": s["value"], "kind": s["kind"]} for s in b.get("steps", [])],
            "buyer_price": b.get("buyer_price"), "imbalance": b.get("imbalance"),
            "deals": [slim(d) for d in pick], "n_deals": len(dl), "n_chains": len(deals.get("chains", [])) if isinstance(deals, dict) else 0,
            "first_deal": min((d["date"] for d in dl if d.get("date")), default=None)}


def _site(args):
    """Ein Standort, eigener Prozess: Profil bauen und alle Konfigurationen rechnen."""
    site, nat, store, rb, cfg, variants = args
    if site == NATIONAL:
        zf = nat[["price", "pv_fc", "pv_act", "installed_mw"]].copy()
        zf.attrs["share"] = 1.0
    else:
        zf = smard.zone_frame(nat, store, site)
    attrs = dict(zf.attrs)
    zf["rebap"] = rb
    cov = zf[["pv_fc", "pv_act"]].notna().mean().mul(100).round(1).to_dict()
    dc = model.DispatchCache(HERE / ".cache" / "dispatch")
    res = model.compute(zf, cfg, variants=variants, cache=dc, tag=site)
    print(f"{site}: fertig, Abdeckung {cov}, Jahre aus dem Zwischenspeicher {dc.hits}, neu gerechnet {dc.misses}", flush=True)
    return site, res, attrs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--store", default=str(HERE / "data" / "smard.json.gz"))
    ap.add_argument("--rebap", default=str(HERE / "data" / "rebap.json.gz"))
    ap.add_argument("--out", default=str(HERE / "output"))
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--fetch", action="store_true", help="Datenbasis vor dem Lauf fortschreiben")
    ap.add_argument("--quick", action="store_true", help="nur die Standardkonfiguration rechnen")
    ap.add_argument("--sites", default="", help="nur diese Profile rechnen und zwischenspeichern, z. B. deutschland,50hertz")
    ap.add_argument("--cached", action="store_true", help="Standorte aus dem Zwischenspeicher uebernehmen")
    ap.add_argument("--home", default="", help="Zieldatei der Startseite (Standard: <out>/home.html)")
    ap.add_argument("--index-url", default="index.html", help="Adresse der Indexseite, wie die Startseite sie verlinkt")
    ap.add_argument("--inline", action="store_true", help="Tagesdaten in die Seite einbetten (eine einzige Datei)")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    a = ap.parse_args()

    cfg = model.Config.load(a.config)
    if a.fetch:
        smard.update(a.store, start=a.start)
        try:
            rebap.update(a.rebap, start=a.start)
        except Exception as e:  # noqa: BLE001  -- reBAP ist Zusatz: ohne ihn greift die Annahme
            print(f"reBAP nicht aktualisiert: {e}")
        if os.environ.get("NT_CLIENT_ID") and os.environ.get("NT_CLIENT_SECRET"):
            try:
                ch = marktwerte.update()
                print(f"Amtliche Monatswerte: {'geaendert ' + ', '.join(ch) if ch else 'unveraendert'}")
            except Exception as e:  # noqa: BLE001
                print(f"Amtliche Monatswerte nicht aktualisiert: {e}")
        else:
            print("Amtliche Monatswerte: keine Zugangsdaten, Datei bleibt unveraendert")
    store = smard.load(a.store)
    nat = smard.national_frame(store, smard.installed_monthly(store), start=a.start)
    # Day-Ahead-Preise für morgen stehen ab Mittag fest; gerechnet wird höchstens bis heute.
    morgen = pd.Timestamp.now(tz=smard.TZ).normalize() + pd.Timedelta(days=1)
    nat = nat[nat.index < morgen]
    rb = rebap.series(rebap.load(a.rebap), nat.index)
    print(f"Datenbasis {nat.index[0].date()} bis {nat.index[-1].date()}, Abdeckung in %: "
          f"{nat.notna().mean().mul(100).round(1).to_dict()}")
    print(f"reBAP: {rb.notna().mean() * 100:.1f} % des Zeitraums, bis {rb.dropna().index[-1].date() if rb.notna().any() else '-'}")

    off0 = load_content("marktwerte_amtlich")
    off_solar = {k: v["solar"] for k, v in (off0.get("values", {}) if isinstance(off0, dict) else {}).items() if v.get("solar")}
    cfg.peakiness_by_year = model.calibrate_peakiness(nat, off_solar)
    print(f"Formkorrektur je Jahr: {cfg.peakiness_by_year}")

    variants = None
    if a.quick:
        t, r, d, g = cfg.default_variant.split("_")
        variants = [model.Plant(t, float(r), float(d.rstrip("h")), float(g))]
    t0 = time.time()
    # Zwischenspeicher je Standort: --sites rechnet nur die genannten und legt sie ab,
    # --cached setzt die Seite aus dem Zwischenspeicher zusammen (lange Laeufe in Etappen).
    cache = HERE / ".cache"
    cache.mkdir(exist_ok=True)
    todo = [x for x in (a.sites.split(",") if a.sites else PROFILES) if x in PROFILES]
    done = []
    if a.cached:
        todo = [x for x in PROFILES if not (cache / f"{x}.pkl").exists()]
        done = [pickle.loads((cache / f"{x}.pkl").read_bytes()) for x in PROFILES if (cache / f"{x}.pkl").exists()]
    jobs = [(site, nat, store, rb, cfg, variants) for site in todo]
    if a.jobs > 1 and len(jobs) > 1:
        with mp.Pool(min(a.jobs, len(jobs))) as pool:
            new = pool.map(_site, jobs)
    else:
        new = [_site(j) for j in jobs]
    for item in new:
        (cache / f"{item[0]}.pkl").write_bytes(pickle.dumps(item))
    done += new
    if a.sites:
        print(f"Zwischengespeichert: {[x[0] for x in new]} in {time.time() - t0:.0f} s")
        return
    done.sort(key=lambda x: list(PROFILES).index(x[0]))
    if not a.quick:
        gone = model.DispatchCache(HERE / ".cache" / "dispatch").prune(t0 - 60)
        if gone:
            print(f"Zwischenspeicher: {gone} veraltete Dateien entfernt")
    results = {s: r for s, r, _ in done}
    attrs = {s: at for s, _, at in done}
    print(f"Gerechnet in {time.time() - t0:.0f} s")

    first = results[next(iter(results))]
    base0 = first["base"]
    index = base0.index[base0["baseload"].notna()]
    P = periods(index)
    dates = [t.strftime("%Y-%m-%d") for t in index]

    # national: Abgleich gegen die amtlichen Monatswerte
    off = load_content("marktwerte_amtlich")
    offv = off.get("values", {}) if isinstance(off, dict) else {}
    mper = nat.index.tz_localize(None).to_period("M")
    base_m = nat["price"].groupby(mper).mean()
    cnt_m = nat["price"].groupby(mper).count()
    mv_nat = model.market_value_solar(nat)
    national = []
    for m in base_m.index:
        k = str(m)
        full = cnt_m[m] >= (m.days_in_month * 96 - 8)
        o = offv.get(k, {})
        national.append({"month": k, "full": bool(full), "base": clean(base_m[m]), "mv_solar": clean(mv_nat.get(m)),
                         "off_spot": o.get("spot"), "off_solar": o.get("solar")})
    validation = {}
    t = model.validate_market_value(nat, cfg, {k: v["solar"] for k, v in offv.items() if v.get("solar")})
    if len(t):
        w = t["weight"]
        validation = {"rows": t.drop(columns=["weight"]).to_dict("records"),
                      "mae_pct": round(float(t["dev_cal_pct"].abs().mean()), 1),
                      "bias_pct": round(float((t["dev_cal_pct"] * w).sum() / w.sum()), 1),
                      "mae_raw_pct": round(float(t["dev_raw_pct"].abs().mean()), 1)}
        bs = [(r["base"], r["off_spot"]) for r in national if r["full"] and r["off_spot"]]
        if bs:
            validation["base_mae_pct"] = round(float(np.mean([abs(a_ / b_ - 1) * 100 for a_, b_ in bs])), 2)
            validation["base_months"] = len(bs)
        print(f"Abgleich: Marktwert Solar MAE {validation['mae_pct']} %, Bias {validation['bias_pct']:+.1f} %; "
              f"Baseload MAE {validation.get('base_mae_pct')} % ({validation.get('base_months')} Monate)")

    sites = {s: site_payload(s, r, cfg, index, P, attrs[s]) for s, r in results.items()}
    ckey = cfg.default_variant.split("_", 1)[1]
    payload = {
        "meta": {"generated": pd.Timestamp.now(tz=smard.TZ).strftime("%Y-%m-%d %H:%M"),
                 "first_day": dates[0], "last_day": dates[-1],
                 "default_site": next(iter(sites)), "default_cfg": ckey,
                 "config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in dataclasses.asdict(cfg).items()},
                 "pv_mwac": round(cfg.pv_mwac, 2), "periods": P,
                 "rebap_last": rb.dropna().index[-1].strftime("%Y-%m-%d") if rb.notna().any() else None,
                 "official_source": off.get("source") if isinstance(off, dict) else None},
        "dates": dates,
        "base": {k: arr(base0[k].reindex(index), 2) for k in ("baseload", "neg_qh")},
        "national": national, "validation": validation, "sites": sites,
        "evening": abendband.evening_prices(nat["price"]),
        "deals": load_content("deals"), "policy": load_content("policy"),
        "wissen": load_content("vertragswissen"), "geo": load_content("deutschland"),
    }
    yk = [p["key"] for p in P if p["month"] is None][-1]
    for s, sp in sites.items():
        x = sp["variants"].get(ckey, {}).get("periods", {}).get(yk)
        if x:
            print(f"{yk} {s:<10} Baseload {x['base']:.1f} | Solar allein {x['mv_pv']:.1f} -> mit Speicher {x['mv_hyb']:.1f} "
                  f"EUR/MWh | Capture Rate {x['cr_pv']:.0f} -> {x['cr_hyb']:.0f} % | Mehrerloes {x['uplift_a']:.1f} T EUR/MW/a | "
                  f"MAE Tag {sp['dev'][yk]['mae_day']} %")

    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    home = home_payload(sites, cfg, P, dates, payload["deals"])
    # Notizen neben der Startseite ablegen; die Liste geht in Startseite und Indexseite (Policy-Verweise)
    hp = pathlib.Path(a.home) if a.home else out / "home.html"
    hp.parent.mkdir(parents=True, exist_ok=True)
    home["notes"] = payload["notes"] = notizen.build(hp.parent, home_url="../" + hp.name)
    shutil.copytree(HERE / "site" / "fonts", hp.parent / "fonts", dirs_exist_ok=True)   # selbst gehostete Schriften
    (hp.parent / "CNAME").write_text(og.SITE_URL.split("//", 1)[1] + "\n", encoding="utf-8")
    # Vorschaukarten
    fig, yr = home.get("fig") or {}, home["year"]
    f1 = lambda v: f"{v:.1f}".replace(".", ",") if v is not None else "–"                        # noqa: E731
    stand = ".".join(reversed(home["last_day"].split("-")))
    og.card_number(hp.parent / "og" / "home.png", f1(fig.get("mv_hyb")), "€/MWh",
                   f"Marktwert mit Speicher, Profil {home['site']}, {yr['year']}" + (f" bis {stand}" if yr.get("partial") else ""),
                   [("Solar allein", f1(fig.get("mv_pv")) + " €/MWh", og.SOLAR), ("Baseload", f1(fig.get("base")) + " €/MWh", og.MUTED)])
    og.card_text(hp.parent / "og" / "vertrag.png", "Vom Wert zum Vertrag", "Wie aus dem Marktwert ein Preis für den Abnehmer wird", "Settlement-Logik, Prognoserisiko und Abendband")
    og.card_text(hp.parent / "og" / "markt.png", "Markt", "Gezeichnete Verträge mit Solar und Speicher in Deutschland", "Register, Vertragsketten, Rahmenbedingungen, Notizen")
    og.card_text(hp.parent / "og" / "methodik.png", "Methodik", "Offen gerechnet, gegen amtliche Werte geprüft", "Datenquellen, Rechenweg und Datenprüfung")
    og.card_text(hp.parent / "og" / "allgemein.png", "", "Was ein Solarpark mit Speicher am Markt wirklich wert ist", "Täglich nachgerechnet aus öffentlichen Daten")
    notizen.build_pages(hp.parent, home_url=hp.name, contact=os.environ.get("HYBRIDWERT_KONTAKT", "info@hybridwert.de"))
    # Kern und Tagesdaten trennen: Der Kern steht in der Seite, die Tagesdaten je Standort
    # liegen als eigene Datei daneben und werden erst geladen, wenn der Standort gewaehlt ist.
    keys = [p["key"] for p in P]
    daily = {}
    for s, sp in sites.items():
        daily[s], names, addons = split_site(sp, keys)
        payload["meta"]["bridge_names"], payload["meta"]["addon_names"] = names, addons
    dump = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)        # noqa: E731
    esc = lambda t: t.replace("</", "<\\/")                                           # noqa: E731
    blob = dump(payload)
    for old in out.glob("daily-*.json"):
        old.unlink()
    sizes = {}
    for s, dd in daily.items():
        txt = dump(dd)
        sizes[s] = len(txt)
        if not a.inline:
            (out / f"daily-{s}.json").write_text(txt, encoding="utf-8")
    html = (HERE / "template.html").read_text(encoding="utf-8").replace("/*__DATA__*/null", esc(blob))
    html = html.replace("/*__DAILY__*/null", esc(dump(daily)) if a.inline else "null")
    # Vier Seiten aus einer Vorlage; welche Abschnitte sichtbar sind, steuert data-page
    sub = a.index_url.rsplit("/", 1)[0] + "/" if "/" in a.index_url else ""
    pages_meta = {
        "wert": ("Marktwert von Solar mit Speicher · Hybridwert", "Was eine Solaranlage mit Batteriespeicher am Day-Ahead-Markt erlöst, im Vergleich zu Solar allein. Täglich aus öffentlichen Daten nachgerechnet.", "index.html", "/og/home.png"),
        "vertrag": ("Vom Wert zum Vertrag · Hybridwert", "Wie aus dem Marktwert ein Preis für den Abnehmer wird: Settlement-Logik, Prognoserisiko und Abendband.", "vertrag.html", "/og/vertrag.png"),
        "markt": ("Markt · Hybridwert", "Gezeichnete Verträge mit Solar und Speicher in Deutschland, Vertragsketten, Rahmenbedingungen und Notizen.", "markt.html", "/og/markt.png"),
        "methodik": ("Methodik · Hybridwert", "Datenquellen, Rechenweg und Prüfung gegen die amtlichen Marktwerte.", "methodik.html", "/og/methodik.png"),
    }
    for page, (t, d, fname, img) in pages_meta.items():
        page_html = html.replace("__PAGE__", page).replace("<!--__OG__-->", og.meta(t, d, "/" + sub + fname, img))
        (out / fname).write_text(notizen.with_stats(page_html), encoding="utf-8")
    (out / "data.json").write_text(blob, encoding="utf-8")
    hsrc = (HERE / "site" / "index.html").read_text(encoding="utf-8")
    hp.write_text(notizen.with_stats(hsrc.replace("/*__HOME__*/null", esc(dump(home))).replace("__INDEX_URL__", a.index_url)
                                    .replace("<!--__OG__-->", og.meta("Hybridwert: Marktwert von Solar mit Speicher", "Täglich nachgerechneter Benchmark aus öffentlichen Daten: was ein Solarpark mit Batteriespeicher am Markt wert ist, und wie hybride Stromlieferverträge darauf aufbauen.", "/", "/og/home.png"))
                                    .replace("__INDEX_DIR__", a.index_url.rsplit("/", 1)[0] + "/" if "/" in a.index_url else "")), encoding="utf-8")
    print(f"Fertig: {out / 'index.html'} ({len(html) / 1e6:.2f} MB, Tagesdaten je Standort "
          f"{', '.join(f'{v / 1e6:.2f}' for v in sizes.values())} MB{', eingebettet' if a.inline else ''}); Startseite {hp}")


if __name__ == "__main__":
    main()
