"""30 Dec 2026: South East lane closures shown only on National Highways variable message signs."""
import math, re
import sitrep, ticker, closure_filter

DIR = ticker._DIR_RX
J = r"J(?:CT\.?|N|UNCTION)?\s?(\d{1,2}(?:\s?[A-Z])?)\b"
JR = r"J(?:CT\.?|N|UNCTION)?\s?\d{1,2}(?:\s?[A-Z])?\b"
PAIR = re.compile(r"\b" + J + r"\s*(?:-|–|—|TO\b|AND\b|/)\s*" + J, re.I)
ROAD = r"(?:M\d{1,3}|A\d{1,4}(?:\(M\))?)"

LANE_RX = re.compile(
    r"\b(?:LANES?\s+(?:\d(?:\s*(?:AND|&|,|-)?\s*\d)*\s+)?(?:IS\s+|ARE\s+)?CLOS(?:ED|URES?)\b"
    r"|(?:LEFT|RIGHT|SLOW|FAST|OFFSIDE|NEARSIDE|MIDDLE|CENTRE|CENTER)\s+LANES?\s+(?:IS\s+|ARE\s+)?CLOS(?:ED|URES?)\b"
    r"|CLOSED\s+LANES?\b"
    r"|CLOSURE\s+OF\s+(?:\w+\s+)?LANES?\b)"
)
FUTURE_RX = re.compile(
    r"\b(?:OVERNIGHT|TONIGHT|TOMORROW|WEEKENDS?|WEEKNIGHTS?|NIGHTS?|NIGHTLY|PLANNED|ADVANCE|FUTURE"
    r"|WILL\s+(?:BE\s+)?CLOS\w*|TO\s+BE\s+CLOSED|COMING|UPCOMING|NEXT\s+WEEK"
    r"|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY"
    r"|JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?"
    r"|SEP(?:T|TEMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?"
    r"|MON|TUE|WED|THU|FRI|SAT|SUN)\b"
)
TIME_RX = re.compile(
    r"\bFROM\s+(?:\d|MIDNIGHT|NOON|TONIGHT|TOMORROW|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)"
    r"|\b\d{1,2}(?::\d{2})?\s*(?:AM|PM)\b"
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
    r"|\b\d{1,2}:\d{2}\b"
    r"|\bROAD\s*WORKS\b.*\bFROM\b"
    r"|\b(?:\d+\s*H(?:OU)?RS?\s+CLOSURES?)\b"
)
ENDED_RX = re.compile(r"\b(?:RE-?OPEN\w*|END\s+OF\s+(?:LANE|CLOSURE)|NO\s+(?:LANE|CLOSURE)|CLEARED|CANCELLED|CANCELED"
                      r"|LANES?\s+(?:ALL\s+)?OPEN|CLOSURES?\s+(?:ENDED|ENDS|REMOVED)|ALL\s+LANES\s+OPEN)\b")
CAMPAIGN_RX = re.compile(r"\b(?:DON'?T\s+DRINK|DRUG\s+DRIVING|COSTS\s+LIVES|DART\s+CHARGE|PAY\s+ONLINE"
                         r"|SEAT\s*BELTS?|MOBILE\s+PHONES?|THANK\s+YOU|SAFE\s+JOURNEY|CHECK\s+(?:YOUR\s+)?TYRES)\b")
JOURNEY_RX = re.compile(r"(?:^TO\b|\b\d+\s*(?:MINS?|MINUTES)\b|\bJOURNEY\s+TIMES?\b)")

INCIDENTS = [
    (r"\bSTRANDED\s+(?:VEHICLES?|LORR(?:Y|IES)|CARS?|HGV)\b", "stranded/broken down vehicle"),
    (r"\bBROKEN[\s-]*DOWN(?:\s+(?:VEHICLES?|LORRY|CAR))?\b|\bVEHICLE\s+BREAKDOWN\b", "stranded/broken down vehicle"),
    (r"\b(?:ACCIDENTS?|COLLISIONS?|CRASH(?:ES)?)\b", "Accident"),
    (r"\bOBSTRUCTIONS?\b", "Obstruction"),
    (r"\bDEBRIS\b", "Debris"),
    (r"\bVEHICLE\s+(?:ON\s+)?FIRE\b", "Vehicle fire"),
    (r"\bPEOPLE\s+ON\b|\bPERSONS?\s+ON\b|\bPEDESTRIANS?\b", "Person on road"),
    (r"\bANIMALS?\s+ON\b", "Animal on road"),
    (r"\bBLOCKED\s+LANES?\b", "Blocked lane"),
    (r"\bPOLICE\b", "Police incident"),
]


def text(lines):
    t = ticker._legend_text(lines)
    return re.sub(r"\s+", " ", t.replace("/", " ")).strip()


def excluded_message(t):
    return bool(FUTURE_RX.search(t) or TIME_RX.search(t) or ENDED_RX.search(t)
                or CAMPAIGN_RX.search(t) or JOURNEY_RX.search(t))


def is_lane_closure(s):
    if s.get("journey") or "travelTime" in (s.get("type") or ""):
        return False
    t = text(s.get("lines"))
    if not t or sitrep.significance(t, s.get("type") or "") < 3 or excluded_message(t):
        return False
    raw = " / ".join(str(x or "") for x in (s.get("lines") or [])).upper()
    if re.search(r"\b\d{1,2}\s*/\s*\d{1,2}\b", raw):
        return False
    # A hard-shoulder message counts only when it explicitly says a closed lane.
    if "HARD SHOULDER" in t or re.search(r"\bHARD\s+SHOULDERS?\b", t):
        return bool(re.search(r"\b(?:HARD\s+SHOULDERS?\s+(?:AND\s+)?(?:\w+\s+)?LANES?\s+(?:IS\s+)?CLOS(?:ED|URES?)\b"
                              r"|HARD\s+SHOULDERS?\s+CLOS(?:ED|URES?)\b.*\bLANES?\b)", t)
                    and LANE_RX.search(t)) or bool(
                        LANE_RX.search(re.sub(r"HARD\s+SHOULDERS?\s+(?:IS\s+)?CLOS(?:ED|URES?)", "", t)))
    return bool(LANE_RX.search(t))


