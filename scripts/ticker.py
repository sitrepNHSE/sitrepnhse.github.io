import os
#!/usr/bin/env python3
"""Stage 1 South East travel news ticker builder for sitrepnhse.github.io.

Sources (free, public, no sign-ups):
1. National Highways FULL road closures currently in force (reuses nh_closures_part).
2. Met Office South East weather warnings RSS (active only, drop-on-expiry, 10-min cache).
3. LeShuttle / Eurotunnel live status (reuses preshift._parse_eurotunnel result; shown when delayed/closed).
4. BBC News county RSS (Kent, Sussex, Surrey, Hampshire, Berkshire), <6 h old, travel-keyword filtered,
   false-positive filtered, deduped across feeds, 10-min cache.
5. National Rail severe/major disruption (travel-updates list + severe disruption alerts), South East operators or network-wide, 10-min cache.
6. Significant South East planned engineering works from the travel-updates list (RAIL WORKS), in effect now or starting within 12 h.
"""
import datetime as dt
import email.utils
import json
import closure_filter
import re
import urllib.request
import xml.etree.ElementTree as ET

UTC = dt.timezone.utc
TICKER_CACHE_MIN = 10
BBC_MAX_AGE_H = 6
BBC_MAX_ITEMS = 6

MET_RSS_URL = "https://weather.metoffice.gov.uk/public/data/PWSCache/WarningsRSS/Region/se"
MET_FALLBACK_URL = "https://www.metoffice.gov.uk/weather/warnings-and-advice/uk-warnings"
TE_URL = "https://www.trafficengland.com/"
ESHUTTLE_URL = "https://www.leshuttle.com/uk-en/travel-updates/live-departures"

BBC_FEEDS = (
    ("kent", "https://feeds.bbci.co.uk/news/england/kent/rss.xml"),
    ("sussex", "https://feeds.bbci.co.uk/news/england/sussex/rss.xml"),
    ("surrey", "https://feeds.bbci.co.uk/news/england/surrey/rss.xml"),
    ("hampshire", "https://feeds.bbci.co.uk/news/england/hampshire/rss.xml"),
    ("berkshire", "https://feeds.bbci.co.uk/news/england/berkshire/rss.xml"),
)

# Direct travel/transport disruption keywords (always relevant to SE travel)
BBC_DIRECT_RX = re.compile(
    r"\b(?:"
    r"NATS|air\s+traffic|airspace|"
    r"Gatwick|Heathrow|Southampton\s+Airport|Farnborough\s+Airport|"
    r"ferry|ferries|Port\s+of\s+Dover|Dover\s+port|DFDS|P&O\s+Ferries|Wightlink|Red\s+Funnel|Hovertravel|Brittany\s+Ferries|Irish\s+Ferries|"
    r"Eurotunnel|LeShuttle|Channel\s+Tunnel|Operation\s+Brock|Operation\s+Stack|"
    r"rail\s+strike|train\s+strike|tube\s+strike|bus\s+strike|RMT|ASLEF|"
    r"Southeastern|Thameslink|South\s+Western\s+Railway|Great\s+Western\s+Railway|SWR|GWR|"
    r"Southern\s+Rail|Southern\s+trains?|Gatwick\s+Express|National\s+Rail|Network\s+Rail|"
    r"trains?\s+(?:cancelled|delayed|disrupted|suspended|halted)|"
    r"rail\s+(?:disruption|delays|chaos|line\s+closed|services?\s+(?:cancelled|delayed|disrupted|suspended))|"
    r"signalling\s+(?:fault|problem|issue|failure)|signal\s+failure|points\s+failure|level\s+crossing|"
    r"motorway\s+closed|motorway\s+closure|carriageway\s+closed|"
    r"Dartford\s+Crossing|QEII\s+Bridge|Queen\s+Elizabeth\s+II\s+Bridge|Dartford\s+Tunnel|"
    r"Hindhead\s+Tunnel|Southwick\s+Tunnel|Roundhill\s+Tunnel"
    r")\b",
    re.I,
)

# South East strategic roads: only match when paired with a live traffic/disruption word
BBC_ROAD_RX = re.compile(
    r"\b(?:M25|M20|M23|M26|M27|M2|M3|A282|A259|A249|A27|A23|A21|A20|A2|A3)\b"
)
BBC_DISRUPTION_RX = re.compile(
    r"\b(?:"
    r"closed|closure|shut|blocked|crash|collision|pile-?up|overturned|fire|spill|spillage|"
    r"delay|delays|delayed|queue|queues|gridlock|traffic|congestion|diversion|incident|"
    r"broken[\s-]down|lane\s+closed|lanes\s+closed|roadworks|chaos|stranded|flooded|flooding|"
    r"snow|ice|fog|wind|storm|warning|disruption|cancelled|suspended|strike"
    r")\b",
    re.I,
)

# Exclude court/crime/retrospective/human-interest stories that aren't live travel news
BBC_EXCLUDE_RX = re.compile(
    r"\b(?:"
    r"jailed|sentenced|prison|inquest|murder|manslaughter|charged\s+with|pleads?\s+guilty|"
    r"convicted|court\s+told|trial|bailed|arrested\s+over\s+historic|"
    r"memorial|tribute|anniversary|1976|museum|heritage|documentary|"
    r"planning\s+permission|homes\s+plan|housing\s+plan|new\s+homes|council\s+approves|"
    r"school\s+closure|pier\s+closure|shop\s+closure|pub\s+closure|bank\s+closure|"
    r"premier\s+league|football|chelsea|brighton\s+&\s+hove|panto|christmas\s+card"
    r")\b",
    re.I,
)

LEVEL_RANK = {"red": 3, "amber": 2, "yellow": 1}

