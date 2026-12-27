#!/usr/bin/env python3
"""Builds the static data for the /markerposts page (South East marker post / driver location sign lookup).

Sources (public, Open Government Licence):
  * "Strategic Road Network Marker Posts" (Data Mill North, via data.gov.uk, CSV updated 25 Sep 2026):
    https://www.data.gov.uk/dataset/strategic-road-network-marker-posts
    columns: UserFormat, BD (post ref), TN (junction range), Area, DD (road), CN, Beat, Easting, Northing (OSGB36),
             Region, RecordType, LocationType, OA
  * OpenStreetMap (c) OpenStreetMap contributors, ODbL: motorway junction names/refs, motorway services, fuel
    stations, named bridges/tunnels and towns/villages, for the gazetteer search
    (scripts/markerposts_osm_raw.json.gz, pulled from the Overpass API on 24 Dec 2026, SE bounding box).

South East filter: the same functions the live page and /diversions use (sitrep.SE_ROADS, sitrep.in_box,
sitrep.wscc_drop, fetch.on_old_local_stretch, fetch.m25_ok for M25 J1-J14) plus Andrew's explicit drop list.

Outputs: markerposts/data/posts.json (compact posts), markerposts/data/gazetteer.json
Usage: python3 scripts/markerposts.py [--csv FILE]
"""
import collections, csv, gzip, io, json, math, os, re, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sitrep, fetch  # noqa: E402  (existing South East filter logic)
from pyproj import Transformer  # noqa: E402

OUT_DIR = os.path.join(ROOT, "markerposts", "data")
CSV_URL = "https://datamillnorth.org/download/2gpjw/58ebbe5f-bfb2-4a01-bf30-64587f7a51c4/Gazetteer_All_Mposts_only.csv"
OSM_RAW = os.path.join(HERE, "markerposts_osm_raw.json.gz")
SRC_DATE = "25 September 2026"
UA = {"User-Agent": "sitrepnhse-markerposts/1.0 (personal project)"}
DROP_ROADS = {"M4", "M40", "A33", "A26", "A30", "A228", "A329", "A329(M)", "A22", "A229", "A299"}
T = Transformer.from_crs(27700, 4326, always_xy=True)

# Interchange link-road marker posts carry the interchange name in the road column.
LINK_ROADS = {"SWANLEY", "MERSTHAM", "THORPE", "CHILWORTH", "PITSEA"}
ROAD_NAMES = {"SWANLEY": "Swanley interchange links (M25/M20)", "MERSTHAM": "Merstham interchange links (M25/M23)",
              "THORPE": "Thorpe interchange links (M25/M3)", "CHILWORTH": "Chilworth interchange links (M27/M3)",
              "PITSEA": "Portsbridge interchange links (M27/M275)", "A282": "A282 Dartford Crossing"}

# Direction of travel for each carriageway letter, read from the junction-range order in the data
# (e.g. M25 A posts run "J8/9", B posts "J9/8") and checked against the post positions.
DIR = {
    "M25": {"A": "clockwise", "B": "anti-clockwise"},
    "A282": {"A": "northbound, QEII Bridge", "B": "southbound, tunnels"},
    "M26": {"K": "eastbound", "L": "westbound"},
    "M271": {"M": "northbound", "L": "southbound", "J": "northbound", "K": "southbound"},
}
for r, (a, b) in {
    "M2": ("eastbound", "westbound"), "M20": ("eastbound", "westbound"), "M27": ("eastbound", "westbound"),
    "M3": ("southbound", "northbound"), "M23": ("southbound", "northbound"),
    "A2": ("eastbound", "westbound"), "A20": ("eastbound", "westbound"), "A27": ("eastbound", "westbound"),
    "A303": ("eastbound", "westbound"),
    "A3": ("southbound", "northbound"), "A21": ("southbound", "northbound"),
    "A23": ("northbound", "southbound"), "A34": ("northbound", "southbound"), "A3(M)": ("northbound", "southbound"),
    "A404": ("northbound", "southbound"), "A404(M)": ("northbound", "southbound"),
}.items():
    DIR[r] = {"A": a, "B": b}

