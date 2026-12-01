"""Pruefungen des Rechenkerns. Aufruf: python tests/test_model.py"""
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import demo_snapshot  # noqa: E402
import model  # noqa: E402

DT = model.DT


def cfg(**kw):
    c = model.Config(max_cycles_per_day=10, lookahead_hours=0, eta_charge=1.0, eta_discharge=1.0)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_arbitrage_and_efficiency():
    # 1 h PV mit 10 MW bei 10 EUR/MWh, danach 1 h ohne PV bei 100 EUR/MWh
    price = np.r_[np.full(4, 10.0), np.full(4, 100.0)]
    pv = np.r_[np.full(4, 10.0), np.zeros(4)]
    day = np.zeros(8, dtype=np.int64)
    r = model.dispatch(price, price, pv, day, 0.0, 10.0, 40.0, 18.0, cfg(), False)
    assert abs(((r["g"] + r["d"]) * price).sum() * DT - 1000.0) < 1e-3
    c2 = cfg(eta_charge=0.9, eta_discharge=0.9)
    r = model.dispatch(price, price, pv, day, 0.0, 10.0, 40.0, 18.0, c2, False)
    assert abs(((r["g"] + r["d"]) * price).sum() * DT - 810.0) < 1e-3   # 10 MWh * 0.81 * 100


def test_negative_price_and_grid_limit():
    price = np.r_[np.full(4, -50.0), np.full(4, 80.0)]
    pv = np.r_[np.full(4, 18.0), np.full(4, 12.0)]
    c = cfg()
    r = model.dispatch(price, price, pv, np.zeros(8, dtype=np.int64), 0.0, 10.0, 40.0, 18.0, c, False)
    assert r["g"][:4].max() < 1e-6                              # keine Einspeisung bei negativem Preis
    assert abs(r["c"][:4].sum() * DT - 6.0) < 1e-6              # laedt nur, was spaeter durchpasst
    assert (r["g"] + r["d"]).max() <= 18.0 + 1e-6
    assert abs(r["d"].sum() * DT - 6.0) < 1e-6


def test_green_never_charges_from_grid():
    price = np.r_[np.full(8, 5.0), np.full(8, 200.0)]
    pv = np.zeros(16)
    r = model.dispatch(price, price, pv, np.zeros(16, dtype=np.int64), 0.0, 10.0, 40.0, 18.0, cfg(), False)
    assert r["c"].max() < 1e-6 and r["d"].max() < 1e-6 and r["n"].max() < 1e-6


def test_grey_charges_from_grid():
    price = np.r_[np.full(8, 5.0), np.full(8, 200.0)]
    pv = np.zeros(16)
    c = cfg()
    r = model.dispatch(price, price, pv, np.zeros(16, dtype=np.int64), 0.0, 10.0, 40.0, 18.0, c, True)
    bought = r["n"].sum() * DT
    assert bought > 1e-3
    assert abs(r["d"].sum() * DT - bought) < 1e-3               # Wirkungsgrad 1 in dieser Konfiguration
    rev = ((r["g"] + r["d"]) * price - r["n"] * price).sum() * DT
    assert abs(rev - bought * 195.0) < 1e-2


def test_cycle_limit():
    price = np.r_[np.full(8, 5.0), np.full(8, 200.0)]
    pv = np.r_[np.full(8, 3.0), np.zeros(8)]
    c = cfg(max_cycles_per_day=0.05)
    r = model.dispatch(price, price, pv, np.zeros(16, dtype=np.int64), 0.0, 10.0, 40.0, 18.0, c, False)
    assert r["d"].sum() * DT / c.eta_discharge <= 0.05 * 40.0 + 1e-6


