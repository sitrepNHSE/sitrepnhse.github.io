#!/usr/bin/env python3
"""Builds national/data.json for the National full road closures page (seroc.uk/national/, 26 Dec 2026).

Full carriageway and slip road closures on the whole National Highways strategic road network in England:
  * National Highways Road and Lane Closures (DATEX II v2): the downloads already made by fetch.py in the same
    update run are reused (no extra NH API calls).
  * TomTom Traffic Incidents, road closed (iconCategory 8), England covered by bbox tiles. Refreshed at most every
    TT_REFRESH_MIN minutes; the last result is cached in national/tomtom_state.json (committed by the update workflow).
NH data takes priority: a TomTom road-closed item on the same road within DEDUPE_KM of an NH full/slip closure is dropped.
Called from fetch.py at the end of each update run; a failure here never affects the South East data.json.
Keys come from env NH_API_KEY / TOMTOM_API_KEY only and are never written anywhere.
"""
import json, math, os, re, sys, urllib.request, urllib.parse, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sitrep  # noqa: E402
import fetch  # noqa: E402

OUT_DIR = os.path.join(ROOT, "national")
OUT = os.path.join(OUT_DIR, "data.json")
TT_STATE = os.path.join(OUT_DIR, "tomtom_state.json")
CAMS = os.path.join(OUT_DIR, "cameras.json")
REGIONS_FILE = os.path.join(HERE, "nh_regions.json")
UTC = dt.timezone.utc

REGIONS = ["North West", "North East / Yorkshire", "Midlands", "East", "South East", "South West"]
TT_REFRESH_MIN = 30          # national TomTom refresh interval
TT_RETRY_MIN = 30            # after a failed refresh, wait this long before trying again
DEDUPE_KM = 3.0
UPCOMING_HOURS = 12

# England bbox tiles (west, south, east, north), each under TomTom's 10,000 km2 bbox limit; tiles wholly at sea skipped.
TT_TILE_DLON, TT_TILE_DLAT = 1.0, 1.2
TT_EXTENT = (-5.8, 49.85, 1.85, 55.9)

# ---------------------------------------------------------------- regions (ONS regions grouped into NH operational regions)
_REG = None


def _regions():
    global _REG
    if _REG is None:
        _REG = json.load(open(REGIONS_FILE))["regions"]
    return _REG


def _in_ring(x, y, ring):
    c = False
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _seg_dist_km(px, py, ax, ay, bx, by):
    kx = 111.32 * math.cos(math.radians(py))
    ky = 110.57
    px, py = px * kx, py * ky
    ax, ay, bx, by = ax * kx, ay * ky, bx * kx, by * ky
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def locate(lat, lon):
    """-> (NH region or None, in_england). Points just off the simplified coast / border use the nearest region within 3 km."""
    if lat is None or lon is None:
        return None, True
    for g in _regions():
        if any(_in_ring(lon, lat, r) for r in g["rings"]):
            return g["nh"], True
    best, bd = None, 1e9
    for g in _regions():
        for r in g["rings"]:
            xs = [p[0] for p in r]
            ys = [p[1] for p in r]
            if lon < min(xs) - 0.1 or lon > max(xs) + 0.1 or lat < min(ys) - 0.1 or lat > max(ys) + 0.1:
                continue
            for i in range(len(r) - 1):
                d = _seg_dist_km(lon, lat, r[i][0], r[i][1], r[i + 1][0], r[i + 1][1])
                if d < bd:
                    bd, best = d, g["nh"]
    if best and bd <= 3.0:
        return best, True
    return None, False