def incident(s):
    if s.get("journey"):
        return ""
    t = text(s.get("lines"))
    if excluded_message(t):
        return ""
    for rx, label in INCIDENTS:
        if re.search(rx, t):
            return label
    return ""


def direction(s):
    m = DIR.search(s.get("location") or "") or DIR.search(s.get("direction") or "")
    if m:
        return m.group(1).lower().replace("anti-clockwise", "anticlockwise")
    d = (s.get("direction") or "").lower()
    return {"aligned": "", "opposite": "", "unknown": ""}.get(d, d)


def jnorm(v):
    return "J" + re.sub(r"\s+", "", v.upper())


def jkey(v):
    m = re.match(r"J(\d+)([A-Z]?)", v or "")
    if not m:
        return (0, 0)
    return int(m.group(1)), (ord(m.group(2)) - 64 if m.group(2) else 0)


def junctions(loc):
    loc = (loc or "").upper()
    out = []
    for m in re.finditer(r"\b" + J, loc):
        v = jnorm(m.group(1))
        if v not in out:
            out.append(v)
    return out


def km(a, b):
    if not a or not b or None in a or None in b:
        return 9999
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(math.radians(b[1]-a[1])/2)**2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def section(s):
    """(road, direction, a, b, display location, grouping key) for a sign."""
    road = ticker._norm_road(s.get("road"))
    loc = (s.get("location") or "").strip()
    d = direction(s)
    t = ticker._legend_text(s.get("lines"))
    a = b = ""
    # A legend naming a road and a junction pair specifies the stretch itself.
    explicit = re.match(r"^\s*(" + ROAD + r")\b", t)
    lp = PAIR.search(t)
    if explicit and lp:
        road = ticker._norm_road(explicit.group(1))
        a, b = jnorm(lp.group(1)), jnorm(lp.group(2))
        ld = DIR.search(t)
        if ld:
            d = ld.group(1).lower().replace("anti-clockwise", "anticlockwise")
        elif road != ticker._norm_road(s.get("road")):
            d = ""
    else:
        p = PAIR.search(loc.upper())
        if p:
            a, b = jnorm(p.group(1)), jnorm(p.group(2))
        elif lp:
            a, b = jnorm(lp.group(1)), jnorm(lp.group(2))
    head = " ".join(x for x in (road, d) if x)
    if a and b:
        return road, d, a, b, "%s %s to %s" % (head, a, b), "-".join(sorted((a, b), key=jkey))
    js = junctions(loc)
    if len(js) == 1:
        a = js[0]
        slip = " slip" if re.search(r"\b(?:exit|entry|access|slip)\b", loc + " " + t, re.I) else ""
        return road, d, a, "", "%s at %s%s" % (head, a, slip), a + slip
    # A-roads often name crossing roads instead of numbered junctions.
    m = re.search(r"\bbetween\s+(.+?)\s+and\s+(.+)$", loc, re.I)
    if m:
        x, y = m.group(1).strip(), m.group(2).strip()
        return road, d, x.upper(), y.upper(), "%s %s to %s" % (head, x, y), "|".join(sorted((x.upper(), y.upper())))
    rest = re.sub(r"^" + ROAD + r"\b", "", loc, flags=re.I).strip()
    rest = DIR.sub("", rest, count=1).strip()
    rest = re.sub(r"\s+", " ", rest)
    return road, d, "", "", ("%s %s" % (head, rest)).strip(), rest.upper()


def compatible(road, a, b):
    unknown = {"", "both", "bothways", "both ways", "unknown", "aligned", "opposite"}
    a, b = a.replace("anti-clockwise", "anticlockwise"), b.replace("anti-clockwise", "anticlockwise")
    if a in unknown or b in unknown or a == b:
        return True
    if road == "M25":
        ca = a in ("clockwise", "anticlockwise")
        cb = b in ("clockwise", "anticlockwise")
        if ca != cb:
            return True
    return False


def same_section(item_a, item_b, item_loc, other_loc, road):
    """Whether one existing location overlaps the sign-derived section."""
    if not other_loc:
        return False
    o = other_loc.upper()
    a, b = (item_a or "").upper(), (item_b or "").upper()
    isj = lambda x: bool(re.fullmatch(r"J\d+[A-Z]?", x or ""))
    if isj(a):
        ranges = [(jnorm(m.group(1)), jnorm(m.group(2))) for m in PAIR.finditer(o)]
        mine = (jkey(a), jkey(b)) if isj(b) else (jkey(a), jkey(a))
        lo, hi = sorted(mine)
        if ranges:
            for x, y in ranges:
                xlo, xhi = sorted((jkey(x), jkey(y)))
                if lo == hi:
                    if xlo <= lo <= xhi:
                        return True
                elif xlo == xhi:
                    if lo <= xlo <= hi:
                        return True
                elif max(lo, xlo) < min(hi, xhi):
                    return True
            return False
        js = junctions(o)
        if len(js) > 1:
            xlo, xhi = sorted((jkey(js[0]), jkey(js[-1])))
            return max(lo, xlo) < min(hi, xhi)
        if len(js) == 1:
            # A junction-only record on the same endpoint can be a slip-only lane closure.
            p = jkey(js[0])
            if lo == hi:
                return p == lo
            return lo < p < hi
        return False
    if a and b:
        return a in o and b in o
    return bool(item_loc and re.sub(r"\s+", " ", item_loc.upper()).strip() == re.sub(r"\s+", " ", o).strip())