# Met Office RSS description expiry patterns, e.g. "until 18:00 on Wed 23 Dec" or "to 23:59 on 24 Dec 2026"
MET_EXPIRY_RX = re.compile(
    r"(?:to|until)\s+(\d{1,2}:\d{2})\s+(?:(?:GMT|BST|UTC)\s+)?on\s+"
    r"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*,?\s+)?"
    r"(\d{1,2})\s+([A-Za-z]{3,9})(?:\s+(\d{4}))?",
    re.I,
)
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _http_get(url, timeout=12, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "sitrepnhse-livepage"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def _clean(s, n=220):
    s = re.sub(r"\s+", " ", (s or "")).strip()
    if len(s) <= n:
        return s
    cut = s[: n - 1].rsplit(" ", 1)[0]
    return (cut or s[: n - 1]) + "…"


def _iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def _age_min(stamp, now):
    try:
        return (now - dt.datetime.fromisoformat(stamp)).total_seconds() / 60.0
    except Exception:
        return 1e9


def _parse_rfc2822(s):
    if not s:
        return None
    try:
        t = email.utils.parsedate_to_datetime(s.strip())
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        return t.astimezone(UTC)
    except Exception:
        return None


def _parse_met_expiry(desc, now):
    m = MET_EXPIRY_RX.search(desc or "")
    if not m:
        return None
    hhmm, day_s, mon_s, yr_s = m.groups()
    mon = MONTHS.get(mon_s[:3].lower())
    if not mon:
        return None
    try:
        hh, mm = (int(x) for x in hhmm.split(":"))
        day = int(day_s)
        year = int(yr_s) if yr_s else now.year
        # Handle Dec -> Jan year rollover when year isn't specified
        if not yr_s and now.month == 12 and mon == 1:
            year += 1
        elif not yr_s and now.month == 1 and mon == 12:
            year -= 1
        # Met Office warnings are UK local time; treat safely as UTC (within 1h in BST; add 1h margin in BST if needed)
        return dt.datetime(year, mon, day, hh, mm, tzinfo=UTC)
    except Exception:
        return None


def _format_nh_closure(c):
    """Format an NH full road closure like 'M20 J8–9 closed coastbound – collision'."""
    road = (c.get("road") or "").strip()
    direction = (c.get("direction") or "").strip()
    loc = (c.get("location") or "").strip()
    # Simplify verbose DATEX II locations like "M20 eastbound between J8 and J9" -> "M20 J8–9 eastbound"
    loc_short = loc.split(";")[0].strip() if loc else ""
    m = re.match(
        r"^(" + re.escape(road) + r")\s+([a-z-]+bound|clockwise|anti-clockwise)\s+between\s+(J\w+)\s+and\s+(J\w+)$",
        loc_short,
        re.I,
    ) if road else None
    if m:
        head = "%s %s–%s closed %s" % (m.group(1), m.group(3), m.group(4), m.group(2).lower())
    elif loc_short:
        prefix = "" if (road and loc_short.upper().startswith(road.upper())) else (road + " " if road else "")
        dir_part = (" " + direction) if (direction and direction.lower() not in loc_short.lower()) else ""
        head = "%s%s%s closed" % (prefix, loc_short, dir_part)
    else:
        head = ("%s closed %s" % (road, direction)).strip()

    reason = (c.get("reason") or "").strip()
    if reason.lower().startswith("set from roadside"):
        reason = ""
    elif reason.lower().startswith("roadworks:"):
        sub = reason.split(":", 1)[1].strip()
        reason = "roadworks" if (not sub or sub.lower() in ("other works", "maintenance work")) else ("roadworks (" + sub + ")")
    if not reason and c.get("planned"):
        reason = "planned roadworks"
    text = ("%s – %s" % (head, reason)) if reason else head
    if c.get("from_signs"):
        text += " (from signs)"      # 26 Dec 2026: closure record set from roadside signs/signals
    return _clean(text, 140)


def _format_nh_lane(c):
    """Format an unplanned NH lane closure like 'M25 J5–6 clockwise: 2 lanes closed – collision'."""
    road = (c.get("road") or "").strip()
    direction = (c.get("direction") or "").strip()
    loc = (c.get("location") or "").strip()
    loc_short = loc.split(";")[0].strip() if loc else ""
    m = re.match(
        r"^(" + re.escape(road) + r")\s+([a-z-]+bound|clockwise|anti-clockwise)\s+between\s+(J\w+)\s+and\s+(J\w+)$",
        loc_short,
        re.I,
    ) if road else None
    if m:
        head = "%s %s–%s %s" % (m.group(1), m.group(3), m.group(4), m.group(2).lower())
    elif loc_short:
        prefix = "" if (road and loc_short.upper().startswith(road.upper())) else (road + " " if road else "")
        dir_part = (" " + direction) if (direction and direction.lower() not in loc_short.lower()) else ""
        head = "%s%s%s" % (prefix, loc_short, dir_part)
    else:
        head = ("%s %s" % (road, direction)).strip()

    raw_lanes = c.get("lanes") or []
    car_lanes = [l for l in raw_lanes if "lane" in l.lower()]
    if len(car_lanes) == 1:
        lane_txt = "%s closed" % car_lanes[0]
    elif len(car_lanes) > 1:
        lane_txt = "%d lanes closed" % len(car_lanes)
    else:
        lane_txt = "lane closure" if c.get("generic_lane") else "lane closed"

    reason = (c.get("reason") or "").strip()
    if reason.lower().startswith("set from roadside"):
        reason = ""
    base = "%s: %s" % (head, lane_txt)
    text = ("%s – %s" % (base, reason)) if reason else base
    if c.get("sign_lane") or c.get("datex_sign_lane"):
        text = _clean(text, 125) + " (from signs)"
    return _clean(text, 140)


def _nh_items(nh, signs=None, bbc_items=None, filter_now=None):
    """NH full road closures (unplanned first, then planned) + unplanned NH lane closures, currently in force.
    24 Dec 2026: closures shown on NH VMS legends follow NH DATEX closures and outrank TomTom closures."""
    removed = [c for c in (nh or []) if filter_now is not None and closure_filter.hidden(c, filter_now)]
    if filter_now is not None:
        nh = [c for c in (nh or []) if not closure_filter.hidden(c, filter_now)]
    nh_only = [c for c in (nh or []) if c.get("src") == "NH"]
    fulls = [c for c in nh_only if c.get("full")]
    fulls.sort(key=lambda c: (1 if c.get("planned") else 0, c.get("road") or "", c.get("location") or ""))
    unplanned_lanes = [c for c in nh_only if not c.get("full") and not c.get("planned") and c.get("kind") == "lane"]
    # 26 Dec 2026: slip road closures that come only from a sign legend (e.g. "SLIP ROAD / CLOSED-SLOW") are listed as
    # amber slip road closures, not as red full closures, so they never raise the red closure banner.
    sign_slips = [c for c in nh_only if c.get("slip_from_signs") and not c.get("planned")]
    sign_slips.sort(key=lambda c: (c.get("road") or "", c.get("location") or ""))
    unplanned_lanes.sort(key=lambda c: (c.get("road") or "", c.get("location") or ""))

    out = []
    for c in fulls:
        lat, lon = c.get("lat"), c.get("lon")
        url = (
            "https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
            if (lat is not None and lon is not None)
            else TE_URL
        )
        out.append({
            "source": "NH",
            "label": "NH CLOSURE" if not c.get("planned") else "NH PLANNED",
            "severity": "red" if not c.get("planned") else "amber",
            "text": _format_nh_closure(c),
            "time": c.get("start") or c.get("upd"),
            "url": url,
            "expires": c.get("end"),
        })
    # 24 Dec 2026: unplanned full closures reported only by TomTom (already filtered to Andrew's
    # SE NH roads) also lead the ticker, after NH's own unplanned closures, unless NH already has that road closed.
    nh_closed_roads = {(c.get("road") or "").upper() for c in fulls if not c.get("planned")}
    sig_items, sig_roads = [], set()
    removed_signs = []
    for c in sign_closures(signs, filter_closures=filter_now is not None):
        sig_roads.add(c["road"])
        if c["road"] in nh_closed_roads:
            continue  # NH DATEX closure stays top priority
        if filter_now is not None:
            duplicate = any(closure_filter.related(h, c["road"], (c["from"], c["to"]), c["legend"])
                            for h in removed if h.get("src") == "NH" and h.get("full"))
            if duplicate or closure_filter.old(c.get("set_at"), filter_now):
                removed_signs.append({"road": c["road"], "location": c["legend"], "from": c["from"], "to": c["to"]})
                continue
        sig_items.append(_sign_closure_item(c, nh, bbc_items))
    nh_closed_roads |= sig_roads
    tt_fulls = [c for c in (nh or []) if c.get("src") == "TomTom" and c.get("full") and not c.get("planned")
                and (c.get("road") or "").upper() not in nh_closed_roads]
    suppressed_sources = [h for h in removed if h.get("src") == "NH" and h.get("full")] + removed_signs
    if filter_now is not None:
        tt_fulls = [c for c in tt_fulls if not any(
            closure_filter.related(h, r, _tt_junctions(c))
            for h in suppressed_sources for r in _roads_of(c))]
    tt_out = []
    for c in tt_fulls:
        lat, lon = c.get("lat"), c.get("lon")
        url = (
            "https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
            if (lat is not None and lon is not None)
            else TE_URL
        )
        def _j(x):
            m = re.search(r"\b(J\w+)\b", x or "")
            return m.group(1) if m else (x or "").strip()
        a, b = _j(c.get("from")), _j(c.get("to"))
        head = "%s %s–%s closed" % (c.get("road") or "", a, b) if a and b else "%s closed" % (c.get("road") or "")
        ev = [e for e in (c.get("events") or []) if e.lower() not in ("closed", "road closed")]
        reason = ev[0].lower() if ev else ""
        tt_out.append({
            "source": "TomTom",
            "label": "ROAD CLOSED",
            "severity": "red",
            "text": _clean(("%s – %s" % (head, reason)) if reason else head, 140),
            "time": c.get("start"),
            "url": url,
            "expires": c.get("end"),
        })
    n_unpl = sum(1 for c in fulls if not c.get("planned"))
    out[n_unpl:n_unpl] = sig_items + tt_out

    # 30 Dec 2026 (Andrew): active tunnel closures follow full closures and go on the red closure banner.
    import sign_tunnels
    tunnel_out = []
    tunnel_seen = set()
    for c in nh or []:
        label = c.get("tunnel")
        if not label:
            continue
        check_now = filter_now or __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        if not sign_tunnels.sl.active(c, check_now):
            continue
        # Full road closures already appear above; still ensure any full tunnel closure is represented.
        if c.get("full"):
            if c.get("src") == "NH" and not c.get("sign_tunnel_full"):
                if not c.get("planned"):
                    continue
                # An active planned tunnel closure classified as full still belongs on the red banner.
                original = _format_nh_closure(c)
                out[:] = [x for x in out if not (x.get("label") == "NH PLANNED" and x.get("text") == original)]
            if c.get("src") == "TomTom" and c in tt_fulls:
                continue
        shown = c.get("tunnel_display") or sign_tunnels.display(c, label)
        if c.get("from_signs"):
            shown += " (from signs)"
        key = (str(c.get("road") or ""), shown)
        if key in tunnel_seen:
            continue
        tunnel_seen.add(key)
        lat, lon = c.get("lat"), c.get("lon")
        tunnel_out.append({
            "source": "TomTom" if c.get("src") == "TomTom" else "NH",
            "label": "TUNNEL CLOSED",
            "severity": "red",
            "text": _clean(shown, 180),
            "time": c.get("start") or c.get("upd"),
            "url": ("https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
                    if (lat is not None and lon is not None) else TE_URL),
            "expires": c.get("end"),
            "tunnel": True,
        })
    tunnel_at = n_unpl + len(sig_items) + len(tt_out)
    out[tunnel_at:tunnel_at] = tunnel_out

    # Full closures should not also produce duplicate tunnel entries; tunnel lane closures are emitted above.
    tunnel_handled = set()
    for c in nh or []:
        if c.get("tunnel") and not c.get("full"):
            tunnel_handled.add(id(c))
    unplanned_lanes = [c for c in unplanned_lanes if id(c) not in tunnel_handled]
    sign_slips = [c for c in sign_slips if id(c) not in tunnel_handled]
    for c in sign_slips:
        lat, lon = c.get("lat"), c.get("lon")
        loc = (c.get("location") or "").split(";")[0].strip()
        loc = re.sub(r"\s+(?:within|at)\s+", " ", loc) or (c.get("road") or "")
        text = loc + " slip road closed (from signs)"
        if c.get("sign_text"):
            text += " – sign: " + c["sign_text"]
        out.append({
            "source": "NH",
            "label": "NH SLIP ROAD",
            "severity": "amber",
            "text": _clean(text, 140),
            "time": c.get("start") or c.get("upd"),
            "url": ("https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
                    if (lat is not None and lon is not None) else TE_URL),
            "expires": c.get("end"),
        })
    for c in unplanned_lanes:
        lat, lon = c.get("lat"), c.get("lon")
        url = (
            "https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
            if (lat is not None and lon is not None)
            else TE_URL
        )
        out.append({
            "source": "NH",
            "label": "NH LANE",
            "severity": "amber",
            "text": _format_nh_lane(c),
            "time": c.get("start") or c.get("upd"),
            "url": url,
            "expires": c.get("end"),
        })
    return out


def _fetch_met(now, old_cache):
    """Met Office South East weather warnings RSS with 10-min cache and drop-on-expiry."""
    if isinstance(old_cache, dict) and _age_min(old_cache.get("checked", ""), now) < TICKER_CACHE_MIN:
        raw_items = old_cache.get("items") or []
        cache = old_cache
    else:
        try:
            root = ET.fromstring(_http_get(MET_RSS_URL, timeout=12))
            raw_items = []
            for it in root.iter("item"):
                title = _clean(it.findtext("title"), 160)
                desc = _clean(it.findtext("description"), 400)
                link = (it.findtext("link") or "").strip() or MET_FALLBACK_URL
                pub = _parse_rfc2822(it.findtext("pubDate"))
                exp = _parse_met_expiry(desc, now)
                m = re.match(r"\s*(Yellow|Amber|Red)\b", title, re.I)
                level = m.group(1).lower() if m else "yellow"
                # Format nicely: e.g. "Yellow warning of wind affecting London & South East England" -> "Yellow warning: Wind (South East)"
                tm = re.search(r"warning\s+of\s+([a-z,\s&]+?)(?:\s+affecting|$)", title, re.I)
                wtype = tm.group(1).strip().capitalize() if tm else title
                text = "%s weather warning: %s" % (level.capitalize(), wtype) if tm else title
                raw_items.append({
                    "source": "MET",
                    "label": "MET " + level.upper(),
                    "severity": level,
                    "text": _clean(text, 140),
                    "time": _iso(pub) if pub else _iso(now),
                    "url": link,
                    "expires": _iso(exp) if exp else None,
                })
            raw_items.sort(key=lambda x: -LEVEL_RANK.get(x["severity"], 0))
            cache = {"checked": _iso(now), "items": raw_items, "error": None}
        except BaseException as ex:
            err = "met_rss: " + (str(ex)[:60] or type(ex).__name__)
            # Fail soft: do not serve stale warnings if cache is expired
            return [], {"checked": _iso(now), "items": [], "error": err}, [err]

    # Always enforce drop-on-expiry against current time
    active = []
    for it in raw_items:
        exp_s = it.get("expires")
        if exp_s:
            try:
                if dt.datetime.fromisoformat(exp_s) < now:
                    continue
            except Exception:
                pass
        active.append(it)
    errs = [cache["error"]] if cache.get("error") else []
    return active, cache, errs


def _eurotunnel_items(et):
    """Show LeShuttle/Eurotunnel only when not running normally (delays or closed)."""
    if not isinstance(et, dict):
        return []
    state = et.get("state")
    if state not in ("delays", "closed"):
        return []
    status = (et.get("status") or ("Service Closed" if state == "closed" else "Service Delayed")).strip()
    summary = (et.get("summary") or "").strip()
    # Keep the concise operational bullets (check-in / border / departures) without mid-word cutoffs
    parts = [p.strip() for p in summary.split("·") if p.strip()]
    # Drop duplicate leading status and any trailing truncated long paragraph
    kept = []
    for p in parts:
        if p.lower() == status.lower():
            continue
        p = re.sub(r",\s*please\b.*$", "", p, flags=re.I).strip()
        p = re.sub(r"\bapproximately\b", "~", p, flags=re.I)
        if len(p) > 85:
            continue
        kept.append(p)
        if len(kept) >= 3:
            break
    detail = " · ".join(kept)
    text = ("Eurotunnel (LeShuttle): %s – %s" % (status, detail)) if detail else ("Eurotunnel (LeShuttle): %s" % status)
    return [{
        "source": "EUROTUNNEL",
        "label": "EUROTUNNEL",
        "severity": "red" if state == "closed" else "amber",
        "text": _clean(text, 150),
        "time": et.get("checked"),
        "url": et.get("url") or ESHUTTLE_URL,
        "expires": None,
    }]


def _airport_items(airports):
    """Show Gatwick / Heathrow / Southampton only when preshift airport card flags delays or closed."""
    if not isinstance(airports, dict):
        return []
    checked_fallback = airports.get("checked")
    out = []
    for a in (airports.get("items") or []):
        if not isinstance(a, dict):
            continue
        state = a.get("state")
        if state not in ("delays", "closed"):
            continue
        name = (a.get("name") or a.get("code") or "Airport").strip()
        summary = (a.get("summary") or ("Closed / major disruption" if state == "closed" else "Delays")).strip()
        out.append({
            "source": "AIRPORT",
            "label": name.upper(),
            "severity": "red" if state == "closed" else "amber",
            "text": _clean("%s: %s" % (name, summary), 140),
            "time": a.get("checked") or checked_fallback,
            "url": a.get("url") or "",
            "expires": None,
        })
    out.sort(key=lambda x: 0 if x["severity"] == "red" else 1)
    return out


def _bbc_matches(title, desc):
    if BBC_EXCLUDE_RX.search(title):
        return False
    blob = title + " " + desc
    if BBC_DIRECT_RX.search(blob):
        return True
    if BBC_ROAD_RX.search(blob) and BBC_DISRUPTION_RX.search(blob):
        return True
    return False


def _canonical_url(u):
    u = (u or "").strip()
    return u.split("?", 1)[0].split("#", 1)[0].rstrip("/")


def _fetch_bbc(now, old_cache):
    """BBC News South East county RSS feeds: <6 h old, travel-filtered, deduped, 10-min cache."""
    if isinstance(old_cache, dict) and _age_min(old_cache.get("checked", ""), now) < TICKER_CACHE_MIN:
        raw_items = old_cache.get("items") or []
        cache = old_cache
        errs = list(old_cache.get("errors") or [])
    else:
        raw_items, errs = [], []
        seen_urls, seen_titles = set(), set()
        cutoff = now - dt.timedelta(hours=BBC_MAX_AGE_H)
        for county, url in BBC_FEEDS:
            try:
                root = ET.fromstring(_http_get(url, timeout=12))
                for it in root.iter("item"):
                    title = _clean(it.findtext("title"), 140)
                    desc = _clean(it.findtext("description"), 260)
                    link = (it.findtext("link") or "").strip()
                    pub = _parse_rfc2822(it.findtext("pubDate"))
                    if not title or not link or not pub:
                        continue
                    if pub < cutoff or pub > now + dt.timedelta(minutes=15):
                        continue
                    if not _bbc_matches(title, desc):
                        continue
                    cu = _canonical_url(link)
                    nt = re.sub(r"\W+", "", title.lower())
                    if cu in seen_urls or nt in seen_titles:
                        continue
                    seen_urls.add(cu)
                    seen_titles.add(nt)
                    raw_items.append({
                        "source": "BBC",
                        "label": "BBC",
                        "severity": "info",
                        "text": title,
                        "time": _iso(pub),
                        "url": link,
                        "expires": _iso(pub + dt.timedelta(hours=BBC_MAX_AGE_H)),
                    })
            except BaseException as ex:
                errs.append("bbc_%s: %s" % (county, (str(ex)[:50] or type(ex).__name__)))
        raw_items.sort(key=lambda x: x.get("time") or "", reverse=True)
        raw_items = raw_items[:BBC_MAX_ITEMS]
        cache = {"checked": _iso(now), "items": raw_items, "errors": errs}

    # Always re-enforce <6 h cutoff on every run (even cache hit)
    cutoff = now - dt.timedelta(hours=BBC_MAX_AGE_H)
    fresh = []
    for it in raw_items:
        try:
            pub = dt.datetime.fromisoformat(it["time"])
            if pub >= cutoff:
                fresh.append(it)
        except Exception:
            continue
    return fresh[:BBC_MAX_ITEMS], cache, errs


# ---------------------------------------------------------------------------
# 25 Dec 2026: National Rail severe / major disruption (South East operators + network-wide)
# ---------------------------------------------------------------------------
NR_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
NR_UPDATES_URL = "https://nreservices.nationalrail.co.uk/travel-updates"   # fuller list the /disruptions/ page loads
NR_ALERTS_URL = "https://www.nationalrail.co.uk/nreapi/incidents/alerts/"   # severe disruption banner alerts
NR_PAGE_URL = "https://www.nationalrail.co.uk/status-and-disruptions/"
NR_SITE = "https://www.nationalrail.co.uk"
NR_FALLBACK_URL = NR_SITE + "/disruptions/"
NR_SE_NAMES = {"southeastern", "southern", "thameslink", "gatwick express", "south western railway"}
NR_SE_CODES = {"SE", "SN", "TL", "GX", "SW"}
NR_NETWORK_NAMES = {"national rail"}
NR_NETWORK_CODES = {"ZN"}
NR_MAX_ITEMS = 8
NR_STALE_KEEP_MIN = 60  # if every National Rail source fails, keep the last good items this long


def _nr_get_json(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": NR_BROWSER_UA,
        "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(3_000_000).decode("utf-8", "replace"))


def _nr_london_date(stamp):
    try:
        from zoneinfo import ZoneInfo
        t = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        return t.astimezone(ZoneInfo("Europe/London")).strftime("%Y%m%d")
    except Exception:
        return ""


def _nr_norm_ops(ops):
    names, codes = set(), set()
    for o in ops or []:
        if isinstance(o, dict):
            names.add(str(o.get("name") or "").strip().lower())
            codes.add(str(o.get("code") or "").strip().upper())
        else:
            names.add(str(o or "").strip().lower())
    return names, codes


def _nr_relevant(ops):
    names, codes = _nr_norm_ops(ops)
    return bool(names & NR_SE_NAMES or codes & NR_SE_CODES or names & NR_NETWORK_NAMES or codes & NR_NETWORK_CODES)


def _nr_prio(p):
    try:
        return int(str(p).strip())
    except Exception:
        return None


def _nr_item(summary, url, when, expires=None):
    if url and url.startswith("/"):
        url = NR_SITE + url
    return {
        "source": "NATIONAL RAIL",
        "label": "RAIL",
        "severity": "amber",
        "text": _clean(summary, 220),
        "url": url or NR_FALLBACK_URL,
        "time": when or None,
        "expires": expires,
    }


def _nr_from_updates(results):
    """Fuller travel-updates list: unplanned incidents that are severe (0) or major (1)."""
    out = []
    for x in results or []:
        if not isinstance(x, dict) or x.get("type") != "UnplannedIncident":
            continue
        if x.get("cleared"):
            continue
        pr = _nr_prio(x.get("priority"))
        if pr is None or pr > 1:
            continue
        if not _nr_relevant(x.get("operatorsAffected")):
            continue
        summary = x.get("summary") or x.get("name")
        if not summary:
            continue
        slug, created = x.get("slug"), x.get("createdDate")
        day = _nr_london_date(created) if created else ""
        url = "/disruptions/%s-%s/" % (slug, day) if slug and day else NR_FALLBACK_URL
        out.append((str(x.get("id") or ""), _nr_item(summary, url, x.get("lastUpdatedAt"))))
    return out


def _nr_from_alerts(alerts):
    """Severe disruption banner alerts (priority 0/1 by definition)."""
    out = []
    for a in alerts or []:
        if not isinstance(a, dict):
            continue
        pr = _nr_prio(a.get("priority"))
        if pr is not None and pr > 1:
            continue
        if not _nr_relevant(a.get("affectedTocs")):
            continue
        summary = a.get("summary") or a.get("name")
        if not summary:
            continue
        out.append((str(a.get("id") or ""), _nr_item(summary, a.get("url"), a.get("lastUpdated"))))
    return out


def _nr_page_alerts():
    req = urllib.request.Request(NR_PAGE_URL, headers={"User-Agent": NR_BROWSER_UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=15) as r:
        html = r.read(4_000_000).decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("no __NEXT_DATA__")
    d = json.loads(m.group(1))
    return d["props"]["pageProps"]["layoutData"]["alerts"]["queries"][0]["state"]["data"]


def _fetch_national_rail(now, old_cache):
    """National Rail severe/major disruption for SE operators or network-wide. 10-min cache, never raises."""
    if isinstance(old_cache, dict) and _age_min(old_cache.get("checked", ""), now) < TICKER_CACHE_MIN:
        cached = list(old_cache.get("items") or [])
        sel = _nr_select_works(old_cache.get("works"), cached, now)
        return cached + [w["item"] for w in sel], old_cache, []
    errs = []
    found = []
    ok = False
    updates_ok = False
    planned = []
    try:
        d = _nr_get_json(NR_UPDATES_URL)
        results = d.get("results") if isinstance(d, dict) else None
        found += _nr_from_updates(results)
        planned = [x for x in (results or []) if isinstance(x, dict) and x.get("type") == "PlannedIncident"]
        ok = True
        updates_ok = True
    except BaseException as ex:
        errs.append("nr_updates: %s" % (str(ex)[:50] or type(ex).__name__))
    alerts = None
    try:
        alerts = _nr_get_json(NR_ALERTS_URL)
        if not isinstance(alerts, list):
            raise ValueError("unexpected alerts format")
    except BaseException as ex:
        errs.append("nr_alerts: %s" % (str(ex)[:50] or type(ex).__name__))
        try:
            alerts = _nr_page_alerts()
        except BaseException as ex2:
            errs.append("nr_page: %s" % (str(ex2)[:50] or type(ex2).__name__))
            alerts = None
    if alerts is not None:
        ok = True
        found += _nr_from_alerts(alerts)

    if not ok:
        # Every source failed: keep the last good rail items for a while, otherwise show none.
        if isinstance(old_cache, dict) and _age_min(old_cache.get("ok_at", ""), now) < NR_STALE_KEEP_MIN:
            cached = list(old_cache.get("items") or [])
            sel = _nr_select_works(old_cache.get("works"), cached, now)
            return cached + [w["item"] for w in sel], old_cache, errs
        return [], old_cache if isinstance(old_cache, dict) else {}, errs

    items, seen_ids, seen_txt = [], set(), set()
    for iid, it in found:
        key = re.sub(r"\W+", "", (it["text"] or "").lower())
        ukey = _canonical_url(it["url"])
        if (iid and iid in seen_ids) or key in seen_txt or ukey in seen_ids:
            continue
        if iid:
            seen_ids.add(iid)
        seen_ids.add(ukey)
        seen_txt.add(key)
        items.append(it)
    items.sort(key=lambda x: x.get("time") or "", reverse=True)
    items = items[:NR_MAX_ITEMS]

    # Planned engineering works: only from the travel-updates list; keep the last set if that list failed.
    if updates_ok:
        priorities = {}
        if any(_nr_se_only(x.get("operatorsAffected")) for x in planned):
            try:
                priorities = _nr_works_priorities()
            except BaseException as ex:
                errs.append("nr_works_priority: %s" % (str(ex)[:40] or type(ex).__name__))
        works = _nr_planned_works(planned, priorities, now)
    else:
        works = list(old_cache.get("works") or []) if isinstance(old_cache, dict) else []
    cache = {"checked": _iso(now), "ok_at": _iso(now), "items": items, "works": works, "errors": []}
    sel = _nr_select_works(works, items, now)
    return items + [w["item"] for w in sel], cache, errs


# 25 Dec 2026: significant South East planned engineering works ("RAIL WORKS")
NR_WORKS_PAGE_URL = NR_SITE + "/engineering-works/"   # same planned works, but carries the priority field
NR_WORKS_MAX = 4
NR_WORKS_LOOKAHEAD_H = 12
NR_WORKS_SIG_RX = re.compile(
    r"bus(?:es)?\s+replac\w*\s+(?:the\s+)?trains?|trains?\s+(?:are\s+|will\s+be\s+)?replaced\s+by\s+bus|"
    r"replacement\s+bus|rail\s+replacement|bustitution|"
    r"line\s+(?:is\s+|will\s+be\s+)?closed|lines\s+(?:are\s+|will\s+be\s+)?closed|clos(?:ed|ure\s+of)\s+(?:the\s+)?line|"
    r"line\s+closure|railway\s+(?:is\s+|will\s+be\s+)?closed|"
    r"no\s+trains?\b|no\s+(?:train\s+)?services?\s+(?:between|from|to|through|at|via)|"
    r"all\s+lines\s+(?:are\s+)?closed|route\s+(?:is\s+|will\s+be\s+)?closed",
    re.I)
NR_WORKS_MINOR_RX = re.compile(
    r"reduced\s+(?:train\s+)?service|fewer\s+trains|ticket\s+office|\blifts?\b|escalators?|"
    r"station\s+(?:entrance|building|concourse)|car\s+park|waiting\s+room|toilets?",
    re.I)


def _nr_parse_dt(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        return t.astimezone(UTC)
    except Exception:
        return None


def _nr_se_only(ops):
    names, codes = _nr_norm_ops(ops)
    return bool(names & NR_SE_NAMES or codes & NR_SE_CODES)


def _nr_works_priorities():
    """Priority of planned works from the engineering-works page, keyed by id and slug. {} on failure."""
    req = urllib.request.Request(NR_WORKS_PAGE_URL, headers={"User-Agent": NR_BROWSER_UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=15) as r:
        html = r.read(4_000_000).decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("no __NEXT_DATA__")
    d = json.loads(m.group(1))
    out = {}
    for w in (d["props"]["pageProps"].get("data") or {}).get("engineeringWorks") or []:
        pr = _nr_prio(w.get("priority"))
        if pr is None:
            continue
        wid = str(((w.get("sys") or {}).get("id")) or w.get("id") or "")
        if wid:
            out[wid] = pr
        if w.get("slug"):
            out["slug:" + str(w["slug"])] = pr
    return out


def _nr_works_rank(pr, text):
    if pr == 0:
        return 0
    if pr == 1:
        return 1
    if re.search(r"line\s+(?:is\s+|will\s+be\s+)?closed|lines\s+(?:are\s+|will\s+be\s+)?closed|line\s+closure|clos(?:ed|ure\s+of)\s+(?:the\s+)?line|railway\s+(?:is\s+|will\s+be\s+)?closed|all\s+lines|route\s+(?:is\s+|will\s+be\s+)?closed", text, re.I):
        return 2
    if re.search(r"no\s+trains?\b|no\s+(?:train\s+)?services?", text, re.I):
        return 3
    return 4  # buses replace trains


def _nr_planned_works(results, priorities, now):
    """Significant SE planned works in effect now or starting within 12 h. Returns sortable tuples."""
    out = []
    horizon = now + dt.timedelta(hours=NR_WORKS_LOOKAHEAD_H)
    for x in results or []:
        if not isinstance(x, dict) or x.get("type") != "PlannedIncident":
            continue
        if not _nr_se_only(x.get("operatorsAffected")):
            continue
        start = _nr_parse_dt(x.get("startDateTime"))
        end = _nr_parse_dt(x.get("endDateTime"))
        if start is None or start > horizon:
            continue
        if end is not None and end < now:
            continue
        text = "%s %s" % (x.get("name") or "", x.get("summary") or "")
        wid = str(x.get("id") or "")
        pr = _nr_prio(x.get("priority"))
        if pr is None:
            pr = priorities.get(wid, priorities.get("slug:" + str(x.get("slug") or "")))
        significant = pr is not None and pr <= 1
        if not significant:
            if not NR_WORKS_SIG_RX.search(text):
                continue
            # Minor wording only (e.g. lifts, ticket office, reduced service) without a real closure phrase
            if NR_WORKS_MINOR_RX.search(text) and not re.search(
                    r"bus(?:es)?\s+replac|replacement\s+bus|line\s+(?:is\s+|will\s+be\s+)?closed|line\s+closure|no\s+trains?\b", text, re.I):
                continue
        summary = x.get("summary") or x.get("name")
        if not summary:
            continue
        slug = x.get("slug")
        day = _nr_london_date(x.get("startDateTime"))
        url = "/engineering-works/%s-%s/" % (slug, day) if slug and day else NR_SITE + "/engineering-works/"
        it = _nr_item(summary, url, x.get("lastUpdatedAt"), _iso(end) if end else None)
        it["label"] = "RAIL WORKS"
        out.append({"id": wid, "item": it, "rank": _nr_works_rank(pr, text),
                    "active": start <= now, "start": _iso(start), "end": _iso(end) if end else None})
    return out


def _nr_select_works(works, unplanned, now):
    """Re-check the time window, dedupe against unplanned rail items, sort most significant first, cap."""
    horizon = now + dt.timedelta(hours=NR_WORKS_LOOKAHEAD_H)
    up_ids = set()
    up_txt = [re.sub(r"\W+", "", (u.get("text") or "").lower()) for u in unplanned or []]
    up_urls = {_canonical_url(u.get("url")) for u in unplanned or []}
    keep = []
    for w in works or []:
        start, end = _nr_parse_dt(w.get("start")), _nr_parse_dt(w.get("end"))
        if start is None or start > horizon or (end is not None and end < now):
            continue
        it = w["item"]
        key = re.sub(r"\W+", "", (it.get("text") or "").lower())
        if key in up_txt or _canonical_url(it.get("url")) in up_urls or (w.get("id") and w["id"] in up_ids):
            continue
        if any(key and k and (key in k or k in key) and min(len(k), len(key)) > 25 for k in up_txt):
            continue
        keep.append(w)
    keep.sort(key=lambda w: (w["rank"], 0 if w.get("active") else 1, w.get("start") or ""))
    out, seen = [], set()
    for w in keep:
        key = re.sub(r"\W+", "", (w["item"].get("text") or "").lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
    return out[:NR_WORKS_MAX]


def build_ticker(now, old_ticker, nh, eurotunnel, airports=None, signs=None, filter_closures=False):
    old_ticker = old_ticker if isinstance(old_ticker, dict) else {}
    met_list, met_cache, met_errs = _fetch_met(now, old_ticker.get("met_cache"))
    et_list = _eurotunnel_items(eurotunnel)
    ap_list = _airport_items(airports)
    bbc_list, bbc_cache, bbc_errs = _fetch_bbc(now, old_ticker.get("bbc_cache"))
    try:
        rail_list, rail_cache, rail_errs = _fetch_national_rail(now, old_ticker.get("rail_cache"))
    except BaseException as ex:
        rail_list, rail_cache, rail_errs = [], old_ticker.get("rail_cache"), ["nr: %s" % (str(ex)[:50] or type(ex).__name__)]

    nh_list = _nh_items(nh, signs, bbc_list, filter_now=now if filter_closures else None)
    # Drop BBC headlines that repeat a National Rail disruption already shown
    rail_keys = [re.sub(r"\W+", "", (x.get("text") or "").lower()) for x in rail_list]
    if rail_keys:
        bbc_list = [b for b in bbc_list if not any(k and (k in re.sub(r"\W+", "", (b.get("text") or "").lower())) for k in rail_keys)]
    items = nh_list + met_list + et_list + ap_list + rail_list + bbc_list
    counts = {
        "nh": len(nh_list),
        "met": len(met_list),
        "eurotunnel": len(et_list),
        "airports": len(ap_list),
        "bbc": len(bbc_list),
        "rail": len(rail_list),
    }
    errors = met_errs + bbc_errs + rail_errs
    return {
        "items": items,
        "counts": counts,
        "met_cache": met_cache,
        "bbc_cache": bbc_cache,
        "rail_cache": rail_cache,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# 24 Dec 2026: closures shown on National Highways' own VMS legends (e.g. "M3 CLOSED J12-J11")
# are the authoritative closure extent for that road, below NH DATEX closures but above TomTom.
# ---------------------------------------------------------------------------
_SE_ROADS = {
    "M25", "M2", "M20", "M23", "M26", "M27", "M271", "M3",
    "A2", "A20", "A21", "A23", "A27", "A3", "A3(M)", "A303", "A31", "A34",
    "A404", "A404(M)", "A308(M)", "A249", "A282", "A2070", "A259",
}
_RD = r"(M\s?\d{1,3}|A\s?\d{1,4}(?:\s?\(M\))?|A\d{1,3}\s?M)"
_JP = r"(?:JCT\.?|JN|J)?\s?(\d{1,2}\s?[A-Z]?)"
_SEP = r"\s*(?:-|\u2013|\u2014|TO|AND|/|&)\s*"
_JX = r"J(?:CT\.?|N)?\s?\d{1,2}\s?[A-Z]?"
# "M3 CLOSED J12-J11", "M3 CLOSED BETWEEN J12 AND J11", "M3 CLOSED FROM J12 TO J11"
_SIG_A = re.compile(r"\b" + _RD + r"\s+(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+|CARRIAGEWAY\s+)?(?:IS\s+)?CLOSED\s+(?:(?:BETWEEN|FROM|AT)\s+)?" + _JP + _SEP + _JP + r"\b", re.I)
# "M3 J12-J11 CLOSED", "M3 J12 TO J11 CLOSED"
_SIG_B = re.compile(r"\b" + _RD + r"\s+(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+)?" + _JP + _SEP + _JP + r"\s+(?:IS\s+)?CLOSED\b", re.I)
# "M3 CLOSED" with no junctions (extent unknown)
_SIG_C = re.compile(r"\b" + _RD + r"\s+(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+)?(?:IS\s+)?CLOSED\b(?!\s+(?:LANES?|SLIP|EXIT|ENTRY))", re.I)
_NOT_FULL = re.compile(r"\b(?:LANES?\s+CLOSURE|LANES?\s+CLOSED|\d\s+LANES?|SLIP\s+ROAD|HARD\s+SHOULDER|REOPEN|WILL\s+(?:BE\s+)?CLOSED?|TO\s+BE\s+CLOSED|CLOSED\s+(?:TONIGHT|OVERNIGHT|FROM\s+\d|\d{1,2}\s*(?:AM|PM))|PLANNED)\b", re.I)
_DIR_RX = re.compile(r"\b(northbound|southbound|eastbound|westbound|clockwise|anti-?clockwise)\b", re.I)


def _norm_road(r):
    r = re.sub(r"\s+", "", (r or "").upper())
    m = re.match(r"^A(\d{1,3})M$", r)
    if m:
        r = "A%s(M)" % m.group(1)
    return r


def _norm_j(j):
    return "J" + re.sub(r"\s+", "", (j or "").upper())


def _jnum(j):
    m = re.match(r"^J?(\d+)", j or "")
    return int(m.group(1)) if m else None


def _legend_text(lines):
    return re.sub(r"\s+", " ", " ".join(l for l in (lines or []) if l)).strip().upper()


def parse_sign_closure(lines):
    """Return (road, from_j, to_j) if a VMS legend shows a full road closure, else None."""
    t = _legend_text(lines)
    if "CLOS" not in t:
        return None
    for rx in (_SIG_A, _SIG_B):
        for m in rx.finditer(t):
            road = _norm_road(m.group(1))
            if road not in _SE_ROADS:
                continue
            seg = t[max(0, m.start() - 12):m.end() + 12]
            if _NOT_FULL.search(seg):
                continue
            return road, _norm_j(m.group(2)), _norm_j(m.group(3))
    for m in _SIG_C.finditer(t):
        road = _norm_road(m.group(1))
        if road not in _SE_ROADS:
            continue
        seg = t[max(0, m.start() - 12):m.end() + 30]
        if _NOT_FULL.search(seg):
            continue
        # "A249 CLOSED AFTER A2" style: no junction extent, but a road closure all the same
        if re.search(_JX + r"\s*(?:-|\u2013|TO)\s*" + _JX, t[m.end():m.end() + 20]):
            continue
        return None  # no junction extent: not used as an authoritative closure
    return None


_GAZ = None


def _junction_mid(road, a, b):
    """Midpoint of two junctions (or one) from markerposts/data/gazetteer.json, or None."""
    global _GAZ
    if _GAZ is None:
        try:
            gp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "markerposts", "data", "gazetteer.json")
            _GAZ = {x[0].upper(): (x[3], x[4]) for x in json.load(open(gp))["g"] if x[1] == "junction"}
        except Exception:
            _GAZ = {}
    pts = [_GAZ.get(("%s %s" % (road, j)).upper()) for j in (a, b) if j]
    pts = [p for p in pts if p]
    if not pts:
        return None
    return (round(sum(p[0] for p in pts) / len(pts), 5), round(sum(p[1] for p in pts) / len(pts), 5))


def sign_closures(signs, filter_closures=False):
    """Deduplicated closures from NH VMS legends: [{road, from, to, direction, signs, lat, lon, set_at, legend}]."""
    groups = {}
    if filter_closures:
        signs = closure_filter.sign_input(signs)
        closure_filter.mark_scope("SE")
    for s in signs or []:
        p = parse_sign_closure(s.get("lines"))
        if not p:
            continue
        road, a, b = p
        key = (road, frozenset((a, b)))
        g = groups.setdefault(key, {"road": road, "orders": {}, "dirs": {}, "n": 0, "on_road": [], "set_at": None, "legend": _legend_text(s.get("lines"))})
        g["n"] += 1
        if a or b:
            g["orders"][(a, b)] = g["orders"].get((a, b), 0) + 1
        if _norm_road(s.get("road")) == road:
            dm = _DIR_RX.search(s.get("location") or "") or _DIR_RX.search(s.get("direction") or "")
            if dm:
                d = dm.group(1).lower().replace("anticlockwise", "anti-clockwise")
                g["dirs"][d] = g["dirs"].get(d, 0) + 1
            if s.get("lat") is not None:
                g["on_road"].append(s)
        if filter_closures:
            g["set_at"] = closure_filter.earliest(g["set_at"], s.get("set_at"))
        elif s.get("set_at") and (g["set_at"] is None or s["set_at"] < g["set_at"]):
            g["set_at"] = s["set_at"]
    out = []
    for g in groups.values():
        a = b = ""
        if g["orders"]:
            (a, b), _ = sorted(g["orders"].items(), key=lambda kv: -kv[1])[0]
        direction = ""
        if g["dirs"]:
            direction = sorted(g["dirs"].items(), key=lambda kv: -kv[1])[0][0]
        lat = lon = None
        # map point: an on-road sign inside the closed stretch if possible, else (28 Dec 2026, Andrew: M20 J10-J10A was
        # pinned at J13, so the nearest CCTV was wrong) the midpoint of the two junctions from the marker post gazetteer,
        # else the first on-road sign
        inside = None
        na, nb = _jnum(a), _jnum(b)
        if na is not None and nb is not None:
            lo, hi = min(na, nb), max(na, nb)
            for s in g["on_road"]:
                js = [int(x) for x in re.findall(r"\bJ(\d+)", s.get("location") or "")]
                if js and lo <= min(js) and max(js) <= hi:
                    inside = s
                    break
        mid = _junction_mid(g["road"], a, b)
        if inside is not None:
            lat, lon = inside.get("lat"), inside.get("lon")
        elif mid:
            lat, lon = mid
        elif g["on_road"]:
            lat, lon = g["on_road"][0].get("lat"), g["on_road"][0].get("lon")
        set_at = g["set_at"]
        if filter_closures:
            legacy = "signclosure/%s-%s-%s" % (g["road"], a, b)
            set_at = closure_filter.group_time("SE", g["road"], "full", a, b, set_at, legacy)
        out.append({"road": g["road"], "from": a, "to": b, "direction": direction, "signs": g["n"],
                    "lat": lat, "lon": lon, "set_at": set_at, "legend": g["legend"]})
    out.sort(key=lambda c: (c["road"], c["from"]))
    return out


def _roads_of(c):
    return {r.strip().upper() for r in str(c.get("road") or "").split(",") if r.strip()}


def _tt_junctions(c):
    js = []
    for k in ("from", "to"):
        m = re.search(r"\bJ(\d+\s?[A-Z]?)\b", c.get(k) or "")
        js.append(_norm_j(m.group(1)) if m else "")
    return js


def _cause_for(c, lanes, bbc_items):
    """Cause for an NH-signs closure: TomTom only if its extent agrees, else a BBC headline about the same road."""
    road = c["road"]
    pair = {c["from"], c["to"]} - {""}
    for t in lanes or []:
        if t.get("src") != "TomTom" or not t.get("full") or road not in _roads_of(t):
            continue
        tj = set(_tt_junctions(t)) - {""}
        if pair and tj == pair:
            ev = [e for e in (t.get("events") or []) if e.lower() not in ("closed", "road closed")]
            if ev:
                return ev[0].lower()
    for it in bbc_items or []:
        title = it.get("text") or ""
        if not re.search(r"\b" + re.escape(road) + r"\b", title, re.I):
            continue
        m = re.search(r"\bclosed\b.*?\b(?:after|due to|following)\s+(.+)$", title, re.I)
        if m:
            return m.group(1).strip().rstrip(".")
    return ""


def _sign_closure_item(c, lanes, bbc_items):
    road, a, b = c["road"], c["from"], c["to"]
    if a and b:
        head = "%s %s\u2013%s closed" % (road, a, b)
    elif a or b:
        head = "%s %s closed" % (road, a or b)
    else:
        head = "%s closed" % road
    if c.get("direction"):
        head += " " + c["direction"]
    head += " (NH signs)"
    cause = _cause_for(c, lanes, bbc_items)
    text = ("%s \u2013 %s" % (head, cause)) if cause else head
    lat, lon = c.get("lat"), c.get("lon")
    url = ("https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (lat, lon)
           if (lat is not None and lon is not None) else TE_URL)
    return {"source": "NH signs", "label": "ROAD CLOSED", "severity": "red", "text": _clean(text, 140),
            "time": c.get("set_at"), "url": url, "expires": None}


def live_closures(lanes, signs, filter_now=None):
    """Authoritative list of unplanned full closures: NH DATEX, then NH sign legends, then TomTom for roads NH doesn't show closed."""
    out = []
    nh_roads = set()
    removed = [c for c in (lanes or []) if filter_now is not None and closure_filter.hidden(c, filter_now)]
    if filter_now is not None:
        lanes = [c for c in (lanes or []) if not closure_filter.hidden(c, filter_now)]
    for c in lanes or []:
        if c.get("src") == "NH" and c.get("full") and not c.get("planned"):
            loc = (c.get("location") or "").split(";")[0]
            js = re.findall(r"\bJ\d+\s?[A-Z]?\b", loc)
            out.append({"road": c.get("road") or "", "from": _norm_j(js[0][1:]) if js else "", "to": _norm_j(js[-1][1:]) if len(js) > 1 else "",
                        "direction": c.get("direction") or "", "source": "NH", "location": c.get("location") or "",
                        "lat": c.get("lat"), "lon": c.get("lon"), "start": c.get("start")})
            nh_roads |= _roads_of(c)
    sig = sign_closures(signs, filter_closures=filter_now is not None)
    sig_roads = set()
    removed_signs = []
    for c in sig:
        sig_roads.add(c["road"])
        if c["road"] in nh_roads:
            continue
        if filter_now is not None:
            duplicate = any(closure_filter.related(h, c["road"], (c["from"], c["to"]), c["legend"])
                            for h in removed if h.get("src") == "NH" and h.get("full"))
            if duplicate or closure_filter.old(c.get("set_at"), filter_now):
                removed_signs.append({"road": c["road"], "location": c["legend"], "from": c["from"], "to": c["to"]})
                continue
        out.append({"road": c["road"], "from": c["from"], "to": c["to"], "direction": c["direction"], "source": "NH signs",
                    "location": c["legend"], "lat": c["lat"], "lon": c["lon"], "start": c["set_at"], "signs": c["signs"]})
    for c in lanes or []:
        if c.get("src") == "TomTom" and c.get("full") and not c.get("planned"):
            rs = _roads_of(c)
            if rs & (nh_roads | sig_roads):
                continue
            if filter_now is not None and any(
                closure_filter.related(h, r, _tt_junctions(c))
                for h in [x for x in removed if x.get("src") == "NH" and x.get("full")] + removed_signs
                for r in rs):
                continue
            a, b = _tt_junctions(c)
            out.append({"road": c.get("road") or "", "from": a, "to": b, "direction": c.get("direction") or "", "source": "TomTom",
                        "location": "%s \u2192 %s" % (c.get("from") or "", c.get("to") or ""), "from_text": c.get("from"), "to_text": c.get("to"),
                        "events": c.get("events") or [], "lat": c.get("lat"), "lon": c.get("lon"), "start": c.get("start")})
    return out
