#!/usr/bin/env python3
"""
sitrep.py - National Highways South East situation report (personal Developer Portal key).

Fetches, from https://api.data.nationalhighways.co.uk :
  * /roads/v2.0/closures  closureType=unplanned (now-24h .. now+24h) and closureType=planned (active now)
  * /dvms/v1.0/vms        with a South East bBox
filters to the South East, keeps only items active now, splits closures into full carriageway /
slip road / lane closures, and keeps only signs currently showing a message.

Usage:
  python3 /workspace/nh/sitrep.py                  # live fetch, text summary on stdout, JSON saved
  python3 /workspace/nh/sitrep.py --json           # JSON on stdout instead of text
  python3 /workspace/nh/sitrep.py --out FILE.json  # where to save the JSON (default /workspace/nh/sitrep_latest.json)
  python3 /workspace/nh/sitrep.py --from-raw       # re-process the raw pages saved by the last live run (no API calls)
  python3 /workspace/nh/sitrep.py --skip-planned   # skip the (slow, national) planned closures download

Key: read from /home/box/.secrets/nh_api_key (env NH_KEY_FILE overrides). The key is never printed.
Rate limit: 10 calls/min per key; this script spaces calls (shared call log in /workspace/nh/.calls.json).
"""
import argparse, collections, json, os, re, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HOST = "https://api.data.nationalhighways.co.uk"
KEY_FILE = os.environ.get("NH_KEY_FILE", "/home/box/.secrets/nh_api_key")
BASE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(BASE, "raw")
CALL_LOG = "/tmp/nh_calls.json"
LON = ZoneInfo("Europe/London")
UTC = timezone.utc
MAX_CALLS_PER_MIN = 9          # official limit is 10 per key per minute; keep one spare

# South East box (lat_min, lon_min, lat_max, lon_max). West edge -1.65 stops M4/A303 leaking into the
# South West (Swindon/Wiltshire) and A34/M40 into the Midlands; checked against real VMS data (see README).
SE_BOX = (50.70, -1.65, 51.75, 1.50)
# VMS request box: reaches west to -1.80 so signs on the A31 Ringwood-Cadnam stretch (west of -1.65) are returned;
# everything outside SE_BOX is still dropped client-side except A31 on that stretch (in_se_box).
VMS_BOX = (50.70, -1.80, 51.75, 1.50)
SE_ROADS = {
    "M25", "M2", "M20", "M23", "M26", "M27", "M271", "M3",
    "A2", "A20", "A21", "A23", "A27", "A3", "A3(M)", "A303", "A31", "A34",
    "A404", "A404(M)", "A308(M)", "A249", "A282", "A2070", "A259",
    "A24", "A40",
}

CAUSE_WORDS = {
    "maintenanceWork": "maintenance work", "roadworks": "roadworks", "repairWork": "repair work",
    "treeAndVegetationCuttingWork": "tree/vegetation cutting", "sweepingOfRoad": "road sweeping",
    "roadsideWork": "roadside work", "litterClearance": "litter clearance", "other": "other works",
    "roadImprovementOrUpgrading": "road improvement scheme", "constructionWork": "construction work",
    "authorityOperation": "authority operation",
}
DIR_WORDS = {"eastBound": "eastbound", "westBound": "westbound", "northBound": "northbound",
             "southBound": "southbound", "clockwise": "clockwise", "anticlockwise": "anticlockwise",
             "inbound": "inbound", "outbound": "outbound"}


# ---------------------------------------------------------------- HTTP with rate limiting
def load_key():
    if os.environ.get('NH_API_KEY'):
        return os.environ['NH_API_KEY'].strip()
    try:
        k = open(KEY_FILE).read().strip()
    except OSError:
        sys.exit("No API key file at %s" % KEY_FILE)
    if not k:
        sys.exit("API key file is empty")
    return k


def _wait_for_slot():
    now = time.time()
    try:
        calls = [t for t in json.load(open(CALL_LOG)) if now - t < 61]
    except Exception:
        calls = []
    if len(calls) >= MAX_CALLS_PER_MIN:
        sleep = calls[-MAX_CALLS_PER_MIN] + 61 - now
        if sleep > 0:
            time.sleep(sleep)
        now = time.time()
        calls = [t for t in calls if now - t < 61]
    calls.append(time.time())
    json.dump(calls, open(CALL_LOG, "w"))