def active(c, now):
    st, en = closure_filter.parse(c.get("start")), closure_filter.parse(c.get("end"))
    return not ((st and st > now) or (en and en <= now))


def covered(g, c):
    roads = {ticker._norm_road(r.strip()) for r in str(c.get("road") or "").split(",") if r.strip()}
    if g["road"] not in roads:
        return False
    cd = direction(c)
    if not compatible(g["road"], g["direction"], cd):
        return False
    a, b = g["a"], g["b"]
    if str(c.get("sid") or "").startswith("signclosure/"):
        # Sign-only full closures store their extent as "between Jx and Jy".
        parts = [c.get("location") or ""]
    else:
        parts = [p.strip() for p in str(c.get("location") or "").split(";") if p.strip()]
    for p in parts:
        pd = DIR.search(p)
        if pd and not compatible(g["road"], g["direction"], pd.group(1).lower()):
            continue
        # A DATEX lane closure confined to a slip road does not cover a main-carriageway lane closure.
        if c.get("kind") == "lane" and not g["slip"] and re.search(r"\b(?:exit|entry|access|slip)\b", p, re.I) and not PAIR.search(p.upper()):
            continue
        if same_section(a, b, g["location"], p, g["road"]):
            return True
    # No usable location text: use proximity on the same road and direction.
    has_place = any(junctions(p) or re.search(r"\bbetween\b", p, re.I) for p in parts)
    if not has_place and g.get("lat") is not None and c.get("lat") is not None:
        return km((g["lat"], g["lon"]), (c.get("lat"), c.get("lon"))) <= 1.5
    return False


def downstream(signs, road, d, b):
    pts = [s for s in signs if s.get("lat") is not None and s.get("lon") is not None]
    if not pts:
        return None
    if b and re.fullmatch(r"J\d+[A-Z]?", b):
        end = ticker._junction_mid(road, b, "")
        if end:
            return min(pts, key=lambda s: km((s["lat"], s["lon"]), end))
    vec = {"northbound": (0, 1), "southbound": (0, -1), "eastbound": (1, 0), "westbound": (-1, 0)}.get(d)
    if road != "M25" and vec:
        return max(pts, key=lambda s: s["lon"] * math.cos(math.radians(s["lat"])) * vec[0] + s["lat"] * vec[1])
    return pts[-1]


def closed_lanes(texts):
    out = []
    for t in texts:
        for m in re.finditer(r"\bLANES?\s+(\d(?:\s*(?:AND|&|,|-)?\s*\d)*)\s+(?:IS\s+|ARE\s+)?CLOSED\b", t):
            for n in re.findall(r"\d", m.group(1)):
                v = "lane " + n
                if v not in out:
                    out.append(v)
        for m in re.finditer(r"\b(LEFT|RIGHT|SLOW|FAST|OFFSIDE|NEARSIDE|MIDDLE|CENTRE)\s+LANES?\s+(?:IS\s+|ARE\s+)?CLOSED\b", t):
            v = m.group(1).lower() + " lane"
            if v not in out:
                out.append(v)
        if re.search(r"\bHARD\s+SHOULDERS?\s+LANES?\s+(?:IS\s+)?CLOSED\b", t) and "hard shoulder" not in out:
            out.append("hard shoulder")
    return out


def in_scope(road, lat, lon, location=""):
    if road not in ticker._SE_ROADS:
        return False
    if lat is None or lon is None:
        return False
    if not sitrep.in_se_box(lat, lon, road) or sitrep.wscc_drop(road, lat, lon):
        return False
    if road == "M25" and not sitrep.m25_in_scope(location):
        return False
    return True