LT = ["BETWEEN_JUNCTIONS", "WITHIN_JUNCTION", "SLIP", "TUNNEL", "SERVICES", "JUNCTION"]
REF_RE = re.compile(r"^P(\d+)/(\d)([A-Z])$")


def norm_road(r):
    r = " ".join(str(r or "").split()).upper()
    return {"A3M": "A3(M)", "A308M": "A308(M)", "A404M": "A404(M)"}.get(r, r)


def hav(a, b, c, d):
    R = 6371000.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def load_posts(path):
    raw = open(path, "rb").read() if path else urllib.request.urlopen(urllib.request.Request(CSV_URL, headers=UA), timeout=180).read()
    out = []
    for x in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        try:
            x["lon"], x["lat"] = T.transform(float(x["Easting"]), float(x["Northing"]))
        except Exception:
            continue
        out.append(x)
    return out


def in_scope(dd, x):
    road = norm_road(dd)
    lat, lon = x["lat"], x["lon"]
    if dd in LINK_ROADS:
        return sitrep.in_box(lat, lon)
    if road in DROP_ROADS or road not in sitrep.SE_ROADS or not sitrep.in_se_box(lat, lon, road):
        return False
    if sitrep.wscc_drop(road, lat, lon) or fetch.on_old_local_stretch(road, lon):
        return False
    if road == "M25":
        if not fetch.m25_ok(lat, lon):
            return False
        js = [int(n) for n in re.findall(r"J(\d+)", (x["TN"] or "").upper())]
        if js and min(js) >= 15:
            return False
    return True


SIDE_RE = re.compile(r"^(.*?)\s+(?:JUNCTION\s+)?([ABKLMJ])SIDE$")


def tn_points(tn):
    """Junction / landmark names mentioned in a junction-range text."""
    t = " ".join((tn or "").upper().split())
    m = SIDE_RE.match(t)
    if m:
        return [m.group(1).replace(" JUNCTION", "").strip()]
    m = re.match(r"^(?:BEFORE|AFTER)\s+(.*)$", t)
    if m:
        return [m.group(1)]
    if "/" in t:
        return [p.strip() for p in t.split("/") if p.strip()]
    return [t] if t else []


def nice_point(road, p):
    p = p.strip()
    if re.match(r"^\d+[A-Z]?$", p):
        return "J" + p
    if p in ("QEII BRIDGE",):
        return "QEII Bridge"
    if p in ("EAST TUNNEL", "WEST TUNNEL"):
        return "Dartford " + p.title()
    if re.match(r"^[AM]\d", p) or re.match(r"^M\d+J\d", p):
        return p
    return p.title()


def build_posts(rows):
    kept, seen = [], set()
    for x in rows:
        dd = x["DD"].strip().upper()
        if not (x["Region"] in ("SE", "DRC") or dd in ("M25", "A404", "A404M", "A34")):
            continue
        if not in_scope(dd, x):
            continue
        key = (dd, x["BD"].strip().upper(), x["TN"].strip().upper(), round(x["lat"], 5), round(x["lon"], 5))
        if key in seen:
            continue
        seen.add(key)
        kept.append(x)
    by_road = collections.defaultdict(list)
    for x in kept:
        by_road[norm_road(x["DD"].strip().upper()) if x["DD"].strip().upper() not in LINK_ROADS else x["DD"].strip().upper()].append(x)
    return by_road



# ------------------------------------------------------------------ area teams
# Area code from the CSV "Area" column, kept as published (AREA3, AREA4, AREA5 ...).
# Area 34 is the A249 DBFO (Stockbury M2 J5 to Sheerness); the marker post data has no A249 posts,
# so it is drawn from OpenStreetMap geometry in markerposts/data/area34_a249.json.
AREA34_FILE = os.path.join(OUT_DIR, "area34_a249.json")


def letter_of(ref):
    m = REF_RE.match(ref)
    return m.group(3) if m else "".join(c for c in ref if c.isalpha())