# ---------------------------------------------------------------- NH closures
def _nh_items(pages, source, now, future=False):
    """Run sitrep.process_closures without the South East filter, then keep full carriageway and slip closures."""
    if not pages:
        return []
    orig_se, orig_m25 = sitrep.seg_in_se, sitrep.m25_in_scope
    sitrep.seg_in_se = lambda s: bool(s["pts"])
    sitrep.m25_in_scope = lambda t: True
    try:
        items, _ = sitrep.process_closures(pages, source, now, future_until=(now + dt.timedelta(hours=UPCOMING_HOURS)) if future else None)
    finally:
        sitrep.seg_in_se, sitrep.m25_in_scope = orig_se, orig_m25
    out, seen = [], set()
    for c in sitrep.merge_events(items):
        if c["category"] not in ("full", "slip"):
            continue
        ctr = c.get("centre")
        lat, lon = (round(ctr[0], 4), round(ctr[1], 4)) if ctr else (None, None)
        region, england = locate(lat, lon)
        if not england:
            continue
        item = {"src": "NH", "kind": c["category"], "full": c["category"] == "full", "planned": c["source"] == "planned",
                "road": c["road"], "direction": c.get("direction") or "", "location": "; ".join(c.get("locations") or []),
                "lanes": c.get("lanes_closed") or [], "desc": (c.get("description") or "")[:200] if c["source"] == "planned" else "",
                "start": c.get("started"), "end": None if c.get("end_is_placeholder") else c.get("ends"),
                "sid": c.get("situation"), "upd": c.get("last_updated"), "reason": c.get("reason"), "mp": c.get("marker_posts"),
                "region": region or "Other"}
        if lat is not None:
            item["lat"], item["lon"] = lat, lon
        if c["source"] == "planned":
            item["confirmed"] = bool(c.get("confirmed"))
        k = (item["kind"], item["road"], item["direction"], item["location"], item["planned"], item["start"])
        if k not in seen:
            seen.add(k)
            out.append(item)
    return out


def _pick(captured, ctype, hours_ahead=None):
    """Find captured closure pages by the request URL."""
    for url, pages in captured.items():
        if "/roads/v2.0/closures" not in url or ("closureType=" + ctype) not in url:
            continue
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        try:
            a = dt.datetime.fromisoformat(q["startDateTime"][0])
            b = dt.datetime.fromisoformat(q["endDateTime"][0])
        except Exception:
            continue
        span_h = (b - a).total_seconds() / 3600
        if hours_ahead is None:
            if ctype == "unplanned" or span_h < 1:
                return pages
        elif span_h >= hours_ahead - 0.1:
            return pages
    return None


# ---------------------------------------------------------------- TomTom
def _hav(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _seg_hits_box(p, q, b):
    w, s, e, n = b
    x1, y1 = p
    x2, y2 = q
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, x1 - w), (dx, e - x1), (-dy, y1 - s), (dy, n - y1)):
        if pp == 0:
            if qq < 0:
                return False
        else:
            t = qq / pp
            if pp < 0:
                if t > t1:
                    return False
                t0 = max(t0, t)
            else:
                if t < t0:
                    return False
                t1 = min(t1, t)
    return True


def tt_tiles():
    regs = _regions()
    rings = [r for g in regs for r in g["rings"]]
    W, S, E, N = TT_EXTENT
    tiles = []
    lon = W
    while lon < E - 1e-9:
        lat = S
        while lat < N - 1e-9:
            b = (round(lon, 3), round(lat, 3), round(min(lon + TT_TILE_DLON, E), 3), round(min(lat + TT_TILE_DLAT, N), 3))
            hit = False
            for r in rings:
                if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for x, y in r):
                    hit = True
                    break
                if any(_seg_hits_box(r[i], r[i + 1], b) for i in range(len(r) - 1)):
                    hit = True
                    break
            if not hit:
                _, hit = locate((b[1] + b[3]) / 2, (b[0] + b[2]) / 2)
            if hit:
                tiles.append(b)
            lat += TT_TILE_DLAT
        lon += TT_TILE_DLON
    return tiles


_SRN = None


def srn_roads():
    """Road numbers on the NH network, from the national camera list and the national diversion routes."""
    global _SRN
    if _SRN is None:
        s = set()
        for path, key in ((CAMS, "cameras"), (os.path.join(OUT_DIR, "diversions_index.json"), None)):
            try:
                d = json.load(open(path))
                rows = d[key] if key else d
                for r in rows:
                    s.add(sitrep.norm_road(r[1] if key else r.get("road")))
            except Exception:
                pass
        _SRN = {x for x in s if x}
    return _SRN