def build(signs, existing, closures_live, now):
    """Visible sign-only lane closures, after suppression, age filtering and de-duplication."""
    import fetch
    filtered = closure_filter.sign_input(signs or [])
    groups = {}
    for s in filtered:
        if not is_lane_closure(s):
            continue
        road, d, a, b, loc, key = section(s)
        source_road = ticker._norm_road(s.get("road"))
        lat, lon = s.get("lat"), s.get("lon")
        if not in_scope(source_road, lat, lon, s.get("location") or ""):
            continue
        if road == source_road:
            if not in_scope(road, lat, lon, s.get("location") or ""):
                continue
        else:
            mid = ticker._junction_mid(road, a, b)
            if not mid or not in_scope(road, mid[0], mid[1], loc):
                continue
        check_lat, check_lon = (lat, lon)
        if road != source_road:
            check_lat, check_lon = ticker._junction_mid(road, a, b)
        if road not in fetch.LONDON_EXEMPT and fetch.in_london(check_lat, check_lon):
            continue
        slip = bool(re.search(r"\b(?:SLIP|EXIT|ENTRY)\b", text(s.get("lines"))))
        k = (road, d, key, slip)
        g = groups.setdefault(k, {"road": road, "direction": d, "a": a, "b": b, "location": loc,
                                  "key": key, "slip": slip, "signs": []})
        g["signs"].append(s)

    out = []
    if closure_filter._state.get("active"):
        closure_filter.mark_scope("SE")
    full_signs = []
    for c in closures_live or []:
        if c.get("source") == "NH signs":
            a, b = c.get("from") or "", c.get("to") or ""
            full_signs.append({"src": "NH", "kind": "full", "full": True, "road": c.get("road"),
                               "direction": c.get("direction") or "",
                               "location": ("between %s and %s" % (a, b)) if a and b else (a or b),
                               "sid": "signclosure/%s-%s-%s" % (c.get("road"), a, b),
                               "start": c.get("start"), "lat": c.get("lat"), "lon": c.get("lon")})
    # A full closure hidden as stale must not reappear as a lane closure from another sign.
    for c in ticker.sign_closures(signs or [], filter_closures=False):
        if closure_filter.old(c.get("set_at"), now):
            a, b = c.get("from") or "", c.get("to") or ""
            full_signs.append({"src": "NH", "kind": "full", "full": True, "road": c.get("road"),
                               "direction": c.get("direction") or "",
                               "location": ("between %s and %s" % (a, b)) if a and b else (a or b),
                               "sid": "signclosure/%s-%s-%s" % (c.get("road"), a, b),
                               "start": c.get("set_at"), "lat": c.get("lat"), "lon": c.get("lon")})

    for k in sorted(groups, key=lambda v: tuple(str(x) for x in v)):
        g = groups[k]
        road, d, a, b = g["road"], g["direction"], g["a"], g["b"]
        ss = g["signs"]
        on_road = [s for s in ss if ticker._norm_road(s.get("road")) == road and s.get("lat") is not None]
        mid = None
        if a and b and re.fullmatch(r"J\d+[A-Z]?", a) and re.fullmatch(r"J\d+[A-Z]?", b):
            pa, pb = ticker._junction_mid(road, a, ""), ticker._junction_mid(road, b, "")
            if pa and pb:
                mid = ticker._junction_mid(road, a, b)
        ds = downstream(on_road or ss, road, d, b)
        pin = mid or ((ds["lat"], ds["lon"]) if ds else None)
        g["lat"], g["lon"] = pin if pin else (None, None)

        reasons = []
        for s in ss:
            r = incident(s)
            if r and r not in reasons:
                reasons.append(r)
        for s in filtered:
            sec = section(s) if not is_lane_closure(s) else None
            if sec is None:
                continue
            if (sec[0], sec[1], sec[5]) != (road, d, g["key"]):
                continue
            if closure_filter.old(s.get("set_at"), now):
                continue
            r = incident(s)
            if r and r not in reasons:
                reasons.append(r)

        start = closure_filter.earliest(*(s.get("set_at") for s in ss), now=now)
        # Keep direction in the history key so opposite carriageways age independently.
        start = closure_filter.group_time("SE", road, "lane-" + (d or "unknown") + ("-slip" if g["slip"] else ""),
                                          g["key"], "", start)
        texts = []
        for s in ss:
            tx = " / ".join(str(x).strip() for x in (s.get("lines") or []) if str(x).strip())
            if tx.upper() not in [v.upper() for v in texts]:
                texts.append(tx)
        lanes = closed_lanes([text(s.get("lines")) for s in ss])
        item = {"src": "NH", "kind": "lane", "full": False, "planned": False, "road": road, "direction": d,
                "location": g["location"], "lanes": lanes, "desc": "", "start": start, "end": None,
                "sid": "signlane/%s-%s-%s%s" % (road, d, g["key"], "-slip" if g["slip"] else ""),
                "from_signs": True, "sign_lane": True, "sign_text": " | ".join(texts),
                "signs_count": len(ss), "lat": g["lat"], "lon": g["lon"]}
        if reasons:
            item["reason"] = "; ".join(reasons)
        if closure_filter.hidden(item, now):
            print("Hidden unplanned lane closure: %s (start %s)" % (item["location"], start), file=__import__("sys").stderr)
            continue
        point = (item["lat"], item["lon"])
        if None in point or not in_scope(road, point[0], point[1], item["location"]):
            if ds and in_scope(road, ds["lat"], ds["lon"], item["location"]):
                item["lat"], item["lon"] = ds["lat"], ds["lon"]
            else:
                continue
        if any(c.get("src") == "NH" and (c.get("kind") == "lane" or (c.get("kind") == "slip" and g["slip"]))
               and active(c, now) and covered(g, c) for c in existing or []):
            continue
        if any(covered(g, c) for c in full_signs):
            continue
        out.append(item)
    return out

def _merge_datex_sections(items, signs, now):
    """Merge signal-derived DATEX lane closures for the same road, direction and section."""
    out, groups = [], {}
    filtered = closure_filter.sign_input(signs or [])
    for original in items:
        if not original.get("datex_sign_lane"):
            out.append(original)
            continue
        c = dict(original)
        c["lanes"] = list(c.get("lanes") or [])
        loc = c.get("location") or ""
        parts = [p.strip() for p in loc.split(";") if p.strip()]
        keys = []
        for p in parts:
            sec = section({"road": c.get("road"), "direction": c.get("direction"), "location": p, "lines": []})
            slip = bool(re.search(r"\b(?:exit|entry|access|slip)\b", p, re.I)) and not PAIR.search(p.upper())
            keys.append((sec[0], sec[1], sec[5], slip, bool(c.get("planned"))))
        key = tuple(sorted(set(keys), key=str))
        if key and key in groups:
            e = groups[key]
            for l in c["lanes"]:
                if l not in e["lanes"]:
                    e["lanes"].append(l)
            if c.get("sid") and c["sid"] not in e["signal_ids"]:
                e["signal_ids"].append(c["sid"])
            e["signs_count"] = len(e["signal_ids"])
            e["start"] = closure_filter.earliest(e.get("start"), c.get("start"), now=now) or e.get("start") or c.get("start")
            if c.get("upd") and (not e.get("upd") or (closure_filter.parse(c["upd"]) or now) > (closure_filter.parse(e["upd"]) or now)):
                e["upd"] = c["upd"]
            if not e.get("sign_text") and c.get("sign_text"):
                e["sign_text"] = c["sign_text"]
            if e.get("lat") is None and c.get("lat") is not None:
                e["lat"], e["lon"] = c.get("lat"), c.get("lon")
            if any(str(l).startswith("lane ") for l in e["lanes"]):
                e.pop("generic_lane", None)
            continue
        c["signal_ids"] = [c.get("sid")]
        c["signs_count"] = 1
        if key:
            groups[key] = c
        out.append(c)

    for key, c in groups.items():
        reasons = []
        for s in filtered:
            if closure_filter.old(s.get("set_at"), now):
                continue
            r = incident(s)
            if not r:
                continue
            sec = section(s)
            for k in key:
                if (sec[0], sec[1], sec[5]) == k[:3]:
                    if r not in reasons:
                        reasons.append(r)
        if reasons:
            c["reason"] = "; ".join(reasons)
        k0 = key[0]
        start = closure_filter.group_time("SE", k0[0], "datex-lane-" + (k0[1] or "unknown") + ("-slip" if k0[3] else ""),
                                          "|".join(k[2] for k in key), "", c.get("start"))
        if start:
            c["start"] = start
    return [c for c in out if not (c.get("datex_sign_lane") and closure_filter.hidden(c, now))]


