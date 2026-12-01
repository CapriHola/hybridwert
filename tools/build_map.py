"""Kartengrundlage fuer das Vertragsregister aus den offenen Verwaltungsgrenzen des BKG bauen.

Quelle: Bundesamt fuer Kartographie und Geodaesie, Verwaltungsgebiete 1:1 000 000 (VG1000),
Laenderflaechen, ueber den WFS-Dienst. Lizenz: Datenlizenz Deutschland Namensnennung 2.0.
Ergebnis: content/deutschland.json mit je einem vereinfachten SVG-Pfad je Bundesland.

  python tools/build_map.py            # laedt vom BKG (braucht Netz)
  python tools/build_map.py datei.json # liest ein bereits geladenes GeoJSON
"""
from __future__ import annotations

import datetime
import json
import math
import pathlib
import sys
import urllib.request

URL = ("https://sgx.geodatenzentrum.de/wfs_vg1000?service=WFS&version=2.0.0&request=GetFeature"
       "&typeNames=vg1000:vg1000_lan&outputFormat=application/json&srsName=EPSG:4326")
LON0, LAT1, K = 5.75, 55.12, 62.0          # Ursprung oben links, Pixel je Breitengrad
COS = math.cos(math.radians(51.2))
TOL = 0.35                                 # Vereinfachung in Pixeln
MIN_AREA = 6.0                             # kleinere Inseln und Splitter entfallen (Pixel^2)


def project(lon: float, lat: float) -> tuple[float, float]:
    return (lon - LON0) * COS * K, (LAT1 - lat) * K


def simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker, iterativ."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy)
        best, idx = 0.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            d = abs(dy * (x - x1) - dx * (y - y1)) / n if n else math.hypot(x - x1, y - y1)
            if d > best:
                best, idx = d, i
        if best > tol and idx > 0:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def area(pts: list[tuple[float, float]]) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2.0


def ring_path(ring: list) -> str:
    pts = [project(lon, lat) for lon, lat, *_ in ring]
    if area(pts) < MIN_AREA:
        return ""
    half = len(pts) // 2                    # geschlossener Ring: in zwei Haelften vereinfachen
    s = simplify(pts[:half + 1], TOL)[:-1] + simplify(pts[half:], TOL)
    if s[0] == s[-1]:
        s = s[:-1]
    if len(s) < 3:
        return ""
    return "M" + "L".join(f"{x:.1f},{y:.1f}".replace(".0,", ",").removesuffix(".0") for x, y in s) + "Z"


def build(geo: dict) -> dict:
    by: dict[str, dict] = {}
    for f in geo["features"]:
        p = f["properties"]
        if p.get("gf") not in (4, "4"):                 # nur Landflaechen, keine Kuestengewaesser
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        d = "".join(ring_path(poly[0]) for poly in polys)
        if not d:
            continue
        st = by.setdefault(p["ars"], {"id": p.get("lkz") or p["ars"], "name": p["gen"], "d": ""})
        st["d"] += d
    states = [by[k] for k in sorted(by)]
    xs, ys = [], []
    for st in states:
        for seg in st["d"].replace("Z", "").split("M")[1:]:
            for xy in seg.split("L"):
                x, y = xy.split(",")
                xs.append(float(x)); ys.append(float(y))
    year = datetime.date.today().year
    return {"w": math.ceil(max(xs)) + 2, "h": math.ceil(max(ys)) + 2, "lon0": LON0, "lat1": LAT1,
            "cos": round(COS, 5), "k": K,
            "source": f"Kartengrundlage: © GeoBasis-DE / BKG ({year}), Verwaltungsgebiete 1:1 000 000, "
                      "Datenlizenz Deutschland Namensnennung 2.0, vereinfacht",
            "license": "https://www.govdata.de/dl-de/by-2-0",
            "states": states}


def main() -> None:
    if len(sys.argv) > 1:
        geo = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "hybridwert"}), timeout=180) as r:
            geo = json.loads(r.read().decode("utf-8"))
    out = build(geo)
    path = pathlib.Path(__file__).resolve().parents[1] / "content" / "deutschland.json"
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out['states'])} Laender, {out['w']} x {out['h']} px, {sum(len(s['d']) for s in out['states'])} Zeichen Pfad")
    print([s["name"] for s in out["states"]])


if __name__ == "__main__":
    main()
