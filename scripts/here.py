#!/usr/bin/env python3
"""HERE Traffic API v7 incidents as a second-opinion source next to TomTom.
Cost control (HERE Base plan: pay-as-you-grow above the free monthly allowance, card on file): the API is read at most once per
HERE_EVERY_MIN minutes (cache lives in data.json, key "here"), in 4 bbox slices (HERE caps a bbox at 1 degree), never Traffic Flow,
with a hard monthly request cap (MONTH_CAP) and a longer back-off after any failure. Key from env HERE_API_KEY only."""
import json, math, os, urllib.request, urllib.parse, datetime as dt
import sitrep

BASE = os.path.dirname(os.path.abspath(__file__))
HERE_EVERY_MIN = 180        # one fetch (4 requests) every 3 hours = about 960 requests in a 31-day month
RETRY_AFTER_FAIL_MIN = 60
MONTH_CAP = 1100            # hard stop, under 50% of the lowest free allowance found (2,500 requests/month)
SLICES = 4
LAT_S, LAT_N = 50.72, 51.72  # 1.00 degree tall, the API maximum; covers every TomTom-kept incident (50.77 to 51.51)
LON_W, LON_E = min(sitrep.SE_BOX[1], -1.80), sitrep.SE_BOX[3]   # -1.80: A31 Ringwood-Cadnam stretch (Andrew 27 Dec 2026)
TYPE_LABEL = {"accident": "Accident", "congestion": "Congestion", "construction": "Road works", "roadClosure": "Road closed",
              "laneRestriction": "Lane restriction", "disabledVehicle": "Broken-down vehicle", "roadHazard": "Road hazard",
              "other": "Incident", "plannedEvent": "Planned event", "weather": "Weather"}

try:
    _idx = json.load(open(os.path.join(BASE, "se_road_index.json")))
except Exception:
    _idx = None
CELL = 0.01
_grid = {}


def _build():
    if not _idx or _grid:
        return
    names = _idx["roads"]
    for road_i, flat in _idx["ways"]:
        pts = list(zip(flat[0::2], flat[1::2]))
        for a, b in zip(pts, pts[1:]):
            for cy in range(int(min(a[0], b[0]) / CELL) - 0, int(max(a[0], b[0]) / CELL) + 1):
                for cx in range(int(min(a[1], b[1]) / CELL) - 1, int(max(a[1], b[1]) / CELL) + 1):
                    _grid.setdefault((cy, cx), []).append((names[road_i], a, b))


def _dist_m(p, a, b):
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by = (a[1] - p[1]) * k * 111320, (a[0] - p[0]) * 111320, (b[1] - p[1]) * k * 111320, (b[0] - p[0]) * 111320
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, -(ax * dx + ay * dy) / L))
    return math.hypot(ax + t * dx, ay + t * dy)


def match_road(p, tol=60):
    """Nearest South East road number to a (lat, lon) point within tol metres, else None."""
    _build()
    cy, cx = int(p[0] / CELL), int(p[1] / CELL)
    best, road = tol, None
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for name, a, b in _grid.get((cy + dy, cx + dx), ()):
                d = _dist_m(p, a, b)
                if d < best:
                    best, road = d, name
    return road


def hav_km(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 111.32, (a[1] - b[1]) * k * 111.32)


def month_key(now):
    return now.strftime("%Y-%m")


def fetch_raw(key):
    edges = [LON_W + (LON_E - LON_W) * i / SLICES for i in range(SLICES + 1)]
    seen, calls = {}, 0
    err = None
    for i in range(SLICES):
        q = urllib.parse.urlencode({"in": "bbox:%.4f,%.4f,%.4f,%.4f" % (edges[i], LAT_S, edges[i + 1], LAT_N), "locationReferencing": "shape",
                                    "lang": "en-GB", "apiKey": key}, safe=":,")
        calls += 1
        try:
            with urllib.request.urlopen("https://data.traffic.hereapi.com/v7/incidents?" + q, timeout=60) as r:
                for x in json.load(r).get("results", []):
                    seen[x["incidentDetails"]["id"]] = x
        except BaseException as ex:
            err = "%s" % (getattr(ex, "code", None) or type(ex).__name__)
            break
    return seen, calls, err