def _tt_fetch():
    key = os.environ["TOMTOM_API_KEY"]
    fields = "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,events{description,code,iconCategory},startTime,endTime,from,to,length,delay,roadNumbers,timeValidity}}}"
    got, tiles = {}, tt_tiles()
    calls = 0
    for w, s, e, n in tiles:
        q = urllib.parse.urlencode({"key": key, "bbox": "%.3f,%.3f,%.3f,%.3f" % (w, s, e, n), "fields": fields,
                                    "language": "en-GB", "timeValidityFilter": "present", "categoryFilter": "8"})
        calls += 1
        with urllib.request.urlopen("https://api.tomtom.com/traffic/services/5/incidentDetails?" + q, timeout=60) as r:
            for inc in json.load(r).get("incidents", []):
                got[inc["properties"]["id"]] = inc
    srn = srn_roads()
    out = []
    for inc in got.values():
        p, g = inc["properties"], inc.get("geometry") or {}
        if p.get("iconCategory") != 8:
            continue
        co = g.get("coordinates") or []
        if g.get("type") == "LineString" and co:
            pts = co
        elif g.get("type") == "Point" and co:
            pts = [co]
        else:
            continue
        lon, lat = pts[len(pts) // 2]
        roads = []
        for x in p.get("roadNumbers") or []:
            rr = sitrep.norm_road(x)
            if rr and rr not in roads and (not srn or rr in srn):
                roads.append(rr)
        if not roads:
            continue
        region, england = locate(lat, lon)
        if not england:
            continue
        # road closed (iconCategory 8) is kept by the 36 h stale rule, as on the South East page
        ev = [x.get("description") for x in p.get("events", []) if x.get("description")]
        out.append({"src": "TomTom", "kind": "full", "full": True, "planned": False, "road": ", ".join(roads), "direction": "",
                    "location": "", "from": p.get("from") or "", "to": p.get("to") or "", "delay_s": p.get("delay") or 0,
                    "events": ev, "start": p.get("startTime"), "end": p.get("endTime"), "id": p.get("id"),
                    "length_m": round(p.get("length") or 0), "magnitude": fetch.MAG.get(p.get("magnitudeOfDelay"), "unknown"),
                    "lat": round(lat, 4), "lon": round(lon, 4), "region": region or "Other",
                    "pts": [[round(c[1], 4), round(c[0], 4)] for c in pts[:: max(1, len(pts) // 12)]]})
    return out, calls, len(tiles)


def tomtom_national(now):
    """Returns (items, info). Uses the cached result unless it is older than TT_REFRESH_MIN."""
    try:
        st = json.load(open(TT_STATE))
    except Exception:
        st = {}
    def age_min(iso):
        try:
            return (now - dt.datetime.fromisoformat(iso)).total_seconds() / 60
        except Exception:
            return 1e9
    items = st.get("items") or []
    fetched = st.get("fetched_at")
    tried = st.get("tried_at")
    due = age_min(fetched) >= TT_REFRESH_MIN if fetched else True
    if due and tried and age_min(tried) < TT_RETRY_MIN and st.get("last_error"):
        due = False
    info = {"refresh_min": TT_REFRESH_MIN, "fetched_at": fetched, "tiles": st.get("tiles"), "cached": True}
    if not due:
        info["status"] = st.get("status") or "ok"
        if st.get("last_error"):
            info["status"] = "unavailable (%s), showing last result" % st["last_error"] if fetched else "unavailable (%s)" % st["last_error"]
        return items, info
    st["tried_at"] = now.isoformat(timespec="seconds")
    try:
        items, calls, ntiles = _tt_fetch()
        st.update({"items": items, "fetched_at": now.isoformat(timespec="seconds"), "status": "ok", "tiles": ntiles, "calls": calls})
        st.pop("last_error", None)
        info.update({"fetched_at": st["fetched_at"], "tiles": ntiles, "cached": False, "status": "ok"})
    except BaseException as ex:
        msg = str(ex)[:60] or type(ex).__name__
        if isinstance(ex, urllib.error.HTTPError) and ex.code == 403:
            msg = "HTTP 403 (TomTom key refused or out of credits)"
        st["last_error"] = msg
        st["status"] = "unavailable"
        info["status"] = "unavailable (%s)%s" % (msg, ", showing last result" if fetched else "")
        print("WARN national tomtom", msg, file=sys.stderr)
    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump(st, open(TT_STATE, "w"), separators=(",", ":"), ensure_ascii=False)
    return items, info


def dedupe_tt(tt, nh):
    keep, dropped = [], 0
    for t in tt:
        troads = {r.strip() for r in t["road"].split(",")}
        tpts = t.get("pts") or [[t["lat"], t["lon"]]]
        dup = False
        for c in nh:
            if c.get("lat") is None or c["road"] not in troads:
                continue
            if min(_hav(c["lat"], c["lon"], p[0], p[1]) for p in tpts) <= DEDUPE_KM:
                dup = True
                break
        if dup:
            dropped += 1
        else:
            keep.append(t)
    for t in keep:
        t.pop("pts", None)
    return keep, dropped


# ---------------------------------------------------------------- cameras
def cameras_dead_national(prev, body):
    dead = set(prev or [])
    try:
        ids = {c[0] for c in json.load(open(CAMS))["cameras"]}
    except Exception:
        return sorted(dead), set()
    try:
        req = urllib.request.Request(fetch.CAM_STATUS_URL, headers={"User-Agent": "sitrepnhse-livepage"})
        with urllib.request.urlopen(req, timeout=20) as r:
            dl = json.load(r).get("dead")
        if isinstance(dl, list):
            dead = {str(x) for x in dl if str(x) in ids}
    except BaseException as ex:
        print("WARN national cameras_dead", str(ex)[:60], file=sys.stderr)
    return sorted(dead), ids


def cameras_blank_national(prev_check, body, dead, ids, now):
    """Placeholder-image check, same logic as fetch.cameras_blank_part, scoped to cameras the national page can link to."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    prev_check = prev_check or {}
    checked = dict(prev_check.get("checked") or {})
    blank = set(prev_check.get("blank") or [])
    try:
        cams = json.load(open(CAMS))["cameras"]
        items = list(body.get("closures") or []) + list(body.get("upcoming") or [])
        cands = fetch.camera_shortlist({"lanes": items}, cams, fetch.BLANK_SHORTLIST, set(dead or []))
        due = []
        for cid in sorted(cands):
            t = checked.get(cid)
            try:
                age = (now - dt.datetime.fromisoformat(t)).total_seconds() / 60 if t else None
            except Exception:
                age = None
            if age is None or age >= fetch.BLANK_RECHECK_MIN:
                due.append(cid)
        due = due[:120]
        if due:
            fetch._load_placeholder_ref()
            t_end = time.monotonic() + 30
            def _check(cid):
                if time.monotonic() > t_end:
                    return "skipped"
                return fetch._is_placeholder(cid)
            with ThreadPoolExecutor(fetch.BLANK_WORKERS) as ex:
                results = list(ex.map(_check, due))
            stamp = now.isoformat(timespec="seconds")
            for cid, res in zip(due, results):
                if res is None or res == "skipped":
                    continue
                checked[cid] = stamp
                if res:
                    blank.add(cid)
                else:
                    blank.discard(cid)
            print("national camera placeholder check: %d candidates, %d checked, %d blank" % (len(cands), len(due), len(blank & cands)), file=sys.stderr)
        blank = {b for b in blank if b in ids}
        checked = {k: v for k, v in checked.items() if k in ids}
    except BaseException as ex:
        print("WARN national cameras_blank", str(ex)[:60], file=sys.stderr)
    return sorted(blank), {"blank": sorted(blank), "checked": checked}


# ---------------------------------------------------------------- main
def build(now, captured, se_status=None):
    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        old = json.load(open(OUT))
    except Exception:
        old = {}
    status = {}
    un_pages = _pick(captured, "unplanned")
    pl_pages = _pick(captured, "planned")
    pl12_pages = _pick(captured, "planned", UPCOMING_HOURS)
    closures = []
    if un_pages is None and pl_pages is None and pl12_pages is None:
        status["closures"] = "unavailable (no NH closures download in this run)"
        closures = [c for c in old.get("closures") or [] if c.get("src") == "NH"]
    else:
        status["closures"] = "ok"
        if un_pages is not None:
            closures += _nh_items(un_pages, "unplanned", now)
        if pl12_pages is not None:
            planned_all = _nh_items(pl12_pages, "planned", now)
            closures += planned_all
            upcoming = _nh_items(pl12_pages, "planned", now, future=True)
        elif pl_pages is not None:
            closures += _nh_items(pl_pages, "planned", now)
            upcoming = []
        else:
            upcoming = []
    if un_pages is None and pl_pages is None and pl12_pages is None:
        upcoming = old.get("upcoming") or []
    tt, tt_info = tomtom_national(now)
    tt_keep, tt_dropped = dedupe_tt([dict(t) for t in tt], closures)
    status["tomtom"] = tt_info.get("status") or "ok"
    allc = closures + tt_keep
    rank = lambda x: (0 if not x["planned"] else 1, x["src"] != "NH", x["road"])
    allc.sort(key=rank)
    upcoming.sort(key=lambda x: (x["start"] or "", x["road"]))
    by_region = {r: {"unplanned": 0, "planned": 0, "upcoming": 0} for r in REGIONS}
    for c in allc:
        by_region.setdefault(c["region"], {"unplanned": 0, "planned": 0, "upcoming": 0})
        by_region[c["region"]]["planned" if c["planned"] else "unplanned"] += 1
    for c in upcoming:
        by_region.setdefault(c["region"], {"unplanned": 0, "planned": 0, "upcoming": 0})
        by_region[c["region"]]["upcoming"] += 1
    body = {"region": "National Highways England", "status": status, "tomtom": tt_info,
            "counts": {"closures": len(allc), "unplanned": sum(1 for c in allc if not c["planned"]),
                       "planned": sum(1 for c in allc if c["planned"]),
                       "full": sum(1 for c in allc if c["kind"] == "full"), "slip": sum(1 for c in allc if c["kind"] == "slip"),
                       "nh": len(closures), "tomtom": len(tt_keep), "tomtom_duplicates_removed": tt_dropped,
                       "upcoming": len(upcoming)},
            "by_region": by_region, "closures": allc, "upcoming": upcoming}
    dead, ids = cameras_dead_national(old.get("cameras_dead"), body)
    blank, bcheck = cameras_blank_national(old.get("cameras_blank_check"), body, dead, ids, now)
    body["cameras_blank_check"] = bcheck
    body["cameras_dead"] = sorted(set(dead) | set(blank))
    old_cmp = dict(old)
    old_cmp.pop("updated_at", None)
    if old_cmp == json.loads(json.dumps(body)):
        print("national: no change")
        return body
    body["updated_at"] = now.isoformat(timespec="seconds")
    json.dump(body, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    print("national written", body["counts"], status)
    return body


if __name__ == "__main__":
    # manual run: download the NH closure feeds directly (3 requests) and build national/data.json
    now = dt.datetime.now(UTC)
    api = sitrep.Api()
    f = "%Y-%m-%dT%H:%M:%S"
    cap = {}
    for u in (sitrep.HOST + "/roads/v2.0/closures?closureType=unplanned&startDateTime=%s&endDateTime=%s" % ((now - dt.timedelta(hours=24)).strftime(f), (now + dt.timedelta(hours=24)).strftime(f)),
              sitrep.HOST + "/roads/v2.0/closures?closureType=planned&startDateTime=%s&endDateTime=%s" % (now.strftime(f), (now + dt.timedelta(minutes=1)).strftime(f)),
              sitrep.HOST + "/roads/v2.0/closures?closureType=planned&startDateTime=%s&endDateTime=%s" % (now.strftime(f), (now + dt.timedelta(hours=12)).strftime(f))):
        cap[u] = api.pages(u)
    build(now, cap)