def test_premium_rule():
    """Die Praemie ist abschaltbar und im Index aus; die Rechenregel wird trotzdem geprueft."""
    idx = pd.date_range("2026-06-01", periods=8, freq="15min", tz=demo_snapshot.TZ)
    df = pd.DataFrame({"price": [-10.0, 20.0, 20.0, 20.0, 20.0, 20.0, 20.0, 20.0],
                       "pv_act": np.full(8, 100.0)}, index=idx)
    c = model.Config(aw_eur_mwh=50.0, market_premium=True)
    p = model.premium_per_mwh(df, c)
    mv = float(model.market_value_solar(df).iloc[0])
    assert abs(mv - df["price"].mean()) < 1e-9                  # gleiche Mengen -> Mittelwert
    assert p.iloc[0] == 0.0                                     # keine Praemie bei negativem Preis
    assert abs(p.iloc[1] - (50.0 - mv)) < 1e-9
    assert (model.premium_per_mwh(df, model.Config(market_premium=False)) == 0).all()
    assert model.Config().market_premium is False, "Foerderung ist im Index standardmaessig aus"


def test_pipeline_invariants():
    snap = pathlib.Path(__file__).resolve().parents[1] / "data" / "demo.json.gz"
    if not snap.exists():
        print("  (uebersprungen: data/demo.json.gz fehlt)")
        return
    c = model.Config.load(str(pathlib.Path(__file__).resolve().parents[1] / "config.json"))
    c.backtest_days = 120
    df = demo_snapshot.load_frame(str(snap))
    res = model.compute(df, c, variants=[model.Plant("gruen", 50, 2, 100), model.Plant("grau", 50, 2, 100)])
    q = res["df"]
    for key, v in res["variants"].items():
        pw, cap, grid = v["sizes"]
        grey = v["plant"].storage_type == "grau"
        col = "pv_act_mw" if key.endswith("pap") else "pv_fc_mw"
        disp = model.run_variant(q["price"].to_numpy() + (0 if grey else model.premium_per_mwh(q, c).to_numpy()),
                                 q["price"].to_numpy(), q[col].to_numpy(),
                                 q.index.normalize().as_unit("s").asi8.astype(np.int64),
                                 pw, cap, grid, c, grey)
        m = ~np.isnan(disp["g"].to_numpy())
        g, cc, d, n, s = (disp[k].to_numpy()[m] for k in ("g", "c", "d", "n", "s"))
        pv = q[col].to_numpy()[m]
        assert (g + cc <= pv + 1e-6).all(), key                 # nur PV-Strom in Erzeugung und Ladung
        assert (g + d <= grid + 1e-6).all(), key                # Netzanschluss
        assert (s >= -1e-6).all() and (s <= cap + 1e-6).all(), key
        assert (cc + n <= pw + 1e-6).all(), key
        if not grey:
            assert n.max() < 1e-9, key                          # Gruenstromspeicher laedt nie aus dem Netz
        d_ = v["daily"]
        assert (d_["cycles"].dropna() <= c.max_cycles_per_day + 1e-6).all(), key
        assert d_["discharge"].sum() <= d_["charge"].sum() * c.eta_charge * c.eta_discharge + 1e-3, key
        assert d_["rev"].sum() >= d_["ref_rev"].sum() - 1e-6, key   # Speicher kann nicht schaden
    print("  Flottenertrag kWh/kWp:", res["meta"]["fleet_yield_kwh_per_kwp"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)


def test_smard_merge_keeps_history_and_overwrites_recent():
    import smard
    old = {"t0": 10, "v": [1.0, 2.0, 3.0]}
    rows = [[12 * smard.QH_MS, 3.5], [14 * smard.QH_MS, 4.0], [11 * smard.QH_MS, None]]
    m = smard.merge(old, rows)
    assert m["t0"] == 10
    assert m["v"] == [1.0, 2.0, 3.5, None, 4.0]    # juengerer Wert ersetzt, None loescht nichts, Raster lueckenlos


def test_smard_update_only_fetches_recent_weeks(tmp_path):
    import smard
    week = 7 * 86_400_000
    weeks = [1_546_210_800_000 + i * week for i in range(6)]
    calls = []

    def fake(url):
        calls.append(url)
        if "index_quarterhour" in url:
            return {"timestamps": weeks}
        if "index_year" in url:
            return {"timestamps": []}
        ts = int(url.rsplit("_", 1)[1].split(".")[0])
        return {"series": [[ts + i * smard.QH_MS, 1.0] for i in range(4)]}

    path = str(tmp_path / "z.json.gz")
    smard.update(path, start="2019-01-01", fetch=fake)
    first = len([c for c in calls if "_quarterhour_" in c])
    calls.clear()
    smard.update(path, start="2019-01-01", fetch=fake)
    second = len([c for c in calls if "_quarterhour_" in c])
    n = len(smard.series_plan())
    assert first == 6 * n and second < first        # zweiter Lauf laedt nur das Ende nach
    assert smard.last_known(smard.load(path)["series"]["TenneT_act"]) is not None


def test_rebap_parse_csv():
    import rebap
    txt = "Datum;Zeitzone;von;bis;Einheit;reBAP unterdeckt;reBAP ueberdeckt\r\n30.09.2026;UTC;22:00;22:15;EUR/MWh;136,02;136,02\r\n30.09.2026;UTC;22:15;22:30;EUR/MWh;-1.234,50;-1.234,50\r\n"
    d = rebap.parse_csv(txt)
    ks = sorted(d)
    assert len(ks) == 2 and ks[1] - ks[0] == 1 and d[ks[0]] == 136.02 and d[ks[1]] == -1234.5


def test_rebap_parse_csv_api_layout():
    import rebap
    txt = "Datum;von;Zeitzone von;bis;Zeitzone bis;reBAP unterdeckt;reBAP ueberdeckt\n01.10.2026;00:00;UTC;00:15;UTC;55,10;55,10\n"
    d = rebap.parse_csv(txt)
    assert list(d.values()) == [55.1]


def test_rebap_update_survives_rejected_range(tmp_path):
    """Lehnt die Quelle einen Zeitraum ab, der in die Zukunft reicht, wird tageweise bis zum letzten Tag geladen."""
    import pandas as pd
    import rebap
    today = pd.Timestamp.now(tz=rebap.TZ).tz_localize(None).normalize()
    last_pub = today - pd.Timedelta(days=10)

    def fake(a, b):
        a, b = pd.Timestamp(a), pd.Timestamp(b)
        if b > last_pub + pd.Timedelta(days=1):
            if (b - a).days > 1 or a > last_pub:
                raise RuntimeError("HTTP 500")
        head = "Datum;Zeitzone;von;bis;Einheit;reBAP unterdeckt;reBAP ueberdeckt"
        rows = [f"{d:%d.%m.%Y};UTC;12:00;12:15;EUR/MWh;10,00;10,00" for d in pd.date_range(a, b - pd.Timedelta(days=1))]
        return "\n".join([head] + rows)

    st = rebap.update(str(tmp_path / "r.json.gz"), start=(today - pd.Timedelta(days=50)).strftime("%Y-%m-%d"), fetch=fake)
    last = pd.Timestamp(st["t"][-1] * rebap.QH_MS, unit="ms").normalize()
    assert last == last_pub and len(st["t"]) == 41


def test_dispatch_cache_reproduces_uncached_run(tmp_path):
    """Fahrplan mit Zwischenspeicher == Fahrplan ohne; geaenderte Eingaben treffen den Speicher nicht."""
    import numpy as np
    import pandas as pd
    idx = pd.date_range("2023-12-28", "2025-01-04 23:45", freq="15min", tz="Europe/Berlin")
    rng = np.random.default_rng(1)
    hours = np.asarray(idx.hour + idx.minute / 60, dtype=float)
    price = np.asarray(60 + 40 * np.sin((hours - 13) / 24 * 2 * np.pi) + rng.normal(0, 8, len(idx)), dtype=float)
    pv = np.asarray(np.clip(np.sin((hours - 6) / 12 * np.pi), 0, None) * 15 * rng.uniform(0.3, 1.0, len(idx)), dtype=float)
    day = idx.normalize().as_unit("s").asi8.astype(np.int64)
    cfg = model.Config()
    args = (price, price, pv, day, 9.0, 18.0, 18.0, cfg, False)
    plain = model.run_variant(*args)
    dc = model.DispatchCache(tmp_path)
    first = model.run_variant(*args, years=idx.year.to_numpy(), cache=dc, tag="t")
    assert dc.hits == 0 and len(list(tmp_path.glob("*.npz"))) == 2          # 2023 und 2024 abgelegt, 2025 nicht
    again = model.run_variant(*args, years=idx.year.to_numpy(), cache=dc, tag="t")
    assert dc.hits == 2
    for k in ("g", "c", "d", "s", "prov"):
        assert np.allclose(plain[k], first[k], equal_nan=True) and np.array_equal(first[k], again[k], equal_nan=True)
    price2 = price.copy()
    price2[np.asarray(idx.year == 2024)] += 1.0
    dc2 = model.DispatchCache(tmp_path)
    model.run_variant(price2, price2, pv, day, 9.0, 18.0, 18.0, cfg, False, years=idx.year.to_numpy(), cache=dc2, tag="t")
    assert dc2.hits <= 1 and dc2.misses >= 1                                # 2024 neu, 2023 hoechstens ueber die Vorausschau


def test_marktwerte_parse_and_update(tmp_path):
    import json
    import marktwerte
    txt = ("Monat;MW-EPEX in ct/kWh;MW Wind Onshore in ct/kWh;PM Wind Onshore fernsteuerbar in ct/kWh;MW Wind Offshore in ct/kWh;"
           "PM Wind Offshore fernsteuerbar in ct/kWh;MW Solar in ct/kWh;PM Solar fernsteuerbar in ct/kWh\n"
           "1/2025;11,414;8,506;;9,702;;11,511;\n10/2026;16,927;12,202;;14,562;;13,390;\n11/2026;;;;;;;\n")
    d = marktwerte.parse(txt)
    assert d == {"2025-01": {"spot": 114.14, "solar": 115.11}, "2026-10": {"spot": 169.27, "solar": 133.9}}
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"unit": "EUR/MWh", "values": {"2025-01": {"spot": 114.14, "solar": 115.11}, "2019-01": {"spot": 1.0, "solar": 2.0}}}))
    assert marktwerte.update(p, fetch=lambda *a: txt) == ["2026-10"]
    v = json.loads(p.read_text())["values"]
    assert list(v) == ["2019-01", "2025-01", "2026-10"] and v["2019-01"]["spot"] == 1.0
    assert marktwerte.update(p, fetch=lambda *a: txt) == []