def km_key(ref):
    m = REF_RE.match(ref)
    return int(m.group(1)) * 10 + int(m.group(2)) if m else None


def area_boundaries(by_road):
    """Points where the area changes between neighbouring posts on the same road and carriageway,
    or where a road ends at another road whose posts are in a different area.
    Returns (boundaries, odd_posts). odd_posts: single posts whose area differs from both neighbours."""
    posts = []
    for road, xs in by_road.items():
        for x in xs:
            ref = x["BD"].strip().upper()
            posts.append({"road": road, "ref": ref, "lat": x["lat"], "lon": x["lon"], "area": x["Area"].strip().upper(),
                          "L": letter_of(ref), "k": km_key(ref)})
    grid = collections.defaultdict(list)
    for i, p in enumerate(posts):
        grid[(int(p["lat"] * 250), int(p["lon"] * 150))].append(i)

    def neigh(i, rad):
        p = posts[i]
        gi, gj = int(p["lat"] * 250), int(p["lon"] * 150)
        out = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for j in grid.get((gi + di, gj + dj), []):
                    if j == i:
                        continue
                    d = hav(p["lat"], p["lon"], posts[j]["lat"], posts[j]["lon"])
                    if d <= rad:
                        out.append((d, j))
        return sorted(out)

    NB = [neigh(i, 450) for i in range(len(posts))]
    groups = collections.defaultdict(list)
    for i, p in enumerate(posts):
        groups[(p["road"], p["L"])].append(i)
    odd = set()
    for idx in groups.values():
        for i in idx:
            p = posts[i]
            if p["k"] is None:
                continue
            near = [j for d, j in NB[i] if posts[j]["road"] == p["road"] and posts[j]["L"] == p["L"] and posts[j]["k"] is not None and d > 3]
            before = [j for j in near if posts[j]["k"] < p["k"]]
            after = [j for j in near if posts[j]["k"] > p["k"]]
            if not before or not after:
                continue
            b = max(before, key=lambda j: posts[j]["k"])
            a = min(after, key=lambda j: posts[j]["k"])
            if posts[b]["area"] == posts[a]["area"] != p["area"] and p["k"] - posts[b]["k"] <= 3 and posts[a]["k"] - p["k"] <= 3:
                odd.add(i)
    cands = []
    for i, p in enumerate(posts):
        for d, j in NB[i]:
            if j < i:
                continue
            q = posts[j]
            if q["road"] != p["road"] or q["L"] != p["L"] or q["area"] == p["area"] or d < 3:
                continue
            if p["k"] is not None and q["k"] is not None and abs(p["k"] - q["k"]) > 3:
                continue
            if i in odd or j in odd:
                continue
            cands.append((i, j, d))

    def xy(a, b):
        return ((b["lon"] - a["lon"]) * math.cos(math.radians(a["lat"])) * 111320, (b["lat"] - a["lat"]) * 110540)

    ends = []
    for i, p in enumerate(posts):
        same = [(d, j) for d, j in NB[i] if d > 3 and posts[j]["road"] == p["road"] and posts[j]["L"] == p["L"]]
        if not same:
            continue
        angs = [math.atan2(xy(p, posts[j])[0], xy(p, posts[j])[1]) for d, j in same]
        if any(abs((angs[a] - angs[b] + math.pi) % (2 * math.pi) - math.pi) > math.radians(100)
               for a in range(len(angs)) for b in range(a + 1, len(angs))):
            continue  # neighbours on both sides: not an end of this carriageway
        other = [(d, j) for d, j in NB[i] if posts[j]["road"] != p["road"] and posts[j]["area"] != p["area"]]
        if other:
            ends.append((i, other[0][1], other[0][0]))
    pts = []
    for i, j, d in cands:
        p, q = posts[i], posts[j]
        pts.append({"roads": [p["road"]], "lat": (p["lat"] + q["lat"]) / 2, "lon": (p["lon"] + q["lon"]) / 2,
                    "areas": sorted([p["area"], q["area"]]), "refs": [p["ref"], q["ref"]], "kind": "along"})
    for i, j, d in ends:
        p, q = posts[i], posts[j]
        pts.append({"roads": sorted([p["road"], q["road"]]), "lat": (p["lat"] + q["lat"]) / 2, "lon": (p["lon"] + q["lon"]) / 2,
                    "areas": sorted([p["area"], q["area"]]), "refs": [p["ref"], q["ref"]], "kind": "end"})
    clusters = []
    for c in sorted(pts, key=lambda c: c["kind"] != "along"):
        for cl in clusters:
            if cl["areas"] == c["areas"] and hav(cl["lat"], cl["lon"], c["lat"], c["lon"]) < 350:
                cl["members"].append(c)
                break
        else:
            clusters.append({"areas": c["areas"], "lat": c["lat"], "lon": c["lon"], "members": [c]})
    out = []
    for cl in clusters:
        along = [m for m in cl["members"] if m["kind"] == "along"] or cl["members"]
        la = sum(m["lat"] for m in along) / len(along)
        lo = sum(m["lon"] for m in along) / len(along)
        roads = sorted({r for m in cl["members"] for r in m["roads"]})
        out.append({"lat": round(la, 5), "lon": round(lo, 5), "areas": cl["areas"], "roads": roads})
    return out, sorted(posts[i]["ref"] + "," + posts[i]["road"] for i in odd)


