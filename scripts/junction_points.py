#!/usr/bin/env python3
"""Build junction plot points (roundabout / junction centre, entry and exit slips per direction)
for the SE Incident Map and the live map incident tool.

Junction list: the junction entries in markerposts/data/gazetteer.json (OpenStreetMap place names,
plus the numbered junctions), on the roads covered by the marker post data.
Geometry: OpenStreetMap via the Overpass API (motorway/trunk/primary carriageways, *_link slip roads,
junction=roundabout/circular ways). (c) OpenStreetMap contributors, ODbL.

Usage:
  python3 scripts/junction_points.py                 # download from Overpass, write incident-map/data/junction_points.json
  python3 scripts/junction_points.py --osm FILE      # reuse a saved Overpass JSON response
  python3 scripts/junction_points.py --save-osm FILE # also keep the raw Overpass response
"""
import argparse, json, math, os, re, sys, urllib.parse, urllib.request, collections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
POSTS = os.path.join(ROOT, "markerposts", "data", "posts.json")
GAZ = os.path.join(ROOT, "markerposts", "data", "gazetteer.json")
OUT = os.path.join(ROOT, "incident-map", "data", "junction_points.json")
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
BBOX = "50.75,-1.75,51.80,1.50"
QUERY = """[out:json][timeout:300];
(
  way(%s)[highway~"^(motorway|trunk|primary|motorway_link|trunk_link|primary_link)$"];
  way(%s)[junction~"^(roundabout|circular)$"];
);
out body geom;""" % (BBOX, BBOX)

LINK_CLASSES = {"motorway_link", "trunk_link", "primary_link"}
MAIN_CLASSES = {"motorway", "trunk", "primary"}
R_LINKS = 1000
R_ROUND = 450
MAIN_SNAP = 35
ROUND_SNAP = 30
SLIP_BACK = 110
# Entry slips (K/M): plot point this far back along the slip from its roundabout / local-road end,
# so it sits on the slip near the roundabout without overlapping the roundabout point.
ENTRY_FROM_END = 30
DEDUP_M = 28


def dist(a, b, c, d):
    dy = (c - a) * 111320.0
    dx = (d - b) * 111320.0 * math.cos(math.radians((a + c) / 2))
    return math.hypot(dx, dy)


def fetch_osm():
    data = urllib.parse.urlencode({"data": QUERY}).encode()
    last = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "seroc-live-junction-points/1.0 (personal project)"})
            with urllib.request.urlopen(req, timeout=320) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            last = e
            print("Overpass failed:", url, e, file=sys.stderr)
    raise SystemExit("Overpass download failed: %s" % last)


class Grid:
    def __init__(self, cell=0.005):
        self.cell = cell
        self.g = collections.defaultdict(list)

    def add(self, lat, lon, item):
        self.g[(int(lat / self.cell), int(lon / self.cell))].append(item)

    def near(self, lat, lon, radius_m):
        n = int(radius_m / 111320.0 / self.cell) + 1
        ci, cj = int(lat / self.cell), int(lon / self.cell)
        for i in range(ci - n, ci + n + 1):
            for j in range(cj - n, cj + n + 1):
                yield from self.g.get((i, j), [])


def way_len(pts):
    return sum(dist(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]) for k in range(len(pts) - 1))


def point_from_start(pts, metres):
    left = metres
    for k in range(len(pts) - 1):
        seg = dist(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1])
        if seg >= left and seg > 0:
            f = left / seg
            return (pts[k][0] + (pts[k + 1][0] - pts[k][0]) * f, pts[k][1] + (pts[k + 1][1] - pts[k][1]) * f)
        left -= seg
    return pts[-1]


def seg_dist(p, a, b):
    kx = 111320.0 * math.cos(math.radians(p[0]))
    px, py = p[1] * kx, p[0] * 111320.0
    ax, ay = a[1] * kx, a[0] * 111320.0
    bx, by = b[1] * kx, b[0] * 111320.0
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def refs_of(r):
    return set(x.strip() for x in re.split(r"\s*;\s*", r["ref"] or ""))