# 30 Dec 2026: one event can set signals across several contiguous sections (e.g. Dartford A282 northbound).
MERGE_WINDOW = __import__("datetime").timedelta(minutes=10)
PLACE = r"(?:J\s?\d{1,2}(?:[A-Z])?|[ABM]\d{1,4}(?:\(M\))?(?:/[ABM]\d{1,4}(?:\(M\))?)*)"
TUNNEL_RX = re.compile(r"\b(LEFT|RIGHT|WEST|WESTERN|EAST|EASTERN)\s+(?:TUNNEL|BORE)\s+(?:IS\s+)?CLOS(?:ED|URE)\b")


def _dir(d):
    return str(d or "").lower().replace("anti-clockwise", "anticlockwise").strip()


def _node(v):
    v = re.sub(r"\s+", "", v.upper())
    return v


def extents(c):
    """Junction points and directed stretches named by a record or sign; None if its location is unclear."""
    road = ticker._norm_road(c.get("road"))
    loc = str(c.get("location") or "")
    parts = [p.strip() for p in loc.split(";") if p.strip()]
    nodes, edges = [], []
    for p in parts:
        u = p.upper()
        found = False
        for m in re.finditer(r"\bBETWEEN\s+(" + PLACE + r")\s+AND\s+(" + PLACE + r")\b", u):
            a, b = _node(m.group(1)), _node(m.group(2))
            edges.append((a, b))
            nodes.extend((a, b))
            found = True
        if found:
            continue
        m = PAIR.search(u)
        if m and re.search(r"\b(?:J\d|J\s)", m.group(0)):
            a, b = jnorm(m.group(1)), jnorm(m.group(2))
            edges.append((a, b))
            nodes.extend((a, b))
            continue
        m = re.search(r"\b(?:WITHIN|AT)\s+(?:THE\s+)?(" + PLACE + r")(?:\s+JUNCTION)?\b", u)
        if not m:
            m = re.search(r"\b(?:EXIT\s+(?:FOR|TO)|ACCESS\s+FROM)\s+(" + PLACE + r")\b", u)
        if not m:
            # "M25 J18 anti-clockwise exit", ignoring the road name itself.
            rest = re.sub(r"^" + ROAD + r"\b", "", u, count=1).strip()
            m = re.search(r"\b(J\d{1,2}[A-Z]?)\b", rest)
        if not m:
            return None
        nodes.append(_node(m.group(1)))
    if not nodes:
        return None
    return {"nodes": list(dict.fromkeys(nodes)), "edges": edges}


def _is_slip(c):
    loc = str(c.get("location") or "")
    parts = [p for p in loc.split(";") if p.strip()]
    return c.get("kind") == "slip" or bool(parts) and all(
        re.search(r"\b(?:exit|entry|access|slip)\b", p, re.I) and not re.search(r"\bbetween\b", p, re.I)
        for p in parts)


def tunnel_reason(legend, road, d):
    t = closure_filter.norm([legend])
    if not t or excluded_message(t):
        return ""
    ms = list(TUNNEL_RX.finditer(t))
    if len(ms) != 1 or re.search(r"\b(?:BOTH|ALL)\b", t):
        return ""
    side = {"WESTERN": "WEST", "EASTERN": "EAST"}.get(ms[0].group(1), ms[0].group(1))
    if road == "A282" and _dir(d) == "northbound":
        if side == "LEFT":
            return "Left (west) tunnel closed"
        if side == "RIGHT":
            return "Right (east) tunnel closed"
    return side.capitalize() + " tunnel closed"


def _companion(c, s, now):
    """A VMS message on the same road and direction, at or next to this closure."""
    road = ticker._norm_road(c.get("road"))
    if ticker._norm_road(s.get("road")) != road:
        return False
    d, sd = _dir(direction(c)), _dir(direction(s))
    if not d or d != sd:
        return False
    if s.get("journey") or closure_filter.old(s.get("set_at"), now):
        return False
    ids = {closure_filter.ident(x) for x in (c.get("signal_ids") or [c.get("sid")]) if x}
    exact = closure_filter.ident(s.get("sid")) in ids
    ct, st = closure_filter.parse(c.get("start")), closure_filter.parse(s.get("set_at"))
    if ct and st and abs(ct - st) > __import__("datetime").timedelta(minutes=30) and not exact:
        return False
    if exact:
        return True
    a, b = extents(c), extents(s)
    dist = 9999
    if None not in (c.get("lat"), c.get("lon"), s.get("lat"), s.get("lon")):
        dist = km((c["lat"], c["lon"]), (s["lat"], s["lon"]))
    if a and b and set(a["nodes"]) & set(b["nodes"]):
        return dist <= 5 or dist == 9999
    if not a or not b:
        return dist <= 1.0
    return False


def _tunnel_for(c, signs, now):
    road, d = ticker._norm_road(c.get("road")), direction(c)
    own = tunnel_reason(c.get("sign_text") or "", road, d)
    if own:
        return [own]
    out = []
    for s in signs:
        if _companion(c, s, now):
            r = tunnel_reason(" ".join(str(x or "") for x in s.get("lines") or []), road, d)
            if r and r not in out:
                out.append(r)
    return out


