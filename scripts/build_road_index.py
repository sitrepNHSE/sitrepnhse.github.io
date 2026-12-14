#!/usr/bin/env python3
"""One-off builder for scripts/se_road_index.json: road-number geometry for the South East strategic roads, used to give HERE
incidents (which carry no road numbers) a road by position. Source: OpenStreetMap contributors (ODbL), fetched once via Overpass
(ways highway=motorway/trunk/primary (+links) whose ref is in sitrep.SE_ROADS, inside sitrep.SE_BOX), simplified to ~8 m.
Usage: python3 build_road_index.py osm_elements.json  -> writes se_road_index.json (static; rebuild only if the road network changes)."""
import json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sitrep

def dp(pts, tol):
    if len(pts) < 3:
        return pts
    (y1, x1), (y2, x2) = pts[0], pts[-1]
    k = math.cos(math.radians(y1))
    best, bi = 0, 0
    for i in range(1, len(pts) - 1):
        y, x = pts[i]
        dx, dy = (x2 - x1) * k * 111320, (y2 - y1) * 111320
        px, py = (x - x1) * k * 111320, (y - y1) * 111320
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, (px * dx + py * dy) / L))
        d = math.hypot(px - t * dx, py - t * dy)
        if d > best:
            best, bi = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return dp(pts[:bi + 1], tol)[:-1] + dp(pts[bi:], tol)

els = json.load(open(sys.argv[1]))
roads, ways = [], []
for e in els:
    if e.get("type") != "way" or not e.get("geometry"):
        continue
    refs = [sitrep.norm_road(r) for r in (e.get("tags", {}).get("ref") or "").split(";")]
    refs = [r for r in refs if r in sitrep.SE_ROADS]
    if not refs:
        continue
    pts = [(round(p["lat"], 5), round(p["lon"], 5)) for p in e["geometry"]]
    pts = dp(pts, 8)
    for r in set(refs):
        if r not in roads:
            roads.append(r)
        ways.append([roads.index(r), [v for p in pts for v in p]])
json.dump({"source": "OpenStreetMap contributors (ODbL), via Overpass, December 2026", "roads": roads, "ways": ways},
          open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "se_road_index.json"), "w"), separators=(",", ":"))
print(len(ways), "ways;", sum(len(w[1]) // 2 for w in ways), "points;", len(roads), "roads")