def is_round_way(r):
    return r["junction"] in ("roundabout", "circular")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--osm")
    ap.add_argument("--save-osm")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    if args.osm:
        osm = json.load(open(args.osm))
    else:
        osm = fetch_osm()
        if args.save_osm:
            json.dump(osm, open(args.save_osm, "w"))
    osm_ts = osm.get("osm3s", {}).get("timestamp_osm_base", "")

    posts = json.load(open(POSTS))
    gaz = [x for x in json.load(open(GAZ))["g"] if x[1] == "junction"]
    dirs = posts["dirs"]

    LT = posts["meta"]["lt"]
    mainposts = Grid()
    allposts = Grid()
    for road, R in posts["roads"].items():
        dd = dirs.get(road, {})
        for a in R["p"]:
            ref, lat, lon = a[0], a[1], a[2]
            lt = LT[a[4]] if a[4] < len(LT) else ""
            m = re.search(r"[A-Z]$", ref)
            letter = m.group(0) if m else ""
            cw = dd.get(letter, "")
            rec = (road, ref, lat, lon, lt, cw)
            allposts.add(lat, lon, rec)
            if lt != "SLIP" and cw and "slip" not in cw and "link" not in cw:
                mainposts.add(lat, lon, rec)

    def nearest_main_post(lat, lon, road, radius=650):
        best, bd = None, radius
        for p in mainposts.near(lat, lon, radius):
            if p[0] != road:
                continue
            d = dist(lat, lon, p[2], p[3])
            if d < bd:
                bd, best = d, p
        return best

    def nearest_post_ref(lat, lon, road):
        best, bd = None, 400
        for p in allposts.near(lat, lon, 400):
            d = dist(lat, lon, p[2], p[3]) - (60 if p[0] == road else 0)
            if d < bd:
                bd, best = d, p
        return best[1] if best else ""

    def jnum(s):
        m = re.match(r"^(.*?) (J\d+[A-Z]?)$", s or "")
        return (m.group(1), m.group(2)) if m else None

    cands = []
    for name, _, road, lat, lon, alias in gaz:
        cands.append({"name": name, "road": road, "lat": lat, "lon": lon, "alias": alias, "j": jnum(name) or jnum(alias)})
    merged = []
    for c in sorted(cands, key=lambda c: (0 if jnum(c["name"]) else 1)):
        dup = None
        for m in merged:
            if dist(c["lat"], c["lon"], m["lat"], m["lon"]) < 60 or (c["j"] and m["j"] and c["j"] == m["j"]):
                dup = m
                break
        if dup:
            if not dup["j"] and c["j"]:
                dup["j"] = c["j"]
            continue
        merged.append(dict(c))
    junctions = []
    for m in merged:
        if m["j"]:
            road, jn = m["j"]
            label = road + " " + jn
            name = m["name"] if not jnum(m["name"]) else (m["alias"] if m["alias"] and not jnum(m["alias"]) else "")
        else:
            road, jn = m["road"], ""
            nm = m["name"]
            if nm in ("Nb", "Sb", "Met", "J1A M"):
                continue
            label = nm if nm.upper().startswith(road.upper() + " ") else road + " " + nm
            name = ""
        junctions.append({"road": road, "jn": jn, "label": label, "name": name, "lat": m["lat"], "lon": m["lon"]})

    # Roads covered by the marker posts but with no junction in the gazetteer (A404): use the places where
    # the marker post section name changes (sections are named "FROM/TO" by the junctions at each end).
    covered = set(j["road"] for j in junctions)
    for road, R in posts["roads"].items():
        if road in covered or road in ("CHILWORTH", "MERSTHAM", "PITSEA", "SWANLEY", "THORPE"):
            continue
        names = set()
        for tn in R["tn"]:
            for part in tn.split("/"):
                part = part.strip()
                if part:
                    names.add(part)
        extra = []
        for nm in sorted(names):
            pts = [a for a in R["p"] if nm in [x.strip() for x in R["tn"][a[3]].split("/")]]
            if not pts:
                continue
            # the end of each section nearest the junction: posts whose section starts/ends with nm
            ends = [a for a in pts if R["tn"][a[3]].split("/")[0].strip() == nm or R["tn"][a[3]].split("/")[-1].strip() == nm]
            use = ends or pts
            # pick, for each section touching nm, the post closest to the other sections' posts... simpler: centroid of the
            # posts in sections named nm/... or .../nm, which cluster at that junction
            lat = sum(a[1] for a in use) / len(use)
            lon = sum(a[2] for a in use) / len(use)
            # centroid of a whole section is mid-section; instead use the section endpoint nearest the neighbouring section
            best = None
            for a in use:
                tn = R["tn"][a[3]]
                others = [b for b in R["p"] if R["tn"][b[3]] != tn and nm in [x.strip() for x in R["tn"][b[3]].split("/")]]
                if not others:
                    continue
                dmin = min(dist(a[1], a[2], b[1], b[2]) for b in others)
                if best is None or dmin < best[0]:
                    best = (dmin, a)
            if best:
                lat, lon = best[1][1], best[1][2]
            extra.append({"road": road, "jn": "", "label": road + " / " + nm, "name": "", "lat": lat, "lon": lon})
        for e in extra:
            if any(dist(e["lat"], e["lon"], j["lat"], j["lon"]) < 300 for j in junctions):
                continue
            junctions.append(e)

    ways = [e for e in osm["elements"] if e["type"] == "way" and "nodes" in e]
    node_ways = collections.defaultdict(list)
    W = {}
    for w in ways:
        t = w.get("tags", {})
        hw = t.get("highway")
        pts = [(g["lat"], g["lon"]) for g in w["geometry"]]
        if len(pts) != len(w["nodes"]) or len(pts) < 2:
            continue
        nodes = list(w["nodes"])
        ow = t.get("oneway")
        oneway = ow in ("yes", "1", "true") or (hw in ("motorway", "motorway_link") and ow != "no") or t.get("junction") in ("roundabout", "circular")
        if ow == "-1":
            nodes = nodes[::-1]
            pts = pts[::-1]
            oneway = True
        rec = {"id": w["id"], "hw": hw, "ref": t.get("ref", ""), "junction": t.get("junction"), "nodes": nodes, "pts": pts, "oneway": oneway}
        W[w["id"]] = rec
        for n in nodes:
            node_ways[n].append(w["id"])

    links = [r for r in W.values() if r["hw"] in LINK_CLASSES and not is_round_way(r)]
    mains = [r for r in W.values() if r["hw"] in MAIN_CLASSES and not is_round_way(r)]
    rounds = [r for r in W.values() if is_round_way(r)]

    link_grid, main_grid, round_grid = Grid(), Grid(), Grid()
    for r in links:
        for p in r["pts"]:
            link_grid.add(p[0], p[1], r["id"])
    for r in mains:
        for p in r["pts"]:
            main_grid.add(p[0], p[1], r["id"])
    for r in rounds:
        for p in r["pts"]:
            round_grid.add(p[0], p[1], r["id"])

    def dist_to_way(p, r):
        return min(seg_dist(p, r["pts"][k], r["pts"][k + 1]) for k in range(len(r["pts"]) - 1))

    def mainline_at(p, road, radius=MAIN_SNAP):
        best, bd = None, radius
        for wid in set(main_grid.near(p[0], p[1], radius + 50)):
            r = W[wid]
            if road not in refs_of(r):
                continue
            d = dist_to_way(p, r)
            if d < bd:
                bd, best = d, r
        return best

    def roundabout_at(p, radius=ROUND_SNAP):
        for wid in set(round_grid.near(p[0], p[1], radius + 50)):
            if dist_to_way(p, W[wid]) < radius:
                return W[wid]
        return None

    node_ids = {}
    for r0 in W.values():
        for n0, p0 in zip(r0["nodes"], r0["pts"]):
            node_ids[(round(p0[0], 7), round(p0[1], 7))] = n0

    def touches_road_or_roundabout(p):
        n = node_ids.get((round(p[0], 7), round(p[1], 7)))
        if n is None:
            return False
        for wid in node_ways[n]:
            o = W.get(wid)
            if o and (is_round_way(o) or o["hw"] not in LINK_CLASSES):
                return True
        return False

    def extend_chain(r, go_forward, max_m=900):
        """Polyline from the mainline end of link r, going away from the mainline along connected links."""
        pts = list(r["pts"] if go_forward else r["pts"][::-1])
        cur, fwd = r, go_forward
        seen = {r["id"]}
        while way_len(pts) < max_m:
            endnode = cur["nodes"][-1] if fwd else cur["nodes"][0]
            if roundabout_at(pts[-1]) is not None:
                break
            nxt = None
            for wid in node_ways[endnode]:
                if wid in seen:
                    continue
                o = W.get(wid)
                if not o or o["hw"] not in LINK_CLASSES or is_round_way(o):
                    continue
                if o["nodes"][0] == endnode:
                    nxt = (o, True)
                    break
                if o["nodes"][-1] == endnode and not o["oneway"]:
                    nxt = (o, False)
                    break
            if not nxt:
                break
            o, ofwd = nxt
            seen.add(o["id"])
            add = o["pts"] if ofwd else o["pts"][::-1]
            pts += add[1:]
            cur, fwd = o, ofwd
        return pts

    # Same road and same name for two different junctions (e.g. two "A2 Thong"): add east/west (or north/south).
    bylab = collections.defaultdict(list)
    for J in junctions:
        bylab[J["label"]].append(J)
    for lab, arr in bylab.items():
        if len(arr) < 2:
            continue
        lats = [j["lat"] for j in arr]
        lons = [j["lon"] for j in arr]
        ew = (max(lons) - min(lons)) * math.cos(math.radians(lats[0])) >= (max(lats) - min(lats))
        arr.sort(key=(lambda j: j["lon"]) if ew else (lambda j: -j["lat"]))
        words = (["west", "east"] if ew else ["north", "south"]) if len(arr) == 2 else None
        for i, j in enumerate(arr):
            j["label"] = lab + " (" + (words[i] if words else str(i + 1)) + ")"

    out_points = []
    for J in junctions:
        road = J["road"]
        clat, clon = J["lat"], J["lon"]
        jpts = []
        rnear = []
        for wid in set(round_grid.near(clat, clon, R_ROUND)):
            r = W[wid]
            d = min(dist(clat, clon, p[0], p[1]) for p in r["pts"])
            if d <= R_ROUND:
                rnear.append((d, r))
        groups = []
        for d, r in sorted(rnear, key=lambda x: x[0]):
            groups.append({"nodes": set(r["nodes"]), "ways": [r], "d": d})
        changed = True
        while changed:
            changed = False
            for i in range(len(groups)):
                for k in range(i + 1, len(groups)):
                    if groups[i]["nodes"] & groups[k]["nodes"]:
                        groups[i]["nodes"] |= groups[k]["nodes"]
                        groups[i]["ways"] += groups[k]["ways"]
                        groups[i]["d"] = min(groups[i]["d"], groups[k]["d"])
                        del groups[k]
                        changed = True
                        break
                if changed:
                    break
        kept = []
        for g in groups:
            pts = [p for w in g["ways"] for p in w["pts"]]
            c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            g["c"] = c
            near_main = any(mainline_at(p, road, 150) for p in pts) or mainline_at(c, road, 260) is not None
            near_link = False
            for p in pts:
                for wid in set(link_grid.near(p[0], p[1], 60)):
                    if dist_to_way(p, W[wid]) < 25:
                        near_link = True
                        break
                if near_link:
                    break
            if near_main or near_link:
                kept.append(g)
        kept.sort(key=lambda g: dist(clat, clon, g["c"][0], g["c"][1]))
        kept = kept[:3]
        if kept:
            for g in kept:
                lab = J["label"] + " roundabout"
                if len(kept) > 1:
                    c = g["c"]
                    rlat = sum(h["c"][0] for h in kept) / len(kept)
                    rlon = sum(h["c"][1] for h in kept) / len(kept)
                    dy = (c[0] - rlat) * 111320.0
                    dx = (c[1] - rlon) * 111320.0 * math.cos(math.radians(c[0]))
                    ang = (math.degrees(math.atan2(dx, dy)) + 360) % 360
                    comp = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
                    side = comp[int((ang + 22.5) // 45) % 8]
                    if math.hypot(dx, dy) < 25:
                        side = "central"
                    g["side"] = side
                    lab += " (" + side + " side)" if side != "central" else " (central)"
                jpts.append({"kind": "roundabout", "label": lab, "lat": g["c"][0], "lon": g["c"][1], "dir": ""})
        else:
            best, bd = None, 200
            for wid in set(main_grid.near(clat, clon, 250)):
                r = W[wid]
                if road not in refs_of(r):
                    continue
                for p in r["pts"]:
                    d = dist(clat, clon, p[0], p[1])
                    if d < bd:
                        bd, best = d, p
            c = best or (clat, clon)
            jpts.append({"kind": "junction", "label": J["label"] + " junction", "lat": c[0], "lon": c[1], "dir": ""})

        found = []
        for wid in set(link_grid.near(clat, clon, R_LINKS)):
            r = W[wid]
            s, e = r["pts"][0], r["pts"][-1]
            if min(dist(clat, clon, s[0], s[1]), dist(clat, clon, e[0], e[1])) > R_LINKS:
                continue
            ms, me = mainline_at(s, road), mainline_at(e, road)
            if ms and not me:
                chain = extend_chain(r, True)
                L = way_len(chain)
                pt = point_from_start(chain, min(SLIP_BACK, L * 0.5))
                mp = nearest_main_post(s[0], s[1], road)
                found.append({"type": "exit", "dir": mp[5] if mp else "", "pt": pt, "join": s, "len": L})
            elif me and not ms:
                chain = extend_chain(r, False)
                L = way_len(chain)
                # chain runs from the mainline join to the roundabout / local-road end: step back from that end.
                # Stop at the first roundabout or local/main road the chain meets, if it carries on past it.
                cum = [0.0]
                for k in range(1, len(chain)):
                    cum.append(cum[-1] + dist(chain[k - 1][0], chain[k - 1][1], chain[k][0], chain[k][1]))
                L_end = L
                for k in range(1, len(chain)):
                    if touches_road_or_roundabout(chain[k]):
                        L_end = cum[k]
                        break
                back = ENTRY_FROM_END if L_end >= 2 * ENTRY_FROM_END else L_end * 0.5
                pt_end = point_from_start(chain, max(0.0, L_end - back))
                # Selection and de-duplication still use the original mid-slip position, so the same points survive.
                pt = point_from_start(chain, min(SLIP_BACK, L * 0.5))
                mp = nearest_main_post(e[0], e[1], road)
                found.append({"type": "entry", "dir": mp[5] if mp else "", "pt": pt, "join": e, "len": L, "pt_end": pt_end})
        uniq = []
        for f in sorted(found, key=lambda f: -f["len"]):
            if any(u["type"] == f["type"] and (dist(u["pt"][0], u["pt"][1], f["pt"][0], f["pt"][1]) < 60 or dist(u["join"][0], u["join"][1], f["join"][0], f["join"][1]) < 80) for u in uniq):
                continue
            uniq.append(f)
        by = collections.defaultdict(list)
        for f in uniq:
            by[(f["type"], f["dir"])].append(f)
        for (typ, dr), arr in by.items():
            arr.sort(key=lambda f: dist(clat, clon, f["join"][0], f["join"][1]))
            for f in arr[:1] if dr else arr[:2]:
                dshort = {"clockwise": "CW", "anti-clockwise": "ACW"}.get(dr, dr.split(",")[0])
                # Usual NH convention: A carriageway exit = J slip, A entry = K, B exit = L, B entry = M.
                # A/B come from the marker post carriageway directions for this road.
                cw = None
                dd = dirs.get(road, {})
                for letter in ("A", "B"):
                    dname = (dd.get(letter) or "").split(",")[0].strip()
                    if dname and dr and dname == dr.split(",")[0].strip():
                        cw = letter
                slip_letter = ""
                if cw:
                    slip_letter = {("A", "exit"): "J", ("A", "entry"): "K", ("B", "exit"): "L", ("B", "entry"): "M"}[(cw, typ)]
                if slip_letter:
                    lab = J["label"] + " " + slip_letter + "-slip (" + cw + " cway " + typ + ", " + dshort + ")"
                else:
                    lab = J["label"] + (" " + dshort if dshort else "") + " " + typ + " slip"
                jpts.append({"kind": typ, "label": lab, "lat": f["pt"][0], "lon": f["pt"][1], "dir": dshort, "slip": slip_letter, "cway": cw or "",
                             "end": f.get("pt_end") if typ == "entry" else None})
        for p in jpts:
            p["road"] = road
            p["junction"] = J["jn"]
            p["jlabel"] = J["label"]
            p["name"] = J["name"]
            p.setdefault("slip", "")
            p.setdefault("cway", "")
            p["postRef"] = nearest_post_ref(p["lat"], p["lon"], road)
        out_points.append((J, jpts))

    final = []
    for J, jpts in out_points:
        counts = collections.Counter(p["label"] for p in jpts)
        seen = collections.Counter()
        for p in jpts:
            if counts[p["label"]] > 1:
                seen[p["label"]] += 1
                p["label"] += " " + str(seen[p["label"]])
            if any(dist(p["lat"], p["lon"], q["lat"], q["lon"]) < DEDUP_M for q in final):
                continue
            p["dlat"], p["dlon"] = p["lat"], p["lon"]
            final.append(p)

    # Move entry slip points to the roundabout / local-road end (after selection, so the same points are kept).
    for p in final:
        if p["kind"] == "entry" and p.get("end"):
            p["lat"], p["lon"] = p["end"]
            p["postRef"] = nearest_post_ref(p["lat"], p["lon"], p["road"])

    # tidy numbered labels ("... (central) 2") when only one point with that label survives
    base = collections.Counter(re.sub(r" \d+$", "", p["label"]) for p in final)
    for p in final:
        b = re.sub(r" \d+$", "", p["label"])
        if b != p["label"] and base[b] == 1:
            p["label"] = b
    rows = [[p["road"], p["junction"], p["jlabel"], p["kind"], p["dir"], p["label"], round(p["lat"], 5), round(p["lon"], 5), p["postRef"], p["name"], p.get("slip", ""), p.get("cway", "")] for p in final]
    order = {"roundabout": 0, "junction": 0, "exit": 1, "entry": 2}
    rows.sort(key=lambda r: (r[0], r[2], order[r[3]], r[4]))
    doc = {
        "meta": {
            "source": "OpenStreetMap contributors (ODbL), via Overpass API; junction list from markerposts/data/gazetteer.json",
            "osm_timestamp": osm_ts,
            "fields": ["road", "junction", "junctionLabel", "kind", "direction", "label", "lat", "lon", "nearestPostRef", "junctionName", "slipLetter", "carriageway"],
            "junctions": len(out_points),
            "points": len(rows),
        },
        "p": rows,
    }
    json.dump(doc, open(args.out, "w"), separators=(",", ":"), ensure_ascii=False)
    kinds = collections.Counter(r[3] for r in rows)
    print("junctions", len(out_points), "points", len(rows), dict(kinds))
    if args.report:
        for J, jpts in out_points:
            print(J["label"], "|", J["name"], "|", "; ".join(p["label"][len(J["label"]):].strip() for p in jpts))


if __name__ == "__main__":
    main()