def test_abendband_daily_and_aggregate():
    """Speicher fuellt sich mittags bis zur Kapazitaet; teuerste Viertelstunden >= gleichmaessig; Fehlmenge aus Prognose minus Ist."""
    import numpy as np
    import pandas as pd
    import abendband
    idx = pd.date_range("2026-06-01", "2026-06-02 23:45", freq="15min", tz="Europe/Berlin")
    h = np.asarray(idx.hour, dtype=float)
    price = np.where((h >= 17) & (h < 22), 100 + 20 * (h - 17), 50.0)
    pv_fc = np.where((h >= 8) & (h < 18), 15.0, 0.0)
    pv_act = pv_fc.copy()
    pv_act[(idx.day == 2) & (h >= 10) & (h < 15)] = 2.0          # zweiter Tag: mittags trueb
    df = pd.DataFrame({"price": price, "pv_fc_mw": pv_fc, "pv_act_mw": pv_act, "rebap": 200.0}, index=idx)
    d = abendband.daily(df, pw=9.0, cap=18.0, eta_c=1.0, eta_d=1.0)
    assert list(d["e_fc"].round(6)) == [18.0, 18.0]                # 9 MW x 5 h = 45 MWh moeglich, Kapazitaet 18
    assert abs(d["e_act"].iloc[1] - 10.0) < 1e-9                   # 2 MW x 5 h
    assert abs(d["short"].iloc[1] - 8.0) < 1e-9 and d["short"].iloc[0] == 0
    assert (d["top"] >= d["even"]).all() and abs(d["even"].iloc[0] - 140.0) < 1e-9
    assert abs(d["top"].iloc[0] - 170.0) < 1e-9                    # 18 MWh mit 9 MW = 2 h: 20-21 Uhr (160) und 21-22 Uhr (180)
    a = abendband.aggregate(d)
    assert a["full_pct"] == 100 and a["short_pct"] == 50 and a["form"] == 30.0
    assert abs(a["cost_rebap"] - round(8.0 * 200.0 / 36.0, 2)) < 1e-9
    assert abendband.hour_histogram(d)[5] == 100.0                 # 21 Uhr


