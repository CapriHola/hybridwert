"""Rechenkern des Index.

Referenzanlage: PV-Anlage mit co-lokalisiertem Speicher hinter einem Netzanschluss.
Das PV-Profil ist das deutsche Flottenprofil, normiert ueber die installierte Leistung,
und auf die Referenzanlage skaliert.

Speichertypen
  gruen: laedt ausschliesslich aus der PV-Anlage. Die gelieferte Menge bleibt vollstaendig der
         Anlage zurechenbar, was fuer Herkunftsnachweise und stuendliches Matching zaehlt.
  grau:  darf auch aus dem Netz laden. Hoeherer Arbitragewert, aber die gelieferte Menge ist
         nicht mehr vollstaendig der Anlage zurechenbar.

Mengenbasis
  pay-as-nominated (PaN): Menge = Day-Ahead-Prognose der PV-Erzeugung.
  pay-as-produced  (PaP): Menge = gemessene PV-Erzeugung.

Benchmark mit perfekter Voraussicht ueber den Optimierungshorizont. Brutto, ohne
Degradation, Ausgleichsenergie, Netzentgelte, Vermarktungs- und Betriebskosten.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import pathlib

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import linprog

DT = 0.25
EPS = 1e-4          # Mini-Strafterm: kein Umwaelzen ohne Wertbeitrag


# --------------------------------------------------------------------------- Konfiguration

@dataclasses.dataclass
class Plant:
    """Eine Variante des Rasters."""
    storage_type: str        # "gruen" | "grau"
    ratio_pct: float         # Speicherleistung in % der Modulleistung (MWp), 50 % = 10 MW an 20 MWp
    duration_h: float        # 2 oder 4
    grid_pct: float          # Netzanschluss in % der PV-Leistung (AC)

    def key(self) -> str:
        return f"{self.storage_type}_{int(self.ratio_pct)}_{int(self.duration_h)}h_{int(self.grid_pct)}"

    def label(self) -> str:
        lade = "lädt nur aus der Anlage" if self.storage_type == "gruen" else "lädt auch aus dem Netz"
        return (f"Speicher {lade}, {int(self.ratio_pct)} % der Modulleistung, "
                f"{int(self.duration_h)} h, Netzanschluss {int(self.grid_pct)} %")

    def short(self) -> str:
        return ("nur Anlage" if self.storage_type == "gruen" else "auch Netz") + \
               f" · {int(self.ratio_pct)} % · {int(self.duration_h)} h · Netz {int(self.grid_pct)} %"


@dataclasses.dataclass
class Config:
    pv_mwp: float = 20.0
    dc_ac_ratio: float = 1.111          # 20 MWp an 18 MWac
    specific_yield_kwh_per_kwp: float | None = 1050.0   # None = Flottenertrag uebernehmen
    profile_peakiness: float = 1.2      # Formkorrektur, falls fuer ein Jahr kein kalibrierter Wert vorliegt
    peakiness_by_year: dict = dataclasses.field(default_factory=dict)   # {Jahr: Exponent}, siehe calibrate_peakiness
    eta_charge: float = 0.934
    eta_discharge: float = 0.934        # zusammen 87,2 % AC-AC inkl. Hilfsenergie; gleich wie im BET-Index (87,3 %)
    soh: float = 1.0
    max_cycles_per_day: float = 2.0
    lookahead_hours: int = 12
    aw_eur_mwh: float = 50.0            # anzulegender Wert der Marktpraemie
    imbalance_spread_eur_mwh: float = 40.0   # Kosten je MWh absoluter Prognoseabweichung
    trading_fee_eur_mwh: float = 2.0         # Vermarktungsentgelt
    margin_eur_mwh: float = 3.0              # Marge und Risikoabschlag des Vermarkters
    market_premium: bool = False       # Foerderung bleibt aussen vor: der Index zeigt Marktpreise
    backtest_days: int = 0                # 0 = gesamte Datenbasis
    detail_days: int = 30
    ratios_pct: tuple = (25.0, 50.0, 75.0)
    durations_h: tuple = (2.0, 4.0)
    grid_pct: tuple = (100.0, 50.0)
    storage_types: tuple = ("gruen",)          # nur Gruenstromspeicher; Netzladung bleibt im Rechenkern testbar
    default_variant: str = "gruen_50_2h_100"
    pap_variants: tuple = ("gruen_50_2h_100",)

    @classmethod
    def load(cls, path: str) -> "Config":
        with open(path) as f:
            raw = json.load(f)
        known = {f.name for f in dataclasses.fields(cls)}
        kw = {k: (tuple(v) if isinstance(v, list) else v) for k, v in raw.items() if k in known}
        return cls(**kw)

    @property
    def pv_mwac(self) -> float:
        return self.pv_mwp / self.dc_ac_ratio

    def variants(self) -> list[Plant]:
        out = []
        for st in self.storage_types:
            for r in self.ratios_pct:
                for d in self.durations_h:
                    for g in self.grid_pct:
                        out.append(Plant(st, r, d, g))
        return out

    def sizes(self, p: Plant) -> tuple[float, float, float]:
        """(Speicherleistung MW, Speicherkapazitaet MWh, Netzanschluss MW)."""
        pw = self.pv_mwp * p.ratio_pct / 100.0
        return pw, pw * p.duration_h * self.soh, self.pv_mwac * p.grid_pct / 100.0


# --------------------------------------------------------------------------- Referenzprofil

def reference_profile(df: pd.DataFrame, cfg: Config) -> tuple[pd.DataFrame, dict]:
    """Flottenprofil -> Leistung der Referenzanlage in MW.

    Schritt 1: Kapazitaetsfaktor = Flottenleistung / installierte Leistung des Monats.
    Schritt 2: Formkorrektur cf**gamma. In den gemessenen Flottendaten fehlen mittags Eigenverbrauch
      und Abregelung; das Profil ist dadurch flacher als die tatsaechliche Einspeisung. Gamma wird gegen die
      amtlichen Monatsmarktwerte Solar kalibriert (siehe validate_market_value).
    Schritt 3: Skalierung auf den spezifischen Ertrag der Referenzanlage.
    Prognose und Ist durchlaufen dieselben Schritte, damit die Abweichung erhalten bleibt.
    """
    out = df.copy()
    inst = out["installed_mw"]
    meta: dict = {}
    g = gamma_series(out.index, cfg)
    cf_fc = (out["pv_fc"] / inst).clip(lower=0) ** g
    cf_act = (out["pv_act"] / inst).clip(lower=0) ** g
    full = cf_fc.notna().groupby(out.index.normalize()).all()
    mask = full.reindex(out.index.normalize()).to_numpy()
    yield_shape = float(cf_fc.where(mask).mean() * 8760.0)          # Ertrag bei 1 MWp Referenz
    meta["fleet_yield_kwh_per_kwp"] = round(float((out["pv_fc"] / inst).where(mask).mean() * 8760.0), 1)
    meta["profile_peakiness"] = round(float(g.iloc[-1]), 2)
    meta["peakiness_by_year"] = {str(k): v for k, v in sorted(cfg.peakiness_by_year.items())}
    scale = pd.Series(float(cfg.pv_mwp), index=out.index)
    if cfg.specific_yield_kwh_per_kwp:
        # Je Kalenderjahr normieren: Der Flottenertrag je installiertem kW sinkt ueber die Jahre
        # (Eigenverbrauch, Abregelung, Zubau im Jahresverlauf) und schwankt mit dem Wetter. Beides
        # soll den Ertrag der Referenzanlage nicht bewegen. Volle Jahre: Ertrag des Jahres.
        # Angebrochenes Jahr: Ertrag der letzten 365 Tage, damit die Saison vollstaendig ist.
        cfm = cf_fc.where(mask)
        yrs = out.index.year
        last = out.index[-1]
        trailing = float(cfm[out.index > last - pd.Timedelta(days=365)].mean() * 8760.0)
        ymap = {}
        for y in sorted(set(yrs)):
            sel = yrs == y
            days = int(sel.sum() / 96)
            yy = float(cfm[sel].mean() * 8760.0) if days >= 360 else trailing
            ymap[int(y)] = yy if yy and yy == yy else yield_shape
        scale = scale * cfg.specific_yield_kwh_per_kwp / pd.Series(yrs.map(ymap), index=out.index).astype(float)
        meta["specific_yield_kwh_per_kwp"] = cfg.specific_yield_kwh_per_kwp
        meta["yield_norm"] = "kalenderjahr"
    else:
        meta["specific_yield_kwh_per_kwp"] = round(yield_shape, 1)
    out["pv_fc_mw"] = np.minimum(cf_fc * scale, cfg.pv_mwac)
    out["pv_act_mw"] = np.minimum(cf_act * scale, cfg.pv_mwac)
    meta["installed_mw_last"] = float(inst.dropna().iloc[-1]) if inst.notna().any() else None
    meta["clipped_share_pct"] = round(float((cf_act * scale > cfg.pv_mwac).mean() * 100), 2)
    return out, meta


def gamma_series(index: pd.DatetimeIndex, cfg: Config) -> pd.Series:
    """Exponent der Formkorrektur je Viertelstunde: der Wert des Kalenderjahres, sonst der Standardwert."""
    by = {int(k): float(v) for k, v in (cfg.peakiness_by_year or {}).items()}
    return pd.Series([by.get(int(y), float(cfg.profile_peakiness)) for y in index.year], index=index, dtype=float)


def calibrate_peakiness(df: pd.DataFrame, official: dict, lo: float = 0.9, hi: float = 1.5) -> dict:
    """Exponent je Kalenderjahr so waehlen, dass der nachgerechnete Marktwert Solar des Jahres
    (nationales Ist-Profil, energiegewichtet ueber die vollen Monate) den amtlichen trifft.

    Hintergrund: Bis 2023 trifft das unkorrigierte Flottenprofil die amtlichen Werte fast exakt.
    Seit 2024 liegt es zunehmend darueber, 2026 um mehrere Prozent. In den Messwerten fehlt dann
    Erzeugung in den Mittagsstunden; der Exponent stellt das Gewicht dieser Stunden wieder her.
    """
    d = df.dropna(subset=["price", "pv_act", "installed_mw"])
    m = d.index.tz_localize(None).to_period("M").astype(str)
    cf = (d["pv_act"] / d["installed_mw"]).clip(lower=0)
    out = {}
    for y in sorted(set(d.index.year)):
        months = [k for k, v in official.items() if k.startswith(str(y)) and v and (m == k).sum() >= 28 * 96]
        if not months:
            continue
        sel = {k: (m == k) for k in months}
        w = {k: float(d["pv_act"][sel[k]].sum()) for k in months}
        best, best_err = None, None
        for g in np.arange(lo, hi + 1e-9, 0.01):
            q = cf ** g
            bias = sum(w[k] * (float((d["price"][sel[k]] * q[sel[k]]).sum() / q[sel[k]].sum()) / official[k] - 1)
                       for k in months) / sum(w.values())
            if best_err is None or abs(bias) < best_err:
                best, best_err = round(float(g), 2), abs(bias)
        out[int(y)] = best
    return out


def validate_market_value(df: pd.DataFrame, cfg: Config, official: dict) -> pd.DataFrame:
    """Nachgerechneten Marktwert Solar gegen die amtlichen Monatswerte stellen.

    Die Nachrechnung nutzt dasselbe korrigierte Profil wie der Index. Bleibt die Abweichung
    klein, trifft die Formkorrektur den Wertverlauf der realen Anlagen.
    """
    d = df.dropna(subset=["price", "pv_act", "installed_mw"])
    m = d.index.tz_localize(None).to_period("M").astype(str)
    cf = (d["pv_act"] / d["installed_mw"]).clip(lower=0)
    q = cf ** gamma_series(d.index, cfg)
    rows = []
    for k, v in sorted(official.items()):
        s = (m == k)
        if s.sum() < 0.9 * len(d[m == k]) or not s.any():
            continue
        full_month = s.sum() >= 28 * 96
        if not full_month:
            continue
        raw = float((d["price"][s] * cf[s]).sum() / cf[s].sum())
        cal = float((d["price"][s] * q[s]).sum() / q[s].sum())
        rows.append({"month": k, "official": v, "raw": round(raw, 2), "calibrated": round(cal, 2),
                     "dev_raw_pct": round((raw / v - 1) * 100, 1),
                     "dev_cal_pct": round((cal / v - 1) * 100, 1),
                     "weight": float(d["pv_act"][s].sum())})
    t = pd.DataFrame(rows)
    return t


def market_value_solar(df: pd.DataFrame) -> pd.Series:
    """Monatlicher Marktwert Solar aus Preis und nationaler Ist-Erzeugung (EUR/MWh)."""
    ok = df["price"].notna() & df["pv_act"].notna()
    m = df.index.tz_localize(None).to_period("M")
    num = (df["price"] * df["pv_act"]).where(ok).groupby(m).sum(min_count=1)
    den = df["pv_act"].where(ok).groupby(m).sum(min_count=1)
    return num / den


def premium_per_mwh(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """Marktpraemie je MWh und Viertelstunde: max(0, AW - Marktwert Solar), nicht bei negativen Preisen."""
    if not cfg.market_premium:
        return pd.Series(0.0, index=df.index)
    mv = market_value_solar(df)
    mv = mv.ffill().bfill()
    m = df.index.tz_localize(None).to_period("M")
    per_month = (cfg.aw_eur_mwh - mv).clip(lower=0.0)
    p = pd.Series(m.map(per_month.to_dict()), index=df.index, dtype=float).fillna(0.0)
    return p.where(df["price"] >= 0, 0.0)


# --------------------------------------------------------------------------- Optimierung

def dispatch(price_eff: np.ndarray, price_raw: np.ndarray, pv: np.ndarray, day_id: np.ndarray,
             soc0: float, pw: float, cap: float, grid: float, cfg: Config, grey: bool) -> dict:
    """Lineares Programm ueber einen Horizont.

    Variablen je Viertelstunde: g (PV->Netz), c (PV->Speicher), d (Speicher->Netz),
    s (Fuellstand am Ende), bei Graustrom zusaetzlich n (Netz->Speicher).
    """
    T = len(price_eff)
    nvar = 5 if grey else 4
    I = sparse.identity(T, format="csr")
    Z = sparse.csr_matrix((T, T))
    cost = [-price_eff * DT, np.full(T, EPS), -price_eff * DT + EPS, np.zeros(T)]
    bounds = ([(0.0, float(min(p, grid))) for p in pv]
              + [(0.0, float(min(p, pw))) for p in pv]
              + [(0.0, pw)] * T + [(0.0, cap)] * T)
    if grey:
        cost.append(price_raw * DT + EPS)
        bounds += [(0.0, pw)] * T
    blocks = lambda *b: sparse.hstack(list(b) + [Z] * (nvar - len(b)), format="csr")   # noqa: E731
    days = np.unique(day_id)
    cyc = sparse.csr_matrix((np.full(T, DT / cfg.eta_discharge),
                             (np.searchsorted(days, day_id), np.arange(T))), shape=(len(days), T))
    rows = [sparse.hstack([I, I] + [Z] * (nvar - 2), format="csr"),                 # g + c <= pv
            sparse.hstack([I, Z, I] + [Z] * (nvar - 3), format="csr")]              # g + d <= Netzanschluss
    b_ub = [pv, np.full(T, grid)]
    if grey:
        rows.append(sparse.hstack([Z, I, Z, Z, I], format="csr"))                   # c + n <= Speicherleistung
        b_ub.append(np.full(T, pw))
        rows.append(sparse.hstack([Z, Z, Z, Z, I], format="csr"))                   # n <= Netzanschluss
        b_ub.append(np.full(T, grid))
    rows.append(sparse.hstack([sparse.csr_matrix((len(days), 2 * T)), cyc,
                               sparse.csr_matrix((len(days), (nvar - 3) * T))], format="csr"))
    b_ub.append(np.full(len(days), cfg.max_cycles_per_day * cap))
    A_ub = sparse.vstack(rows, format="csr")
    S = I - sparse.diags(np.ones(T - 1), -1, format="csr")
    eq = [Z, -cfg.eta_charge * DT * I, (DT / cfg.eta_discharge) * I, S]
    if grey:
        eq.append(-cfg.eta_charge * DT * I)
    A_eq = sparse.hstack(eq, format="csr")
    b_eq = np.zeros(T)
    b_eq[0] = soc0
    res = linprog(np.concatenate(cost), A_ub=A_ub, b_ub=np.concatenate(b_ub),
                  A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(f"Optimierung fehlgeschlagen: {res.message}")
    x = res.x
    out = {"g": x[:T], "c": x[T:2 * T], "d": x[2 * T:3 * T], "s": x[3 * T:4 * T]}
    out["n"] = x[4 * T:5 * T] if grey else np.zeros(T)
    return out


CACHE_VERSION = "2"        # erhoehen, wenn sich dispatch() oder run_variant() inhaltlich aendern


class DispatchCache:
    """Zwischenspeicher fuer Fahrplaene abgeschlossener Kalenderjahre.

    Schluessel ist ein Hash ueber alles, was den Fahrplan eines Jahres bestimmt: Preise, Erzeugung
    (einschliesslich der Vorausschau ins Folgejahr), Anfangsfuellstand, Anlagengroesse und die
    Parameter der Optimierung. Aendert sich eine Eingabe, etwa durch eine Datenkorrektur oder eine
    neue Kalibrierung, passt der Hash nicht mehr und das Jahr wird neu gerechnet.
    """

    def __init__(self, root):
        self.root = pathlib.Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.hits = self.misses = 0

    @staticmethod
    def key(arrays, scalars) -> str:
        h = hashlib.sha1(CACHE_VERSION.encode())
        for a in arrays:
            # auf sechs Nachkommastellen runden: Rechner mit anderem Prozessor liefern in der letzten
            # Stelle andere Summen, das soll den Schluessel nicht aendern
            h.update(np.round(np.nan_to_num(np.asarray(a, dtype=np.float64), nan=-9e9), 6).tobytes())
        h.update(json.dumps(scalars, sort_keys=True).encode())
        return h.hexdigest()[:20]

    def path(self, tag: str, year: int, key: str) -> pathlib.Path:
        return self.root / f"{tag}_{year}_{key}.npz"

    def load(self, tag: str, year: int, key: str):
        f = self.path(tag, year, key)
        if not f.exists():
            self.misses += 1
            return None
        try:
            z = np.load(f)
            out = {k: z[k] for k in z.files}
        except Exception:  # noqa: BLE001  -- beschaedigte Datei: neu rechnen
            self.misses += 1
            return None
        os.utime(f, None)                       # als benutzt markieren, siehe prune()
        self.hits += 1
        return out

    def save(self, tag: str, year: int, key: str, **arrays) -> None:
        tmp = self.root / f".{tag}_{year}_{key}.{os.getpid()}.tmp.npz"
        np.savez_compressed(tmp, **arrays)
        os.replace(tmp, self.path(tag, year, key))

    def prune(self, older_than: float) -> int:
        """Dateien entfernen, die seit `older_than` (Unixzeit) nicht benutzt wurden."""
        n = 0
        for f in self.root.glob("*.npz"):
            if f.stat().st_mtime < older_than:
                f.unlink()
                n += 1
        return n


def run_variant(price_eff: np.ndarray, price_raw: np.ndarray, pv: np.ndarray, day_code: np.ndarray,
                pw: float, cap: float, grid: float, cfg: Config, grey: bool,
                years: np.ndarray | None = None, cache: DispatchCache | None = None, tag: str = "") -> pd.DataFrame:
    """Rollierend je Liefertag, Horizont = Tag + Vorausschau, nur der Tag wird festgeschrieben.

    Mit `years` und `cache` werden abgeschlossene Kalenderjahre aus dem Zwischenspeicher gelesen;
    das letzte Jahr der Daten wird immer gerechnet.
    """
    n = len(price_eff)
    names = ("g", "c", "d", "s", "n")
    cols = {k: np.full(n, np.nan) for k in names}
    prov = np.zeros(n)
    ok = ~(np.isnan(price_eff) | np.isnan(pv))
    starts = np.flatnonzero(np.r_[True, day_code[1:] != day_code[:-1]])
    ends = np.r_[starts[1:], n]
    look = int(cfg.lookahead_hours / DT)
    yr = years[starts] if years is not None else np.zeros(len(starts), dtype=int)
    last_year = int(yr[-1]) if len(yr) else 0
    params = {"pw": pw, "cap": cap, "grid": grid, "grey": bool(grey), "eta_c": cfg.eta_charge,
              "eta_d": cfg.eta_discharge, "cyc": cfg.max_cycles_per_day, "look": cfg.lookahead_hours}
    soc = 0.0
    for y in dict.fromkeys(int(v) for v in yr):                 # Jahre in Reihenfolge
        sel = np.flatnonzero(yr == y)
        ra, rb = int(starts[sel[0]]), int(ends[sel[-1]])
        key = None
        if cache is not None and years is not None and y < last_year:
            hz = min(n, rb + look)
            key = cache.key((price_eff[ra:hz], price_raw[ra:hz], pv[ra:hz]), {**params, "soc": round(soc, 4)})
            got = cache.load(tag, y, key)
            if got is not None and len(got["g"]) == rb - ra:
                for k in names:
                    cols[k][ra:rb] = got[k]
                prov[ra:rb] = got["prov"]
                soc = float(got["soc_end"])
                continue
        for a, b in zip(starts[sel], ends[sel]):
            if not ok[a:b].all():
                soc = 0.0
                continue
            h = b
            while h < min(n, b + look) and ok[h]:
                h += 1
            r = dispatch(price_eff[a:h], price_raw[a:h], pv[a:h], day_code[a:h], min(soc, cap),
                         pw, cap, grid, cfg, grey)
            m = b - a
            for k in names:
                cols[k][a:b] = r[k][:m]
            prov[a:b] = float(h < b + look)
            soc = float(max(0.0, r["s"][m - 1]))
        if key is not None:
            cache.save(tag, y, key, soc_end=np.float64(soc), prov=prov[ra:rb], **{k: cols[k][ra:rb] for k in names})
    cols["prov"] = prov
    return pd.DataFrame(cols)


# --------------------------------------------------------------------------- Kennzahlen

def _attribute_discharge(c: np.ndarray, d: np.ndarray, day_id: np.ndarray, val: np.ndarray,
                         eta: float, n_days: int) -> tuple[np.ndarray, np.ndarray]:
    """Erloes der Entladung dem Tag zuordnen, an dem die Energie geladen wurde (FIFO).

    Ohne diese Zuordnung zeigt ein trueber Tag, an dem der Speicher die Energie vom Vortag
    abgibt, einen Marktwert je MWh weit ueber jedem Tagespreis, und der Ladetag steht bei null.
    val: Erloes je Viertelstunde fuer die entladene Energie. Rueckgabe: Erloes je Tag und der Teil
    davon, der erst an einem spaeteren Tag verkauft wurde.
    """
    out = np.zeros(n_days)
    later = np.zeros(n_days)
    queue: list[list[float]] = []          # [Tag, noch nicht entladene Energie AC-seitig geladen]
    for i in range(len(c)):
        if c[i] > 0:
            queue.append([day_id[i], c[i]])
        if d[i] > 0 and val[i] != 0:
            need = d[i] / eta                  # dafuer geladene Energie
            per = val[i] / need
            while need > 1e-9 and queue:
                take = min(need, queue[0][1])
                out[int(queue[0][0])] += take * per
                if queue[0][0] < day_id[i]:
                    later[int(queue[0][0])] += take * per
                queue[0][1] -= take
                need -= take
                if queue[0][1] <= 1e-9:
                    queue.pop(0)
            if need > 1e-9:                    # Anfangsbestand ohne bekannte Ladung: am Entladetag
                out[day_id[i]] += need * per
    return out, later


def _daily(df: pd.DataFrame, disp: pd.DataFrame, pv_col: str, prem: np.ndarray,
           cfg: Config, pw: float, cap: float, grid: float, grey: bool) -> pd.DataFrame:
    p = df["price"].to_numpy()
    pv = df[pv_col].to_numpy()
    day = df.index.normalize()
    valid = pd.Series(~(np.isnan(p) | np.isnan(pv)), index=df.index).groupby(day).all()
    g, c, d, nn = (disp[k].to_numpy() for k in ("g", "c", "d", "n"))
    exp = g + d
    # PV allein: Abregelung bei negativem Preis, Einspeisung auf den Netzanschluss begrenzt
    g0 = np.where(p >= 0, np.minimum(pv, grid), 0.0)
    prem_pv = 0.0 if grey else prem
    q = pd.DataFrame({
        "pv_potential": pv * DT,                                   # Erzeugungspotenzial der Anlage
        "ref_exp": g0 * DT,
        "ref_rev": (g0 * (p + prem_pv)) * DT,
        "exp": exp * DT,
        "rev": (exp * (p + prem_pv) - nn * p) * DT,
        "charge": (c + nn) * DT,
        "grid_charge": nn * DT,
        "discharge": d * DT,
        "spot_rev": (exp * p - nn * p) * DT,
    }, index=df.index)
    out = q.groupby(day).sum(min_count=1).where(valid)
    # Fuer Tageswerte: Entladeerloes dem Ladetag zuordnen. Summen ueber Zeitraeume bleiben bei "rev".
    days_u, day_id = np.unique(day.to_numpy(), return_inverse=True)
    dval = np.nan_to_num(d * (p + prem_pv)) * DT
    shifted, later = _attribute_discharge(np.nan_to_num(c + nn) * DT, np.nan_to_num(d) * DT, day_id, dval,
                                   cfg.eta_charge * cfg.eta_discharge, len(days_u))
    direct = pd.Series(np.nan_to_num(g * (p + prem_pv) - nn * p) * DT, index=df.index).groupby(day).sum()
    out["rev_day"] = (direct.to_numpy() + shifted)
    out["rev_day"] = out["rev_day"].where(valid)
    out["rev_later"] = pd.Series(later, index=out.index).where(valid)
    out["curtailed"] = out["pv_potential"] - (out["exp"] - out["discharge"]) - (out["charge"] - out["grid_charge"])
    out["cycles"] = (out["discharge"] / cfg.eta_discharge) / cap if cap else np.nan
    out["uplift"] = out["rev"] - out["ref_rev"]
    out["provisional"] = pd.Series(disp["prov"].to_numpy(), index=df.index).groupby(day).max()
    out.attrs["grey"] = grey
    return out


def _rates(d: pd.DataFrame, cfg: Config, pw: float) -> pd.DataFrame:
    """Kennzahlen je Tag. Marktwert = Erloes je MWh Erzeugungspotenzial (Bezug wie im BET-Index)."""
    r = pd.DataFrame(index=d.index)
    ratio = lambda a, b: (a / b).where(b > 0)        # noqa: E731
    r["mv_pv"] = ratio(d["ref_rev"], d["pv_potential"])
    rd = d["rev_day"] if "rev_day" in d else d["rev"]
    r["mv_hyb"] = ratio(rd, d["pv_potential"])
    r["cp_pv"] = ratio(d["ref_rev"], d["ref_exp"])
    r["cp_hyb"] = ratio(d["rev"], d["exp"])
    if d.attrs.get("grey"):
        # Bei Graustrom enthaelt die Einspeisung zugekaufte Energie: ein Capture Price
        # je eingespeister MWh waere keine Aussage ueber den PV-Strom mehr.
        r["cp_hyb"] = np.nan
    r["uplift_mw"] = (rd - d["ref_rev"]) / pw if pw else np.nan
    return r


def compute(df_all: pd.DataFrame, cfg: Config, variants: list[Plant] | None = None,
            progress=None, cache: DispatchCache | None = None, tag: str = "") -> dict:
    scaled, meta = reference_profile(df_all, cfg)
    days_all = scaled.index.normalize().unique()
    start = days_all[-cfg.backtest_days] if (cfg.backtest_days and len(days_all) > cfg.backtest_days) else days_all[0]
    df = scaled[scaled.index >= start].copy()
    day = df.index.normalize()
    day_code = day.as_unit("s").asi8.astype(np.int64)
    p = df["price"].to_numpy()
    years = df.index.year.to_numpy()
    prem = premium_per_mwh(df, cfg).to_numpy()

    base = pd.DataFrame(index=day.unique())
    grp = df.groupby(day)
    price_ok = grp["price"].apply(lambda x: x.notna().all())
    base["baseload"] = grp["price"].mean().where(price_ok)
    base["neg_qh"] = grp["price"].apply(lambda x: int((x < 0).sum())).where(price_ok)
    base["premium"] = grp.apply(lambda x: float(prem[df.index.get_indexer(x.index)].max()))
    top4 = grp["price"].apply(lambda x: x.nlargest(16).mean())
    pvw = (df["price"] * df["pv_fc_mw"]).groupby(day).sum(min_count=1) / df["pv_fc_mw"].groupby(day).sum(min_count=1)
    base["shift_spread"] = top4 - pvw
    both = df["pv_fc_mw"].notna() & df["pv_act_mw"].notna()
    e_fc = (df["pv_fc_mw"] * DT).where(both).groupby(day).sum(min_count=1)
    e_act = (df["pv_act_mw"] * DT).where(both).groupby(day).sum(min_count=1)
    absdev = (df["pv_act_mw"] - df["pv_fc_mw"]).abs().where(both).groupby(day).sum(min_count=1) * DT
    base["e_fc"], base["e_act"], base["absdev"] = e_fc, e_act, absdev
    base["dev_vol_pct"] = ((e_act / e_fc - 1.0) * 100).where(e_fc > 0)
    base["dev_profile_pct"] = (absdev / e_fc * 100).where(e_fc > 0)

    variants = variants if variants is not None else cfg.variants()
    res: dict[str, dict] = {}
    for i, pl in enumerate(variants):
        pw, cap, grid = cfg.sizes(pl)
        grey = pl.storage_type == "grau"
        p_eff = p + (0.0 if grey else prem)
        for basis, col in (("pan", "pv_fc_mw"), ("pap", "pv_act_mw")):
            if basis == "pap" and pl.key() not in cfg.pap_variants:
                continue
            if progress:
                progress(f"{pl.key()} / {basis} ({i + 1}/{len(variants)})")
            disp = run_variant(p_eff, p, df[col].to_numpy(), day_code, pw, cap, grid, cfg, grey,
                               years=years, cache=cache, tag=f"{tag}_{pl.key()}_{basis}")
            d = _daily(df, disp, col, prem, cfg, pw, cap, grid, grey)
            res[f"{pl.key()}|{basis}"] = {
                "plant": pl, "sizes": (pw, cap, grid), "daily": d,
                "rates": _rates(d, cfg, pw),
                "disp": disp if (pl.key() == cfg.default_variant and basis == "pan") else None,
            }
            if pl.key() == cfg.default_variant and basis == "pan":
                res[f"{pl.key()}|{basis}"]["delivered"] = realise_grid_first(
                    df["pv_act_mw"].to_numpy(), p, disp["g"].to_numpy(), disp["c"].to_numpy(),
                    disp["d"].to_numpy(), pw, cap, grid, cfg)
    return {"df": df, "base": base, "variants": res, "meta": meta,
            "mv_solar": market_value_solar(df)}


def rolling(d: pd.DataFrame, r: pd.DataFrame, base: pd.Series, pw: float) -> pd.DataFrame:
    """Rollierende Kennzahlen als Quotient der Summen, 30 und 365 Tage."""
    out = pd.DataFrame(index=d.index)
    for w, mp in ((30, 20), (365, 300)):
        s = lambda col: d[col].rolling(w, min_periods=mp).sum()      # noqa: E731
        out[f"base_{w}"] = base.rolling(w, min_periods=mp).mean()
        out[f"mv_pv_{w}"] = s("ref_rev") / s("pv_potential")
        out[f"mv_hyb_{w}"] = s("rev") / s("pv_potential")
        out[f"cp_pv_{w}"] = s("ref_rev") / s("ref_exp")
        out[f"cp_hyb_{w}"] = s("rev") / s("exp")
        # Capture Rate nach der gebraeuchlichen Definition: Marktwert je MWh
        # ERZEUGUNGSPOTENZIAL geteilt durch den Baseload. Gleicher Nenner wie der
        # amtliche Marktwert Solar, damit gegen netztransparenz pruefbar.
        # Nicht der Erlös je gelieferter MWh (cp_*): dessen Nenner schrumpft um
        # Abregelung und Speicherverluste und hebt die Quote ohne Mehrerloes.
        out[f"cr_pv_{w}"] = out[f"mv_pv_{w}"] / out[f"base_{w}"] * 100
        out[f"cr_hyb_{w}"] = out[f"mv_hyb_{w}"] / out[f"base_{w}"] * 100
        out[f"uplift_kw_a_{w}"] = d["uplift"].rolling(w, min_periods=mp).mean() * 365 / pw / 1000.0
    _ = r
    return out


# --------------------------------------------------------------------------- Settlement-Logik

def realise_grid_first(pv_act: np.ndarray, price: np.ndarray, g: np.ndarray, c: np.ndarray, d: np.ndarray,
                       pw: float, cap: float, grid: float, cfg: Config) -> np.ndarray:
    """Den am Vortag nominierten Fahrplan mit der tatsaechlichen Erzeugung umsetzen.

    Betriebsweise "Netzfahrplan zuerst", ohne Nachhandel am Intraday-Markt: In jeder Viertelstunde
    wird zuerst die nominierte Einspeisung (g + d) aus der Anlage bedient, fehlt Solarstrom, aus dem
    Speicher. Was danach an Solarstrom bleibt, geht in den Speicher (gruen: nur aus der Anlage), der
    Rest als Mehrmenge ins Netz, bei negativem Preis wird er abgeregelt. Fehlt mittags Solarstrom,
    laedt der Speicher weniger und die Fehlmenge erscheint abends, wenn er leer ist. Der Fuellstand
    wird ueber die Tage fortgeschrieben. Rueckgabe: tatsaechliche Einspeisung je Viertelstunde in MW.
    """
    eta_c, eta_d = cfg.eta_charge, cfg.eta_discharge
    n = len(pv_act)
    out = np.full(n, np.nan)
    s = 0.0
    for t in range(n):
        a, x = pv_act[t], g[t] + d[t]
        if np.isnan(a) or np.isnan(x) or np.isnan(price[t]):
            continue
        pv_g = min(a, x, grid)
        dis = min(max(x - pv_g, 0.0), pw, s * eta_d / DT)
        ch = min(a - pv_g, pw, (cap - s) / eta_c / DT) if dis <= 0 else 0.0
        rest = a - pv_g - ch
        extra = min(rest, grid - pv_g - dis) if price[t] >= 0 else 0.0
        out[t] = pv_g + dis + max(extra, 0.0)
        s = min(max(s + ch * eta_c * DT - dis / eta_d * DT, 0.0), cap)
    return out


def settlement_bridge(res: dict, cfg: Config, key: str, mask=None) -> dict:
    """Wertbruecke vom Baseload zum fairen Festpreis eines Hybrid-PPA.

    Teil 1, Mengenbruecke: Erzeugungspotenzial -> gelieferte Menge.
    Teil 2, Wertbruecke je MWh Potenzial: Baseload, Solar-Profileffekt, vermiedene
      Negativpreise, Shift durch den Speicher, Marktpraemie -> Bruttowert.
      Der Bruttowert ist der Benchmark: so viel ist der nominierte Fahrplan am
      Day-Ahead-Markt wert, bei perfekter Voraussicht und ohne Kosten.
    Teil 3, Abzuege je gelieferter MWh: Prognosefehler, Vermarktung, Marge.
      Was bleibt, ist der Festpreis, den ein Vermarkter mindestens bieten koennen muesste.
    """
    v = res["variants"][key]
    q = res["df"]
    pw, cap, grid = v["sizes"]
    grey = v["plant"].storage_type == "grau"
    disp = v["disp"]
    if disp is None:
        return {}
    disp = disp.copy()
    disp.index = q.index
    real = v.get("delivered")
    real = pd.Series(real if real is not None else np.full(len(q), np.nan), index=q.index)
    if mask is not None:                 # Zeitraum eingrenzen (Monat, Jahr)
        q, disp, real = q[mask], disp[mask], real[mask]
        if not len(q):
            return {}
    col = "pv_act_mw" if key.endswith("pap") else "pv_fc_mw"
    p = q["price"].to_numpy()
    a = q[col].to_numpy()
    prem = np.zeros(len(q)) if grey else premium_per_mwh(q, cfg).to_numpy()
    g, c, d, n = (disp[k].to_numpy() for k in ("g", "c", "d", "n"))
    e = g + d
    ok = ~(np.isnan(p) | np.isnan(a) | np.isnan(e))
    p, a, e, d, c, n, prem = p[ok], a[ok], e[ok], d[ok], c[ok], n[ok], prem[ok]

    A = float(a.sum() * DT)
    E = float(e.sum() * DT)
    charged = float((c + n).sum() * DT)
    discharged = float(d.sum() * DT)
    losses = charged - discharged
    curtailed = A - (E - discharged) - (charged - float(n.sum() * DT))
    # Abregelung nach Ursache: Viertelstunden mit negativem Preis gegen Netzanschluss/voller Speicher.
    # Je Viertelstunde: Solarpotenzial, das weder direkt eingespeist noch geladen wurde.
    curt_q = np.clip(a - g[ok] - c, 0.0, None)
    negq = p < 0
    curt_neg = float(curt_q[negq].sum() * DT)
    pv_curt = float((a - np.where(p >= 0, np.minimum(a, grid), 0.0)).sum() * DT)
    pv_curt_neg = float(a[negq].sum() * DT)
    B = float(np.mean(p))
    g0 = np.where(p >= 0, np.minimum(a, grid), 0.0)
    R_pot = float((a * p).sum() * DT)
    R_curt = float((g0 * p).sum() * DT)
    R_spot = float((e * p).sum() * DT - (n * p).sum() * DT)
    R_prem = float((e * prem).sum() * DT)
    R = R_spot + R_prem

    steps = [
        ("Baseload", "Erzeugungspotenzial zum Baseload-Preis", B, "start"),
        ("Solar-Profil", "Solar-Profileffekt: die Anlage erzeugt, wenn alle erzeugen", (R_pot - B * A) / A, "neg"),
        ("Negativpreise", "vermiedene Negativpreise: die Anlage speist nicht ein, wenn der Preis unter null liegt", (R_curt - R_pot) / A, "pos"),
        ("Speicher-Shift", "Shift durch den Speicher, netto nach Verlusten", (R_spot - R_curt) / A, "pos"),
        ("Marktprämie", "Marktprämie", R_prem / A, "pos"),
        ("Bruttowert", "Bruttowert des nominierten Fahrplans", R / A, "total"),
    ]
    steps = [x for x in steps if x[3] != "pos" or abs(x[2]) >= 0.005]
    per_delivered = R / E if E else float("nan")

    # Ausgleichsenergie je nominierter MWh, als Zahlungsstrom gegen den nominierten Bruttowert:
    # Der Verkaeufer hat den Fahrplan zum Day-Ahead-Preis verkauft (steckt im Bruttowert). Was er
    # weniger liefert, kauft er zum reBAP nach; was er mehr liefert, bekommt er zum reBAP vergütet.
    # Kosten je Viertelstunde = (nominiert - geliefert) * reBAP. Ohne Nachhandel am Intraday-Markt.
    # Hybrid: geliefert aus realise_grid_first (Mittagsfehler wandert ueber den Speicher in den Abend).
    # Zum Vergleich Solar allein mit derselben Regel: nominiert Prognose, geliefert Ist, beide
    # bei negativem Preis abgeregelt.
    pr = q["price"]
    nom = (disp["g"] + disp["d"])
    dev = (nom - real).where(real.notna() & nom.notna())
    fc_g = np.minimum(q["pv_fc_mw"], grid).where(pr >= 0, 0.0)
    act_g = np.minimum(q["pv_act_mw"], grid).where(pr >= 0, 0.0)
    dev_pv = (fc_g - act_g).where(q["pv_fc_mw"].notna() & q["pv_act_mw"].notna() & pr.notna())
    E_pv = float(fc_g.where(dev_pv.notna()).sum() * DT)
    dev_abs = float(dev.abs().sum() * DT)
    assumed = dev_abs * cfg.imbalance_spread_eur_mwh / E if E else 0.0
    imb = {"mode": "annahme", "cost": round(assumed, 2), "assumed": round(assumed, 2), "coverage_pct": 0.0,
           "dev_pct": round(dev_abs / E * 100, 1) if E else None,
           "pv_dev_pct": round(float(dev_pv.abs().sum() * DT) / E_pv * 100, 1) if E_pv else None}
    if "rebap" in q.columns:
        rb_ = q["rebap"]
        have = dev.notna() & rb_.notna()
        cov = float(dev.abs().where(have).sum() / dev.abs().sum()) if dev_abs else 0.0
        imb["coverage_pct"] = round(cov * 100, 1)
        if cov >= 0.9:
            e_cov = float(nom.where(have).sum() * DT)
            cost = float((dev * rb_).where(have).sum() * DT)
            dcov = float(dev.abs().where(have).sum() * DT)
            short = dev.clip(lower=0).where(have)
            have_pv = dev_pv.notna() & rb_.notna()
            short_pv = dev_pv.clip(lower=0).where(have_pv)
            e_pv_cov = float(fc_g.where(have_pv).sum() * DT)
            spread = (rb_ - pr).where(have)
            wavg = lambda w, x: round(float((w * x).sum() / w.sum()), 1) if w.sum() > 0 else None  # noqa: E731
            imb.update({"mode": "rebap", "cost": round(cost / e_cov, 2) if e_cov else 0.0,
                        "per_dev_mwh": round(cost / dcov, 1) if dcov else None,
                        "spread_abs_mean": round(float(spread.abs().mean()), 1),
                        "short_mwh": round(float(short.sum() * DT), 1),
                        "short_rebap": wavg(short, rb_), "short_da": wavg(short, pr),
                        "pv_cost": round(float((dev_pv * rb_).where(have_pv).sum() * DT) / e_pv_cov, 2) if e_pv_cov else None,
                        "pv_short_mwh": round(float(short_pv.sum() * DT), 1),
                        "pv_short_rebap": wavg(short_pv, rb_), "pv_short_da": wavg(short_pv, pr),
                        "last": q.index[have.to_numpy()][-1].strftime("%Y-%m-%d") if have.any() else None})
    imbalance = imb["cost"]
    add = [
        ("Ausgleichsenergie für Prognosefehler", imbalance),
        ("Vermarktungsentgelt", cfg.trading_fee_eur_mwh),
        ("Marge und Risiko", cfg.margin_eur_mwh),
    ]
    ded = [(n_, -x) for n_, x in add]
    buyer = per_delivered + sum(x for _, x in add)
    # Solar allein, gleiche Logik: nominiert die Prognose, bei negativem Preis abgeregelt
    ok_pv = fc_g.notna() & pr.notna()
    e_pv = float(fc_g.where(ok_pv).sum() * DT)
    r_pv = float((fc_g * pr).where(ok_pv).sum() * DT)
    pv_per_del = r_pv / e_pv if e_pv else float("nan")
    pv_imb = imb.get("pv_cost") if imb.get("mode") == "rebap" else (
        float(dev_pv.abs().sum() * DT) * cfg.imbalance_spread_eur_mwh / e_pv if e_pv else 0.0)
    pv_add = [pv_imb or 0.0, cfg.trading_fee_eur_mwh, cfg.margin_eur_mwh]
    fair = per_delivered + sum(x for _, x in ded)

    # Top-Bottom-Shift als Preisindikator
    day = q.index.normalize()
    nq = max(1, int(round(cap / pw * 4)))
    top = q.groupby(day)["price"].apply(lambda x: x.nlargest(nq).mean())
    pvw = ((q["price"] * q[col]).groupby(day).sum(min_count=1)
           / q[col].groupby(day).sum(min_count=1))
    spread = (top - pvw).dropna()
    captured = (R_spot - R_curt) / discharged if discharged else float("nan")
    # Top-Bottom fuer die tatsaechlich gefahrene Menge: je Tag die teuersten Viertelstunden, bis die
    # entladene Energie gedeckt ist, gegen die billigsten Viertelstunden mit Solarerzeugung, bis die
    # geladene Energie gedeckt ist (Preis unter null zaehlt als null: der Strom waere sonst abgeregelt).
    # Ist der Speicher nicht voll, speist er nur in die teuersten Stunden ein; ein Vergleich mit dem
    # Mittel ueber die volle Speicherdauer waere schief. Ergebnis je entladener MWh, wie "captured".
    dser = pd.Series(disp["d"].to_numpy(), index=q.index)
    cser = pd.Series((disp["c"] + disp["n"]).to_numpy(), index=q.index)
    d_day = (dser * DT).groupby(day).sum(min_count=1)
    c_day = (cser * DT).groupby(day).sum(min_count=1)
    def _fill(prices: np.ndarray, room: np.ndarray, mwh: float) -> float:
        val, left = 0.0, mwh
        for pr_, r_ in zip(prices, room):
            if left <= 1e-9:
                break
            take = min(r_, left)
            val += pr_ * take
            left -= take
        return val
    tb = {}
    for dy, qd in q.groupby(day):
        dm, cm = float(d_day.get(dy, np.nan)), float(c_day.get(dy, np.nan))
        if not (np.isfinite(dm) and dm > 1e-6 and np.isfinite(cm)):
            continue
        pz = qd["price"].to_numpy()
        okp = ~np.isnan(pz)
        o_top = np.argsort(-np.where(okp, pz, -np.inf))
        top_v = _fill(pz[o_top], np.full(len(pz), pw * DT), dm)
        pv_room = np.minimum(np.nan_to_num(qd[col].to_numpy()), pw) * DT
        pc = np.where(okp, np.maximum(pz, 0.0), np.inf)
        o_bot = np.argsort(pc)
        bot_v = _fill(pc[o_bot], pv_room[o_bot], cm)
        tb[dy] = ((top_v - bot_v) / dm, dm)
    if tb:
        vals = np.array([v for v, _ in tb.values()]); wts = np.array([w_ for _, w_ in tb.values()])
        spread_act = float((vals * wts).sum() / wts.sum())
    else:
        spread_act = float("nan")
    fill = (d_day / (cap * cfg.eta_discharge)).reindex(spread.index).fillna(0.0)

    return {
        "variant": key, "label": v["plant"].label(),
        "energy": {"potential": A, "delivered": E, "curtailed": curtailed,
                   "losses": losses, "charged": charged, "discharged": discharged,
                   "curtailed_neg": curt_neg, "curtailed_other": max(curtailed - curt_neg, 0.0),
                   "pv_curtailed": pv_curt, "pv_curtailed_neg": pv_curt_neg,
                   "neg_hours": float(negq.sum() * DT), "grid_mw": grid,
                   "neg_hours_charged": float((negq & (c > 1e-6)).sum() * DT)},
        "steps": [{"short": sh, "name": n_, "value": round(x, 2), "kind": k} for sh, n_, x, k in steps],
        "gross_per_delivered": round(per_delivered, 2),
        "deductions": [{"name": n_, "value": round(x, 2)} for n_, x in ded],
        "fair_price": round(fair, 2),                 # Erzeugerseite: Wert minus Kosten
        "addons": [{"name": n_, "value": round(x, 2)} for n_, x in add],
        "buyer_price": round(buyer, 2),              # Abnehmerseite: Wert plus Kosten
        "revenue": round(R / 1000.0, 1),                # T EUR am Day-Ahead-Markt im Zeitraum
        "pv": {"revenue": round(r_pv / 1000.0, 1), "potential": round(A, 0), "delivered": round(e_pv, 0),
               "per_delivered": round(pv_per_del, 2), "imbalance": round(pv_imb or 0.0, 2),
               "addons": [round(x, 2) for x in pv_add], "buyer_price": round(pv_per_del + sum(pv_add), 2)},
        "imbalance": imb,
        "shift": {"spread_mean": round(float(spread.mean()), 2),
                  "spread_actual": round(spread_act, 2),
                  "fill_pct": round(float(fill.mean()) * 100, 1),
                  "utilisation_actual_pct": round(float(captured / spread_act * 100), 1) if spread_act == spread_act and spread_act else None,
                  "captured_per_mwh": round(float(captured), 2),
                  "utilisation_pct": round(float(captured / spread.mean() * 100), 1) if len(spread) else None,
                  "hours": round(cap / pw, 1),
                  "cycles_per_day": round(discharged / cfg.eta_discharge / cap / (len(spread) or 1), 2)},
        "deviation_pct_of_delivered": round(dev_abs / E * 100, 1) if E else None,
    }
