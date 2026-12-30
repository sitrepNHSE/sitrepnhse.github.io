#!/usr/bin/env python3
"""Builds the static data for the /diversions page (South East agreed diversion routes).

Sources (public, Open Government Licence v3.0):
  * National Highways "Diversion Routes Public View" (2026):
    https://opendata.nationalhighways.co.uk/datasets/dcf7f6b642924f00a5410acbbb56b15b
    FeatureServer .../Diversion_Route_Data_Service_(Production_View)/FeatureServer
    layers 1 SRNClosureStretch, 2 DiversionRoute, 3 DiversionPoint
  * Highways England "Agreed Diversion Routes" (published 2021, EPSG:27700), used only for SE routes
    that the 2026 set does not have (e.g. the M25):
    https://s3.eu-west-2.amazonaws.com/data.highwaysengland.co.uk/agreed-diversion-routes/Highways_England_Agreed_Diversion_Routes.geojson

The route description fields only describe the closed stretch, so the plain-words route ("roads used,
in order") is derived by matching the diversion line against OpenStreetMap road names/refs
(scripts/diversions_osm_roads.json.gz, (c) OpenStreetMap contributors, ODbL). Nothing is invented:
stretches that cannot be matched are shown as "unnamed link".

South East filter: sitrep.SE_ROADS + sitrep.wscc_drop (West Sussex council roads, A27 Portsbridge-Pevensey,
A259 Pevensey-Brenzett, TfL A3 in Greater London) + fetch.on_old_local_stretch (old A2 Strood-Brenley,
old A20 Swanley-Folkestone) + SE box; M25 only where the closed stretch is within J1-J14 (incl. J1a/J1b).

Usage: python3 scripts/diversions.py            (downloads fresh data, rewrites diversions/data/)
       python3 scripts/diversions.py --cached DIR (use previously downloaded raw files in DIR)
"""
import collections, gzip, json, math, os, re, sys, urllib.request, urllib.parse, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sitrep, fetch  # noqa: E402  (existing South East filter logic)

OUT_DIR = os.path.join(ROOT, "diversions", "data")
OSM_PATH = os.path.join(HERE, "diversions_osm_roads.json.gz")
OLD_CACHE = os.path.join(HERE, "diversions_2021_snapshot.geojson.gz")

NH_FS = ("https://services-eu1.arcgis.com/mZXeBXkkZpekxjXT/arcgis/rest/services/"
         "Diversion_Route_Data_Service_(Production_View)/FeatureServer")
NH_ITEM = "https://www.arcgis.com/sharing/rest/content/items/dcf7f6b642924f00a5410acbbb56b15b?f=json"
OLD_URL = ("https://s3.eu-west-2.amazonaws.com/data.highwaysengland.co.uk/agreed-diversion-routes/"
           "Highways_England_Agreed_Diversion_Routes.geojson")
OLD_FS = "https://services6.arcgis.com/IKPVPelwyCSgqgDF/ArcGIS/rest/services/AgreedDivRoutes/FeatureServer/0"

UA = {"User-Agent": "sitrepnhse-diversions/1.0 (personal project)"}


def get_json(url, timeout=120, tries=4):
    import time
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as ex:  # transient cut-offs / timeouts: retry
            last = ex
            print("download retry %d for %s: %s" % (i + 1, url[:120], ex), file=sys.stderr)
            time.sleep(3 * (i + 1))
    raise last


def download_layer(layer):
    feats, off = [], 0
    while True:
        q = urllib.parse.urlencode({"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson",
                                    "resultOffset": off, "resultRecordCount": 500})
        d = get_json(NH_FS + "/%d/query?" % layer + q)
        fs = d.get("features", [])
        feats += fs
        if len(fs) < 500:
            break
        off += len(fs)
    return feats


def cl(x):
    return " ".join(str(x if x is not None else "").split())


def parts(g):
    if not g:
        return []
    if g["type"] == "LineString":
        return [g["coordinates"]]
    if g["type"] == "MultiLineString":
        return g["coordinates"]
    return []


def coords_of(g):
    return [c for p in parts(g) for c in p]