def test_abendband_band_length_and_evening_prices():
    import numpy as np
    import pandas as pd
    import abendband
    idx = pd.date_range("2026-06-01", periods=96 * 2, freq="15min", tz="Europe/Berlin")
    h = idx.hour
    df = pd.DataFrame({"price": np.where(h >= 18, 100.0, 20.0), "pv_fc_mw": np.where((h >= 10) & (h < 15), 20.0, 0.0),
                       "rebap": 50.0}, index=idx)
    df["pv_act_mw"] = df["pv_fc_mw"] * 0.5
    d = abendband.daily(df, pw=9.0, cap=36.0, eta_c=1.0, eta_d=1.0, band=(18, 22))
    a = abendband.aggregate(d)
    assert int(d["band_q"].iloc[0]) == 16
    assert a["cost_rebap"] is not None                         # 4-Stunden-Band zaehlt als vollstaendig
    e = abendband.evening_prices(df["price"])
    assert e["hours"] == list(range(16, 23))
    assert e["v"]["2026"][6] == [20.0, 20.0, 100.0, 100.0, 100.0, 100.0, 100.0]
    assert e["v"]["2026"][0][2] == 100.0 and e["v"]["2026"][0][0] == 20.0 and e["v"]["2026"][1][0] is None


def test_smard_installed_monthly():
    import smard
    ms = lambda d: int(pd.Timestamp(d, tz=smard.TZ).timestamp() * 1000)
    store = {"installed": {"DE": [[ms("2024-01-01"), 1200.0], [ms("2025-01-01"), 2400.0]]}}
    inst = smard.installed_monthly(store, until="2025-07")
    assert inst["2024-01"] == 1200.0 and inst["2025-01"] == 2400.0
    assert 1200.0 < inst["2024-07"] < 2400.0                        # dazwischen interpoliert
    assert abs(inst["2025-07"] - (2400.0 + 1200.0 * 181 / 366)) < 1.0   # mit letztem Zuwachs fortgeschrieben
    assert smard.installed_monthly({"installed": {}}) == {}


