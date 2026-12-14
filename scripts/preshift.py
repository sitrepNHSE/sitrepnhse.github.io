#!/usr/bin/env python3
"""Pre-shift snapshot sections for the live page (planned closures, weather and floods, Kent ports / Operation Brock,
Dartford Crossing, events). Every function is called inside try/except from fetch.py, so one failure never breaks the page.
Public data only: NH Developer Portal API (key from env/file via sitrep.Api), Met Office warnings RSS, Environment Agency
flood-monitoring API (OGL), National Highways' own Operation Brock page (OGL, robots allow), fixturedownload.com JSON feeds."""
import html, json, re, urllib.request, datetime as dt
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import sitrep

UTC, LON = dt.timezone.utc, ZoneInfo("Europe/London")
UA = "sitrepnhse-live-page/1.0 (+https://sitrepnhse.github.io; personal project using public data)"


def http_get(url, timeout=25, limit=4_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit).decode("utf-8", "replace")


def clean(s, n=300):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n]


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def age_min(stamp, now):
    try:
        return (now - dt.datetime.fromisoformat(stamp)).total_seconds() / 60
    except Exception:
        return 1e9


# ---------------------------------------------------------------- 1. planned closures starting in the next 12 hours
def _midpoint(c):
    line = c.get("line") or []
    if line:
        return line[len(line) // 2]
    return c.get("lat_lon")


def planned_part(now, hours=12, cap=60):
    api = sitrep.Api()
    f = "%Y-%m-%dT%H:%M:%S"
    url = sitrep.HOST + "/roads/v2.0/closures?closureType=planned&startDateTime=%s&endDateTime=%s" % (
        now.strftime(f), (now + dt.timedelta(hours=hours)).strftime(f))
    items, _ = sitrep.process_closures(api.pages(url), "planned", now, future_until=now + dt.timedelta(hours=hours))
    merged = {}
    for c in items:
        if c["category"] not in ("full", "lane", "shoulder", "slip"):
            continue
        k = (c["road"], c["category"], c["direction"] or "", c["started"], c["ends"])
        m = merged.get(k)
        if m is None:
            m = merged[k] = {"road": c["road"], "direction": c["direction"] or "", "kind": c["category"], "full": c["category"] == "full",
                             "location": [], "lanes": [], "start": c["started"], "end": c["ends"], "desc": (c.get("description") or "")[:160]}
        if c["location"] and c["location"] not in m["location"]:
            m["location"].append(c["location"])
        for l in c["lanes_closed"]:
            if l not in m["lanes"]:
                m["lanes"].append(l)
        if m.get("lat") is None:      # midpoint of the closure stretch, from the feed's GML posList (already parsed by sitrep)
            pt = _midpoint(c)
            if pt:
                m["lat"], m["lon"] = round(pt[0], 4), round(pt[1], 4)
    out = []
    for m in merged.values():
        locs = m["location"]
        m["more"] = max(0, len(locs) - 1)
        m["location"] = locs[0] if locs else ""
        out.append(m)
    out.sort(key=lambda x: (x["start"], not x["full"], x["road"]))
    return {"total": len(out), "hours": hours, "items": out[:cap]}


# ---------------------------------------------------------------- 2. weather and flood warnings
SE_COUNTIES = {"kent", "medway", "surrey", "east sussex", "west sussex", "brighton and hove", "hampshire", "portsmouth", "southampton",
               "isle of wight", "berkshire", "west berkshire", "reading", "wokingham", "bracknell forest", "windsor and maidenhead", "slough",
               "buckinghamshire", "oxfordshire"}
LEVEL = {"red": 3, "amber": 2, "yellow": 1}


def met_office():
    """Met Office National Severe Weather Warnings, RSS for London & South East England (empty channel = none in force)."""
    root = ET.fromstring(http_get("https://www.metoffice.gov.uk/public/data/PWSCache/WarningsRSS/Region/se"))
    out = []
    for it in root.iter("item"):
        title = clean(it.findtext("title"), 160)
        m = re.match(r"\s*(Yellow|Amber|Red)\b", title, re.I)
        out.append({"title": title, "level": (m.group(1).lower() if m else "yellow"), "text": clean(it.findtext("description"), 400),
                    "link": (it.findtext("link") or "").strip(), "published": clean(it.findtext("pubDate"), 40)})
    out.sort(key=lambda x: -LEVEL.get(x["level"], 0))
    return out


def floods():
    d = json.loads(http_get("https://environment.data.gov.uk/flood-monitoring/id/floods?min-severity=3"))
    warn, alert = [], []
    for i in d.get("items", []):
        area = i.get("floodArea") or {}
        counties = {c.strip().lower() for c in (area.get("county") or "").split(",")}
        if not counties & SE_COUNTIES:
            continue
        lvl = i.get("severityLevel")
        if lvl not in (1, 2, 3):
            continue
        row = {"name": clean(i.get("description"), 120), "severity": i.get("severity"), "level": lvl, "county": clean(area.get("county"), 80),
               "water": clean(area.get("riverOrSea"), 60), "changed": i.get("timeSeverityChanged"),
               "text": clean(i.get("message"), 220),
               "link": "https://check-for-flooding.service.gov.uk/target-area/" + str(i.get("floodAreaID") or "")}
        (warn if lvl <= 2 else alert).append(row)
    warn.sort(key=lambda x: (x["level"], x["name"]))
    alert.sort(key=lambda x: x["name"])
    return {"warnings": warn, "alerts": alert}


# ---------------------------------------------------------------- 3. Kent ports and Operation Brock
BROCK_URL = "https://nationalhighways.co.uk/roads-and-travel/live-travel-updates/operation-brock/"
BROCK_RX = re.compile(r"BROCK|STACK|CONTRAFLOW|CONTRA-FLOW|EU FREIGHT|PORT TRAFFIC|EUROTUNNEL|CHANNEL TUNNEL|DOVER", re.I)


def brock_page():
    t = http_get(BROCK_URL, limit=1_500_000)
    t = re.sub(r"(?is)<script.*?<\/script>|<style.*?</style>", "", t)
    t = re.sub(r"<[^>]+>", "\n", t)
    lines = [clean(x, 200) for x in t.split("\n")]
    lines = [x for x in lines if x and x.lower() != "nbsp;"]
    i = next(n for n, x in enumerate(lines) if x.lower().startswith("status of operation brock"))
    status = next(x for x in lines[i + 1:i + 6] if x.lower() != "nbsp" and x.lower() != "alerts")
    return status


def ports_part(now, old, nh, signs, speed, tomtom):
    out = {"dover": {"status": None, "url": "https://www.portofdover.com/"},
           "eurotunnel": {"status": None, "url": "https://www.leshuttle.com/uk-en/travel-updates/live-departures"}}
    # Operation Brock status as published by National Highways (cached 15 minutes in data.json)
    ob = (old or {}).get("ports", {}).get("brock") if isinstance(old, dict) else None
    if ob and ob.get("status") and age_min(ob.get("checked", ""), now) < 15:
        brock = ob
    else:
        try:
            st = brock_page()
            brock = {"status": st, "checked": iso(now), "url": BROCK_URL}
        except BaseException as ex:
            brock = {"status": None, "checked": iso(now), "url": BROCK_URL, "error": (str(ex)[:60] or type(ex).__name__)}
            if ob and ob.get("status") and age_min(ob.get("checked", ""), now) < 180:
                brock = dict(ob, stale=True)
    s = (brock.get("status") or "")
    brock["active"] = None if not s else (not re.fullmatch(r"\s*M20 is open\.?\s*", s, re.I))
    out["brock"] = brock
    # inferred from NH data: M20 closures near the Brock section (J7-J11) and signs mentioning Brock / Stack / port traffic
    infer = {"m20": [], "signs": []}
    for c in nh:
        if c["road"] == "M20" or (c["road"] == "A20" and re.search(r"DOVER|FOLKESTONE|EUROTUNNEL", c["location"], re.I)):
            infer["m20"].append({"kind": c["kind"], "full": c["full"], "planned": c["planned"], "direction": c["direction"],
                                 "location": c["location"][:140], "lanes": c["lanes"], "start": c["start"]})
    for sg in signs:
        txt = " ".join(sg["lines"])
        if BROCK_RX.search(txt) and sg["road"] in ("M20", "A20", "M2", "A2", "A249", "M26", "A259"):
            infer["signs"].append({"road": sg["road"], "direction": sg["direction"], "location": sg["location"], "lines": sg["lines"],
                                   "strong": bool(re.search(r"BROCK|STACK|CONTRAFLOW|EU FREIGHT|PORT TRAFFIC", txt, re.I))})
    infer["m20_speed"] = [{"location": x["location"], "mph": x["mph"]} for x in speed if x["road"] == "M20"][:4]
    out["inferred"] = infer
    kent = [i for i in tomtom if set(i["roads"]) & {"M20", "A20", "M2", "A2"} and i["delay_s"] > 0]
    kent.sort(key=lambda x: -x["delay_s"])
    out["kent_roads"] = [{"roads": i["roads"], "from": i["from"], "to": i["to"], "delay_s": i["delay_s"], "type": i["type"],
                          "lat": i["lat"], "lon": i["lon"]} for i in kent[:3]]
    return out


# ---------------------------------------------------------------- 4. Dartford Crossing
def dartford_part(nh, signs, speed, tomtom):
    near = re.compile(r"DARTFORD|A282|\bJ\s*(1[AB]|2)\b|JUNCTION\s*(1[AB]|2)\b", re.I)
    cl = [{"kind": c["kind"], "full": c["full"], "planned": c["planned"], "road": c["road"], "direction": c["direction"], "location": c["location"][:160],
           "lanes": c["lanes"], "start": c["start"], "end": c["end"]}
          for c in nh if c["road"] == "A282" or (c["road"] == "M25" and near.search(c["location"])) or re.search("DARTFORD", c["location"], re.I)]
    sg = [{"road": s["road"], "direction": s["direction"], "location": s["location"], "lines": s["lines"], "sig": s["sig"]}
          for s in signs if s["road"] == "A282" or "DARTFORD" in s["location"].upper() or (s["road"] == "M25" and near.search(s["location"]))]
    sp = [{"road": x["road"], "direction": x["direction"], "location": x["location"], "mph": x["mph"], "kind": x["kind"]}
          for x in speed if x["road"] == "A282" or "DARTFORD" in x["location"].upper()]
    inc = [{"type": i["type"], "roads": i["roads"], "from": i["from"], "to": i["to"], "delay_s": i["delay_s"], "events": i["events"],
            "lat": i["lat"], "lon": i["lon"]}
           for i in tomtom if "A282" in i["roads"] or ("M25" in i["roads"] and i["lon"] >= 0.17 and i["lat"] >= 0.0 and 51.38 <= i["lat"] <= 51.47)]
    alert_signs = [s for s in sg if s["sig"] >= 2]
    return {"closures": cl, "signs": sg, "speed": sp, "incidents": inc, "restrictions": len(cl) + len(sp) + len(inc) + len(alert_signs)}


# ---------------------------------------------------------------- 6. events (fixture feeds, cached 3 hours in data.json)
FIX = "https://fixturedownload.com/feed/json/"
FEEDS = [  # feed, competition, {venue name in feed: area}
    ("epl-2026", "Premier League", {"American Express Stadium": "Brighton", "Selhurst Park": "Selhurst, south London"}),
    ("championship-2026", "Championship", {"St. Mary's Stadium": "Southampton", "Fratton Park": "Portsmouth", "The Valley": "Charlton, south-east London",
                                           "The Den": "Millwall, south-east London"}),
    ("efl-league-two-2026", "League Two", {"Priestfield Stadium": "Gillingham", "Broadfield Stadium": "Crawley"}),
    ("6-nations-2027", "Six Nations rugby", {"Allianz Stadium": "Twickenham"}),
    ("premiership-rugby-2026", "Premiership Rugby", {"Allianz Stadium": "Twickenham", "Twickenham Stoop": "Twickenham"}),
]
CACHE_H = 3


def events_part(now, old):
    oe = (old or {}).get("events") if isinstance(old, dict) else None
    if oe and oe.get("fetched_at") and age_min(oe["fetched_at"], now) < CACHE_H * 60:
        return oe
    today = now.astimezone(LON).date()
    lo = dt.datetime.combine(today, dt.time(0), LON)
    hi = lo + dt.timedelta(days=8)
    items, ok, fail = [], 0, []
    for feed, comp, venues in FEEDS:
        try:
            for m in json.loads(http_get(FIX + feed)):
                if m.get("Location") not in venues:
                    continue
                t = dt.datetime.strptime(m["DateUtc"].replace("Z", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
                if not (lo <= t < hi):
                    continue
                items.append({"title": "%s v %s" % (m["HomeTeam"], m["AwayTeam"]), "venue": m["Location"], "area": venues[m["Location"]],
                              "comp": comp, "start": iso(t)})
            ok += 1
        except BaseException as ex:
            fail.append("%s (%s)" % (feed, (str(ex)[:40] or type(ex).__name__)))
    if not ok:
        if oe:
            return dict(oe, stale=True)
        raise RuntimeError("no fixture feed reachable: " + "; ".join(fail)[:80])
    items.sort(key=lambda x: (x["start"], x["title"]))
    return {"fetched_at": iso(now), "items": items, "feeds_ok": ok, "feeds_failed": fail,
            "covers": "Brighton, Southampton, Portsmouth, Gillingham, Crawley, Selhurst Park, The Valley, The Den and Twickenham (football and rugby fixtures)"}
