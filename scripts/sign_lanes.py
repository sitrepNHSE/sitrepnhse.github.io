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

def merge_datex(items, signs, now):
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
