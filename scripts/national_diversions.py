#!/usr/bin/env python3
"""Builds national/diversions.json and national/diversions_index.json for the National full closures page.

National Highways "Diversion Routes Public View" (2026) only, whole of England: no South East filtering and no
2021 Highways England dataset. Same entry format as diversions/data/diversions.json (scripts/diversions.py), so the
page reuses the same matcher and inline panel. Road names along each route come from OpenStreetMap
(scripts/diversions_osm_national.json.gz, (c) OpenStreetMap contributors, ODbL); where that file is missing the
South East extract scripts/diversions_osm_roads.json.gz is used and routes outside it show the map only.

Usage: python3 scripts/national_diversions.py            (downloads fresh NH data)
       python3 scripts/national_diversions.py --cached DIR
"""
import collections, json, os, sys, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import diversions as dv  # noqa: E402

OUT_DIR = os.path.join(ROOT, "national")
OSM_NAT = os.path.join(HERE, "diversions_osm_national.json.gz")


def norm_road(r):
    r = dv.norm_road(r)
    return {"A40 TRUNK ROAD": "A40", "A449 TRUNK ROAD": "A449"}.get(r, r)


def build(argv):
    cached = argv[argv.index("--cached") + 1] if "--cached" in argv else None
    if cached:
        stretches = json.load(open(os.path.join(cached, "raw1.geojson")))["features"]
        routes = json.load(open(os.path.join(cached, "raw2.geojson")))["features"]
        points = json.load(open(os.path.join(cached, "raw3.geojson")))["features"]
        src_modified = None
        mp = os.path.join(cached, "item.json")
        if os.path.exists(mp):
            src_modified = json.load(open(mp)).get("modified")
    else:
        stretches = dv.download_layer(1)
        routes = dv.download_layer(2)
        points = dv.download_layer(3)
        try:
            src_modified = dv.get_json(dv.NH_ITEM).get("modified")
        except Exception:
            src_modified = None
    if not src_modified:
        src_modified = 1788878740000

    sidx = collections.defaultdict(list)
    for s in stretches:
        sidx[s["properties"].get("SRNClosureStretchGUID")].append(s)
    pidx = collections.defaultdict(list)
    for p in points:
        pidx[p["properties"].get("DiversionRouteGUID")].append(p)

    osm = OSM_NAT if os.path.exists(OSM_NAT) else dv.OSM_PATH
    matcher = None
    try:
        matcher = dv.RoadMatcher(osm)
    except Exception as e:
        print("OSM matching unavailable:", e, file=sys.stderr)

    entries = []
    stats = collections.Counter()
    for f in routes:
        p = f["properties"]
        road = norm_road(p.get("RoadName"))
        if p.get("RecordState") == "Discontinued" or not road:
            continue
        sts = sidx.get(p.get("SRNClosureStretchGUID"), [])
        st_parts = []
        for s in sts:
            st_parts += [q for q in dv.parts(s["geometry"]) if len(q) > 1]
        if not st_parts and not dv.coords_of(f["geometry"]):
            stats["no_geometry"] += 1
            continue
        direction = dv.cl(p.get("Direction"))
        st0 = sts[0]["properties"] if sts else {}
        jf = dv.cl(p.get("JunctionFrom")) or dv.cl(st0.get("JunctionNumberFrom"))
        jt = dv.cl(p.get("JunctionTo")) or dv.cl(st0.get("JunctionNumberTo"))
        lims, pts_out = [], []
        for q in pidx.get(p.get("DiversionRouteGUID"), []):
            qp = q["properties"]
            t = dv.cl(qp.get("RestrictionType")).lower()
            v = qp.get("MeasureValue")
            u = dv.cl(qp.get("MeasureUnit")).lower()
            if t == "width" and u == "tonnes":
                u = "metres"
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
        rp = dv.parts(f["geometry"])
        roads = []
        if matcher and rp:
            try:
                seq = []
                for q in rp:
                    seq += matcher.sequence(q)
                roads = dv.roads_in_order(seq)
            except Exception as e:
                print("match failed", p.get("DiversionRouteID"), e, file=sys.stderr)
        entries.append({
            "src": "nh2026", "road": road, "dir": direction,
            "dl": dv.DIR_LETTER.get(direction, (direction[:1] or "X").upper()),
            "from": jf, "to": jt, "fromN": dv.jname(jf), "toN": dv.jname(jt),
            "desc": dv.cl(p.get("Description")) or dv.cl(st0.get("Description")),
            "rid": dv.cl(p.get("DiversionRouteID")),
            "no": p.get("RouteNumber") or 1,
            "sym": dv.cl(p.get("SignageSymbol")),
            "cls": dv.cl(p.get("RouteClassification")).replace("Class_", ""),
            "mi": round(p["RouteLengthMiles"], 1) if p.get("RouteLengthMiles") is not None else None,
            "min": p.get("EstimatedTravelTime"),
            "lims": lims, "roads": roads,
            "line": dv.simplify_parts(f["geometry"]),
            "closed": [dv.simplify(q) for q in st_parts],
            "pts": pts_out,
            "toll": dv.cl(p.get("TollOnRoute")) or None,
        })
        stats["nh2026"] += 1

    groups = collections.defaultdict(list)
    for e in entries:
        base = "-".join([dv.tok(e["road"]), dv.tok(e["from"]) if e["from"] else dv.tok(e["desc"])[:18] or "X",
                         dv.tok(e["to"]) if e["to"] else "X", e["dl"]])
        if not e["from"] and not e["to"]:
            base = "-".join([dv.tok(e["road"]), dv.tok(e["desc"])[:24] or dv.tok(e["rid"]), e["dl"]])
        groups[base].append(e)
    for base, es in groups.items():
        es.sort(key=lambda e: (e["no"], e["rid"]))
        for i, e in enumerate(es):
            e["id"] = base if i == 0 else "%s-%d" % (base, i + 1)
    ids = collections.Counter(e["id"] for e in entries)
    assert all(v == 1 for v in ids.values()), [k for k, v in ids.items() if v > 1]
    entries.sort(key=lambda e: (dv.road_order(e["road"]), e["dir"], e["fromN"], e["toN"], e["no"]))

    if not entries:
        sys.exit("No 2026 routes; leaving existing national diversion data unchanged")
    pub = dt.datetime.fromtimestamp(src_modified / 1000, dt.timezone.utc)
    meta = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "source_modified": pub.strftime("%Y-%m-%d"), "source_modified_label": pub.strftime("%-d %B %Y"),
            "counts": {"nh2026": len(entries), "total": len(entries)},
            "roads_named": sum(1 for e in entries if e["roads"]), "scope": "England, NH 2026 diversion routes"}
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "diversions.json"), "w") as fh:
        json.dump({"meta": meta, "entries": entries}, fh, separators=(",", ":"), ensure_ascii=False)
    idx = [{"id": e["id"], "road": e["road"], "dir": e["dir"], "from": e["from"], "to": e["to"],
            "desc": e["desc"], "src": e["src"], "no": e["no"],
            "ends": ([e["closed"][0][0], e["closed"][0][-1]] if e["closed"] else
                     ([e["line"][0][0], e["line"][0][-1]] if e["line"] else None))}
           for e in entries]
    with open(os.path.join(OUT_DIR, "diversions_index.json"), "w") as fh:
        json.dump(idx, fh, separators=(",", ":"), ensure_ascii=False)
    print(json.dumps({"stats": stats, "meta": meta, "osm": os.path.basename(osm)}))


if __name__ == "__main__":
    build(sys.argv[1:])
