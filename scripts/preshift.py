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
                             "location": [], "lanes": [], "start": c["started"], "end": c["ends"], "desc": (c.get("description") or "")[:160],
                             "sid": c.get("situation"), "upd": c.get("last_updated"), "reason": c.get("reason"), "mp": c.get("marker_posts")}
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


# ---------------------------------------------------------------- 2b. live county weather station readings (METAR)
WX_STATIONS = [
    ("Kent", "Lydd (SE coast)", "EGMD", 50.956, 0.939),
    ("Surrey", "Gatwick (border)", "EGKK", 51.148, -0.190),
    ("Sussex", "Shoreham", "EGKA", 50.836, -0.294),
    ("Hampshire", "Odiham", "EGVO", 51.239, -0.945),
    ("Surrey", "Farnborough Airport", "EGLF", 51.276, -0.776),
]
WX_URL = "https://aviationweather.gov/api/data/metar?ids=" + ",".join(s[2] for s in WX_STATIONS) + "&format=json&hours=6"
COMPASS8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def _is_daylight(t_utc, lat, lon):
    import math
    doy = t_utc.timetuple().tm_yday
    decl = math.radians(-23.44 * math.cos(2 * math.pi * (doy + 10) / 365.0))
    lat_r = math.radians(lat)
    hr = t_utc.hour + t_utc.minute / 60.0
    ha = math.radians(15.0 * (hr + lon / 15.0 - 12.0))
    sin_el = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(ha)
    return sin_el > -0.015


def _parse_vis_m(raw_ob, visib):
    raw = raw_ob or ""
    if " CAVOK" in raw:
        return 10000
    m = re.search(r"\s(\d{4})(?:\s|$)", raw)
    if m:
        v = int(m.group(1))
        if v == 9999:
            return 10000
        if 0 <= v <= 9999:
            return v
    if isinstance(visib, (int, float)):
        return int(round(visib * 1609.34))
    if isinstance(visib, str) and visib.endswith("+"):
        return 10000
    return None


def _derive_condition(wx_str, clouds, vis_m, raw_ob, daylight):
    wx = (wx_str or "").upper()
    raw = (raw_ob or "").upper()
    if "TS" in wx:
        return "thunder", "Thunderstorm"
    if any(k in wx for k in ("FZRA", "FZDZ")):
        return "snow", "Freezing rain"
    if ("RA" in wx and "SN" in wx) or "RASN" in wx or "SNRA" in wx:
        return "snow", "Sleet"
    if any(k in wx for k in ("SN", "SG", "PL")):
        return "snow", "Snow"
    if any(k in wx for k in ("GR", "GS")):
        return "snow", "Hail"
    if "SH" in wx:
        if "+" in wx:
            return "showers", "Heavy showers"
        if "-" in wx:
            return "showers", "Light showers"
        return "showers", "Showers"
    if "RA" in wx:
        if "+" in wx:
            return "rain", "Heavy rain"
        if "-" in wx:
            return "rain", "Light rain"
        return "rain", "Rain"
    if "DZ" in wx:
        return "rain", "Drizzle"
    if "FZFG" in wx:
        return "fog", "Freezing fog"
    if "FG" in wx or (vis_m is not None and vis_m < 1000):
        return "fog", "Fog"
    if any(k in wx for k in ("BR", "HZ", "FU", "DU")) or (vis_m is not None and vis_m < 5000):
        return "fog", "Mist"
    covers = {((c.get("cover") or "").upper()) for c in (clouds or []) if isinstance(c, dict)}
    if "OVC" in covers or "VV" in covers:
        return "cloudy", "Overcast"
    if "BKN" in covers:
        return "cloudy", "Cloudy"
    if "SCT" in covers or "FEW" in covers:
        return ("partly-day" if daylight else "partly-night"), "Partly cloudy"
    if not covers or covers & {"CLR", "SKC", "NCD", "NSC"} or "CAVOK" in raw:
        return ("clear-day" if daylight else "clear-night"), ("Sunny" if daylight else "Clear")
    return "cloudy", "Cloudy"


def _rh(t, d):
    import math
    if not isinstance(t, (int, float)) or not isinstance(d, (int, float)):
        return None
    f = lambda x: math.exp(17.625 * x / (243.04 + x))
    return max(0, min(100, round(100 * f(d) / f(t))))


def _dew(t, rh):
    import math
    if not isinstance(t, (int, float)) or not isinstance(rh, (int, float)) or rh <= 0:
        return None
    a = math.log(rh / 100.0) + 17.625 * t / (243.04 + t)
    return round(243.04 * a / (17.625 - a), 1)


