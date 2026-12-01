"""Erzeugt einen SYNTHETISCHEN Snapshot (nur zum Testen ohne Netz) und liest ihn als Raster ein.

Die Werte sind erfunden und sagen nichts ueber den Markt aus.
  python tests/demo_snapshot.py data/demo.json.gz 2026-11-13
"""
import gzip
import json
import pathlib
import sys

import numpy as np
import pandas as pd

TZ = "Europe/Berlin"


def build(end_day: str, days: int = 380, seed: int = 11) -> dict:
    rng = np.random.default_rng(seed)
    end = pd.Timestamp(end_day, tz=TZ) + pd.Timedelta(days=1)
    idx = pd.date_range(end - pd.Timedelta(days=days), end, freq="15min", inclusive="left")
    doy = idx.dayofyear.to_numpy()
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60
    decl = 23.44 * np.sin(2 * np.pi * (doy - 81) / 365)
    lat = np.radians(51.0)
    cos_z = (np.sin(lat) * np.sin(np.radians(decl))
             + np.cos(lat) * np.cos(np.radians(decl)) * np.cos(np.radians(15 * (hour - 12.4))))
    clear = np.clip(cos_z, 0, None) ** 1.15
    dcode = pd.factorize(idx.normalize())[0]
    nd = dcode.max() + 1
    cloud = np.empty(nd); x = 0.0
    err = np.empty(nd); e = 0.0
    for i in range(nd):
        x = 0.6 * x + rng.normal(0, 0.8); cloud[i] = 0.25 + 0.6 / (1 + np.exp(-x))
        e = 0.3 * e + rng.normal(0, 0.08); err[i] = e
    inst = np.linspace(118_000, 133_000, len(idx))                 # MW DC
    wobble = 1 + 0.07 * np.sin(2 * np.pi * (hour - 9) / 9 + dcode)
    potential = inst * clear * cloud[dcode] * 0.80
    forecast = potential * (1 + err[dcode]) * wobble
    dow = idx.dayofweek.to_numpy()
    shape = 20 * np.exp(-((hour - 8) / 2.2) ** 2) + 34 * np.exp(-((hour - 19.5) / 2.4) ** 2) - 12 * np.exp(-((hour - 3.5) / 3) ** 2)
    noise = np.empty(len(idx)); z = 0.0
    for i in range(len(idx)):
        z = 0.97 * z + rng.normal(0, 3.0); noise[i] = z
    price = (95 + 15 * np.cos(2 * np.pi * (doy - 15) / 365) + shape
             - np.where(dow >= 5, 18, 0) - 0.00085 * forecast + noise)
    price = np.round(np.clip(price, -300, 800), 2)
    actual = np.where(price < 0, potential * 0.70, potential)
    iso = [t.isoformat() for t in idx]
    last_act = pd.Timestamp(end_day, tz=TZ)
    snap = {
        "meta": {"source": "SYNTHETISCHE TESTDATEN", "fetched": pd.Timestamp.now(tz=TZ).isoformat(),
                 "start": iso[0][:10], "end": end_day, "demo": True},
        "installed_pv_mw": {},
        "price": {t: float(v) for t, v in zip(iso, price)},
        "pv_fc": {t: round(float(v), 1) for t, v in zip(iso, forecast)},
        "pv_act": {t: round(float(v), 1) for t, v, ts in zip(iso, actual, idx) if ts < last_act},
    }
    for m, v in zip(idx.tz_localize(None).to_period("M"), inst):
        snap["installed_pv_mw"][str(m)] = round(float(v), 1)
    gap = (idx.normalize() == (last_act - pd.Timedelta(days=40)))
    for t, keep in zip(iso, ~(gap & (idx.hour >= 10) & (idx.hour < 15))):
        if not keep:
            snap["pv_act"].pop(t, None)
    return snap


def load_frame(path: str) -> pd.DataFrame:
    """Snapshot als Viertelstundenraster mit price, pv_fc, pv_act (MW) und installed_mw."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        snap = json.load(f)
    cols = {}
    for name in ("price", "pv_fc", "pv_act"):
        s = pd.Series(snap.get(name, {}), dtype=float)
        s.index = pd.DatetimeIndex(pd.to_datetime(s.index, utc=True, format="ISO8601")).tz_convert(TZ)
        cols[name] = s[~s.index.duplicated(keep="last")].sort_index()
    idx = cols["price"].index.union(cols["pv_fc"].index).union(cols["pv_act"].index)
    grid = pd.date_range(idx.min(), idx.max(), freq="15min", tz=TZ)
    df = pd.DataFrame({k: v.reindex(grid) for k, v in cols.items()}, index=grid)
    inst = pd.Series(snap.get("installed_pv_mw", {}), dtype=float)
    inst.index = pd.PeriodIndex(inst.index, freq="M")
    m = df.index.tz_localize(None).to_period("M")
    df["installed_mw"] = pd.Series(m.map(inst.sort_index().to_dict()), index=df.index).ffill().bfill()
    return df


if __name__ == "__main__":
    out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "data/demo.json.gz")
    day = sys.argv[2] if len(sys.argv) > 2 else pd.Timestamp.now(tz=TZ).strftime("%Y-%m-%d")
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        json.dump(build(day), f, separators=(",", ":"))
    print(f"Synthetischer Snapshot: {out} ({out.stat().st_size/1e6:.2f} MB)")