def process(results, now, tomtom_exclude, m25_ok, london_incident, london_exempt):
    """Scope filters identical to the TomTom part (see fetch.tomtom_part). Returns the kept items (pre de-dupe)."""
    out = []
    for x in results:
        d = x["incidentDetails"]
        try:
            st = dt.datetime.fromisoformat(d["startTime"].replace("Z", "+00:00"))
            en = dt.datetime.fromisoformat(d["endTime"].replace("Z", "+00:00"))
        except Exception:
            continue
        if st > now + dt.timedelta(minutes=5) or en < now:
            continue
        pts = [(p["lat"], p["lng"]) for l in x["location"]["shape"]["links"] for p in l["points"]]
        if not pts:
            continue
        mid = pts[len(pts) // 2]
        in_main_box = sitrep.in_box(*mid)
        if not in_main_box and not sitrep.a31_on_stretch(*mid):
            continue
        samp = [pts[int(i * (len(pts) - 1) / 6)] for i in range(7)] if len(pts) > 7 else pts
        roads = [r for r in (match_road(p) for p in samp) if r]
        if not roads or len(roads) * 2 < len(samp):
            continue
        road = max(set(roads), key=roads.count)
        if not in_main_box and road != "A31":
            continue                 # west of the SE box only the A31 Ringwood-Cadnam stretch is in scope
        if road not in sitrep.SE_ROADS or road in tomtom_exclude:
            continue
        if sitrep.wscc_drop(road, mid[0], mid[1]):
            continue
        if road == "M25" and not m25_ok(*mid):
            continue
        if road not in london_exempt and london_incident([[p[1], p[0]] for p in pts], mid[0], mid[1]):
            continue
        det = d.get("summary") or d.get("description") or {}
        out.append({"id": d["id"], "type": TYPE_LABEL.get(d.get("type"), "Incident"), "htype": d.get("type"), "roads": [road],
                    "text": (det.get("value") or "")[:140], "criticality": d.get("criticality"), "closed": bool(d.get("roadClosed")),
                    "start": d["startTime"], "end": d["endTime"], "length_m": round((x["location"].get("length") or 0)),
                    "lat": round(mid[0], 4), "lon": round(mid[1], 4), "pts": [[round(p[0], 4), round(p[1], 4)] for p in samp[:6]]})
    uniq = []
    for i in out:      # HERE lists the same works once per carriageway: collapse identical, nearby entries
        if not any(u["roads"] == i["roads"] and u["htype"] == i["htype"] and u["text"] == i["text"] and u["start"] == i["start"]
                   and u["end"] == i["end"] and hav_km((u["lat"], u["lon"]), (i["lat"], i["lon"])) < 1.0 for u in uniq):
            uniq.append(i)
    out = uniq
    crit = {"critical": 0, "major": 1, "minor": 2, "low": 3}
    out.sort(key=lambda i: (not i["closed"], crit.get(i["criticality"], 4), i["roads"][0]))
    return out


def here_part(now, old, tomtom, helpers):
    """Returns the "here" block. old = previous data.json["here"] (cache). Reads HERE only when the cache is old enough."""
    key = os.environ.get("HERE_API_KEY")
    old = old or {}
    mk = month_key(now)
    usage = old.get("usage") if (old.get("usage") or {}).get("month") == mk else {"month": mk, "calls": 0}
    last_ok = old.get("fetched_at")
    last_try = old.get("attempted_at")

    def age(s):
        try:
            return (now - dt.datetime.fromisoformat(s)).total_seconds() / 60
        except Exception:
            return 1e9
    due = age(last_ok) >= HERE_EVERY_MIN and age(last_try) >= (RETRY_AFTER_FAIL_MIN if last_try and last_try != last_ok else HERE_EVERY_MIN - 5)
    block = {k: old.get(k) for k in ("fetched_at", "attempted_at", "raw", "kept", "items", "error")}
    block["usage"] = usage
    block["note"] = "cached"
    if due:
        if not key:
            block["error"] = "no HERE_API_KEY"
        elif usage["calls"] + SLICES > MONTH_CAP:
            block["error"] = "monthly request cap reached (%d)" % usage["calls"]
        else:
            seen, calls, err = fetch_raw(key)
            usage["calls"] += calls
            block["attempted_at"] = now.isoformat(timespec="seconds")
            if err:
                block["error"] = "HERE request failed (%s)" % err
            else:
                items = process(list(seen.values()), now, *helpers)
                block.update({"fetched_at": block["attempted_at"], "raw": len(seen), "kept": len(items), "items": items, "error": None, "note": "fresh"})
    items = [i for i in (block.get("items") or []) if dt.datetime.fromisoformat(i["end"].replace("Z", "+00:00")) >= now]
    # de-duplicate against TomTom: same road, HERE midpoint or any sampled point within 1 km of a TomTom midpoint, both active now
    for i in items:
        i["dup"] = False
        for t in tomtom:
            if set(t["roads"]) & set(i["roads"]) and any(hav_km((p[0], p[1]), (t["lat"], t["lon"])) < 1.0 for p in [[i["lat"], i["lon"]]] + i["pts"]):
                i["dup"] = True
                t["also_here"] = True
    block["items"] = items
    return block