def road_sort_key(r):
    order = {"M": 0, "A": 1}
    if r in LINK_ROADS:
        return (2, 0, r)
    m = re.match(r"^([MA])(\d+)", r)
    return (order.get(m.group(1), 3), int(m.group(2)), r) if m else (3, 0, r)


def main():
    args = sys.argv[1:]
    csv_path = args[args.index("--csv") + 1] if "--csv" in args else None
    rows = load_posts(csv_path)
    by_road = build_posts(rows)
    roads = sorted(by_road, key=road_sort_key)

    posts_out, dirs_out, meta_roads = {}, {}, []
    area_ix = {}  # area code -> index stored as the 7th item of each post
    all_posts = []  # (road, ref, lat, lon, letter, tn)
    for road in roads:
        xs = by_road[road]
        tns = sorted({" ".join(x["TN"].upper().split()) for x in xs})
        tn_ix = {t: i for i, t in enumerate(tns)}
        # named points (junctions / landmarks) on this road, averaged from the posts that mention them
        pts = collections.defaultdict(list)
        for x in xs:
            for p in tn_points(x["TN"]):
                pts[p].append((x["lat"], x["lon"]))
        # merge raw names that read the same ("J7" from "J7 ASIDE" and from "J7/6")
        merged = collections.defaultdict(list)
        for p_, v in pts.items():
            merged[nice_point(road, p_)].extend(v)
        pnames = sorted(merged)
        ppos = []
        for p_ in pnames:
            v = merged[p_]
            la = sorted(a for a, b in v)[len(v) // 2]
            lo = sorted(b for a, b in v)[len(v) // 2]
            ppos.append((la, lo))  # median, robust to stray posts
        arr = []
        for x in xs:
            ref = x["BD"].strip().upper()
            if ref == "NONE":
                ref = ""
            m = REF_RE.match(ref)
            letter = m.group(3) if m else ""
            tn = " ".join(x["TN"].upper().split())
            here_nice = {nice_point(road, h) for h in tn_points(tn)}
            best, bd = -1, 1e9
            named = [i for i, p in enumerate(pnames) if p in here_nice]
            pool = named or range(len(pnames))  # the nearest point named in the post's own junction range
            for i in pool:
                d = hav(x["lat"], x["lon"], ppos[i][0], ppos[i][1])
                if d < bd:
                    best, bd = i, d
            lt = x["LocationType"]
            arr.append([ref, round(x["lat"], 5), round(x["lon"], 5), tn_ix[tn], LT.index(lt) if lt in LT else 0, best,
                        area_ix.setdefault(x["Area"].strip().upper(), len(area_ix))])
            all_posts.append((road, ref, x["lat"], x["lon"], letter, tn))
        arr.sort(key=lambda a: (not a[0].startswith("P"), a[0], a[1], a[2]))
        posts_out[road] = {"tn": tns, "pts": [nice_point(road, p) for p in pnames],
                           "ptll": [[round(a, 5), round(b, 5)] for a, b in ppos], "p": arr}
        d = dict(DIR.get(road, {}))
        if road in LINK_ROADS:
            for x in xs:
                ref = x["BD"].strip().upper()
                m = REF_RE.match(ref)
                L = m.group(3) if m else re.sub(r"\d", "", ref)
                tn = " ".join(x["TN"].upper().split())
                if "/" in tn and L not in d:
                    a, b = tn.split("/", 1)
                    d[L] = "link road from %s to %s" % (a, b)
        letters = sorted({(REF_RE.match(a[0]).group(3) if REF_RE.match(a[0]) else re.sub(r"\d", "", a[0])) for a in arr} - {""})
        for L in letters:
            if L not in d:
                d[L] = "slip road" if L in "JKLMGH" else ""
        dirs_out[road] = d
        meta_roads.append({"id": road, "name": ROAD_NAMES.get(road, road), "n": len(arr)})

    os.makedirs(OUT_DIR, exist_ok=True)
    total = sum(len(v["p"]) for v in posts_out.values())
    out = {"meta": {"source": "Strategic Road Network Marker Posts", "source_url": "https://www.data.gov.uk/dataset/strategic-road-network-marker-posts",
                    "source_date": SRC_DATE, "count": total, "roads": meta_roads, "lt": LT},
           "dirs": dirs_out, "roads": posts_out}
    with open(os.path.join(OUT_DIR, "posts.json"), "w") as f:
        json.dump(out, f, separators=(",", ":"), ensure_ascii=False)

    gaz = build_gazetteer(all_posts, posts_out)
    with open(os.path.join(OUT_DIR, "gazetteer.json"), "w") as f:
        json.dump(gaz, f, separators=(",", ":"), ensure_ascii=False)
    # M25 posts outside J1-J14, so a search for e.g. P150/2A,M25 can explain why it is not shown
    out_m25 = []
    seen_o = set()
    for x in rows:
        if x["DD"].strip().upper() != "M25":
            continue
        ref = x["BD"].strip().upper()
        if not REF_RE.match(ref) or in_scope("M25", x):
            continue
        tn = " ".join(x["TN"].upper().split())
        if (ref, tn) in seen_o:
            continue
        seen_o.add((ref, tn))
        out_m25.append([ref, tn])
    out["out_m25"] = out_m25
    # area teams: area code per post (7th item), boundary points, and the Area 34 / Area 4 boundary at M2 J5 Stockbury
    areas = [a for a, i in sorted(area_ix.items(), key=lambda kv: kv[1])]
    bounds, odd = area_boundaries(by_road)
    bl = []
    for b in bounds:
        bl.append([b["lat"], b["lon"], [areas.index(a) for a in b["areas"]], "/".join(b["roads"])])
    j5 = None
    for g in gaz["g"]:
        if g[0] == "M2 J5":
            j5 = g
            break
    if j5 is not None and "AREA4" in areas:
        m2 = [q for q in all_posts if q[0] == "M2"]
        near = min(m2, key=lambda q: hav(j5[3], j5[4], q[2], q[3])) if m2 else None
        lat, lon = (near[2], near[3]) if near and hav(j5[3], j5[4], near[2], near[3]) < 800 else (j5[3], j5[4])
        bl.append([round(lat, 5), round(lon, 5), [areas.index("AREA4"), "34"], "M2/A249"])
    bl.sort(key=lambda b: (b[3], b[1]))
    out["meta"]["areas"] = areas
    out["bounds"] = bl
    print("areas", area_ix, "odd", odd)
    print("bounds", [(b[3], areas[b[2][0]] if isinstance(b[2][0], int) else b[2][0], b[2][1] if b[2][1] == "34" else areas[b[2][1]]) for b in bl])
    with open(os.path.join(OUT_DIR, "posts.json"), "w") as f:
        json.dump(out, f, separators=(",", ":"), ensure_ascii=False)
    print("out_m25", len(out_m25))
    print(json.dumps({"posts": total, "roads": [(m["id"], m["n"]) for m in meta_roads], "gazetteer": len(gaz["g"]),
                      "gaz_types": collections.Counter(g[1] for g in gaz["g"])}, default=dict))


# ------------------------------------------------------------------ gazetteer
def nearest_post(all_posts, lat, lon):
    best, bd = None, 1e12
    for p in all_posts:
        d = hav(lat, lon, p[2], p[3])
        if d < bd:
            best, bd = p, d
    return best, bd


def build_gazetteer(all_posts, posts_out):
    osm = json.load(gzip.open(OSM_RAW, "rt"))
    # spatial grid of posts for distance checks
    grid = collections.defaultdict(list)
    for p in all_posts:
        grid[(int(p[2] * 50), int(p[3] * 50))].append(p)

    def near(lat, lon, maxd):
        best, bd = None, 1e12
        gi, gj = int(lat * 50), int(lon * 50)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for p in grid.get((gi + di, gj + dj), []):
                    d = hav(lat, lon, p[2], p[3])
                    if d < bd:
                        best, bd = p, d
        return best, bd

    entries = []

    def road_of(p):
        return p[0] if p else ""

    # 1) junctions named in the marker post data itself (motorway junction numbers, A-road junction names)
    for road, v in posts_out.items():
        for name, (lat, lon) in zip(v["pts"], v["ptll"]):
            if road in LINK_ROADS:
                continue
            if re.match(r"^J\d+[A-Z]?$", name):
                label = "%s %s" % (road, name)
                entries.append([label, "junction", road, round(lat, 5), round(lon, 5), "mp"])
            elif re.search(r"J\d+[JKLMGH]$", name):
                continue
            elif name in ("QEII Bridge", "Dartford East Tunnel", "Dartford West Tunnel"):
                entries.append([name, "bridge" if "Bridge" in name else "tunnel", road, round(lat, 5), round(lon, 5), ""])
            elif not re.match(r"^[AM]\d", name):
                entries.append([name, "junction", road, round(lat, 5), round(lon, 5), ""])

    # 2) OSM
    for typ, lat, lon, t in osm:
        if lat is None:
            continue
        hw = t.get("highway")
        name = t.get("name") or ""
        if hw == "motorway_junction":
            p, d = near(lat, lon, 400)
            if d > 400:
                continue
            road = road_of(p)
            ref = (t.get("ref") or "").strip()
            if name and re.search(r"services", name, re.I):
                entries.append([name, "services", road, round(lat, 5), round(lon, 5), ""])
                continue
            if ref and re.match(r"^\d+[A-Za-z]?$", ref) and road.startswith("M"):
                label = "%s J%s" % (road, ref.upper())
                entries.append([label, "junction", road, round(lat, 5), round(lon, 5), name])
                if name:
                    entries.append([name, "junction", road, round(lat, 5), round(lon, 5), label])
            elif name:
                entries.append([name, "junction", road, round(lat, 5), round(lon, 5), (road + " J" + ref) if ref else ""])
            if t.get("alt_name"):
                entries.append([t["alt_name"], "junction", road, round(lat, 5), round(lon, 5), name])
        elif hw in ("services", "rest_area"):
            if not name:
                continue
            p, d = near(lat, lon, 500)
            if d > 500:
                continue
            entries.append([name, "services", road_of(p), round(lat, 5), round(lon, 5), ""])
        elif t.get("amenity") == "fuel":
            p, d = near(lat, lon, 150)
            if d > 150 or not name:
                continue
            entries.append([name, "services", road_of(p), round(lat, 5), round(lon, 5), "fuel"])
        elif hw in ("motorway", "trunk"):
            nm = t.get("tunnel:name") or t.get("bridge:name") or name
            kind = "tunnel" if ("tunnel" in t or "tunnel:name" in t) else "bridge"
            kind_t = ("tunnel" in t or "tunnel:name" in t)
            p, d = near(lat, lon, 3500 if kind_t else 250)
            if d > (3500 if kind_t else 250) or not nm:
                continue
            entries.append([nm, kind, road_of(p), round(lat, 5), round(lon, 5), t.get("ref") or ""])
            for k in ("alt_name",):
                if t.get(k):
                    entries.append([t[k], kind, road_of(p), round(lat, 5), round(lon, 5), nm])
        elif t.get("place") in ("city", "town", "village", "suburb"):
            if not name:
                continue
            lim = {"city": 6000, "town": 5000, "village": 3000, "suburb": 3000}[t["place"]]
            p, d = near(lat, lon, lim)
            if d > lim:
                continue
            entries.append([name, t["place"], road_of(p), round(lat, 5), round(lon, 5), ""])

    # tidy names
    ents = []
    for e in entries:
        n = " ".join(str(e[0]).split())
        if e[1] == "services":
            n = re.sub(r"^(RoadChef|Moto|Welcome Break|Extra)\s+", "", n, flags=re.I)
        if not n:
            continue
        if e[1] == "bridge" and not re.search(r"bridge|viaduct", n, re.I):
            e[1] = "landmark"  # OSM tags the road as being on a bridge; the name is the road/bypass/interchange name
        e[0] = n
        ents.append(e)

    # junction-number entries ("M25 J6"): one per road + junction, placed at the centre of its mentions
    ents = [e for e in ents if not (e[1] == "junction" and re.search(r"J\d+[JKLMGH]$", e[0]))]  # slip-road labels
    jn = collections.defaultdict(list)
    rest = []
    for e in ents:
        if e[1] == "junction" and re.match(r"^[AM]\d+(?:\([A-Z]\))?\sJ\d+[A-Z]?$", e[0]) and not re.search(r"J\d+[JKLMGH]$", e[0]):
            jn[e[0].upper().replace("  ", " ")].append(e)
        else:
            rest.append(e)
    names_for = collections.defaultdict(set)
    for e in rest:
        if e[1] == "junction" and e[5] and re.match(r"^[AM]\d+(?:\([A-Z]\))?\sJ\d+[A-Z]?$", e[5]):
            names_for[e[5].upper()].add(e[0])
    out = []
    for label, es in jn.items():
        osm_es = [x for x in es if x[5] != "mp"] or es  # OSM junction nodes sit on the junction itself
        lat = sum(x[3] for x in osm_es) / len(osm_es)
        lon = sum(x[4] for x in osm_es) / len(osm_es)
        nms = sorted(names_for.get(label, set()) | {x[5] for x in es if x[5] and x[5] != "mp" and not re.match(r"^[AM]\d", x[5])})
        road = label.split(" ")[0]
        out.append([label, "junction", road, round(lat, 5), round(lon, 5), ", ".join(nms[:2])])
        for nm in nms:
            # the junction name points at the same spot, with the number as its detail
            for r_ in rest:
                if r_[0] == nm and r_[1] == "junction" and hav(r_[3], r_[4], lat, lon) < 3000:
                    r_[3], r_[4] = round(lat, 5), round(lon, 5)
                    if not r_[5]:
                        r_[5] = label

    # de-duplicate other entries (same name and type within 1.5 km)
    for e in rest:
        dup = None
        for o in out:
            same_kind = o[1] == e[1] or ({o[1], e[1]} <= {"junction", "landmark", "bridge", "tunnel"})
            if o[0].lower() == e[0].lower() and same_kind and hav(o[3], o[4], e[3], e[4]) < 1500:
                dup = o
                break
        if dup:
            if not dup[5] and e[5]:
                dup[5] = e[5]
            continue
        out.append(e)
    out.sort(key=lambda e: (e[0].lower(), e[3]))
    return {"g": out}


if __name__ == "__main__":
    main()
