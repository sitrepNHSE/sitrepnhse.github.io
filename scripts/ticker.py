#!/usr/bin/env python3
"""Stage 1 South East travel news ticker builder for sitrepnhse.github.io.

Sources (free, public, no sign-ups):
1. National Highways FULL road closures currently in force (reuses nh_closures_part).
2. Met Office South East weather warnings RSS (active only, drop-on-expiry, 10-min cache).
3. LeShuttle / Eurotunnel live status (reuses preshift._parse_eurotunnel result; shown when delayed/closed).
4. BBC News county RSS (Kent, Sussex, Surrey, Hampshire, Berkshire), <6 h old, travel-keyword filtered,
   false-positive filtered, deduped across feeds, 10-min cache.
"""
import datetime as dt
import email.utils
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
        lane_txt = "lane closed"

    reason = (c.get("reason") or "").strip()
    if reason.lower().startswith("set from roadside"):
        reason = ""
    base = "%s: %s" % (head, lane_txt)
    text = ("%s – %s" % (base, reason)) if reason else base
    return _clean(text, 140)


def _nh_items(nh):
    """NH full road closures (unplanned first, then planned) + unplanned NH lane closures, currently in force."""
    nh_only = [c for c in (nh or []) if c.get("src") == "NH"]
    fulls = [c for c in nh_only if c.get("full")]
    fulls.sort(key=lambda c: (1 if c.get("planned") else 0, c.get("road") or "", c.get("location") or ""))
    unplanned_lanes = [c for c in nh_only if not c.get("full") and not c.get("planned") and c.get("kind") == "lane"]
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
    tt_fulls = [c for c in (nh or []) if c.get("src") == "TomTom" and c.get("full") and not c.get("planned")
                and (c.get("road") or "").upper() not in nh_closed_roads]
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
    out[n_unpl:n_unpl] = tt_out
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


def build_ticker(now, old_ticker, nh, eurotunnel, airports=None):
    old_ticker = old_ticker if isinstance(old_ticker, dict) else {}
    nh_list = _nh_items(nh)
    met_list, met_cache, met_errs = _fetch_met(now, old_ticker.get("met_cache"))
    et_list = _eurotunnel_items(eurotunnel)
    ap_list = _airport_items(airports)
    bbc_list, bbc_cache, bbc_errs = _fetch_bbc(now, old_ticker.get("bbc_cache"))

    items = nh_list + met_list + et_list + ap_list + bbc_list
    counts = {
        "nh": len(nh_list),
        "met": len(met_list),
        "eurotunnel": len(et_list),
        "airports": len(ap_list),
        "bbc": len(bbc_list),
    }
    errors = met_errs + bbc_errs
    return {
        "items": items,
        "counts": counts,
        "met_cache": met_cache,
        "bbc_cache": bbc_cache,
        "errors": errors,
    }