def normalize_tunnel_closures(items, signs, now):
    """Closing one tunnel bore is a partial closure, even if the signal record was classified as full or slip."""
    filtered = closure_filter.sign_input(signs or [])
    for c in items or []:
        if (c.get("src") != "NH" or c.get("planned") or not str(c.get("sid") or "").startswith("signs/")
                or c.get("kind") not in ("full", "slip", "lane")):
            continue
        # Use the record's own legend first. A neighbouring lane record can inherit a tunnel message.
        own = tunnel_reason(c.get("sign_text") or "", ticker._norm_road(c.get("road")), direction(c))
        generic_tunnel = ""
        if not own:
            import sign_tunnels
            generic = sign_tunnels.parse(c.get("sign_text") or "", ticker._norm_road(c.get("road")), direction(c))
            if generic and generic != "Both tunnels closed":
                generic_tunnel = own = generic
        if c.get("kind") in ("full", "slip") and not own:
            continue
        rs = [generic_tunnel] if generic_tunnel else _tunnel_for(c, filtered, now)
        if len(rs) != 1:
            continue
        if c.get("kind") != "lane" or c.get("datex_sign_lane"):
            c.update(kind="lane", full=False, datex_sign_lane=True, from_signs=True, generic_lane=not bool(c.get("lanes")),
                     reason=rs[0])
            c.pop("slip_from_signs", None)
            if c.get("datex_sign_lane") and not c.get("lanes"):
                c["generic_lane"] = True
    return items


def _span(group):
    edges, display = [], {}
    adj = {}
    for c in group:
        e = extents(c)
        for n in e["nodes"]:
            adj.setdefault(n, set())
            loc = str(c.get("location") or "").upper()
            display.setdefault(n, n)
        for a, b in e["edges"]:
            edges.append((a, b))
            adj[a].add(b)
            adj[b].add(a)
    if len(adj) < 2:
        return group[0].get("location")
    leaves = [n for n, ns in adj.items() if len(ns) <= 1]

    def path(a, b):
        q = [[a]]
        seen = {a}
        while q:
            p = q.pop(0)
            if p[-1] == b:
                return p
            for n in sorted(adj[p[-1]]):
                if n not in seen:
                    seen.add(n)
                    q.append(p + [n])
        return []

    best = []
    candidates = leaves if len(leaves) >= 2 else list(adj)
    for i, a in enumerate(candidates):
        for b in candidates[i + 1:]:
            p = path(a, b)
            if len(p) > len(best):
                best = p
    if len(best) < 2:
        return group[0].get("location")
    score = 0
    for a, b in edges:
        if a in best and b in best:
            score += 1 if best.index(a) < best.index(b) else -1
    if score < 0:
        best.reverse()
    c = group[0]
    head = "%s %s" % (ticker._norm_road(c.get("road")), _dir(direction(c)))
    return "%s %s to %s" % (head, display[best[0]], display[best[-1]])


def _known_reason(c):
    r = str(c.get("reason") or "").strip()
    return "" if not r or r.lower().startswith("set from roadside") else r


