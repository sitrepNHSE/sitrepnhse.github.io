#!/usr/bin/env python3
"""Builds data.json for the live South East page: set VMS signs, active speed restrictions, TomTom incidents.
Reuses sitrep.py / matrix.py (copied from the Signs & Signals box): dedupe + South East filters
(no M4, no M40, M25 J1-J14 incl. J1a/J1b, A282 separate). Keys come from env NH_API_KEY and TOMTOM_API_KEY only."""
import json, os, re, sys, urllib.request, urllib.parse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sitrep, matrix, preshift, ticker, closure_filter, sign_lanes, sign_incidents

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data.json")
UTC, LON = dt.timezone.utc, sitrep.LON
JT_RE = re.compile(r"^\s*to\b", re.I)
TT_TYPES = {1: "Accident", 2: "Fog", 3: "Dangerous conditions", 4: "Rain", 5: "Ice", 6: "Congestion", 7: "Lane closed",
            8: "Road closed", 9: "Road works", 10: "Wind", 11: "Flooding", 14: "Broken-down vehicle"}
MAG = {0: "unknown", 1: "minor", 2: "moderate", 3: "major", 4: "closure"}


def vms_part(now):
    global CAPTURED_VMS
    api = sitrep.Api()
    # 28 Dec 2026: fetch national VMS once (5 pages) and reuse for SE signs, sign_legends_national and national.py (0 extra calls).
    pages = api.pages(sitrep.HOST + "/dvms/v1.0/vms")
    pages, dropped = sitrep.dedupe_vms_pages(pages)
    CAPTURED_VMS = pages
    signs, stats, _ = sitrep.process_vms(pages, now)
    raw = matrix.raw_lines_by_controller(pages)
    out = []
    for s in signs:
        if "travelTime" in (s["type"] or ""):
            continue                      # travel-time signs dropped, as in the sitrep
        r = raw.get(s["controller"], {"lines": [], "size": None})
        lines = [matrix.clean(x) for x in r["lines"]]
        while lines and not lines[-1]:
            lines.pop()
        if not lines:
            lines = [x.strip() for x in s["legend"].split(" / ")]
        out.append({"road": s["road"], "direction": s["direction"] or "", "location": s["location"] or "", "set_at": s["set_at"],
                    "lines": lines, "size": r["size"] or "", "journey": bool(JT_RE.search(s["legend"])),
                    "sig": sitrep.significance(s["legend"], ""),
                    "lat": round(s["lat_lon"][0], 5) if s.get("lat_lon") else None, "lon": round(s["lat_lon"][1], 5) if s.get("lat_lon") else None,
                    "sid": s.get("controller"), "set_by": s.get("set_by"), "reason": s.get("reason")})
    out.sort(key=lambda x: (x["road"], x["lines"], x["location"], x["set_at"] or ""))
    return out, dropped


def speed_part(now):
    api = sitrep.Api()
    seen, out = set(), []
    for typ in ("planned", "unplanned"):
        url = sitrep.HOST + "/sma/v1.0/speedManagedAreas?speedRestrictionType=" + typ
        if typ == "unplanned":
            f = "%Y-%m-%dT%H:%M:%S"
            url += "&startDateTime=" + (now - dt.timedelta(hours=24)).strftime(f) + "&endDateTime=" + now.strftime(f)
        for pg in api.pages(url, max_pages=8):
            for sit in sitrep.get_in(pg, "D2Payload", "situation", default=[]):
                for rec in sit.get("situationRecord", []):
                    r = rec.get("sitSpeedManagement")
                    if not r or sitrep.get_in(r, "validity", "validityStatus") != "active":
                        continue
                    kmh = r.get("temporarySpeedLimit") or 0
                    if kmh <= 0:
                        continue
                    src = sitrep.get_in(r, "source", "sourceIdentification") or ""
                    ends = sitrep.get_in(r, "validity", "validityTimeSpecification", "overallEndTime")
                    if src == "Signs and Signals" and ends and sitrep.p_time(ends) < now - dt.timedelta(minutes=30):
                        continue         # placeholder 15-min end long gone: stale
                    for seg in sitrep.segments(r):
                        if not sitrep.seg_in_se(seg):
                            continue
                        if seg["road"] == "M25" and not sitrep.m25_in_scope(seg["desc"]):
                            continue
                        com = ((r.get("generalPublicComment") or [{}])[0].get("comment") or "").strip()
                        item = {"road": seg["road"], "direction": sitrep.display_direction(seg["desc"], seg["direction"]) or "",
                                "location": seg["desc"] or "", "mph": round(kmh / 1.609344), "kind": "signals" if src == "Signs and Signals" else "roadworks",
                                "mandatory": r.get("complianceOption") == "mandatory", "comment": com,
                                "ends": None if src == "Signs and Signals" else ends}
                        if src == "Signs and Signals":
                            item["since"] = sitrep.get_in(r, "validity", "validityTimeSpecification", "overallStartTime")
                        k = (item["road"], item["location"], item["mph"], com, item["kind"])
                        if k not in seen:
                            seen.add(k)
                            out.append(item)
                        break
    out.sort(key=lambda x: (x["road"], x["location"]))
    return out


def m25_ok(lat, lon):
    """TomTom has no junction numbers: M25 J1-J14 by coordinates = the southern arc, Dartford round to Heathrow.
    Drops everything north of ~51.47N (J14/J15 at the M4) and the Dartford Crossing / J30-J31 end (east of 0.23E, north of 51.44N)."""
    return lat <= 51.47 and -0.55 <= lon <= 0.33 and not (lon > 0.23 and lat > 51.44)


# Andrew 27 Dec 2026: TomTom switched off completely. While False no TomTom request is made by any script or workflow.
# The TOMTOM_API_KEY secret is kept so TomTom can be switched back on by setting this to True.
TOMTOM_ENABLED = False

TOMTOM_EXCLUDE = {"A40", "A24", "A404"}  # Andrew 13 Dec 2026: drop these from TomTom incidents only

# Andrew 13 Dec 2026: drop TomTom incidents inside the TfL / Greater London boundary (ONS London region, scripts/greater_london.json).
# M25 and A282 incidents are left as they are.
LONDON_EXEMPT = {"M25", "A282"}
try:
    LONDON_RING = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "greater_london.json")))["ring"]