def test_realise_grid_first_moves_shortfall_to_evening():
    """Fehlt mittags Solarstrom, laedt der Speicher weniger und die Fehlmenge erscheint abends."""
    c = model.Config(eta_charge=1.0, eta_discharge=1.0)
    price = np.array([20.0, 20.0, 150.0, 150.0])
    g = np.array([4.0, 4.0, 0.0, 0.0]); ch = np.array([4.0, 4.0, 0.0, 0.0]); d = np.array([0.0, 0.0, 4.0, 4.0])
    act = np.array([8.0, 6.0, 0.0, 0.0])              # zweite Viertelstunde 2 MW weniger als geplant
    out = model.realise_grid_first(act, price, g, ch, d, pw=10.0, cap=4.0, grid=20.0, cfg=c)
    assert np.allclose(out[:2], [4.0, 4.0])          # Netzfahrplan mittags gehalten
    assert abs((g + d - out)[2:].sum() - 2.0) < 1e-9  # Fehlmenge abends: 2 MW eine Viertelstunde lang


def test_entladeerloes_geht_an_den_ladetag():
    import numpy as np
    from model import _attribute_discharge
    c = np.array([4.0, 0, 0, 0]); d = np.array([0, 0, 0, 3.6])
    day = np.array([0, 0, 1, 1]); val = np.array([0, 0, 0, 360.0])
    out, later = _attribute_discharge(c, d, day, val, 0.9, 2)
    assert abs(out[0] - 360.0) < 1e-6 and out[1] == 0
    assert abs(later[0] - 360.0) < 1e-6