def merge_contiguous(items, signs, now):
    filtered = closure_filter.sign_input(signs or [])
    items = [dict(c) if (c.get("datex_sign_lane") or c.get("sign_lane")) else c for c in items]

    for c in items:
        if not c.get("datex_sign_lane"):
            continue
        tunnel = _tunnel_for(c, filtered, now)
        reasons = []
        existing = _known_reason(c)
        if existing:
            reasons.extend(x.strip() for x in existing.split(";") if x.strip())
        if len(tunnel) == 1 and tunnel[0] not in reasons:
            reasons.append(tunnel[0])
        for s in filtered:
            if not _companion(c, s, now):
                continue
            r = incident(s)
            t = text(s.get("lines"))
            if not r and not excluded_message(t) and re.search(r"\bBRIDGE\s+(?:IS\s+)?CLOSED\b", t):
                r = "Bridge closed"
            if r and r not in reasons:
                # Don't spread general incident messages across neighbouring sections beyond the existing matching.
                a, b = extents(c), extents(s)
                if a and b and set(a["nodes"]) == set(b["nodes"]):
                    reasons.append(r)
        if reasons:
            c["reason"] = "; ".join(reasons)

    def eligible(c):
        d = _dir(direction(c))
        # 30 Dec 2026: lane closures shown only on signs (sign_lane) merge the same way as DATEX signal records.
        return ((c.get("datex_sign_lane") or c.get("sign_lane")) and c.get("kind") == "lane" and not c.get("planned")
                and d in ("northbound", "southbound", "eastbound", "westbound", "clockwise", "anticlockwise")
                and closure_filter.parse(c.get("start")) is not None and extents(c) is not None)

    clusters = []
    for i, c in enumerate(items):
        if eligible(c):
            clusters.append([i])

    def joins(left, right):
        a, b = items[left[0]], items[right[0]]
        if ticker._norm_road(a.get("road")) != ticker._norm_road(b.get("road")):
            return False
        if _dir(direction(a)) != _dir(direction(b)):
            return False
        ls, rs = [items[i] for i in left], [items[i] for i in right]
        both = ls + rs
        times = [closure_filter.parse(c.get("start")) for c in both]
        if max(times) - min(times) > MERGE_WINDOW:
            return False
        reasons = { _known_reason(c) for c in both if _known_reason(c) }
        tunnels = {r for c in both for r in _known_reason(c).split("; ") if r.endswith("tunnel closed")}
        if len(tunnels) > 1:
            return False
        incidents = {r for c in both for r in _known_reason(c).split("; ")
                     if r and not r.endswith("tunnel closed")}
        if len(incidents) > 1:
            return False
        # Keep separate slip-only closures separate. A slip may join a contiguous main-carriageway event.
        if all(_is_slip(c) for c in both):
            return False
        connected = False
        for x in ls:
            for y in rs:
                ex, ey = extents(x), extents(y)
                if set(ex["nodes"]) & set(ey["nodes"]):
                    connected = True
        if not connected:
            return False
        pts = [(c["lat"], c["lon"]) for c in both if c.get("lat") is not None and c.get("lon") is not None]
        if any(km(p, q) > 8 for n, p in enumerate(pts) for q in pts[n + 1:]):
            return False
        return True

    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if joins(clusters[i], clusters[j]):
                    clusters[i] = sorted(clusters[i] + clusters[j])
                    del clusters[j]
                    changed = True
                    break
            if changed:
                break

    replace, drop = {}, set()
    for cl in clusters:
        if len(cl) < 2:
            continue
        group = [items[i] for i in cl]
        span = _span(group)
        last = None
        # Pin the merged item at the downstream-most point of the merged span (the end of the span in the direction of travel).
        m = re.search(r"\s(\S+) to (\S+)$", span or "")
        if m:
            end_node = m.group(2)
            cands = [c for c in group if end_node in extents(c)["nodes"] and not _is_slip(c) and c.get("lat") is not None]
            road0 = ticker._norm_road(group[0].get("road"))
            end_pt = ticker._junction_mid(road0, end_node, "") if re.fullmatch(r"J\d+[A-Z]?", end_node) else None
            if cands and end_pt:
                last = min(cands, key=lambda c: km((c["lat"], c["lon"]), end_pt))
            elif cands:
                last = cands[-1]
        base = dict(last or next((c for c in group if not _is_slip(c)), group[0]))
        if last is not None:
            base["lat"], base["lon"] = last["lat"], last.get("lon")
        ids, lanes, reasons, texts, locations = [], [], [], [], []

        def add(lst, values):
            for v in values:
                if v and v not in lst:
                    lst.append(v)

        for c in group:
            add(ids, c.get("signal_ids") or [c.get("sid")])
            add(lanes, c.get("lanes") or [])
            add(reasons, [x.strip() for x in _known_reason(c).split(";") if x.strip()])
            add(texts, [x.strip() for x in str(c.get("sign_text") or "").split(" | ") if x.strip()])
            add(locations, [x.strip() for x in str(c.get("location") or "").split(";") if x.strip()])
        base.update(location=span, lanes=lanes, merged_locations=locations)
        if any(c.get("datex_sign_lane") for c in group):
            base.update(signal_ids=ids, signs_count=len(ids))
        else:
            base["signs_count"] = sum(int(c.get("signs_count") or 1) for c in group)
            merged_ids = []
            add(merged_ids, [c.get("sid") for c in group])
            base["merged_sids"] = merged_ids
        base["start"] = closure_filter.earliest(*(c.get("start") for c in group), now=now) or base.get("start")
        updates = [c.get("upd") for c in group if closure_filter.parse(c.get("upd"))]
        if updates:
            base["upd"] = max(updates, key=closure_filter.parse)
        ends = [c.get("end") for c in group]
        base["end"] = None if any(not e for e in ends) else max(ends, key=lambda e: closure_filter.parse(e) or now)
        if reasons:
            base["reason"] = "; ".join(reasons)
        if texts:
            base["sign_text"] = " | ".join(texts)
        if lanes:
            base.pop("generic_lane", None)
        else:
            base["generic_lane"] = True
        if base.get("lat") is None:
            p = next((c for c in group if c.get("lat") is not None), None)
            if p:
                base["lat"], base["lon"] = p["lat"], p.get("lon")
        replace[cl[0]] = base
        drop.update(cl[1:])
    return safe_fold_causeless_signals([replace.get(i, c) for i, c in enumerate(items) if i not in drop], signs, now)


def _fold_parts(c):
    """Original sections and their extents, including the display form "A to B" used by merged items."""
    road = ticker._norm_road(str(c.get("road") or "").split(",")[0])
    locs = c.get("merged_locations") or c.get("tunnel_extent") or [c.get("location") or ""]
    out = []
    for loc in locs:
        for p in str(loc or "").split(";"):
            p = p.strip()
            if not p:
                continue
            e = extents({"road": road, "location": p})
            if not e:
                m = re.search(r"\b(" + PLACE + r")\s+(?:TO|–|—|-)\s+(" + PLACE + r")\b", p.upper())
                if m:
                    a, b = _node(m.group(1)), _node(m.group(2))
                    e = {"nodes": [a, b], "edges": [(a, b)]}
            out.append((p, e))
    return out


def _shared_nodes(a, b):
    for x in a:
        for y in b:
            if x == y or (("/" in x or "/" in y) and set(x.split("/")) & set(y.split("/"))):
                return True
    return False


def _inside_junctions(nodes, edges):
    for n in nodes:
        if not re.fullmatch(r"J\d{1,2}[A-Z]?", n):
            continue
        for a, b in edges:
            if re.fullmatch(r"J\d{1,2}[A-Z]?", a) and re.fullmatch(r"J\d{1,2}[A-Z]?", b):
                lo, hi = sorted((jkey(a), jkey(b)))
                if lo <= jkey(n) <= hi:
                    return True
    return False