# ---------------------------------------------------------------- South East filter
DROP_ROADS = {"M4", "M40", "A33", "A26", "A30", "A228", "A329", "A329(M)", "A22", "A229", "A299"}


def norm_road(r):
    r = cl(r).upper()
    r = {"A3M": "A3(M)", "A308M": "A308(M)", "A404M": "A404(M)"}.get(r, r)
    return r


def in_scope(road, stretch_pts, m25_text=""):
    """stretch_pts: [[lon, lat], ...] of the closed stretch (or of the route if no stretch geometry)."""
    if road in DROP_ROADS or road not in sitrep.SE_ROADS or not stretch_pts:
        return False
    m = stretch_pts[len(stretch_pts) // 2]
    if not any(sitrep.in_se_box(c[1], c[0], road) for c in (stretch_pts[0], m, stretch_pts[-1])):
        return False
    if sitrep.wscc_drop(road, m[1], m[0]) or fetch.on_old_local_stretch(road, m[0]):
        return False
    if road == "A3" and sitrep.in_greater_london(m[1], m[0]):
        return False
    if road == "M25":
        js = [int(x) for x in re.findall(r"J(?:CT)?\s*(\d+)", (m25_text or "").upper())]
        if js and not any(j <= 14 for j in js):
            # J2-30 etc. run north of the river: judge by where the closed stretch is
            return fetch.m25_ok(m[1], m[0])
        if not js:
            return fetch.m25_ok(m[1], m[0])
    return True


# ---------------------------------------------------------------- ids
DIR_LETTER = {"Northbound": "N", "Southbound": "S", "Eastbound": "E", "Westbound": "W",
              "Clockwise": "C", "Anti-clockwise": "A", "Anticlockwise": "A"}
DIR_OLD = {"NB": "Northbound", "SB": "Southbound", "EB": "Eastbound", "WB": "Westbound",
           "CW": "Clockwise", "AC": "Anti-clockwise"}


def tok(s):
    s = cl(s).upper()
    s = re.sub(r"\bJUNCTION\b", "J", s)
    s = re.sub(r"[^A-Z0-9]+", "", s)
    return s or "X"


def jname(s):
    """Display form of a junction / endpoint label."""
    s = cl(s)
    if not s:
        return ""
    m = re.fullmatch(r"(?:J|JCT)?\s*(\d+\s*[A-Za-z]?)", s, re.I)
    if m:
        return "J" + m.group(1).replace(" ", "").lower()
    if s.isupper() and not re.match(r"^[ABM]\d", s):
        s = s.replace("-", " ").title()
    return s


def road_order(r):
    m = re.match(r"([MA])(\d+)(.*)", r)
    if not m:
        return (2, 0, r)
    return (0 if m.group(1) == "M" else 1, int(m.group(2)), m.group(3))


# ---------------------------------------------------------------- geometry
def simplify(cs, tol_deg=0.00006):
    if len(cs) < 3:
        return [[round(c[0], 5), round(c[1], 5)] for c in cs]
    try:
        from shapely.geometry import LineString
        s = LineString([(c[0], c[1]) for c in cs]).simplify(tol_deg)
        cs = list(s.coords)
    except Exception:
        pass
    out = []
    for c in cs:
        p = [round(c[0], 5), round(c[1], 5)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def simplify_parts(g):
    ps = [simplify(p) for p in parts(g) if len(p) > 1]
    return ps


# ---------------------------------------------------------------- OSM road matching
class RoadMatcher:
    def __init__(self, path):
        from shapely.geometry import LineString
        from shapely.strtree import STRtree
        self.kx = 111320 * math.cos(math.radians(51.3))
        self.ky = 110540
        self.ways, geoms = [], []
        with gzip.open(path, "rt") as f:
            for line in f:
                hw, ref, name, g = json.loads(line)
                if len(g) < 2:
                    continue
                self.ways.append((hw, ref, name))
                geoms.append(LineString([self.P(c) for c in g]))
        self.geoms = geoms
        self.tree = STRtree(geoms)

    def P(self, c):
        return (c[0] * self.kx, c[1] * self.ky)

    @staticmethod
    def clean_ref(ref):
        if not ref:
            return None
        r = ref.split(";")[0].strip().upper().replace(" ", "")
        return r or None

    def cands_at(self, line, d0, tol=20):
        from shapely.geometry import LineString  # noqa
        p = line.interpolate(d0)
        a = line.interpolate(max(0, d0 - 8))
        b = line.interpolate(min(line.length, d0 + 8))
        hd = math.atan2(b.y - a.y, b.x - a.x)
        out = []
        for i in self.tree.query(p.buffer(tol)):
            g = self.geoms[i]
            d = g.distance(p)
            if d > tol:
                continue
            s = g.project(p)
            q1 = g.interpolate(max(0, s - 8))
            q2 = g.interpolate(min(g.length, s + 8))
            wh = math.atan2(q2.y - q1.y, q2.x - q1.x)
            ang = abs((hd - wh + math.pi) % (2 * math.pi) - math.pi)
            ang = min(ang, math.pi - ang)
            if ang > math.radians(40):
                continue
            out.append((d, i))
        return out

    def key_of(self, i):
        hw, ref, name = self.ways[i]
        ref = self.clean_ref(ref)
        if ref:
            return ("r", ref)
        if name:
            return ("n", name)
        return ("u", None)

    def sequence(self, coords, step=10):
        from shapely.geometry import LineString
        line = LineString([self.P(c) for c in coords])
        if line.length < 1:
            return []
        n = max(2, int(line.length / step))
        SC = [self.cands_at(line, line.length * k / n) for k in range(n + 1)]
        cost, back = [], []
        for k, C in enumerate(SC):
            keys = {self.key_of(i) for d, i in C} or {("x", None)}
            row, bk = {}, {}
            for key in keys:
                ds = [d for d, i in C if self.key_of(i) == key]
                em = (min(ds) / 4.0 if ds else 5.0) + (3.0 if key[0] == "u" else 0.0) + (0.8 if key[0] == "n" else 0.0)
                if key[0] == "x":
                    em = 6.0
                if k == 0:
                    row[key] = em
                    bk[key] = None
                    continue
                prev = cost[-1]
                pk = min(prev, key=lambda q: prev[q] + (0.0 if q == key else 7.0))
                row[key] = em + prev[pk] + (0.0 if pk == key else 7.0)
                bk[key] = pk
            cost.append(row)
            back.append(bk)
        k = len(SC) - 1
        key = min(cost[k], key=cost[k].get)
        seq = [None] * (k + 1)
        while k >= 0:
            seq[k] = key
            key = back[k].get(key) if key is not None else None
            k -= 1
        res = []
        for k, key in enumerate(seq):
            if key is None or key[0] in ("x", "u"):
                res.append((None, None))
                continue
            if key[0] == "r":
                nmc = collections.Counter()
                for d, i in SC[k]:
                    if self.clean_ref(self.ways[i][1]) == key[1] and self.ways[i][2]:
                        nmc[self.ways[i][2]] += 1
                res.append((key[1], nmc.most_common(1)[0][0] if nmc else None))
            else:
                res.append((None, key[1]))
        return res


def roads_in_order(seq, minrun=4):
    """Collapse the per-sample road sequence into an ordered list of roads."""
    runs = []
    for s in seq:
        k = (s[0], None) if s[0] else s  # group by ref when there is one
        if runs and runs[-1][0] == k:
            runs[-1][1] += 1
            if s[1]:
                runs[-1][2][s[1]] += 1
        else:
            runs.append([k, 1, collections.Counter([s[1]] if s[1] else [])])
    # absorb very short runs into the previous (or next) run
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for j, r in enumerate(runs):
            if r[1] < minrun:
                if 0 < j < len(runs) - 1 and runs[j - 1][0] == runs[j + 1][0]:
                    runs[j - 1][1] += r[1] + runs[j + 1][1]
                    runs[j - 1][2].update(r[2])
                    runs[j - 1][2].update(runs[j + 1][2])
                    del runs[j:j + 2]
                    changed = True
                    break
                if r[0] == (None, None) or r[1] < 2:
                    if j > 0:
                        runs[j - 1][1] += r[1]
                    else:
                        runs[j + 1][1] += r[1]
                    del runs[j]
                    changed = True
                    break
        j = 1
        while j < len(runs):
            if runs[j][0] == runs[j - 1][0]:
                runs[j - 1][1] += runs[j][1]
                runs[j - 1][2].update(runs[j][2])
                del runs[j]
            else:
                j += 1
    out = []
    for k, n, names in runs:
        ref = k[0]
        name = names.most_common(1)[0][0] if names else (k[1] if not ref else None)
        if ref and name and name.upper().replace(" ", "") == ref:
            name = None
        item = {"r": ref, "n": name} if ref else ({"n": name} if name else {"u": 1})
        if out and out[-1] == item:
            continue
        out.append(item)
    # drop unnamed links at the very start/end and collapse repeats around them
    while out and out[0].get("u"):
        out.pop(0)
    while out and out[-1].get("u"):
        out.pop()
    res = []
    for it in out:
        if res and res[-1] == it:
            continue
        if it.get("u") and res and res[-1].get("u"):
            continue
        res.append(it)
    return res


def route_label(it):
    if it.get("u"):
        return "unnamed link"
    if it.get("r"):
        return it["r"] + (" (%s)" % it["n"] if it.get("n") else "")
    return it.get("n") or ""


# ---------------------------------------------------------------- main build
def build(argv):
    cached = None
    if "--cached" in argv:
        cached = argv[argv.index("--cached") + 1]
    if cached:
        stretches = json.load(open(os.path.join(cached, "raw1.geojson")))["features"]
        routes = json.load(open(os.path.join(cached, "raw2.geojson")))["features"]
        points = json.load(open(os.path.join(cached, "raw3.geojson")))["features"]
        src_modified = None
        mp = os.path.join(cached, "item.json")
        if os.path.exists(mp):
            src_modified = json.load(open(mp)).get("modified")
    else:
        stretches = download_layer(1)
        routes = download_layer(2)
        points = download_layer(3)
        try:
            src_modified = get_json(NH_ITEM).get("modified")
        except Exception:
            src_modified = None
    if not src_modified:
        src_modified = 1788878740000  # item modified 8 Sep 2026 (fallback)

    sidx = collections.defaultdict(list)
    for s in stretches:
        sidx[s["properties"].get("SRNClosureStretchGUID")].append(s)
    pidx = collections.defaultdict(list)
    for p in points:
        pidx[p["properties"].get("DiversionRouteGUID")].append(p)

    matcher = None
    if os.path.exists(OSM_PATH):
        try:
            matcher = RoadMatcher(OSM_PATH)
        except Exception as e:
            print("OSM matching unavailable:", e, file=sys.stderr)

    entries = []
    stats = collections.Counter()
    for f in routes:
        p = f["properties"]
        road = norm_road(p.get("RoadName"))
        if p.get("RecordState") == "Discontinued":
            continue
        sts = sidx.get(p.get("SRNClosureStretchGUID"), [])
        st_parts = []
        for s in sts:
            st_parts += [q for q in parts(s["geometry"]) if len(q) > 1]
        # judge location by the longest piece of the closed stretch (pieces may be listed in any order)
        st_pts = max(st_parts, key=len) if st_parts else coords_of(f["geometry"])
        txt = " ".join([cl(p.get("JunctionFrom")), cl(p.get("JunctionTo")), cl(p.get("Description"))]
                       + [cl(s["properties"].get("JunctionNumberFrom")) + " " + cl(s["properties"].get("JunctionNumberTo")) for s in sts])
        if not in_scope(road, st_pts, txt):
            stats["dropped"] += 1
            continue
        direction = cl(p.get("Direction"))
        st0 = sts[0]["properties"] if sts else {}
        jf = cl(p.get("JunctionFrom")) or cl(st0.get("JunctionNumberFrom"))
        jt = cl(p.get("JunctionTo")) or cl(st0.get("JunctionNumberTo"))
        lims = []
        pts_out = []
        for q in pidx.get(p.get("DiversionRouteGUID"), []):
            qp = q["properties"]
            t = cl(qp.get("RestrictionType")).lower()
            v = qp.get("MeasureValue")
            u = cl(qp.get("MeasureUnit")).lower()
            if t == "width" and u == "tonnes":
                u = "metres"  # source unit mislabelled; the route attribute WidthLimitMetres carries the same value
            unit = {"metres": "m", "tonnes": "t", "feet": "ft"}.get(u, u)
            lims.append({"t": t, "v": v, "u": unit})
            if q.get("geometry"):
                c = q["geometry"]["coordinates"]
                pts_out.append({"t": t, "v": v, "u": unit, "c": [round(c[0], 5), round(c[1], 5)]})
        for key, t, u in (("HeightLimitMetres", "height", "m"), ("WidthLimitMetres", "width", "m"),
                          ("WeightLimitTonnes", "weight", "t")):
            v = p.get(key)
            if v is not None and not any(l["t"] == t and abs((l["v"] or 0) - v) < 0.01 for l in lims):
                lims.append({"t": t, "v": v, "u": u})
        rp = parts(f["geometry"])
        roads = []
        if matcher and rp:
            try:
                seq = []
                for q in rp:
                    seq += matcher.sequence(q)
                roads = roads_in_order(seq)
            except Exception as e:
                print("match failed", p.get("DiversionRouteID"), e, file=sys.stderr)
        e = {
            "src": "nh2026",
            "road": road,
            "dir": direction,
            "dl": DIR_LETTER.get(direction, (direction[:1] or "X").upper()),
            "from": jf, "to": jt,
            "fromN": jname(jf), "toN": jname(jt),
            "desc": cl(p.get("Description")) or cl(st0.get("Description")),
            "rid": cl(p.get("DiversionRouteID")),
            "no": p.get("RouteNumber") or 1,
            "sym": cl(p.get("SignageSymbol")),
            "cls": cl(p.get("RouteClassification")).replace("Class_", ""),
            "mi": round(p["RouteLengthMiles"], 1) if p.get("RouteLengthMiles") is not None else None,
            "min": p.get("EstimatedTravelTime"),
            "lims": lims,
            "roads": roads,
            "line": simplify_parts(f["geometry"]),
            "closed": [simplify(q) for q in st_parts],
            "pts": pts_out,
            "toll": cl(p.get("TollOnRoute")) or None,
        }
        entries.append(e)
        stats["nh2026"] += 1

    # ---------------- older Highways England 2021 dataset: only SE routes the 2026 set lacks
    old = None
    old_from_snapshot = False
    try:
        if cached and os.path.exists(os.path.join(cached, "old2021.geojson")):
            old = json.load(open(os.path.join(cached, "old2021.geojson")))["features"]
        else:
            old = get_json(OLD_URL, timeout=180)["features"]
    except Exception as ex:
        print("2021 GeoJSON download failed:", ex, file=sys.stderr)
        try:
            from pyproj import Transformer  # noqa
            fs, off = [], 0
            while True:
                q = urllib.parse.urlencode({"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson",
                                            "resultOffset": off, "resultRecordCount": 1000})
                d = get_json(OLD_FS + "/query?" + q)
                fs += d.get("features", [])
                if len(d.get("features", [])) < 1000:
                    break
                off += 1000
            old = fs
            old_is_4326 = True
        except Exception as ex2:
            print("2021 FeatureServer download failed:", ex2, file=sys.stderr)
    old_is_4326 = False
    if old is None and os.path.exists(OLD_CACHE):
        with gzip.open(OLD_CACHE, "rt") as fh:
            old = json.load(fh)["features"]
        old_from_snapshot = True
        print("using cached 2021 snapshot", file=sys.stderr)
    old_added = []
    if old_from_snapshot:
        old_is_4326 = False
    if old:
        try:
            from pyproj import Transformer
            T = Transformer.from_crs(27700, 4326, always_xy=True)
        except Exception:
            T = None
        from shapely.geometry import LineString
        from shapely.ops import unary_union
        kx = 111320 * math.cos(math.radians(51.3))
        ky = 110540

        def P(c):
            return (c[0] * kx, c[1] * ky)

        new_routes = collections.defaultdict(list)
        new_stretch = collections.defaultdict(list)
        for e in entries:
            for q in e["line"]:
                if len(q) > 1:
                    new_routes[e["road"]].append(LineString([P(c) for c in q]))
            for q in e["closed"]:
                if len(q) > 1:
                    new_stretch[e["road"]].append(LineString([P(c) for c in q]))
        ru = {r: unary_union(v) for r, v in new_routes.items()}
        su = {r: unary_union(v) for r, v in new_stretch.items()}
        SYM_OLD = {"FS": "Square - Solid", "OS": "Square - Hollow", "FT": "Triangle - Solid", "OT": "Triangle - Hollow",
                   "FD": "Diamond - Solid", "OD": "Diamond - Hollow", "FC": "Circle - Solid", "OC": "Circle - Hollow"}
        for f in old:
            p = f["properties"]
            road = norm_road(p.get("Route"))
            if road not in sitrep.SE_ROADS or road in DROP_ROADS:
                continue
            cs = []
            for q in parts(f["geometry"]):
                if old_is_4326 or (q and abs(q[0][0]) <= 180 and abs(q[0][1]) <= 90):
                    cs.append([list(c[:2]) for c in q])
                elif T is not None:
                    cs.append([list(T.transform(c[0], c[1])) for c in q])
            cs = [q for q in cs if len(q) > 1]
            if not cs:
                continue
            flat = [c for q in cs for c in q]
            a, b = flat[0], flat[-1]
            desc = cl(p.get("Descriptio"))
            ref = cl(p.get("Reference"))
            # scope: use the route ends (they sit at the ends of the closed stretch)
            ends = [a, b]
            if not (sitrep.in_se_box(a[1], a[0], road) or sitrep.in_se_box(b[1], b[0], road)):
                continue
            mid_e = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
            if (sitrep.wscc_drop(road, mid_e[1], mid_e[0]) or fetch.on_old_local_stretch(road, mid_e[0])
                    or all(sitrep.wscc_drop(road, c[1], c[0]) or fetch.on_old_local_stretch(road, c[0]) for c in ends)):
                stats["old_dropped"] += 1
                continue
            if road == "A3" and all(sitrep.in_greater_london(c[1], c[0]) for c in ends):
                continue
            if road == "M25":
                txt_u = (desc + " " + cl(p.get("Old_Ref"))).upper()
                js = [int(x) for x in re.findall(r"J(?:UNCTIONS?|CT)?\s*(\d+)", txt_u)]
                js += [int(b) for b in re.findall(r"J(?:UNCTIONS?|CT)?\s*\d+\s*[AB]?\s*(?:TO|-)\s*(?:J(?:UNCTIONS?|CT)?\s*)?(\d+)", txt_u)]
                if js:
                    # in scope only if the closed stretch lies within J1-J14 (incl. J1a/J1b): both named junctions <= 14
                    if not all(j <= 14 for j in js):
                        stats["old_dropped"] += 1
                        continue
                elif not any(fetch.m25_ok(c[1], c[0]) for c in ends):
                    stats["old_dropped"] += 1
                    continue
            line = unary_union([LineString([P(c) for c in q]) for q in cs])
            cov_r = line.intersection(ru[road].buffer(60)).length / max(line.length, 1) if road in ru else 0.0
            chord = LineString([P(a), P(b)])
            cov_s = (chord.intersection(su[road].buffer(100)).length / chord.length) if road in su and chord.length > 0 else 0.0
            stats["old_in_scope"] += 1
            if cov_r >= 0.5 or cov_s >= 0.6:
                stats["old_already_in_2026"] += 1
                continue
            direction = DIR_OLD.get(cl(p.get("Direction")).upper(), cl(p.get("Direction")))
            roads = []
            if matcher:
                try:
                    seq = []
                    for q in cs:
                        seq += matcher.sequence(q)
                    roads = roads_in_order(seq)
                except Exception:
                    pass
            ln_m = line.length
            e = {
                "src": "he2021",
                "road": road, "dir": direction,
                "dl": DIR_LETTER.get(direction, (direction[:1] or "X").upper()),
                "from": "", "to": "", "fromN": "", "toN": "",
                "desc": desc, "rid": ref, "no": 1,
                "sym": SYM_OLD.get(cl(p.get("Symbol")).upper(), ""),
                "cls": "", "mi": round(ln_m / 1609.344, 1), "min": None,
                "lims": [], "roads": roads,
                "line": [simplify(q) for q in cs],
                "closed": [],
                "pts": [], "toll": None,
                "ends": [[round(a[0], 5), round(a[1], 5)], [round(b[0], 5), round(b[1], 5)]],
                "_cov": [round(cov_r, 2), round(cov_s, 2)],
            }
            # junction pair from the description, e.g. "M25 JUNCTIONS 5 TO 6", "M27 Jct 9 to Jct 11"
            m = re.search(r"(?:JUNCTIONS?|JCTS?|J)\s*(\d+\s*[AB]?)\s*(?:TO|-|–)\s*(?:J(?:UNCTION|CT)?\s*)?(\d+\s*[AB]?)", desc.upper())
            if m:
                e["from"], e["to"] = "J" + m.group(1).replace(" ", "").lower(), "J" + m.group(2).replace(" ", "").lower()
                # description gives the closed stretch in road order; the route runs from -> to in travel direction
            else:
                m = re.search(r"J(\d+[AB]?)-(\d+[AB]?)", cl(p.get("Old_Ref")).upper())
                if m:
                    e["from"], e["to"] = "J" + m.group(1).lower(), "J" + m.group(2).lower()
            e["fromN"], e["toN"] = e["from"], e["to"]
            old_added.append(e)
        stats["old_added"] = len(old_added)
        # The 2021 dataset has no closed-stretch layer. Derive it after deduplication so the
        # selection of legacy routes and their IDs stays unchanged.
        from diversions_closed import fill_legacy_closed
        stats["old_closed_derived"] = fill_legacy_closed(old_added, simplify)

    all_e = entries + old_added
    # ---------------- anchor ids
    groups = collections.defaultdict(list)
    for e in all_e:
        base = "-".join([tok(e["road"]), tok(e["from"]) if e["from"] else tok(e["desc"])[:18] or "X",
                         tok(e["to"]) if e["to"] else "X", e["dl"]])
        if not e["from"] and not e["to"]:
            base = "-".join([tok(e["road"]), tok(e["desc"])[:24] or tok(e["rid"]), e["dl"]])
        groups[base].append(e)
    for base, es in groups.items():
        es.sort(key=lambda e: (e["src"] != "nh2026", e["no"], e["rid"]))
        for i, e in enumerate(es):
            e["id"] = base if i == 0 else "%s-%d" % (base, i + 1)
    ids = collections.Counter(e["id"] for e in all_e)
    assert all(v == 1 for v in ids.values()), [k for k, v in ids.items() if v > 1]

    all_e.sort(key=lambda e: (road_order(e["road"]), e["dir"], e["fromN"], e["toN"], e["no"]))
    for e in all_e:
        e.pop("_cov", None) if "--keep-cov" not in argv else None

    pub = dt.datetime.fromtimestamp(src_modified / 1000, dt.timezone.utc)
    meta = {
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "source_modified": pub.strftime("%Y-%m-%d"),
        "source_modified_label": pub.strftime("%-d %B %Y"),
        "counts": {"nh2026": stats["nh2026"], "he2021": stats["old_added"], "total": len(all_e)},
        "roads_named": sum(1 for e in all_e if e["roads"]),
    }
    # safety: never replace the published page data with an empty/broken download
    if not stats["nh2026"]:
        sys.exit("No 2026 routes kept; leaving existing diversions/data unchanged")
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "diversions.json"), "w") as fh:
        json.dump({"meta": meta, "entries": all_e}, fh, separators=(",", ":"), ensure_ascii=False)
    # small index for the live page links
    idx = [{"id": e["id"], "road": e["road"], "dir": e["dir"], "from": e["from"], "to": e["to"],
            "desc": e["desc"], "src": e["src"], "no": e["no"],
            "ends": e.get("ends") or ([e["closed"][0][0], e["closed"][0][-1]] if e["closed"] else
                                      ([e["line"][0][0], e["line"][0][-1]] if e["line"] else None))}
           for e in all_e]
    with open(os.path.join(OUT_DIR, "index.json"), "w") as fh:
        json.dump(idx, fh, separators=(",", ":"), ensure_ascii=False)
    print(json.dumps({"stats": stats, "meta": meta}, default=str))
    return all_e


if __name__ == "__main__":
    build(sys.argv[1:])