class Api:
    def __init__(self):
        self.key = load_key()
        self.calls = 0

    def get(self, url):
        """GET one page. Returns (json, x-next-url or None)."""
        if not url.startswith(HOST + "/"):
            raise ValueError("refusing non-NH url")
        last = None
        for attempt in range(4):
            _wait_for_slot()
            req = urllib.request.Request(url, headers={
                "Ocp-Apim-Subscription-Key": self.key,
                "X-Response-MediaType": "application/json",
                "Accept": "application/json",
                "User-Agent": "signs-and-signals-sitrep/1.0",
            })
            self.calls += 1
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    body = r.read()
                    nxt = r.headers.get("x-next")
                    return json.loads(body), nxt
            except urllib.error.HTTPError as e:
                last = e.code
                if e.code == 401:
                    sys.exit("401 from API: key missing/invalid (re-copy it from the portal profile page)")
                if e.code == 429:
                    time.sleep(35)
                    continue
                if e.code >= 500:
                    time.sleep(5 * (attempt + 1))
                    continue
                sys.exit("HTTP %s from %s" % (e.code, url.split("?")[0]))
            except Exception as e:  # network/timeouts
                last = repr(e)[:80]
                time.sleep(5)
        sys.exit("giving up on %s (%s)" % (url.split("?")[0], last))

    def pages(self, url, max_pages=80):
        out = []
        seen = set()
        while url and url not in seen and len(out) < max_pages:
            seen.add(url)
            data, nxt = self.get(url)
            out.append(data)
            url = nxt
        return out


# ---------------------------------------------------------------- helpers
def p_time(s):
    """API times look like 2026-12-12T01:18:44.44Z (fraction is odd). Parse to aware UTC."""
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)


def lon_str(dt, with_date=False):
    d = dt.astimezone(LON)
    return d.strftime("%a %d %b %H:%M") if with_date else d.strftime("%H:%M")


def norm_road(name):
    n = (name or "").upper().replace(" ", "")
    n = re.sub(r"^(A\d+|M\d+)M$", lambda m: m.group(1) + "(M)", n) if re.match(r"^A\d+M$", n) else n
    return n


def pts_of(poslist):
    v = [float(x) for x in (poslist or "").split()]
    return list(zip(v[0::2], v[1::2]))


def in_box(lat, lon):
    return SE_BOX[0] <= lat <= SE_BOX[2] and SE_BOX[1] <= lon <= SE_BOX[3]


# Andrew 20 Dec 2026: drop West Sussex County Council roads. A259 kept only on the National Highways trunk stretch
# Pevensey (A27 roundabout, ~0.33E) to Brenzett (A2070). Inside West Sussex keep only NH roads (A27, A23, M23, A3).
A259_NH_MIN_LON, A259_NH_MAX_LON = 0.32, 0.88   # Pevensey .. Brenzett (A2070)
WSX_KEEP = {"A27", "A23", "M23", "A3"}
WSX_RING = [[-0.94,50.78],[-0.93,50.86],[-0.90,50.95],[-0.85,51.02],[-0.77,51.09],[-0.67,51.10],[-0.45,51.13],[-0.25,51.14],[-0.13,51.16],[0.04,51.14],[0.05,51.07],[-0.02,51.02],[-0.10,50.96],[-0.15,50.90],[-0.18,50.86],[-0.22,50.82],[-0.22,50.70],[-0.95,50.70],[-0.94,50.78]]


# Andrew 21 Dec 2026: drop A27 stretches that are not National Highways. The NH trunk A27 runs from the eastern end of the
# M27 at Portsbridge / M27 J12, Portsmouth (~1.065W) east to the Pevensey roundabout with the A259 (~0.342E). West of
# Portsbridge (Hilsea Western Road, Portchester, Fareham, Southampton, Romsey, Whiteparish) the A27 is a council road.
# Checked against OpenStreetMap: council A27 (primary) ends at lon -1.0729, NH A27 (trunk, operator National Highways)
# runs lon -1.0633 to 0.3423. The A27 runs roughly west-east, so a longitude window is enough.
A27_NH_MIN_LON, A27_NH_MAX_LON = -1.068, 0.345


# Andrew 21 Dec 2026: the A3 Kingston bypass inside Greater London (north-east of the Hook underpass / London boundary,
# ~0.3085W) is TfL's road, not National Highways. Drop A3 locations inside the Greater London boundary
# (scripts/greater_london.json on the live page, copied next to this file on the box). The NH A3 Esher bypass and
# everything south-west of the boundary stay. Checked against OpenStreetMap: TfL-operated A3 starts at lon -0.3085.
try:
    _GL_PATHS = [os.path.join(BASE, "greater_london.json"), os.path.join(BASE, "scripts", "greater_london.json"),
                 "/workspace/nh/livepage/scripts/greater_london.json"]
    LONDON_RING_SE = json.load(open(next(p for p in _GL_PATHS if os.path.exists(p))))["ring"]
except Exception:
    LONDON_RING_SE = []


def in_greater_london(lat, lon):
    ring, c = LONDON_RING_SE, False
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


def in_west_sussex(lat, lon):
    ring, c = WSX_RING, False
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