except Exception:
    LONDON_RING = []


def in_london(lat, lon):
    """Ray-casting point-in-polygon (pure Python). Ring is [lon, lat] pairs, closed."""
    ring, x, y, c = LONDON_RING, lon, lat, False
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


# Hide TomTom incident-type entries (not roadworks 9, road closed 8, lane closed 7)
# that have been up for more than 36 hours with no delay (Andrew, 26 Dec 2026).
TT_STALE_KEEP = {7, 8, 9}
TT_STALE_HOURS = 36
def stale_tt(p):
    import datetime as _dt
    if p.get("iconCategory") in TT_STALE_KEEP or (p.get("delay") or 0) > 0:
        return False
    st = p.get("startTime")
    if not st:
        return False
    try:
        t = _dt.datetime.fromisoformat(st.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (_dt.datetime.now(_dt.timezone.utc) - t).total_seconds() > TT_STALE_HOURS * 3600


def london_incident(pts, lat, lon):
    """True if the incident is mostly or entirely inside Greater London, or (at least) its midpoint is inside."""
    if not LONDON_RING:
        return False
    if in_london(lat, lon):
        return True
    flags = [in_london(p[1], p[0]) for p in pts]
    return bool(flags) and sum(flags) * 2 > len(flags)


def tomtom_part():
    if not TOMTOM_ENABLED:
        return []                  # switched off: no TomTom call
    key = os.environ["TOMTOM_API_KEY"]
    s, w, n, e = sitrep.SE_BOX
    w = min(w, -1.80)   # Andrew 27 Dec 2026: include the A31 Ringwood-Cadnam stretch, which runs west of -1.65
    fields = "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,events{description,code,iconCategory},startTime,endTime,from,to,length,delay,roadNumbers,timeValidity}}}"
    edges = [w + (e - w) * i / 4 for i in range(5)]
    got = {}
    for i in range(4):
        q = urllib.parse.urlencode({"key": key, "bbox": "%.4f,%.4f,%.4f,%.4f" % (edges[i], s, edges[i + 1], n), "fields": fields,
                                    "language": "en-GB", "timeValidityFilter": "present"})
        with urllib.request.urlopen("https://api.tomtom.com/traffic/services/5/incidentDetails?" + q, timeout=60) as r:
            for inc in json.load(r).get("incidents", []):
                got[inc["properties"]["id"]] = inc
    out = []
    for inc in got.values():
        p, g = inc["properties"], inc.get("geometry") or {}
        co = g.get("coordinates") or []
        if g.get("type") == "LineString" and co:
            lon, lat = co[len(co) // 2]
            pts = co
        elif g.get("type") == "Point" and co:
            lon, lat = co
            pts = [co]
        else:
            continue
        roads = [sitrep.norm_road(x) for x in (p.get("roadNumbers") or [])]
        if not sitrep.in_box(lat, lon) and not ("A31" in roads and sitrep.in_se_box(lat, lon, "A31")):
            continue
        keep = []
        for r in roads:
            if r not in sitrep.SE_ROADS or r in TOMTOM_EXCLUDE:
                continue                 # also drops M4 / M40
            if r == "M25" and not m25_ok(lat, lon):
                continue
            keep.append(r)
        if not keep:
            continue
        if not LONDON_EXEMPT.intersection(keep) and london_incident(pts, lat, lon):
            continue                 # inside Greater London (TfL area), except M25 / A282
        if stale_tt(p):
            continue                 # long-running (>36 h) incident-type item with no delay: likely stale
        ev = [x.get("description") for x in p.get("events", []) if x.get("description")]
        out.append({"type": TT_TYPES.get(p.get("iconCategory"), "Incident"), "cat": p.get("iconCategory"), "roads": keep, "events": ev,
                    "from": p.get("from") or "", "to": p.get("to") or "", "delay_s": p.get("delay") or 0,
                    "length_m": round(p.get("length") or 0), "magnitude": MAG.get(p.get("magnitudeOfDelay"), "unknown"),
                    "id": p.get("id"), "end": p.get("endTime"),
                    "mag": p.get("magnitudeOfDelay") or 0, "start": p.get("startTime"), "lat": round(lat, 4), "lon": round(lon, 4)})
    out.sort(key=lambda x: (-({4: 5, 3: 4, 2: 3, 1: 2, 0: 1}.get(x["mag"], 0)), -x["delay_s"], x["roads"]))
    return out


def nh_closures_part(now):
    """Lane, hard-shoulder, slip and full closures from /roads/v2.0/closures, active now, South East filters (sitrep.py)."""
    api = sitrep.Api()
    f = "%Y-%m-%dT%H:%M:%S"
    u = sitrep.HOST + "/roads/v2.0/closures?closureType=unplanned&startDateTime=%s&endDateTime=%s" % ((now - dt.timedelta(hours=24)).strftime(f), (now + dt.timedelta(hours=24)).strftime(f))
    un, _ = sitrep.process_closures(api.pages(u), "unplanned", now, live_filter=True)
    u = sitrep.HOST + "/roads/v2.0/closures?closureType=planned&startDateTime=%s&endDateTime=%s" % (now.strftime(f), (now + dt.timedelta(minutes=1)).strftime(f))
    pl, _ = sitrep.process_closures(api.pages(u), "planned", now)
    out, seen = [], set()
    for c in sitrep.merge_events(un + pl):
        if c["category"] not in ("full", "lane", "shoulder", "slip"):
            continue
        locs = c.get("locations") or []
        item = {"src": "NH", "kind": c["category"], "full": c["category"] == "full", "planned": c["source"] == "planned",
                "road": c["road"], "direction": c.get("direction") or "", "location": "; ".join(locs),
                "lanes": c.get("lanes_closed") or [], "desc": (c.get("description") or "")[:200] if c["source"] == "planned" else "",
                "start": c.get("started"), "end": None if c.get("end_is_placeholder") else c.get("ends"),
                "sid": c.get("situation"), "upd": c.get("last_updated"), "reason": c.get("reason"), "mp": c.get("marker_posts")}
        if c.get("tunnel_datex"):
            item["tunnel_datex"] = c["tunnel_datex"]
        ctr = c.get("centre")
        if ctr:
            item["lat"], item["lon"] = round(ctr[0], 4), round(ctr[1], 4)
        k = (item["kind"], item["road"], item["direction"], item["location"], item["planned"])
        if c.get("generic_lane"):
            item["generic_lane"] = True
        if c.get("_started_exact"):
            item["_started_exact"] = c["_started_exact"]
        if c["category"] == "lane" and c["source"] == "unplanned" and str(c.get("situation") or "").startswith("signs/"):
            item["datex_sign_lane"] = True
        # Signal-derived DATEX lane closures are filtered and merged per section later (sign_lanes.merge_datex).
        if item.get("datex_sign_lane"):
            out.append(item)
        elif k not in seen:
            seen.add(k)
            out.append(item)
    return out


# Andrew 14 Dec 2026: drop the old, de-trunked (local authority) A2 and A20 stretches that run parallel to the M2 / M20.
# A2: between Strood / M2 J1 and Brenley Corner (M2 J7). A20: between Swanley / M20 J1 and Folkestone / M20 J13.
# Cuts checked against OpenStreetMap road geometry: the old A2 (OSM primary) runs lon 0.456 to 0.925, the trunk A2 ends at
# 0.435 (west) and resumes at 0.925 (Brenley); the old A20 runs lon 0.194 to 1.130, the trunk A20 ends at 0.187 (Swanley) and
# resumes at 1.160 (Folkestone). Both roads run roughly west-east, so a longitude window is enough. Applied to TomTom (incidents and
# TomTom lane closures) and HERE; National Highways' own data only covers its network and is left alone.
OLD_A2 = (0.450, 0.925)
OLD_A20 = (0.192, 1.145)


def on_old_local_stretch(roads, lon):
    if lon is None:
        return False
    roads = roads if isinstance(roads, (list, tuple, set)) else [r.strip() for r in str(roads).split(",")]
    roads = set(roads)
    if "A2" in roads and OLD_A2[0] < lon < OLD_A2[1]:
        return True
    if "A20" in roads and OLD_A20[0] < lon < OLD_A20[1]:
        return True
    return False



# 26 Dec 2026 (Andrew): unplanned closure records come from roadside signs/signals (situation id "signs/..."), and the
# record itself says "carriagewayClosures" even when the sign only closes a slip road (e.g. M25 J2 "SLIP ROAD / CLOSED-SLOW").
# Such items are relabelled from the sign text: slip / exit / entry / link wording -> slip road closure (kind "slip",
# full false); any other sign-derived full closure stays full but is marked from_signs. The sign text is kept in sign_text.
SIGN_SLIP_RE = re.compile(r"\bSLIP|\bEXITS?\b|\bENTRY\b|\bENTRANCE\b|\bLINK\b", re.I)


def is_sign_derived(c):
    return c.get("src", "NH") == "NH" and (str(c.get("sid") or "").startswith("signs/")
                                          or str(c.get("reason") or "").lower().startswith("set from roadside"))


def sign_legends_national():
    """controller id -> text lines, from the national VMS feed (reuses CAPTURED_VMS when already fetched)."""
    pages = CAPTURED_VMS
    if pages is None:
        api = sitrep.Api()
        pages = api.pages(sitrep.HOST + "/dvms/v1.0/vms")
    raw = matrix.raw_lines_by_controller(pages)
    return {k: [matrix.clean(x) for x in v["lines"]] for k, v in raw.items()}


def previous_sign_texts(*paths_and_keys):
    """sid -> sign_text remembered in earlier output files (only closure legends are stored there)."""
    prev = {}
    for path, key in paths_and_keys:
        try:
            for c in json.load(open(path)).get(key) or []:
                if c.get("sid") and c.get("sign_text") and c["sid"] not in prev:
                    prev[c["sid"]] = c["sign_text"]
        except Exception:
            pass
    return prev


def label_sign_closures(items, legends, national_fallback=False, previous=None):
    legends = dict(legends or {})
    todo = [c for c in items if is_sign_derived(c)]
    if national_fallback and any(c.get("sid") not in legends for c in todo):
        try:
            legends.update({k: v for k, v in sign_legends_national().items() if k not in legends})
        except BaseException as ex:
            print("WARN sign legends", (str(ex)[:60] or type(ex).__name__), file=sys.stderr)
    for c in todo:
        c["from_signs"] = True
        lines = [x for x in (legends.get(c.get("sid")) or []) if x and x.strip()]
        text = " / ".join(x.strip() for x in lines)
        # the sign may have been changed since the closure record was set (e.g. now a journey-time legend):
        # only use the text if it still mentions a closure
        if text and re.search(r"CLOS", text, re.I):
            c["sign_text"] = text
        else:
            # sign cleared or changed since: keep the closure legend seen on an earlier run (carried in the previous data file)
            text = (previous or {}).get(c.get("sid")) or ""
            if text:
                c["sign_text"] = text
        if c.get("kind") == "full" and text and SIGN_SLIP_RE.search(text):
            c["kind"], c["full"] = "slip", False
            c["slip_from_signs"] = True
    return items

def lanes_part(nh, tt):
    out = list(nh)
    for i in tt:
        if i.get("cat") not in (7, 8):
            continue
        out.append({"src": "TomTom", "kind": "full" if i["cat"] == 8 else "lane", "full": i["cat"] == 8, "planned": False,
                    "road": ", ".join(i["roads"]), "direction": "", "location": "", "from": i["from"], "to": i["to"],
                    "delay_s": i["delay_s"], "events": i["events"], "start": i.get("start"), "end": i.get("end"),
                    "id": i.get("id"), "length_m": i.get("length_m"), "magnitude": i.get("magnitude"),
                    "lat": i.get("lat"), "lon": i.get("lon")})
    rank = lambda x: (0 if x["full"] else 1 if not x["planned"] else 2, x["src"] != "NH", x["road"])
    out.sort(key=rank)
    return out


def preshift_block(now, status, old_ps, nh, data):
    """'Before your shift' sections. Each part is isolated: a failure only sets its own status and leaves that part empty."""
    ps, partial = {}, [k for k in ("closures", "speed", "tomtom") if status.get(k) not in ("ok", "off")]

    def run(key, skey, fn):
        try:
            ps[key], status[skey] = fn(), "ok"
        except BaseException as ex:                       # SystemExit from sitrep.Api included
            ps[key], status[skey] = None, "unavailable (%s)" % (str(ex)[:60] or type(ex).__name__)
            print("WARN", skey, status[skey], file=sys.stderr)
    run("planned", "planned12", lambda: preshift.planned_part(now))
    run("met", "weather_met", preshift.met_office)
    run("floods", "weather_floods", preshift.floods)
    run("weather_obs", "weather_obs", lambda: preshift.weather_obs(now, old_ps.get("weather_obs")))
    run("ports", "ports", lambda: dict(preshift.ports_part(now, old_ps, nh, data["signs"], data["speed"], data["tomtom"]), partial=partial))
    run("airports", "airports", lambda: preshift.airports_part(now, old_ps))
    run("dartford", "dartford", lambda: dict(preshift.dartford_part(nh, data["signs"], data["speed"], data["tomtom"]), partial=partial))
    run("events", "events", lambda: preshift.events_part(now, old_ps))
    return ps


CAM_STATUS_URL = "https://trafficengland.uk/api/camera-status"


def _previous_camera_status(old_data):
    """Previous status-feed result only: cameras_dead also contains merged placeholder flags."""
    bc = old_data.get("cameras_blank_check") or {}
    if isinstance(bc.get("status_dead"), list):
        return list(bc["status_dead"])
    prev = old_data.get("cameras_dead")
    if isinstance(prev, list):
        return sorted(set(prev) - set(bc.get("blank") or []))
    return prev


def cameras_dead_part(old_data):
    """Nearest-camera links: ids of public cameras currently marked unavailable (trafficengland.uk camera status).
    Keeps only cameras listed in cameras.json; on failure keeps the previous status-feed list."""
    prev = _previous_camera_status(old_data)
    try:
        req = urllib.request.Request(CAM_STATUS_URL, headers={"User-Agent": "sitrepnhse-livepage"})
        with urllib.request.urlopen(req, timeout=20) as r:
            dead = json.load(r).get("dead")
        if not isinstance(dead, list):
            raise ValueError("no dead list")
        with open(os.path.join(os.path.dirname(OUT), "cameras.json")) as f:
            ids = {c[0] for c in json.load(f)["cameras"]}
        return sorted(str(x) for x in dead if str(x) in ids)
    except BaseException as ex:
        print("WARN cameras_dead", str(ex)[:60], file=sys.stderr)
        return prev


# Andrew 16 Dec 2026: some cameras show the "CAMERA UNAVAILABLE" placeholder image without being in the status feed's dead list.
# Check the current image of candidate cameras (those the page could link to) and treat placeholder ones as unavailable too.
CAM_IMAGE_URL = "https://public.highwaystrafficcameras.co.uk/cctvpublicaccess/images/%s.jpg"
# md5 of the placeholder: 9106 (16 Dec 2026) and the second version seen on some cameras the same day.
PLACEHOLDER_MD5 = {"8fdd6e6a1938baf43c5be6f671ea1634", "93603034b53a530f6f51b03ea5e08591"}
BLANK_RECHECK_MIN = 4      # re-check on each 5-minute data run (Andrew: rechecked each time the page refreshes)
BLANK_MAX_PER_RUN = 250    # safety cap on image requests per run
BLANK_WORKERS = 4          # polite: a few requests at a time
BLANK_BUDGET_S = 75        # stop starting image checks after this many seconds, so the data run is not held up
BLANK_SHORTLIST = 5        # per row: its nearest eligible cameras not already in the status dead list, in the order the page would try them
BLANK_SIDE_SHORTLIST = 3   # per row: top upstream and top downstream cameras on the same road (for placeholder checking)
CAM_SIDE_MAX_KM = 10.0     # max distance from nearest camera for upstream/downstream cameras
CAM_SIDE_MIN_ALONG_KM = 0.2  # skip co-located / opposite-carriageway cameras within 200 m along the road
_BLANK_ERRORS = {}


def _hav_km(a, b, c, d):
    import math
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def camera_candidates(body, cams):
    """Cameras that could be linked from any map-linked row: same road within 3 km, or any road within 1.5 km
    (the page's rules). Same sections as the map links in index.html."""
    ps = body.get("preshift") or {}
    items = list(body.get("lanes") or []) + list(body.get("incidents") or []) + list(body.get("sign_incidents") or [])
    items += list(((ps.get("planned") or {}).get("items")) or [])
    items += list(((ps.get("ports") or {}).get("kent_roads")) or [])
    items += list(((ps.get("dartford") or {}).get("incidents")) or [])
    out = set()
    for x in items:
        if x.get("lat") is None or x.get("lon") is None:
            continue
        roads = set(x.get("roads") or ([x["road"]] if x.get("road") else []))
        for c in cams:
            d = _hav_km(x["lat"], x["lon"], c[4], c[5])
            if d <= 1.5 or (d <= 3.0 and c[1] in roads):
                out.add(c[0])
    return out


PLACEHOLDER_CONTENT_MD5 = {"feb8ebc219c8fcb4a826eeb7ebe654bd", "2bf2155b5bb9e16f9fe1ed809a20cd26"}
_BLANK_RECOVERY_FAILED = {}
_BLANK_PENDING = {}
_SE_CAMERA_RESULTS = {}    # successful South East image checks reused by the national check in the same run
_BLANK_ATTEMPTS = {}       # failed attempts from the current process, persisted in cameras_blank_check


def _jpeg_camera_info(data):
    """JPEG dimensions and content hash, ignoring metadata segments and comments. None if malformed."""
    import hashlib
    if len(data) < 4 or data[:2] != bytes((255, 216)):
        return None, None
    i = 2
    out = bytearray(data[:2])
    dims = None
    while i < len(data):
        if data[i] != 255:
            return None, None
        while i < len(data) and data[i] == 255:
            i += 1
        if i >= len(data):
            return None, None
        marker = data[i]
        i += 1
        if marker == 0xd9:
            return None, None
        if marker == 0x01 or 0xd0 <= marker <= 0xd7:
            out.extend((255, marker))
            continue
        if i + 2 > len(data):
            return None, None
        n = int.from_bytes(data[i:i + 2], "big")
        if n < 2 or i + n > len(data):
            return None, None
        seg = data[i:i + n]
        if marker in (0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf):
            if n < 7:
                return None, None
            dims = (int.from_bytes(seg[5:7], "big"), int.from_bytes(seg[3:5], "big"))
        if not (0xe0 <= marker <= 0xef or marker == 0xfe):
            out.extend((255, marker))
            out.extend(seg)
        i += n
        if marker == 0xda:
            if bytes((255, 217)) not in data[i:]:
                return None, None
            out.extend(data[i:])
            return dims, hashlib.md5(out).hexdigest()
    return None, None


def _camera_image_is_placeholder(data):
    """Only match the known placeholder images; dark, small or night-time camera images are not placeholders."""
    import hashlib
    if not data.startswith(bytes((255, 216))):
        return None
    if hashlib.md5(data).hexdigest() in PLACEHOLDER_MD5:
        return True
    dims, content = _jpeg_camera_info(data)
    if dims == (352, 288) and content in PLACEHOLDER_CONTENT_MD5:
        return True
    if dims is None:
        return None
    return False


def _road_axis(road, lat0, lon0, direction, cams):
    """Unit (ux, uy) tangent along road in local km at (lat0, lon0), oriented in direction of travel if known."""
    import math
    km_deg = 111.32
    d = re.sub(r"[^a-z]", "", (direction or "").lower())
    if road == "M25":
        rx = (lon0 - (-0.128)) * math.cos(math.radians(51.507)) * km_deg
        ry = (lat0 - 51.507) * km_deg
        r = math.hypot(rx, ry) or 1.0
        ux, uy = ry / r, -rx / r       # clockwise tangent around London
        if d == "anticlockwise":
            return -ux, -uy
        if d in ("northbound", "southbound", "eastbound", "westbound"):
            tx = 1.0 if d == "eastbound" else (-1.0 if d == "westbound" else 0.0)
            ty = 1.0 if d == "northbound" else (-1.0 if d == "southbound" else 0.0)
            if ux * tx + uy * ty < 0:
                ux, uy = -ux, -uy
        return ux, uy
    cos_l = math.cos(math.radians(lat0))
    pts = [((c[5] - lon0) * cos_l * km_deg, (c[4] - lat0) * km_deg) for c in cams if c[1] == road]
    near = [p for p in pts if math.hypot(p[0], p[1]) <= 15.0]
    if len(near) >= 2:
        pts = near
    ux, uy = 1.0, 0.0
    if len(pts) >= 2:
        mx = sum(p[0] for p in pts) / len(pts)
        my = sum(p[1] for p in pts) / len(pts)
        sxx = sum((p[0] - mx) ** 2 for p in pts)
        syy = sum((p[1] - my) ** 2 for p in pts)
        sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
        ang = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
        ux, uy = math.cos(ang), math.sin(ang)
    if d in ("northbound", "southbound", "eastbound", "westbound"):
        tx = 1.0 if d == "eastbound" else (-1.0 if d == "westbound" else 0.0)
        ty = 1.0 if d == "northbound" else (-1.0 if d == "southbound" else 0.0)
        dot = ux * tx + uy * ty
        if abs(dot) < 0.15:
            ux, uy = tx, ty
        elif dot < 0:
            ux, uy = -ux, -uy
    elif abs(ux) >= abs(uy):
        if ux < 0:
            ux, uy = -ux, -uy
    else:
        if uy < 0:
            ux, uy = -ux, -uy
    return ux, uy



def step_cameras(steps_file, anchors):
    """Andrew 26 Dec 2026: cameras reachable by stepping up to 8 upstream/downstream from an anchor camera
    (cam_steps.json chains), so the placeholder check also covers the step-through camera view."""
    try:
        steps = json.load(open(steps_file))
    except Exception:
        return set()
    out = set()
    for a in anchors:
        st = steps.get(a)
        if not st:
            continue
        for side in st:
            for cid, _km in side[:10]:
                out.add(cid)
    return out

def camera_shortlist(body, cams, n, skip=frozenset()):
    """For each map-linked row, the n nearest cameras it could be linked to (same road within 3 km, or any
    in-scope road within 1.5 km), plus the top upstream and downstream cameras on the same road within 10 km.
    These are the cameras the page tries, including fallbacks when nearer ones are unavailable."""
    import math
    km_deg = 111.32
    ps = body.get("preshift") or {}
    items = list(body.get("lanes") or []) + list(body.get("incidents") or []) + list(body.get("sign_incidents") or [])
    items += list(((ps.get("planned") or {}).get("items")) or [])
    items += list(((ps.get("ports") or {}).get("kent_roads")) or [])
    items += list(((ps.get("dartford") or {}).get("incidents")) or [])
    items += [sg for sg in (body.get("signs") or []) if not sg.get("journey")]   # Andrew 20 Dec 2026: cameras on VMS rows too
    live_cams = [c for c in cams if c[0] not in skip]
    out = set()
    for x in items:
        if x.get("lat") is None or x.get("lon") is None:
            continue
        roads = set(x.get("roads") or ([x["road"]] if x.get("road") else []))
        live = sorted((_hav_km(x["lat"], x["lon"], c[4], c[5]), c) for c in live_cams)
        elig = [(d, c[0]) for d, c in live if d <= 1.5 or (d <= 3.0 and c[1] in roads)]
        for _, cid in elig[:n]:
            out.add(cid)
        same = next((t for t in live if t[1][1] in roads), None)
        c0t = same if (same and same[0] <= 3.0) else (live[0] if (live and live[0][0] <= 1.5) else None)
        if not c0t:
            continue
        c0 = c0t[1]
        road = c0[1]
        ux, uy = _road_axis(road, c0[4], c0[5], x.get("direction") or "", cams)
        cos_l = math.cos(math.radians(c0[4]))
        ups, dns = [], []
        for _, c in live:
            if c[0] == c0[0] or c[1] != road:
                continue
            dx = (c[5] - c0[5]) * cos_l * km_deg
            dy = (c[4] - c0[4]) * km_deg
            d0 = math.hypot(dx, dy)
            if d0 > CAM_SIDE_MAX_KM:
                continue
            along = dx * ux + dy * uy
            if abs(along) < CAM_SIDE_MIN_ALONG_KM:
                continue
            (ups if along < 0 else dns).append((d0, c[0]))
        for _, cid in sorted(ups)[:BLANK_SIDE_SHORTLIST]:
            out.add(cid)
        for _, cid in sorted(dns)[:BLANK_SIDE_SHORTLIST]:
            out.add(cid)
    return out


def _is_placeholder(cid):
    """True/False, or None if the image could not be read."""
    try:
        req = urllib.request.Request(CAM_IMAGE_URL % cid, headers={"User-Agent": "sitrepnhse-livepage", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        return _camera_image_is_placeholder(data)
    except BaseException as ex:
        k = type(ex).__name__ + " " + str(ex)[:40]
        _BLANK_ERRORS[k] = _BLANK_ERRORS.get(k, 0) + 1
        return None


def _camera_age(t, now):
    try:
        age = (now - dt.datetime.fromisoformat(t)).total_seconds() / 60 if t else None
        return age if age is not None and age >= 0 else None
    except Exception:
        return None


def restore_dropped_camera_checks(prev, scope):
    """One-time recovery: requeue cameras cleared after the first fixed run ran out of time."""
    prev = dict(prev or {})
    if prev.get("recovery") == "2027-01-01":
        return prev
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "camera_recheck_recovery.json")
    with open(path) as f:
        recovery = json.load(f)
    checked = prev.get("checked") or {}
    blank = set(prev.get("blank") or [])
    pending = set(prev.get("pending") or [])
    for cid in recovery.get(scope, []):
        if cid not in blank and str(checked.get(cid) or "") < "2027-01-01T20:28:00+00:00":
            pending.add(cid)
    prev["pending"] = sorted(pending)
    prev["recovery"] = "2027-01-01"
    return prev


def refresh_blank_cameras(prev, cands, ids, now, limit, budget, scope):
    """Shared by the South East and national pages. Recheck every hidden camera first, wherever it is."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    prev = prev or {}
    checked = {k: v for k, v in (prev.get("checked") or {}).items() if k in ids}
    blank = set(prev.get("blank") or []) & set(ids)
    pending = (set(prev.get("pending") or []) & set(ids)) - blank
    attempts = {k: v for k, v in (prev.get("attempts") or {}).items() if k in ids}
    _BLANK_ATTEMPTS[scope] = attempts
    _BLANK_PENDING[scope] = sorted(pending)
    priority_ids = blank | pending

    def priority(cid):
        ages = [a for a in (_camera_age(checked.get(cid), now), _camera_age(attempts.get(cid), now)) if a is not None]
        return (0, 0.0, cid) if not ages else (1, -min(ages), cid)

    # Hidden flags must not survive merely because the camera left the current shortlist.
    flagged = sorted(priority_ids, key=priority)
    others = []
    for cid in set(cands) & set(ids):
        if cid in priority_ids:
            continue
        age = _camera_age(checked.get(cid), now)
        if age is None or age >= BLANK_RECHECK_MIN:
            others.append(cid)
    new = [cid for cid in others if _camera_age(checked.get(cid), now) is None]
    old = [cid for cid in others if _camera_age(checked.get(cid), now) is not None]
    new.sort(key=priority)
    old.sort(key=priority)
    rest = []
    for i in range(max(len(new), len(old))):
        if i < len(new):
            rest.append(new[i])
        if i < len(old):
            rest.append(old[i])

    if len(flagged) <= limit:
        due = flagged + rest[:limit - len(flagged)]
    else:
        # Only if hidden cameras exceed the whole budget, leave room to discover new placeholders.
        first = max(1, int(limit * 0.8))
        due = flagged[:first] + rest[:limit - first]
        used = set(due)
        due += [cid for cid in flagged[first:] if cid not in used][:limit - len(due)]
    due = due[:limit]

    stamp = now.isoformat(timespec="seconds")
    failed = 0
    if scope == "se":
        _SE_CAMERA_RESULTS.clear()
    reused = 0
    if due:
        t_end = time.monotonic() + budget

        def check(cid):
            nonlocal reused
            if scope == "national" and cid in _SE_CAMERA_RESULTS:
                result, when = _SE_CAMERA_RESULTS[cid]
                if time.monotonic() - when <= 300:
                    with lock:
                        reused += 1
                    return result
            if time.monotonic() > t_end:
                return "skipped"
            return _is_placeholder(cid)

        _BLANK_ERRORS.clear()
        import threading
        lock = threading.Lock()
        with ThreadPoolExecutor(BLANK_WORKERS) as ex:
            results = list(ex.map(check, due))
        for cid, res in zip(due, results):
            if res == "skipped":
                failed += 1
                continue
            if res is None:
                failed += 1
                attempts[cid] = stamp
                continue
            attempts.pop(cid, None)
            pending.discard(cid)
            checked[cid] = stamp
            if scope == "se":
                _SE_CAMERA_RESULTS[cid] = (res, time.monotonic())
            if res:
                blank.add(cid)
            else:
                blank.discard(cid)
    # Unverified flags stay in the priority queue: a timeout must not unhide known placeholder cameras.
    _BLANK_PENDING[scope] = sorted(pending - blank)
    attempts = {k: v for k, v in attempts.items()
                if _camera_age(v, now) is not None and _camera_age(v, now) < 60}
    _BLANK_ATTEMPTS[scope] = attempts
    label = "camera placeholder check" if scope == "se" else "national camera placeholder check"
    if due:
        print("%s: %d candidates, %d checked, %d unreadable, %d blank" % (label, len(cands), len(due), failed, len(blank)),
              ("errors: " + "; ".join("%s x%d" % kv for kv in _BLANK_ERRORS.items())) if _BLANK_ERRORS else "",
              ("reused from South East: %d" % reused) if reused else "", file=sys.stderr)
    return sorted(blank), checked


def camera_check_data(blank, checked, status_dead, scope):
    out = {"blank": blank, "checked": checked, "recovery": "2027-01-01"}
    if isinstance(status_dead, (list, set, tuple)):
        out["status_dead"] = sorted(status_dead)
    attempts = _BLANK_ATTEMPTS.get(scope) or {}
    if attempts:
        out["attempts"] = attempts
    if _BLANK_RECOVERY_FAILED.get(scope):
        out.pop("recovery", None)
    if _BLANK_PENDING.get(scope):
        out["pending"] = list(_BLANK_PENDING[scope])
    return out


def cameras_blank_part(body, old_data, dead, now):
    """Returns (blank ids, checked-at map) for cameras showing the placeholder image."""
    prev = old_data.get("cameras_blank_check") or {}
    _BLANK_RECOVERY_FAILED["se"] = False
    _SE_CAMERA_RESULTS.clear()
    _BLANK_ATTEMPTS["se"] = dict(prev.get("attempts") or {})
    _BLANK_PENDING["se"] = list(prev.get("pending") or [])
    try:
        prev = restore_dropped_camera_checks(prev, "se")
        _BLANK_PENDING["se"] = list(prev.get("pending") or [])
        with open(os.path.join(os.path.dirname(OUT), "cameras.json")) as f:
            cams = json.load(f)["cameras"]
        ids = {c[0] for c in cams}
        cands = camera_shortlist(body, cams, BLANK_SHORTLIST, set(dead or []))
        cands |= step_cameras(os.path.join(os.path.dirname(OUT), "cam_steps.json"), set(cands))
        cands -= set(dead or [])
        return refresh_blank_cameras(prev, cands, ids, now, BLANK_MAX_PER_RUN, BLANK_BUDGET_S, "se")
    except BaseException as ex:
        print("WARN cameras_blank", str(ex)[:60], file=sys.stderr)
        checked = dict(prev.get("checked") or {})
        _BLANK_RECOVERY_FAILED["se"] = prev.get("recovery") != "2027-01-01"
        return sorted(set(prev.get("blank") or [])), checked

def _main_se():
    now = dt.datetime.now(UTC)
    status, data = {}, {}
    data["signs"], dropped = vms_part(now)              # failure here fails the run; data.json stays as it was
    status["vms"] = "ok"
    closure_filter.prepare(now, CAPTURED_VMS)
    for name, fn in (("speed", lambda: speed_part(now)), ("tomtom", tomtom_part)):
        if name == "tomtom" and not TOMTOM_ENABLED:
            data[name], status[name] = [], "off"   # switched off: not an error, pages show nothing about TomTom
            continue
        try:
            data[name], status[name] = fn(), "ok"
        except BaseException as ex:                       # SystemExit from sitrep.Api included: skip gracefully
            data[name], status[name] = [], "unavailable (%s)" % (str(ex)[:60] or type(ex).__name__)
            print("WARN", name, status[name], file=sys.stderr)
    data["tomtom"] = [i for i in data["tomtom"] if not on_old_local_stretch(i["roads"], i.get("lon"))]
    data["tomtom"] = [dict(i, roads=[r for r in i["roads"] if not sitrep.wscc_drop(r, i.get("lat"), i.get("lon"))]) for i in data["tomtom"]]
    data["tomtom"] = [i for i in data["tomtom"] if i["roads"]]
    try:
        nh, status["closures"] = nh_closures_part(now), "ok"
    except BaseException as ex:
        nh, status["closures"] = [], "unavailable (%s)" % (str(ex)[:60] or type(ex).__name__)
        print("WARN closures", status["closures"], file=sys.stderr)
    try:
        label_sign_closures(nh, {s.get("sid"): s.get("lines") for s in data["signs"]}, national_fallback=True,
                            previous=previous_sign_texts((OUT, "lanes")))
    except BaseException as ex:
        print("WARN sign closures", (str(ex)[:60] or type(ex).__name__), file=sys.stderr)
    import national as _national
    closure_filter.update_suppression(_national._pick(CAPTURED_CLOSURES, "unplanned")
                                      if status.get("closures") == "ok" else None)
    closure_filter._state["suppression_checked"] = True
    try:
        sign_lanes.normalize_tunnel_closures(nh, data["signs"], now)
        import sign_tunnels
        sign_tunnels.normalize_existing(nh, data["signs"], now)
    except Exception as ex:
        print("WARN tunnel closures", str(ex)[:120], file=sys.stderr)
    closure_filter.adjust_datex(nh, available=status.get("closures") == "ok")
    all_lanes = lanes_part(nh, data["tomtom"])
    lanes = closure_filter.visible(all_lanes, now)
    hidden_items = [c for c in all_lanes if closure_filter.hidden(c, now)]
    closure_filter.strip_internal(lanes)
    # 30 Dec 2026: DATEX signal records take priority; merge records for the same section.
    try:
        lanes[:] = sign_lanes.merge_datex(lanes, data["signs"], now)
    except BaseException as ex:
        print("WARN merge DATEX sign lanes", (str(ex)[:120] or type(ex).__name__), file=sys.stderr)
    visible_nh = [c for c in nh if not closure_filter.hidden(c, now)]
    try:
        old_data = json.load(open(OUT))
    except Exception:
        old_data = {}
    old_ps = old_data.get("preshift") or {}
    # Hidden closures remain available to deduplication only, so another source does not recreate them.
    ticker_lanes = lanes + hidden_items
    try:
        # 24 Dec 2026: authoritative unplanned full closures (NH DATEX > NH sign legends > TomTom), used by /diversions
        closures_live = ticker.live_closures(ticker_lanes, data["signs"], filter_now=now)
        have_closures_live = True
    except BaseException as ex:
        closures_live, have_closures_live = [], False
        print("WARN closures_live", str(ex)[:60], file=sys.stderr)
    # 30 Dec 2026 (Andrew): lane closures shown on signs only, e.g. M23 northbound J9 to J8.
    try:
        derived_lanes = sign_lanes.build(data["signs"], all_lanes, closures_live, now)
    except BaseException as ex:
        derived_lanes = []
        print("WARN sign lane closures", (str(ex)[:120] or type(ex).__name__), file=sys.stderr)
    lanes.extend(derived_lanes)
    if derived_lanes:
        # 30 Dec 2026 (Andrew): one event shown on signs in neighbouring sections (e.g. M27 eastbound "at J8" and "J8 to J9")
        # is listed once. Sign-only items were already de-duplicated against DATEX records in sign_lanes.build.
        lanes[:] = sign_lanes.merge_sign_lanes(lanes, data["signs"], now)
    try:
        import sign_tunnels
        tunnel_lanes = sign_tunnels.build(data["signs"], all_lanes + [c for c in lanes if not any(c is x for x in all_lanes)], closures_live, now)
        lanes.extend(tunnel_lanes)
        sign_tunnels.annotate(lanes, data["signs"], now)
    except BaseException as ex:
        print("WARN tunnel closures from signs", (str(ex)[:120] or type(ex).__name__), file=sys.stderr)
    # Include tunnel closures created from signs above, before ticker, counts and pages are built.
    lanes[:] = sign_lanes.safe_fold_causeless_signals(lanes, data["signs"], now)
    ticker_lanes = lanes + hidden_items
    ps = preshift_block(now, status, old_ps, visible_nh, data)
    try:
        tk = ticker.build_ticker(now, old_data.get("ticker"), ticker_lanes, (ps.get("ports") or {}).get("eurotunnel"), ps.get("airports"), data["signs"], filter_closures=True)
        status["ticker"] = "ok" if not tk.get("errors") else ("partial (%s)" % "; ".join(tk["errors"])[:60])
    except BaseException as ex:
        tk = {"items": [], "counts": {"nh": 0, "met": 0, "eurotunnel": 0, "bbc": 0}, "errors": [str(ex)[:60]]}
        status["ticker"] = "unavailable (%s)" % (str(ex)[:60] or type(ex).__name__)
        print("WARN ticker", status["ticker"], file=sys.stderr)
    cam_dead = cameras_dead_part(old_data)
    body = {"region": "National Highways South East", "status": status, "repeated_vms_records_removed": dropped,
            "counts": {"signs": sum(1 for s in data["signs"] if not s["journey"]), "journey_signs": sum(1 for s in data["signs"] if s["journey"]),
                       "speed": len(data["speed"]), "incidents": len(data["tomtom"]),
                       "lanes": len(lanes), "lanes_full": sum(1 for x in lanes if x["full"]), "lanes_nh": sum(1 for x in lanes if x["src"] == "NH" and not x["full"]),
                       "lanes_tomtom": sum(1 for x in lanes if x["src"] == "TomTom" and not x["full"])},
            "signs": data["signs"], "speed": data["speed"], "incidents": data["tomtom"], "lanes": lanes, "preshift": ps, "ticker": tk}
    if have_closures_live:
        body["closures_live"] = closures_live
    # 28 Dec 2026 (Andrew): a closure shown only on roadside signs (not yet in NH's closures feed) put the banner up while
    # the lane closures section stayed empty, so sign-only full closures are also listed there, marked "(from signs)".
    try:
        for c in body.get("closures_live") or []:
            if c.get("source") != "NH signs":
                continue
            a, b = c.get("from") or "", c.get("to") or ""
            where = ("between %s and %s" % (a, b)) if a and b else (a or b)
            lanes.append({"src": "NH", "kind": "full", "full": True, "planned": False, "road": c.get("road") or "",
                          "direction": c.get("direction") or "", "location": where, "lanes": [], "desc": "",
                          "start": c.get("start"), "end": None, "sid": "signclosure/%s-%s-%s" % (c.get("road"), a, b),
                          "from_signs": True, "sign_text": c.get("location") or "", "signs_count": c.get("signs"),
                          "lat": c.get("lat"), "lon": c.get("lon")})
        lanes[:] = sign_lanes.safe_fold_causeless_signals(lanes, data["signs"], now)
        body["counts"].update({"lanes": len(lanes), "lanes_full": sum(1 for x in lanes if x["full"])})
    except BaseException as ex:
        print("WARN sign closures to lanes", str(ex)[:60], file=sys.stderr)
    # 30 Dec 2026 (Andrew): incident reports from signs. Confirmed ones are attached to the matching closure card.
    try:
        import copy
        lanes_before = copy.deepcopy(lanes)
        try:
            reports = sign_incidents.build(data["signs"], lanes, now)
        except BaseException:
            lanes[:] = lanes_before
            raise
        body["sign_incidents"] = reports
        # 30 Dec 2026 (Andrew): unconfirmed reports stay off the ticker/banner until a closure confirms them.
    except BaseException as ex:
        body["sign_incidents"] = []
        print("WARN sign incidents", (str(ex)[:120] or type(ex).__name__), file=sys.stderr)
    if cam_dead is not None:
        body["cameras_dead"] = cam_dead
    blank, checked = cameras_blank_part(body, old_data, cam_dead or [], now)
    body["cameras_blank_check"] = camera_check_data(blank, checked, cam_dead, "se")
    if blank or cam_dead is not None:
        body["cameras_dead"] = sorted(set(cam_dead or []) | set(blank))
    closure_filter.save_safely()
    try:
        old = json.load(open(OUT))
        old.pop("updated_at", None)
    except Exception:
        old = None
    if old == json.loads(json.dumps(body)):
        print("no change"); return
    body["updated_at"] = now.isoformat(timespec="seconds")
    json.dump(body, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    print("written", body["counts"], status)


# 26 Dec 2026: National full closures page (national/data.json). The NH closure downloads made above are captured and
# reused, so the national page adds no NH API calls. A failure here never affects the South East data.json.
CAPTURED_CLOSURES = {}
CAPTURED_VMS = None
_ORIG_PAGES = sitrep.Api.pages


def _pages_capture(self, url, max_pages=80):
    out = _ORIG_PAGES(self, url, max_pages)
    if "/roads/v2.0/closures" in (url or ""):
        CAPTURED_CLOSURES[url] = out
    return out


def main():
    sitrep.Api.pages = _pages_capture
    try:
        _main_se()
    finally:
        sitrep.Api.pages = _ORIG_PAGES
        try:
            import national
            national.build(dt.datetime.now(UTC), CAPTURED_CLOSURES, vms_pages=CAPTURED_VMS)
        except BaseException as ex:
            print("WARN national", (str(ex)[:80] or type(ex).__name__), file=sys.stderr)


if __name__ == "__main__":
    main()