def metar_weather_obs(now):
    """Official airfield METAR observations (aviationweather.gov, keyless, updated every 30 min), one per SE county."""
    rows = json.loads(http_get(WX_URL, timeout=15))
    by_id, hist_by_id = {}, {}
    rows.sort(key=lambda x: -(x.get("obsTime") or 0))
    for m in rows:
        cid = (m.get("icaoId") or "").upper()
        if cid:
            hist_by_id.setdefault(cid, []).append(m)
        if cid and cid not in by_id:
            by_id[cid] = m
    stations = []
    for county, label, icao, lat, lon in WX_STATIONS:
        m = by_id.get(icao)
        if not m:
            stations.append({"county": county, "station": label, "icao": icao, "missing": True})
            continue
        obs_epoch = m.get("obsTime")
        if isinstance(obs_epoch, (int, float)):
            obs_dt = dt.datetime.fromtimestamp(obs_epoch, tz=UTC)
        elif m.get("reportTime"):
            obs_dt = dt.datetime.fromisoformat(m["reportTime"].replace("Z", "+00:00")).astimezone(UTC)
        else:
            obs_dt = now
        obs_iso = iso(obs_dt)
        stale = (now - obs_dt).total_seconds() > 7200
        temp = m.get("temp")
        wspd = m.get("wspd")
        wgst = m.get("wgst")
        wdir = m.get("wdir")
        if isinstance(wdir, (int, float)):
            wdir_txt = COMPASS8[int((wdir + 22.5) // 45) % 8]
        elif str(wdir).upper() == "VRB":
            wdir_txt = "VRB"
        else:
            wdir_txt = ""
        vis_m = _parse_vis_m(m.get("rawOb"), m.get("visib"))
        cond_code, cond_label = _derive_condition(
            m.get("wxString"), m.get("clouds"), vis_m, m.get("rawOb"), _is_daylight(obs_dt, lat, lon)
        )
        stations.append({
            "county": county,
            "station": label,
            "icao": icao,
            "temp_c": round(temp) if isinstance(temp, (int, float)) else None,
            "wind_mph": round(wspd * 1.15078) if isinstance(wspd, (int, float)) else None,
            "gust_mph": round(wgst * 1.15078) if isinstance(wgst, (int, float)) else None,
            "wind_dir": wdir_txt,
            "vis_m": vis_m,
            "cond": cond_code,
            "cond_label": cond_label,
            "obs_time": obs_iso,
            "stale": stale,
            "dew_c": m.get("dewp") if isinstance(m.get("dewp"), (int, float)) else None,
            "humidity": _rh(temp, m.get("dewp")),
            "pressure_hpa": round(m["altim"]) if isinstance(m.get("altim"), (int, float)) else None,
            "wind_deg": wdir if isinstance(wdir, (int, float)) else None,
            "clouds": ", ".join("%s %d ft" % (c.get("cover"), c.get("base")) for c in (m.get("clouds") or [])
                                if isinstance(c, dict) and c.get("cover") and isinstance(c.get("base"), (int, float))) or None,
            "present_wx": m.get("wxString") or None,
            "raw_metar": m.get("rawOb") or None,
            "trend": [{"t": iso(dt.datetime.fromtimestamp(h["obsTime"], tz=UTC)),
                       "temp_c": h.get("temp"),
                       "wind_mph": round(h["wspd"] * 1.15078) if isinstance(h.get("wspd"), (int, float)) else None,
                       "gust_mph": round(h["wgst"] * 1.15078) if isinstance(h.get("wgst"), (int, float)) else None,
                       "vis_m": _parse_vis_m(h.get("rawOb"), h.get("visib"))}
                      for h in (hist_by_id.get(icao) or []) if isinstance(h.get("obsTime"), (int, float))]
                      [:6],
        })
    if all(s.get("missing") for s in stations):
        raise RuntimeError("no METAR stations returned")
    return {"fetched_at": iso(now), "stations": stations}


# ---------------------------------------------------------------- 2c. Met Office DataHub land observations (8 stations, hourly)
# Geohashes are fixed (from the DataHub 'nearest' lookup), so no 'nearest' calls are made at runtime.
MO_STATIONS = [
    # county, station name, geohash, lat, lon
    ("Kent", "Manston", "u10und", 51.342, 1.346),
    ("Surrey", "Charlwood", "gcpffx", 51.150, -0.236),
    ("Sussex", "Herstmonceux", "u101x2", 50.891, 0.324),
    ("Sussex", "Thorney Island", "gcp34f", 50.815, -0.928),
    ("Hampshire", "Odiham", "gcp76x", 51.237, -0.939),
    ("Hampshire", "Middle Wallop", "gcnfur", 51.150, -1.566),
]
MO_BASE = "https://data.hub.api.metoffice.gov.uk/observation-land/1/"
MO_MIN_AGE = 45 * 60          # refresh every ~45 min: ~224 calls/day (free plan allows 360)
MO_RETRY_AFTER_FAIL = 55 * 60  # after a failed Met Office attempt, wait before trying again
MS_TO_MPH = 2.236936

# Met Office significant weather codes
MO_CODES = {
    0: ("clear-night", "Clear"), 1: ("clear-day", "Sunny"),
    2: ("partly-night", "Partly cloudy"), 3: ("partly-day", "Partly cloudy"),
    5: ("fog", "Mist"), 6: ("fog", "Fog"), 7: ("cloudy", "Cloudy"), 8: ("cloudy", "Overcast"),
    9: ("showers", "Light showers"), 10: ("showers", "Light showers"), 11: ("rain", "Drizzle"),
    12: ("rain", "Light rain"), 13: ("showers", "Heavy showers"), 14: ("showers", "Heavy showers"),
    15: ("rain", "Heavy rain"), 16: ("snow", "Sleet showers"), 17: ("snow", "Sleet showers"), 18: ("snow", "Sleet"),
    19: ("snow", "Hail showers"), 20: ("snow", "Hail showers"), 21: ("snow", "Hail"),
    22: ("snow", "Snow showers"), 23: ("snow", "Snow showers"), 24: ("snow", "Light snow"),
    25: ("snow", "Snow showers"), 26: ("snow", "Snow showers"), 27: ("snow", "Heavy snow"),
    28: ("thunder", "Thundery showers"), 29: ("thunder", "Thundery showers"), 30: ("thunder", "Thunder"),
}


def _mo_key():
    import os
    k = (os.environ.get("METOFFICE_API_KEY") or "").strip()
    if not k:
        try:
            k = open("/home/box/.secrets/metoffice_api_key").read().strip()
        except Exception:
            k = ""
    return k


def _mo_get(path, key):
    req = urllib.request.Request(MO_BASE + path, headers={"apikey": key, "Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read(2_000_000).decode("utf-8", "replace"))


def _age(now, iso_s):
    try:
        return (now - dt.datetime.fromisoformat(str(iso_s).replace("Z", "+00:00"))).total_seconds()
    except Exception:
        return None


def _mo_condition(code, vis_m, obs_dt, lat, lon):
    if isinstance(code, (int, float)) and int(code) in MO_CODES:
        return MO_CODES[int(code)]
    if vis_m is not None and vis_m < 1000:
        return "fog", "Fog"
    if vis_m is not None and vis_m < 5000:
        return "fog", "Mist"
    return "cloudy", ""


def metoffice_obs(now):
    key = _mo_key()
    if not key:
        raise RuntimeError("Met Office key not available")
    stations, errors = [], []
    for county, label, gh, lat, lon in MO_STATIONS:
        try:
            rows = _mo_get(gh, key)
            rows = [r for r in rows if isinstance(r, dict) and r.get("datetime")]
            rows.sort(key=lambda r: r["datetime"])
            r = next((x for x in reversed(rows) if isinstance(x.get("temperature"), (int, float))), None)
            if r is None:
                raise RuntimeError("no reading")
            obs_dt = dt.datetime.fromisoformat(r["datetime"].replace("Z", "+00:00")).astimezone(UTC)
            code = r.get("weather_code")
            if code is None:
                code = next((x.get("weather_code") for x in reversed(rows) if x.get("weather_code") is not None
                             and 0 <= (_age(obs_dt, x["datetime"]) or 0) <= 3 * 3600), None)
            vis = r.get("visibility")
            vis_m = int(round(vis)) if isinstance(vis, (int, float)) else None
            cond, cond_label = _mo_condition(code, vis_m, obs_dt, lat, lon)
            ws, wg, wd = r.get("wind_speed"), r.get("wind_gust"), r.get("wind_direction")
            stations.append({
                "county": county, "station": label, "geohash": gh,
                "temp_c": round(r["temperature"]),
                "wind_mph": round(ws * MS_TO_MPH) if isinstance(ws, (int, float)) else None,
                "gust_mph": round(wg * MS_TO_MPH) if isinstance(wg, (int, float)) else None,
                "wind_dir": wd if isinstance(wd, str) else "",
                "vis_m": vis_m,
                "cond": cond, "cond_label": cond_label,
                "obs_time": iso(obs_dt),
                "stale": (now - obs_dt).total_seconds() > 3 * 3600,
                "temp_exact": r["temperature"],
                "humidity": r.get("humidity") if isinstance(r.get("humidity"), (int, float)) else None,
                "dew_c": _dew(r["temperature"], r.get("humidity")),
                "pressure_hpa": r.get("mslp") if isinstance(r.get("mslp"), (int, float)) else None,
                "pressure_tendency": {"R": "Rising", "F": "Falling", "S": "Steady"}.get(r.get("pressure_tendency")),
                "present_wx": cond_label or None,
                "trend": [{"t": iso(dt.datetime.fromisoformat(x["datetime"].replace("Z", "+00:00"))),
                           "temp_c": x.get("temperature"),
                           "wind_mph": round(x["wind_speed"] * MS_TO_MPH) if isinstance(x.get("wind_speed"), (int, float)) else None,
                           "gust_mph": round(x["wind_gust"] * MS_TO_MPH) if isinstance(x.get("wind_gust"), (int, float)) else None,
                           "vis_m": int(round(x["visibility"])) if isinstance(x.get("visibility"), (int, float)) else None}
                          for x in reversed(rows[-6:])],
            })
        except BaseException as ex:
            errors.append("%s: %s" % (label, type(ex).__name__))
            stations.append({"county": county, "station": label, "geohash": gh, "missing": True, "_failed": True})
    if all(s.get("missing") for s in stations):
        raise RuntimeError("Met Office returned no stations (%s)" % "; ".join(errors)[:80])
    return stations, errors


METAR_CARDS = [("Kent", "Lydd Airport", "EGMD"), ("Surrey", "Farnborough Airport", "EGLF")]


def _metar_cards(now, prev_stations):
    """Airport METAR cards (free, refreshed every run): Lydd (Kent's second card) and Farnborough (Surrey's first card,
    covering the M3/A3/west M25 side). Keeps each previous card if METAR fails."""
    try:
        m = metar_weather_obs(now)
        got = {x.get("icao"): dict(x) for x in m.get("stations") or []}
    except BaseException:
        got = {}
    out = {}
    for county, label, icao in METAR_CARDS:
        card = got.get(icao)
        if card is None or card.get("missing"):
            prev = next((x for x in prev_stations or [] if x.get("icao") == icao and not x.get("missing")), None)
            card = dict(prev) if prev else {"county": county, "icao": icao, "missing": True}
        card["county"], card["station"], card["icao"] = county, label, icao
        card.pop("geohash", None)
        out[icao] = card
    return out


def _with_lydd(now, result, prev_stations):
    """Insert Lydd Airport straight after Manston, and Farnborough Airport just before Charlwood (Surrey's first card)."""
    if not isinstance(result, dict) or result.get("source") != "metoffice":
        return result
    icaos = {c[2] for c in METAR_CARDS}
    sts = [x for x in result.get("stations") or []
           if x.get("icao") not in icaos and x.get("geohash") not in ("u107dp", "gcpgvg")]
    cards = _metar_cards(now, prev_stations)
    idx = next((i for i, x in enumerate(sts) if x.get("geohash") == "u10und"), -1) + 1
    sts.insert(idx, cards["EGMD"])
    idx = next((i for i, x in enumerate(sts) if x.get("geohash") == "gcpffx"), len(sts))
    sts.insert(idx, cards["EGLF"])
    out = dict(result)
    out["stations"] = sts
    return out


def weather_obs(now, old=None):
    """6 Met Office DataHub land-observation stations plus Lydd and Farnborough Airport METARs, 2 cards per county.
    Met Office data is refreshed at most hourly and cached in data.json; Lydd is refreshed every run.
    Falls back to the 4 airfield METAR cards if the Met Office cannot be read and no recent Met Office cache exists."""
    old = old if isinstance(old, dict) else {}
    prev_stations = old.get("stations") or []
    old_is_mo = old.get("source") == "metoffice" and any(not s.get("missing") for s in prev_stations)
    fetched_age = _age(now, old.get("fetched_at")) if old_is_mo else None
    if old_is_mo and fetched_age is not None and 0 <= fetched_age < MO_MIN_AGE:
        return _with_lydd(now, old, prev_stations)
    attempt_age = _age(now, old.get("mo_attempt_at"))
    if old.get("mo_attempt_failed") and attempt_age is not None and 0 <= attempt_age < MO_RETRY_AFTER_FAIL and prev_stations:
        return _with_lydd(now, old, prev_stations)
    try:
        stations, errors = metoffice_obs(now)
        prev = {s.get("geohash"): s for s in prev_stations if old_is_mo}
        for i, s in enumerate(stations):
            if s.pop("_failed", False) and prev.get(s["geohash"]) and not prev[s["geohash"]].get("missing"):
                stations[i] = prev[s["geohash"]]
        res = {"source": "metoffice", "fetched_at": iso(now), "mo_attempt_at": iso(now), "mo_attempt_failed": False,
               "stations": stations, "partial_errors": errors or None}
        return _with_lydd(now, res, prev_stations)
    except BaseException as ex:
        msg = (str(ex)[:80] or type(ex).__name__)
        if old_is_mo and fetched_age is not None and fetched_age < 3 * 3600:
            out = dict(old)
            out.update({"mo_attempt_at": iso(now), "mo_attempt_failed": True, "last_error": msg})
            return _with_lydd(now, out, prev_stations)
        m = metar_weather_obs(now)
        m.update({"source": "metar", "mo_attempt_at": iso(now), "mo_attempt_failed": True, "last_error": msg})
        return m


# ---------------------------------------------------------------- 3. Kent ports and Operation Brock
BROCK_URL = "https://nationalhighways.co.uk/roads-and-travel/live-travel-updates/operation-brock/"
BROCK_RX = re.compile(r"BROCK|STACK|CONTRAFLOW|CONTRA-FLOW|EU FREIGHT|PORT TRAFFIC|EUROTUNNEL|CHANNEL TUNNEL|DOVER", re.I)
ESHUTTLE_URL = "https://www.leshuttle.com/uk-en/travel-updates/live-departures"
ESHUTTLE_API = "https://www.leshuttle.com/api2/travelinfo"
DOVER_URL = "https://www.portofdover.com/"
DOVER_X_URL = "https://x.com/PoD_travelnews"
PORTS_CACHE_MIN = 10
PORTS_STALE_MAX_MIN = 180


def brock_page():
    t = http_get(BROCK_URL, limit=1_500_000)
    t = re.sub(r"(?is)<script.*?<\/script>|<style.*?</style>", "", t)
    t = re.sub(r"<[^>]+>", "\n", t)
    lines = [clean(x, 200) for x in t.split("\n")]
    lines = [x for x in lines if x and x.lower() != "nbsp;"]
    i = next(n for n, x in enumerate(lines) if x.lower().startswith("status of operation brock"))
    status = next(x for x in lines[i + 1:i + 6] if x.lower() != "nbsp" and x.lower() != "alerts")
    return status


def _parse_eurotunnel(raw):
    """Parse LeShuttle /api2/travelinfo JSON (Folkestone UK terminal) into state + short summary."""
    data = json.loads(raw)
    settings = data.get("settings") or {}
    alerts = settings.get("statusAlerts") or {}
    folk_alert = (alerts.get("folkestone") or {}) if alerts.get("isVisible") else {}
    folk = ((data.get("terminals") or {}).get("folkestone")) or {}
    tinfo_top = folk.get("titleInfo") or {}
    title = clean(((tinfo_top.get("title") or {}).get("en")) or "", 100)
    delay_info = tinfo_top.get("delayInfo") or {}
    delay_msg = clean(((delay_info.get("message") or {}).get("en")) or "", 90) if delay_info.get("isVisible") else ""
    service_info = tinfo_top.get("serviceInfo") or {}
    service_msg = clean(((service_info.get("message") or {}).get("en")) or "", 90) if service_info.get("isVisible") else ""

    term = folk.get("terminalInfo") or {}
    colours = []
    if folk_alert.get("colour"):
        colours.append(str(folk_alert["colour"]).lower())
    parts = []
    if title:
        short_title = "Running normally" if re.fullmatch(r"service running normally\.?", title, re.I) else title
        parts.append(short_title)

    box_cols, box_text = {}, {}
    for key, label in (("checkin", "check-in"), ("borderControls", "border"), ("departures", "departures")):
        box = term.get(key) or {}
        if not box.get("isVisible"):
            continue
        col = str(box.get("statusColour") or "").lower()
        if col:
            box_cols[key] = col
            colours.append(col)
        st = clean(((box.get("status") or {}).get("en")) or "", 60)
        if st:
            stl = st.lower()
            box_text[key] = stl
            if key == "departures" and stl in ("on time", "running on time"):
                parts.append(stl)
            else:
                parts.append(f"{label} {stl}")

    if delay_msg:
        parts.append(delay_msg)
    elif service_msg:
        parts.append(service_msg)

    vis_notices = [x for x in (folk.get("travelInfo") or []) if x.get("isVisible")]
    crit_notice = any(str(x.get("criticality") or "").lower() == "critical" for x in vis_notices)
    imp_notice = any(str(x.get("criticality") or "").lower() in ("critical", "important") for x in vis_notices)
    blob = " ".join([title, delay_msg, service_msg] + parts)

    # Routine short border control waits (<30 min, e.g. "approximately 15 min") while service is
    # otherwise running normally with departures on time should stay "normal" (still shown in summary).
    normal_headline = bool(re.fullmatch(r"service running normally\.?", title, re.I))
    dep_ok = box_cols.get("departures", "green") == "green" and box_text.get("departures", "on time") in ("on time", "running on time")
    chk_ok = box_cols.get("checkin", "green") == "green"
    border_mins = [int(m) for m in re.findall(r"(\d+)\s*min", box_text.get("borderControls", ""), re.I)]
    routine_border_only = (
        normal_headline and dep_ok and chk_ok
        and box_cols.get("borderControls") in ("amber", "yellow", "orange")
        and bool(border_mins) and max(border_mins) < 30
        and not folk_alert.get("colour")
    )
    amber_cols = [c for c in colours if c in ("amber", "yellow", "orange")]
    if routine_border_only:
        amber_cols = []

    if "red" in colours or re.search(r"\b(suspend\w*|closed|no service|halted|stopped)\b", blob, re.I):
        state = "closed"
    elif amber_cols or delay_msg or service_msg or crit_notice or imp_notice or re.search(r"\b(delay\w*|queue\w*|disrupt\w*|wait|busy|congest\w*)\b", blob, re.I):
        state = "delays"
    elif title or parts:
        state = "normal"
    else:
        state = "unavailable"

    summary = " \u00b7 ".join(parts) if parts else "Status unavailable"
    return {"state": state, "status": title or None, "summary": summary}


def _eurotunnel_status(now, old_et):
    if isinstance(old_et, dict) and old_et.get("state") in ("normal", "delays", "closed") and age_min(old_et.get("checked", ""), now) < PORTS_CACHE_MIN:
        return old_et
    try:
        parsed = _parse_eurotunnel(http_get(ESHUTTLE_API, timeout=15, limit=500_000))
        return {
            "state": parsed["state"],
            "status": parsed["status"],
            "summary": parsed["summary"],
            "checked": iso(now),
            "url": ESHUTTLE_URL,
            "source": "leshuttle",
        }
    except BaseException as ex:
        err = (str(ex)[:60] or type(ex).__name__)
        if isinstance(old_et, dict) and old_et.get("state") in ("normal", "delays", "closed") and age_min(old_et.get("checked", ""), now) < PORTS_STALE_MAX_MIN:
            return dict(old_et, stale=True, error=err)
        return {
            "state": "unavailable",
            "status": None,
            "summary": "Status unavailable",
            "checked": iso(now),
            "url": ESHUTTLE_URL,
            "source": "leshuttle",
            "error": err,
        }


def ports_part(now, old, nh, signs, speed, tomtom):
    old_ports = (old or {}).get("ports") if isinstance(old, dict) else None
    old_et = (old_ports or {}).get("eurotunnel") if isinstance(old_ports, dict) else None
    out = {
        "dover": {
            "state": "link",
            "status": None,
            "summary": "Status: see @PoD_travelnews",
            "url": DOVER_URL,
            "x_url": DOVER_X_URL,
        },
        "eurotunnel": _eurotunnel_status(now, old_et),
    }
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


# ---------------------------------------------------------------- 3b. Airports (Gatwick & Heathrow)
AIRPORTS = [
    ("LGW", "Gatwick", "https://www.flightradar24.com/data/airports/lgw"),
    ("LHR", "Heathrow", "https://www.flightradar24.com/data/airports/lhr"),
    ("SOU", "Southampton", "https://www.flightradar24.com/data/airports/sou"),
]
FR24_AIRPORT_URL = "https://api.flightradar24.com/common/v1/airport.json?code=%s&plugin[]=details"
AIRPORTS_CACHE_MIN = 15
AIRPORTS_STALE_MAX_MIN = 180


def _classify_airport(stats):
    """Classify Flightradar24 airport stats into open / delays / closed and a brief plain-words summary."""
    dep = (stats or {}).get("departures") or {}
    arr = (stats or {}).get("arrivals") or {}
    dep_r = dep.get("recent") or {}
    arr_r = arr.get("recent") or {}
    dep_q = dep_r.get("quantity") or {}
    arr_q = arr_r.get("quantity") or {}
    dep_t = (dep.get("today") or {}).get("quantity") or {}
    arr_t = (arr.get("today") or {}).get("quantity") or {}

    dep_idx = dep_r.get("delayIndex") if dep_r.get("delayIndex") is not None else dep.get("delayIndex")
    arr_idx = arr_r.get("delayIndex") if arr_r.get("delayIndex") is not None else arr.get("delayIndex")
    dep_avg = dep_r.get("delayAvg") if dep_r.get("delayAvg") is not None else dep.get("delayAvg")
    arr_avg = arr_r.get("delayAvg") if arr_r.get("delayAvg") is not None else arr.get("delayAvg")

    rec_canc = int(dep_q.get("canceled") or 0) + int(arr_q.get("canceled") or 0)
    rec_tot = (
        int(dep_q.get("onTime") or 0) + int(dep_q.get("delayed") or 0) + int(dep_q.get("canceled") or 0) +
        int(arr_q.get("onTime") or 0) + int(arr_q.get("delayed") or 0) + int(arr_q.get("canceled") or 0)
    )
    today_canc = int(dep_t.get("canceled") or 0) + int(arr_t.get("canceled") or 0)

    max_idx = max([x for x in (dep_idx, arr_idx) if isinstance(x, (int, float))], default=0.0)
    dep_avg_n = int(round(dep_avg)) if isinstance(dep_avg, (int, float)) else None
    arr_avg_n = int(round(arr_avg)) if isinstance(arr_avg, (int, float)) else None

    if rec_tot >= 5 and (rec_canc / rec_tot) >= 0.60:
        state = "closed"
        summary = "Closed / major disruption, %d recent cancellation%s" % (rec_canc, "" if rec_canc == 1 else "s")
    elif max_idx >= 2.0 or (dep_avg_n is not None and dep_avg_n >= 30) or (arr_avg_n is not None and arr_avg_n >= 30) or rec_canc >= 5:
        state = "delays"
        bits = []
        if rec_canc > 0:
            bits.append("%d recent cancellation%s" % (rec_canc, "" if rec_canc == 1 else "s"))
        elif today_canc >= 5:
            bits.append("%d cancellations today" % today_canc)
        if dep_avg_n is not None and dep_avg_n >= 15 and (arr_avg_n is None or dep_avg_n >= arr_avg_n):
            bits.append("departures avg %d min late" % dep_avg_n)
        elif arr_avg_n is not None and arr_avg_n >= 15:
            bits.append("arrivals avg %d min late" % arr_avg_n)
        summary = "Delays" + (", " + ", ".join(bits) if bits else "")
    else:
        state = "open"
        summary = "Open, normal"

    return {
        "state": state,
        "summary": summary,
        "dep_index": round(dep_idx, 2) if isinstance(dep_idx, (int, float)) else None,
        "arr_index": round(arr_idx, 2) if isinstance(arr_idx, (int, float)) else None,
        "dep_avg_min": dep_avg_n,
        "arr_avg_min": arr_avg_n,
        "recent_canceled": rec_canc,
        "today_canceled": today_canc,
    }


def _fetch_airport_fr24(code):
    raw = http_get(FR24_AIRPORT_URL % code.lower(), timeout=15, limit=500_000)
    j = json.loads(raw)
    details = ((j.get("result") or {}).get("response") or {}).get("airport", {}).get("pluginData", {}).get("details") or {}
    stats = details.get("stats")
    if not isinstance(stats, dict) or not (stats.get("departures") or stats.get("arrivals")):
        stats = _fr24_schedule_stats(code)  # small airports (e.g. SOU): FR24 publishes no stats, derive from schedule
    if not stats:
        raise RuntimeError("no stats in FR24 response for " + code)
    return _classify_airport(stats)

def _fr24_schedule_stats(code, window_s=2 * 3600):
    """Build FR24-style recent stats from the schedule plugin (flights scheduled in the last 2 h)."""
    import time as _t
    nowt = _t.time()
    out = {}
    for kind, tk in (("departures", "departure"), ("arrivals", "arrival")):
        q = {"onTime": 0, "delayed": 0, "canceled": 0}
        delays = []
        for page in (-1, 1):
            raw = http_get(FR24_AIRPORT_URL % code.lower() + "&plugin[]=schedule&plugin-setting[schedule][mode]=%s&page=%d&limit=100" % (kind, page), timeout=15, limit=900_000)
            data = ((((json.loads(raw).get("result") or {}).get("response") or {}).get("airport") or {}).get("pluginData") or {}).get("schedule", {}).get(kind, {}).get("data") or []
            for f in data:
                fl = f.get("flight") or {}
                tm = fl.get("time") or {}
                sch = (tm.get("scheduled") or {}).get(tk)
                if not sch or not (nowt - window_s <= sch <= nowt):
                    continue
                st = (((fl.get("status") or {}).get("generic") or {}).get("status") or {}).get("text") or ""
                if st.lower().startswith("cancel"):
                    q["canceled"] += 1
                    continue
                act = (tm.get("real") or {}).get(tk) or (tm.get("estimated") or {}).get(tk)
                d = max(0, (act - sch) / 60) if act else 0
                delays.append(d)
                q["delayed" if d >= 15 else "onTime"] += 1
        out[kind] = {"recent": {"quantity": q, "delayAvg": (sum(delays) / len(delays)) if delays else None}}
    return out


def airports_part(now, old):
    res = _airports_part(now, old)
    urls = {c: u for c, _, u in AIRPORTS}
    for x in (res or {}).get("items") or []:
        if isinstance(x, dict) and x.get("code") in urls:
            x["url"] = urls[x["code"]]
    return res


def _airports_part(now, old):
    """Gatwick (LGW), Heathrow (LHR) and Southampton (SOU) live status from Flightradar24 public airport details (cached 15 min)."""
    oa = (old or {}).get("airports") if isinstance(old, dict) else None
    old_items = {x.get("code"): x for x in (oa.get("items") or []) if isinstance(x, dict)} if isinstance(oa, dict) else {}
    if isinstance(oa, dict) and oa.get("checked") and not oa.get("stale") and age_min(oa["checked"], now) < AIRPORTS_CACHE_MIN:
        if all(old_items.get(c, {}).get("state") in ("open", "delays", "closed") for c, _, _ in AIRPORTS):
            return oa

    items, ok, errs = [], 0, []
    for code, name, url in AIRPORTS:
        try:
            info = _fetch_airport_fr24(code)
            items.append({"code": code, "name": name, "url": url, "checked": iso(now), **info})
            ok += 1
        except BaseException as ex:
            err = str(ex)[:60] or type(ex).__name__
            errs.append("%s: %s" % (code, err))
            prev = old_items.get(code)
            if prev and prev.get("state") in ("open", "delays", "closed") and age_min(prev.get("checked", oa.get("checked", "") if isinstance(oa, dict) else ""), now) < AIRPORTS_STALE_MAX_MIN:
                items.append(dict(prev, stale=True))
            else:
                items.append({"code": code, "name": name, "url": url, "state": "unavailable", "summary": "Status unavailable", "error": err})

    if not ok:
        if isinstance(oa, dict) and oa.get("checked") and age_min(oa["checked"], now) < AIRPORTS_STALE_MAX_MIN and any(x.get("state") in ("open", "delays", "closed") for x in items):
            return {"checked": oa["checked"], "stale": True, "source": "flightradar24", "items": items, "error": "; ".join(errs)[:120]}
        return {"checked": iso(now), "stale": False, "source": "flightradar24", "items": items, "error": "; ".join(errs)[:120]}

    return {"checked": iso(now), "stale": ok < len(AIRPORTS), "source": "flightradar24", "items": items}


# ---------------------------------------------------------------- 4. Dartford Crossing
def dartford_part(nh, signs, speed, tomtom):
    near = re.compile(r"DARTFORD|A282|\bJ\s*(1[AB]|2)\b|JUNCTION\s*(1[AB]|2)\b", re.I)
    cl = [{"kind": c["kind"], "full": c["full"], "planned": c["planned"], "road": c["road"], "direction": c["direction"], "location": c["location"][:160],
           "lanes": c["lanes"], "start": c["start"], "end": c["end"], **{k: c[k] for k in ("from_signs", "sign_text", "slip_from_signs") if k in c}}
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