# Andrew 27 Dec 2026: bring the A31 back, but only the National Highways trunk stretch from the A338 junction at
# Ringwood (~1.791W, 50.850N) east to M27 J1 / Cadnam (~1.59W, 50.918N). Still dropped: the A31 west of Ringwood
# (Dorset: Ringwood bypass, Ferndown, Wimborne) and the A31 east of Cadnam (Romsey Road, Winchester, Alton, Farnham,
# Guildford). Checked against OpenStreetMap: the A338 crosses the A31 at lon -1.791; the NH trunk A31 ends at the
# Cadnam interchange (M27 J1) around lon -1.589, and the council A31 (primary) carries on north-east from there.
# The stretch runs roughly west-east, so a longitude window plus a latitude band is enough. The western part of the
# stretch (Ringwood to about lon -1.65) lies west of the South East box, so in_se_box() lets A31 points there through.
A31_NH_MIN_LON, A31_NH_MAX_LON = -1.794, -1.580
A31_NH_MIN_LAT, A31_NH_MAX_LAT = 50.835, 50.935


def a31_on_stretch(lat, lon):
    """True if the point is on the NH A31 between the A338 at Ringwood and M27 J1 (Cadnam)."""
    if lat is None or lon is None:
        return False
    return (A31_NH_MIN_LON <= lon <= A31_NH_MAX_LON) and (A31_NH_MIN_LAT <= lat <= A31_NH_MAX_LAT)


def in_se_box(lat, lon, road=None):
    """South East box test; A31 points on the Ringwood-Cadnam stretch west of the box's west edge (-1.65) also pass."""
    if in_box(lat, lon):
        return True
    return road == "A31" and lon is not None and lon < SE_BOX[1] and a31_on_stretch(lat, lon)


def wscc_drop(road, lat, lon):
    """True for council (non-NH) road locations: A259 west of Pevensey, A27 outside the NH trunk stretch
    (Portsbridge to Pevensey), the TfL A3 Kingston bypass inside Greater London, or any non-NH road inside West Sussex.
    Also True for A31 outside the NH trunk stretch Ringwood (A338) to M27 J1 (Cadnam), Andrew 27 Dec 2026."""
    if road == "A31":
        return not a31_on_stretch(lat, lon)      # Andrew 27 Dec 2026: A31 only Ringwood (A338) to M27 J1
    if lat is None or lon is None:
        return False
    if road == "A259" and not (A259_NH_MIN_LON <= lon <= A259_NH_MAX_LON):
        return True
    if road == "A27" and not (A27_NH_MIN_LON <= lon <= A27_NH_MAX_LON):
        return True                 # Andrew 21 Dec 2026: non-NH A27 west of Portsbridge (or east of Pevensey)
    if road == "A3" and LONDON_RING_SE and in_greater_london(lat, lon):
        return True                 # Andrew 21 Dec 2026: TfL A3 Kingston bypass inside Greater London
    return road not in WSX_KEEP and in_west_sussex(lat, lon)


def get_in(d, *path, default=None):
    for p in path:
        if isinstance(d, dict) and p in d:
            d = d[p]
        else:
            return default
    return d


# ---------------------------------------------------------------- closures
DIR_RE = re.compile(r"\b(north|south|east|west)bound\b|\b(anti-?clockwise|clockwise)\b", re.I)


def display_direction(desc, api_dir):
    m = DIR_RE.search(desc or "")
    if m:
        return re.sub(r"anti-?clockwise", "anticlockwise", m.group(0).lower())
    return DIR_WORDS.get(api_dir, api_dir)


def thin(pts, n=14):
    if len(pts) <= n:
        return [[round(a, 4), round(b, 4)] for a, b in pts]
    step = (len(pts) - 1) / (n - 1)
    return [[round(pts[round(i * step)][0], 4), round(pts[round(i * step)][1], 4)] for i in range(n)]


def lane_label(code):
    m = re.fullmatch(r"cl(\d)", code or "")
    if m:
        return "lane " + m.group(1)
    if code == "lh":
        return "hard shoulder"
    if code == "rh":
        return "offside hard shoulder"
    return code  # unknown codes (nl1, cr1, ...) are shown as supplied


def segments(rec):
    lr = rec.get("locationReference", {})
    locs = get_in(lr, "locLocationGroupByList", "locationContainedInGroup") or [lr]
    for l in locs:
        ll = l.get("locLinearLocation", {})
        spd = ll.get("supplementaryPositionalDescription", {})
        lin = (get_in(l, "locSingleRoadLinearLocation", "linearWithinLinearElement") or [{}])[0]
        road = get_in(lin, "linearElement", "locLinearElementByCode", "roadName")
        pts = pts_of(get_in(ll, "gmlLineString", "locGmlLineString", "posList"))
        lanes, restricted, operational, kind = [], None, None, None
        for cw in spd.get("carriageway", []):
            c = cw.get("carriageway", {})
            kind = kind or c.get("extendedValueG") or c.get("value")
            imp = get_in(cw, "carriagewayExtensionG", "impactOnCarriageway", default={})
            restricted = imp.get("numberOfLanesRestricted", restricted)
            operational = imp.get("numberOfOperationalLanes", operational)
            for ln in cw.get("lane", []):
                u = ln.get("laneUsage", {})
                code = u.get("extendedValueG") or u.get("value")
                st = get_in(ln, "laneExtensionG", "impactOnLanes", "impactExtensionG", "lanesStatus")
                lanes.append((code, (st or "").lower()))
        yield {
            "road": norm_road(road), "direction": lin.get("directionOnLinearSection"),
            "desc": spd.get("locationDescription"), "kind": kind, "lanes": lanes,
            "restricted": restricted, "operational": operational, "pts": pts,
        }