def fold_causeless_signals(items, signs, now, extra=()):
    """30 Dec 2026: drop causeless signal records that belong to a simultaneous tunnel or main-carriageway closure.
    Andrew: the existing closure is left exactly as displayed; the duplicate adds no wording."""
    import sign_tunnels
    items = list(items or [])
    dirs = ("northbound", "southbound", "eastbound", "westbound", "clockwise", "anticlockwise")
    filtered = closure_filter.sign_input(signs or [])

    def road(c):
        return ticker._norm_road(str(c.get("road") or ""))

    def tunnel(c):
        return c.get("tunnel") or sign_tunnels.own_tunnel(c)

    anchors = []
    for a in items + list(extra or []):
        if a.get("src", "NH") != "NH" or a.get("planned") or not active(a, now):
            continue
        if _dir(direction(a)) not in dirs or closure_filter.parse(a.get("start")) is None:
            continue
        if a.get("kind") == "slip":
            continue
        label = tunnel(a)
        if _is_slip(a) and not label:
            continue
        if label:
            rank = 3
        elif a.get("full") or a.get("kind") == "full":
            rank = 2
        elif a.get("kind") == "lane" and (a.get("datex_sign_lane") or a.get("sign_lane") or a.get("from_signs")
                                         or a.get("merged_locations")):
            rank = 1 if (a.get("merged_locations") or len(a.get("signal_ids") or []) > 1) else 0
        else:
            continue
        anchors.append((rank, a))

    def candidate(c):
        if (c.get("src", "NH") != "NH" or c.get("planned") or c.get("full")
                or c.get("kind") not in ("slip", "lane") or not active(c, now)):
            return False
        sid = str(c.get("sid") or "")
        if not sid.startswith("signs/") or c.get("sign_lane") or c.get("slip_from_signs"):
            return False
        if _known_reason(c) or str(c.get("desc") or "").strip() or tunnel(c):
            return False
        legends = [str(c.get("sign_text") or "")]
        ids = {closure_filter.ident(x) for x in [sid] + list(c.get("signal_ids") or []) if x}
        for sign in filtered:
            if closure_filter.ident(sign.get("sid")) in ids and not sign.get("journey"):
                legends.append(" ".join(str(x or "") for x in sign.get("lines") or []))
        for legend in legends:
            t = closure_filter.norm([legend])
            if not t:
                continue
            # An explicit slip-road message is a genuine slip closure of its own.
            if re.search(r"\b(?:SLIP\w*|EXITS?|ENTRY|ENTRANCE|LINKS?)\b", t) and re.search(r"\bCLOS", t):
                return False
            if sign_tunnels.parse(legend, road(c), direction(c)):
                return False
            if any(re.search(rx, t) for rx, _ in INCIDENTS) and not excluded_message(t):
                return False
        return True

    def matches(c, a):
        if c is a or (c.get("sid") and c.get("sid") == a.get("sid")):
            return False
        if not road(c) or road(c) != road(a):
            return False
        d = _dir(direction(c))
        if d not in dirs or d != _dir(direction(a)):
            return False
        ct, at = closure_filter.parse(c.get("start")), closure_filter.parse(a.get("start"))
        if ct is None or at is None or abs(ct - at) > MERGE_WINDOW:
            return False
        dist = None
        if None not in (c.get("lat"), c.get("lon"), a.get("lat"), a.get("lon")):
            dist = km((c["lat"], c["lon"]), (a["lat"], a["lon"]))
            if dist > 8:
                return False
        cp, ap = _fold_parts(c), _fold_parts(a)
        an = {n for _, e in ap if e for n in e["nodes"]}
        ae = [edge for _, e in ap if e for edge in e["edges"]]
        if not cp or not ap:
            return dist is not None and dist <= 1.0 and bool(tunnel(a))
        for p, e in cp:
            if e and an:
                ns = set(e["nodes"])
                if _shared_nodes(ns, an) or _inside_junctions(ns, ae):
                    continue
                return False
            # Named locations (for example Hindhead) may not have junction references.
            named = any(name in p.upper() and any(name in q.upper() for q, _ in ap)
                        for name in ("DARTFORD", "HINDHEAD", "SOUTHWICK", "ROUNDHILL"))
            if named and (dist is None or dist <= 2.0):
                continue
            if dist is not None and dist <= 1.0:
                continue
            return False
        return True

    drop = set()
    for i, c in enumerate(items):
        if not candidate(c):
            continue
        slip = c.get("kind") == "slip" or _is_slip(c)
        own_merged = bool(c.get("merged_locations")) or len(c.get("signal_ids") or []) > 1
        for rank, a in sorted(anchors, key=lambda x: -x[0]):
            if not slip:
                # Lane records join tunnel closures, full closures or another merged main-carriageway event.
                if rank == 0 or (own_merged and rank < 2):
                    continue
            if matches(c, a):
                drop.add(i)
                break
    return [c for i, c in enumerate(items) if i not in drop]


def safe_fold_causeless_signals(items, signs, now, extra=()):
    try:
        return fold_causeless_signals(items, signs, now, extra)
    except Exception as ex:
        print("WARN fold causeless signal records: %s" % str(ex)[:120], file=__import__("sys").stderr)
        return items


def national_fold_causeless_signals(items, se, partial_tunnels, signs, now):
    """National list: partial tunnel and lane closures live only in the South East data, so use those as anchors."""
    import sign_tunnels
    try:
        se = se or {}
        extra = list(se.get("lanes") or [])
        for c in se.get("closures_live") or []:
            extra.append(dict(c, src="NH", kind="full", full=True, planned=False))
        for c in partial_tunnels or []:
            a = dict(c)
            a.pop("_partial_tunnel", None)
            label = sign_tunnels.own_tunnel(a)
            if label and not closure_filter.hidden(a, now):
                extra.append(sign_tunnels.mark(a, label))
        extra = [a for a in extra if active(a, now) and not closure_filter.hidden(a, now)]
        return fold_causeless_signals(items, signs, now, extra)
    except Exception as ex:
        print("WARN national fold causeless signal records: %s" % str(ex)[:120], file=__import__("sys").stderr)
        return items


def merge_datex(items, signs, now):
    merged = _merge_datex_sections(items, signs, now)
    try:
        return merge_contiguous(merged, signs, now)
    except Exception as ex:
        print("WARN merge contiguous sign lanes: %s" % str(ex)[:120], file=__import__("sys").stderr)
        return merged


def merge_sign_lanes(lanes, signs, now):
    """Merge contiguous sign-only lane closures, after they were added and de-duplicated against DATEX records."""
    try:
        return merge_contiguous(lanes, signs, now)
    except Exception as ex:
        print("WARN merge contiguous sign-only lanes: %s" % str(ex)[:120], file=__import__("sys").stderr)
        return lanes