# M25 scope (Andrew, 12 Dec 2026): only junctions 1 to 14, including J1a/J1b.
# An M25 item is dropped only if it is wholly beyond J14 (e.g. J15-J31). Items spanning J14/J15 are kept.
# A282 (Dartford) is a separate road and is not affected.
_M25_TOK = re.compile(r"\b(M\d+|A\d+(?:\(M\))?)\b|\bJ(?:CT|UNCTION)?\.?\s*(\d+)\s*([A-Za-z])?\b", re.I)


def m25_junctions(text):
    """M25 junction numbers named in a location description (junctions of other roads in link-road text ignored)."""
    out, cur = [], "M25"
    for m in _M25_TOK.finditer(text or ""):
        if m.group(1):
            cur = norm_road(m.group(1))
        elif cur == "M25":
            out.append(int(m.group(2)))
    return out


def m25_in_scope(text):
    js = m25_junctions(text)
    if not js:
        return True          # no junction named: keep (none seen in the data so far)
    return any(j <= 14 for j in js)

def seg_in_se(seg):
    if seg["road"] not in SE_ROADS or not seg["pts"]:
        return False
    if wscc_drop(seg["road"], *seg["pts"][len(seg["pts"]) // 2]):
        return False
    return any(in_se_box(*seg["pts"][i], seg["road"]) for i in {0, len(seg["pts"]) // 2, len(seg["pts"]) - 1})


def classify(seg, rec_type, source):
    """-> 'full' | 'slip' | 'lane' | 'shoulder' | None (narrow lanes / speed / no restriction)."""
    if rec_type == "carriagewayClosures":
        return "slip" if seg["kind"] == "slipRoads" else "full"
    closed = sorted({c for c, s in seg["lanes"] if s in ("closed", "divert")})
    cat = _classify_lanes(seg, closed, source)
    # 30 Dec 2026: signal-derived laneClosures records can list only open lanes. Those lists are unreliable,
    # so retain the closure without inferring which lane numbers are closed (Andrew).
    if cat is None and rec_type == "laneClosures":
        return "lane"
    if cat == "full" and seg["kind"] == "slipRoads":
        return "slip"
    return cat


def _classify_lanes(seg, closed, source):
    main_closed = [c for c in closed if c != "lh" and c != "rh"]
    if not closed:
        return None
    if source == "unplanned":
        ids = {c for c, _ in seg["lanes"] if c not in ("lh", "rh")}
        if ids and set(main_closed) >= ids:
            return "full"           # every running lane shown closed
    else:
        if seg["operational"] == 0 and (seg["restricted"] or 0) > 0:
            return "full"
    return "lane" if main_closed else "shoulder"


MP_RE = re.compile(r"\(?\s*(?:MP\s*)?(\d{1,3}/\d[A-Z]?\s*(?:-|to)\s*\d{1,3}/\d[A-Z]?)\s*\)?", re.I)


def process_closures(pages, source, now, future_until=None, live_filter=False):
    items, stats = [], collections.Counter()
    for pg in pages:
        for sit in get_in(pg, "D2Payload", "situation", default=[]):
            for r in sit.get("situationRecord", []):
                for _k, rec in r.items():
                    stats["records"] += 1
                    v = rec.get("validity", {})
                    status = v.get("validityStatus")
                    vt = v.get("validityTimeSpecification", {})
                    start_value = vt.get("overallStartTime") if live_filter and source == "unplanned" else vt["overallStartTime"]
                    if live_filter and source == "unplanned" and not start_value:
                        start_value = rec.get("situationRecordCreationTime")
                    start = p_time(start_value) if start_value else None
                    end = p_time(vt["overallEndTime"])
                    rtype = get_in(rec, "roadOrCarriagewayOrLaneManagementType", "value")
                    # unplanned: 'active' only (end time is a placeholder). planned: 'active' (works confirmed started)
                    # or 'planned' while inside the scheme dates (scheduled, not yet flagged as started); 'suspended' = cancelled.
                    if status != "active" and not (source == "planned" and status == "planned"):
                        stats["not_active_status_" + str(status)] += 1
                        continue
                    if future_until is not None:          # pre-shift view: only records that START after now and by future_until
                        if start <= now or start > future_until:
                            stats["not_in_window"] += 1
                            continue
                    elif start is not None and start > now:
                        stats["not_started"] += 1
                        continue
                    if future_until is None and source == "planned" and end < now:
                        stats["planned_ended"] += 1
                        continue
                    segs = [s for s in segments(rec)]
                    se = [s for s in segs if seg_in_se(s) and (s["road"] != "M25" or m25_in_scope(s["desc"]))]
                    if not se:
                        stats["outside_south_east"] += 1
                        continue
                    comment = ((rec.get("generalPublicComment") or [{}])[0] or {}).get("comment")
                    tunnel_comments = [str((x or {}).get("comment") or "") for x in (rec.get("generalPublicComment") or []) if isinstance(x, dict)]
                    tunnel_comments = [x for x in tunnel_comments if re.search(r"(?i)\b(?:tunnels?|bores?)\b", x)]
                    cause = rec.get("cause", {})
                    dct = cause.get("detailedCauseType", {})
                    words = []
                    for key in ("roadMaintenanceType", "constructionWorkType", "authorityOperationType"):
                        x = dct.get(key)
                        for w in (x if isinstance(x, list) else [x] if x else []):
                            words.append(CAUSE_WORDS.get(w, w))
                    if source == "unplanned":
                        reason = "set from roadside signs/signals - no cause given"
                    else:
                        reason = ("roadworks: " + ", ".join(words)) if words else "roadworks"
                    seen = set()
                    for s in se:
                        cat = classify(s, rtype, source)
                        if cat is None:
                            stats["se_no_closure_(narrow/speed/open)"] += 1
                            continue
                        key = (sit.get("idG"), s["road"], s["direction"], s["desc"], cat)
                        if key in seen:
                            if rtype == "laneClosures":
                                extra = [lane_label(c) for c in sorted({c for c, st in s["lanes"] if st in ("closed", "divert")})]
                                if extra:
                                    for previous in reversed(items):
                                        if (previous["situation"], previous["road"], previous["direction"], previous["location"], previous["category"]) == (sit.get("idG"), s["road"], display_direction(s["desc"], s["direction"]), s["desc"], cat):
                                            for label in extra:
                                                if label not in previous["lanes_closed"]:
                                                    previous["lanes_closed"].append(label)
                                            if any(st in ("closed", "divert") and c not in ("lh", "rh") for c, st in s["lanes"]):
                                                previous.pop("generic_lane", None)
                                            break
                            continue
                        seen.add(key)
                        closed = sorted({c for c, st in s["lanes"] if st in ("closed", "divert")})
                        items.append({
                            "source": source, "situation": sit.get("idG"), "category": cat,
                            "road": s["road"], "direction": display_direction(s["desc"], s["direction"]),
                            "location": s["desc"], "description": comment if source == "planned" else None,
                            "marker_posts": (MP_RE.search(comment).group(1) if comment and MP_RE.search(comment) else None),
                            "lanes_closed": [lane_label(c) for c in closed],
                            "reason": reason,
                            "confirmed": status == "active",
                            "started": start.astimezone(LON).isoformat(timespec="minutes") if start else None,
                            "started_text": lon_str(start, True) if start else "",
                            "ends": end.astimezone(LON).isoformat(timespec="minutes"),
                            "ends_text": lon_str(end, True),
                            "end_is_placeholder": source == "unplanned",
                            "last_updated": p_time(rec["situationRecordVersionTime"]).astimezone(LON).isoformat(timespec="minutes"),
                            "age_hours": round((now - start).total_seconds() / 3600, 1) if start else None,
                            "lat_lon": list(s["pts"][0]) if s["pts"] else None,
                            "line": thin(s["pts"]),
                        })
                        if rtype == "laneClosures" and not any(l and str(l).startswith("lane ") for l in items[-1]["lanes_closed"]):
                            if not any(st in ("closed", "divert") and c not in ("lh", "rh") for c, st in s["lanes"]):
                                items[-1]["generic_lane"] = True
                        if tunnel_comments:
                            items[-1]["tunnel_datex"] = ". ".join(tunnel_comments)[:400]
                        if live_filter and source == "unplanned" and start:
                            items[-1]["_started_exact"] = start.astimezone(LON).isoformat(timespec="seconds")
    return items, dict(stats)


# ---------------------------------------------------------------- VMS
def dedupe_vms_pages(pages):
    """Drop repeated identical VMS controller records (the feed lists some controllers more than once,
    with identical content, on the same page or across pages). Returns (pages, records_removed).
    Shared by sitrep.py and matrix.py so each physical sign is counted once."""
    seen, out, dropped = set(), [], 0
    for p in pages:
        q = json.loads(json.dumps(p))
        keep = []
        for c in q.get("D2Payload", {}).get("vmsControllerStatus", []) or []:
            j = json.dumps(c, sort_keys=True)
            if j in seen:
                dropped += 1
                continue
            seen.add(j)
            keep.append(c)
        q.setdefault("D2Payload", {})["vmsControllerStatus"] = keep
        out.append(q)
    return out, dropped


def process_vms(pages, now):
    signs, stats, unknown_keys = [], collections.Counter(), set()
    for pg in pages:
        for ctl in get_in(pg, "D2Payload", "vmsControllerStatus", default=[]):
            cid = get_in(ctl, "vmsControllerReference", "idG")
            for vs in ctl.get("vmsStatus", []):
                s = vs.get("vmsStatus", {})
                stats["signs_total"] += 1
                ext = s.get("vmsStatusExtensionG", {})
                loc = get_in(ext, "vmsLocation", "locPointLocation", default={})
                pc = get_in(loc, "pointByCoordinates", "pointCoordinates", default={})
                spd = loc.get("supplementaryPositionalDescription", {})
                roads = {norm_road(x.get("roadName")) for x in spd.get("roadInformation", [])}
                desc = spd.get("locationDescription") or ""
                m = re.match(r"\s*(A\d+\(?M?\)?|M\d+)", desc.upper())
                if m:
                    roads.add(norm_road(m.group(1)))
                lat, lon = pc.get("latitude"), pc.get("longitude")
                if lat is None or not roads & SE_ROADS:
                    stats["outside_south_east"] += 1
                    continue
                sign_road = sorted(r for r in roads if r in SE_ROADS)[0]
                if not in_se_box(lat, lon, sign_road):
                    stats["outside_south_east"] += 1
                    continue
                if wscc_drop(sign_road, lat, lon):
                    stats["outside_south_east"] += 1
                    continue
                if sign_road == "M25" and not m25_in_scope(desc):
                    stats["m25_beyond_j14"] += 1
                    continue
                stats["signs_south_east"] += 1
                for vm in s.get("vmsMessage", []):
                    mm = vm.get("vmsMessage", {})
                    legends = []
                    for das in mm.get("displayAreaSettings", []):
                        d = das.get("displayAreaSettings", {})
                        for k in d:
                            if k != "vmsTextDisplay":
                                unknown_keys.add(k)
                        lines = sorted(get_in(d, "vmsTextDisplay", "textLine", default=[]), key=lambda x: x.get("lineIndex", 0))
                        text = " / ".join((x.get("textLine", {}).get("textLine") or "").strip() for x in lines)
                        text = re.sub(r"\s*\[hca\d*\]", "", text)          # hazard-cause placeholders in some legends
                        text = re.sub(r"(\s*/\s*)+$", "", re.sub(r"^(\s*/\s*)+", "", text)).strip()
                        if text:
                            legends.append(text)
                    if not legends:
                        stats["blank"] += 1
                        continue
                    signs.append({
                        "controller": cid, "road": sorted(r for r in roads if r in SE_ROADS)[0] if roads & SE_ROADS else sorted(roads)[0],
                        "direction": display_direction(desc, get_in(spd, "supplementaryPositionalDescriptionExtensionG", "direction")),
                        "location": desc, "legend": " | ".join(legends),
                        "type": ",".join(mm.get("messageInformationType", [])),
                        "set_by": mm.get("messageSetBy"), "reason": mm.get("reasonForSetting"),
                        "set_at": p_time(mm["timeLastSet"]).astimezone(LON).isoformat(timespec="minutes") if mm.get("timeLastSet") else None,
                        "lat_lon": [lat, lon],
                    })
                    stats["showing_message"] += 1
    return signs, dict(stats), sorted(unknown_keys)


SIG_WORDS = [(3, r"CLOSED|CLOSURE|ACCIDENT|INCIDENT|COLLISION|BROKEN|VEHICLE|DANGER|STOP|DIVERT|EXIT"),
             (2, r"LANE|QUEUE|DELAY|CONGESTION|DEBRIS|FOG|ICE|ICY|SNOW|FLOOD|WIND|SLOW|SPEED|\bMPH\b|ROADWORK|POLICE|TRAFFIC"),
             (1, r"WORKFORCE|MAINTENANCE|ROADWORKS|WORKS")]


def significance(legend, vtype):
    if "travelTime" in vtype:
        return 0
    best = 1
    for score, rx in SIG_WORDS:
        if re.search(rx, legend.upper()):
            best = max(best, score)
    return best


def group_vms(signs):
    g = collections.defaultdict(list)
    for s in signs:
        g[(s["legend"], "travelTime" in s["type"])].append(s)
    out = []
    for (legend, tt), lst in g.items():
        out.append({"legend": legend, "count": len(lst), "travel_time": tt,
                    "significance": significance(legend, "travelTime" if tt else ""),
                    "signs": sorted(({k: x[k] for k in ("road", "direction", "location", "set_at", "set_by")} for x in lst),
                                    key=lambda x: (x["road"], x["direction"] or "", x["location"]))})
    out.sort(key=lambda g: (-g["significance"], -g["count"], g["legend"]))
    return out


# ---------------------------------------------------------------- report
CAT_LABEL = {"full": "FULL CARRIAGEWAY CLOSURE", "slip": "SLIP ROAD CLOSURE", "lane": "LANE CLOSURE", "shoulder": "HARD SHOULDER CLOSURE"}
CAT_ORDER = {"full": 0, "slip": 1, "lane": 2, "shoulder": 3}


def merge_events(items):
    """One event per (situation, road, category): segments merged, locations de-duplicated, lines kept for the map."""
    ev = collections.OrderedDict()
    for it in items:
        k = (it["source"], it["situation"], it["road"], it["category"])
        e = ev.get(k)
        if e is None:
            e = dict(it)
            e["id"] = "%s|%s|%s|%s" % k
            e["locations"] = []
            e["lines"] = []
            e["segments"] = 0
            e["directions"] = []
            e["lanes_closed"] = list(it["lanes_closed"])
            e["confirmed"] = it["confirmed"]
            ev[k] = e
        e["segments"] += 1
        e["confirmed"] = e["confirmed"] or it["confirmed"]
        if it["location"] and it["location"] not in e["locations"]:
            e["locations"].append(it["location"])
        if it["direction"] and it["direction"] not in e["directions"]:
            e["directions"].append(it["direction"])
        for l in it["lanes_closed"]:
            if l not in e["lanes_closed"]:
                e["lanes_closed"].append(l)
        if it.get("tunnel_datex") and not e.get("tunnel_datex"):
            e["tunnel_datex"] = it["tunnel_datex"]
        if it.get("generic_lane"):
            if not any(str(l).startswith("lane ") for l in e["lanes_closed"]):
                e["generic_lane"] = True
        elif it["lanes_closed"]:
            e.pop("generic_lane", None)
        if it["line"]:
            e["lines"].append(it["line"])
    out = []
    for e in ev.values():
        e.pop("line", None)
        e.pop("location", None)
        e["direction"] = " / ".join(e["directions"]) if e["directions"] else None
        pts = [p for l in e["lines"] for p in l]
        e["centre"] = pts[len(pts) // 2] if pts else e["lat_lon"]
        out.append(e)
    return out


def text_report(R):
    L = []
    t = R["totals"]
    L.append("NATIONAL HIGHWAYS SOUTH EAST - SITREP  (as of %s Europe/London)" % R["generated_at_text"])
    L.append("Totals: %d full carriageway closures, %d slip road closures, %d lane closures (+%d hard shoulder only), %d signs set (+%d travel-time signs)" % (
        t["full"], t["slip"], t["lane"], t["shoulder"], t["vms_messages"], t["vms_travel_time"]))
    L.append("Unplanned/sign-derived: %d  |  Roadworks (planned, in window): %d" % (t["unplanned_closures"], t["planned_closures"]))
    L.append("")
    items = sorted(R["closures"], key=lambda i: (i["source"] != "unplanned", CAT_ORDER[i["category"]], i["road"], i["direction"] or ""))
    cur = None
    for it in items:
        head = ("UNPLANNED" if it["source"] == "unplanned" else "ROADWORKS") + " - " + CAT_LABEL[it["category"]]
        if head != cur:
            L.append("== " + head)
            cur = head
        locs = it["locations"]
        line = "%s %s: %s" % (it["road"], it["direction"] or "?", "; ".join(locs[:3]) + (" (+%d more)" % (len(locs) - 3) if len(locs) > 3 else ""))
        if it["description"]:
            line += " | " + it["description"].strip()
        if it["marker_posts"]:
            line += " [MP %s]" % it["marker_posts"]
        if it["lanes_closed"]:
            line += " | closed: " + ", ".join(it["lanes_closed"])
        line += " | " + it["reason"]
        if it["source"] == "planned" and not it["confirmed"]:
            line += " | (scheduled, not yet confirmed started)"
        if it["end_is_placeholder"]:
            line += " | set %s (%.1fh ago), end time not given" % (it["started_text"], it["age_hours"])
        else:
            line += " | until %s" % it["ends_text"]
        L.append("  " + line)
    L.append("")
    L.append("== VARIABLE MESSAGE SIGNS SHOWING A MESSAGE (%d, %d distinct legends)" % (R["totals"]["vms_messages"], len(R["vms_groups"])))
    for g in R["vms_groups"]:
        L.append("  [%dx]%s %s" % (g["count"], " (travel time)" if g["travel_time"] else "", g["legend"]))
        for s in g["signs"][:6]:
            L.append("       %s %s - %s (set %s)" % (s["road"], s["direction"] or "", s["location"], (s["set_at"] or "")[11:16]))
        if g["count"] > 6:
            L.append("       ... and %d more" % (g["count"] - 6))
    L.append("")
    L.append("Caveats:")
    for c in R["caveats"]:
        L.append("  - " + c)
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="print JSON instead of the text summary")
    ap.add_argument("--out", default=os.path.join(BASE, "sitrep_latest.json"))
    ap.add_argument("--from-raw", action="store_true", help="re-process saved raw pages, no API calls")
    ap.add_argument("--skip-planned", action="store_true")
    a = ap.parse_args()

    now = datetime.now(UTC)
    os.makedirs(RAW_DIR, exist_ok=True)
    raw = {}
    if a.from_raw:
        for n in ("unplanned", "planned", "vms"):
            p = os.path.join(RAW_DIR, "pages_%s.json" % n)
            raw[n] = json.load(open(p)) if os.path.exists(p) else []
        meta = json.load(open(os.path.join(RAW_DIR, "pages_meta.json")))
        now = datetime.fromisoformat(meta["fetched_at"])
    else:
        api = Api()
        f = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S")
        u = HOST + "/roads/v2.0/closures?closureType=unplanned&startDateTime=%s&endDateTime=%s" % (f(now - timedelta(hours=24)), f(now + timedelta(hours=24)))
        raw["unplanned"] = api.pages(u)
        b = ",".join(str(x) for x in VMS_BOX)
        raw["vms"] = api.pages(HOST + "/dvms/v1.0/vms?bBox=" + b)
        if a.skip_planned:
            raw["planned"] = []
        else:
            u = HOST + "/roads/v2.0/closures?closureType=planned&startDateTime=%s&endDateTime=%s" % (f(now), f(now + timedelta(minutes=1)))
            raw["planned"] = api.pages(u)
        for n, pgs in raw.items():
            json.dump(pgs, open(os.path.join(RAW_DIR, "pages_%s.json" % n), "w"))
        json.dump({"fetched_at": now.isoformat(), "api_calls": api.calls}, open(os.path.join(RAW_DIR, "pages_meta.json"), "w"))

    un, un_stats = process_closures(raw["unplanned"], "unplanned", now)
    pl, pl_stats = process_closures(raw["planned"], "planned", now)
    vms_pages, vms_repeats = dedupe_vms_pages(raw["vms"])
    signs, vms_stats, unknown = process_vms(vms_pages, now)
    vms_stats["repeated_records_removed"] = vms_repeats
    closures = merge_events(un + pl)
    un = [c for c in closures if c["source"] == "unplanned"]
    pl = [c for c in closures if c["source"] == "planned"]
    cnt = collections.Counter(c["category"] for c in closures)
    text_signs = [s for s in signs if "travelTime" not in s["type"]]
    tt_signs = [s for s in signs if "travelTime" in s["type"]]
    stale = [i for i in un if i["age_hours"] > 6]
    caveats = [
        "Unplanned closures are derived from roadside signs/signals (source 'Signs and Signals'); the feed gives no cause (incident vs works) and a fixed 15-minute placeholder end time, so 'active' status is used and end time is shown as not given. %d of %d unplanned items were set more than 6h ago and may be stale." % (len(stale), len(un)),
        "Planned roadworks: counted when inside their scheme dates and not cancelled. %d of %d are flagged 'planned' (scheduled, not yet confirmed started by NH) rather than 'active'; signs on the road corroborate some of them. The end time is the scheme end, which can be well beyond tonight's reopening for long-running schemes." % (sum(1 for c in pl if not c["confirmed"]), len(pl)),
        "No region field exists in the API: South East = allowed road list + bounding box %s; M25 limited to junctions 1-14 (incl. J1a/J1b), A282 kept separately, M4 and M40 excluded; A34/A303 edges are approximate." % (SE_BOX,),
        "Marker posts are only available in planned-closure descriptions; unplanned items give junctions only. Lane codes nl*/cr* are shown as supplied.",
        "VMS: text legends only (no pictograms/matrix symbols); signs with a blank display are excluded; the feed excludes some instructional messages. The feed lists some sign records more than once (identical copies); %d repeated records were removed so each sign is counted once." % vms_repeats,
        "Data is as published at the time of the call (feed batches refresh roughly every 15-30 minutes).",
    ]
    if unknown:
        caveats.append("VMS display fields other than text were present and ignored: " + ", ".join(unknown))
    R = {
        "generated_at": now.astimezone(LON).isoformat(timespec="seconds"),
        "generated_at_text": now.astimezone(LON).strftime("%a %d %b %Y %H:%M"),
        "region": "National Highways South East",
        "se_filter": {"bbox": SE_BOX, "roads": sorted(SE_ROADS)},
        "totals": {
            "full": cnt["full"], "slip": cnt["slip"], "lane": cnt["lane"], "shoulder": cnt["shoulder"],
            "unplanned_closures": len(un), "planned_closures": len(pl),
            "vms_messages": len(text_signs), "vms_travel_time": len(tt_signs),
        },
        "closures": closures,
        "vms_groups": group_vms(signs),
        "stats": {"unplanned": un_stats, "planned": pl_stats, "vms": vms_stats},
        "caveats": caveats,
    }
    json.dump(R, open(a.out, "w"), indent=1)
    print(json.dumps(R, indent=1) if a.json else text_report(R))


if __name__ == "__main__":
    main()
