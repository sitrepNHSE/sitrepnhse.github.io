#!/usr/bin/env python3
"""Builds national/data.json for the National full road closures page (seroc.uk/national/, 26 Dec 2026).

Full carriageway and slip road closures on the whole National Highways strategic road network in England:
  * National Highways Road and Lane Closures (DATEX II v2): the downloads already made by fetch.py in the same
    update run are reused (no extra NH API calls).
Andrew 26 Dec 2026: National Highways closures feed only; TomTom is not used on the national page (SE page only).
Called from fetch.py at the end of each update run; a failure here never affects the South East data.json.
The NH key comes from env NH_API_KEY (or the key file) only and is never written anywhere.
"""
import json, math, os, re, sys, urllib.request, urllib.parse, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sitrep  # noqa: E402
import fetch  # noqa: E402
import matrix  # noqa: E402
import ticker  # noqa: E402
import closure_filter  # noqa: E402

OUT_DIR = os.path.join(ROOT, "national")
OUT = os.path.join(OUT_DIR, "data.json")
CAMS = os.path.join(OUT_DIR, "cameras.json")
REGIONS_FILE = os.path.join(HERE, "nh_regions.json")
UTC = dt.timezone.utc

REGIONS = ["North West", "North East / Yorkshire", "Midlands", "East", "South East", "South West"]
UPCOMING_HOURS = 12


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
        items, _ = sitrep.process_closures(pages, source, now, future_until=(now + dt.timedelta(hours=UPCOMING_HOURS)) if future else None,
                                           live_filter=True)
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
        if c.get("_started_exact"):
            item["_started_exact"] = c["_started_exact"]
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


# ---------------------------------------------------------------- national sign-only closures (28 Dec 2026)
_DIV_IDX = None
_CAMS_LIST = None
_SRN_ROADS = None

_SKIP_SIGN_RE = re.compile(
    r"\b(?:LANES?\s+CLOSURE|LANES?\s+CLOSED|\d+\s+LANES?|HARD\s+SHOULDER|NARROW\s+LANES?"
    r"|REOPEN\w*|WILL\s+(?:BE\s+)?CLOSED?|TO\s+BE\s+CLOSED|PLANNED"
    r"|NIGHT|WEEKNIGHT|WEEKEND|OVERNIGHT|TONIGHT"
    r"|\d+\s*H(?:OU)?R\s+CLOSURES?"
    r"|CLOSED\s+FROM\s+\d|\d{1,2}(?::\d{2})?\s*(?:AM|PM)"
    r"|JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC"
    r"|BLACKWALL|SILVERTOWN|ROTHERHITHE)\b",
    re.I,
)
_RD_TOK = r"(M\s?\d{1,3}|A\s?\d{1,4}(?:\s?\(M\))?|A\d{1,3}\s?M)"
_JP_TOK = r"(?:JCT\.?|JN|J)\s?(\d{1,2}\s?[A-Z]?)"
_SEP_TOK = r"\s*(?:-|–|—|TO|AND|/|&)\s*"
_DIR_OPT = r"(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+|(?:N|S|E|W)\s+|CARRIAGEWAY\s+)?"
# M42 CLOSED J3-J2 / M1 CLOSED J37-J36
_NSIG_A = re.compile(r"\b" + _RD_TOK + r"\s+" + _DIR_OPT + r"(?:IS\s+)?CLOSED\s+(?:(?:BETWEEN|FROM|AT)\s+)?" + _JP_TOK + _SEP_TOK + _JP_TOK + r"\b", re.I)
# M42 J3-J2 CLOSED / M42 J3-J2 Redditch closed / A14 J8-J3 closed
_NSIG_B = re.compile(r"\b" + _RD_TOK + r"\s+" + _DIR_OPT + _JP_TOK + _SEP_TOK + _JP_TOK + r"\s+(?:(?:[A-Z]{2,}\s+){0,2})?(?:IS\s+)?CLOSED\b", re.I)
# M69 J1 CLOSED
_NSIG_J1 = re.compile(r"\b" + _RD_TOK + r"\s+" + _DIR_OPT + _JP_TOK + r"\s+(?:(?:[A-Z]{2,}\s+){0,2})?(?:IS\s+)?CLOSED\b", re.I)
# A64 CLOSED A659 / A52 closed after A6464 / A249 CLOSED AFTER A2 / A14 closed after A143
_NSIG_AT = re.compile(r"\b" + _RD_TOK + r"\s+" + _DIR_OPT + r"(?:IS\s+)?CLOSED\s+(?:(AFTER|AT|NEAR|BY|BEFORE)\s+)?(J\d{1,2}[A-Z]?|[AM]\d{1,4}(?:\(M\))?)\b", re.I)
# EXIT CLOSED TO M42 NORTH / M1 J21A EXIT SLIP CLOSED
_NSIG_SLIP_ROAD = re.compile(r"\b" + _RD_TOK + r"\s+(?:(" + _JP_TOK + r")\s+)?(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+)?(?:EXIT|ENTRY|SLIP(?:\s+ROAD)?|LINK)\s+(?:SLIP\s+)?CLOSED\b", re.I)
_NSIG_SLIP_LOCAL = re.compile(r"\b(EXIT|ENTRY|SLIP(?:\s+ROAD)?|LINK)\s+(?:SLIP\s+)?CLOSED(?:\s+(?:TO|FOR|AT)\s+([A-Z0-9()\s]{2,24}))?", re.I)


def _load_div_idx():
    global _DIV_IDX
    if _DIV_IDX is None:
        try:
            _DIV_IDX = json.load(open(os.path.join(OUT_DIR, "diversions_index.json")))
        except Exception:
            _DIV_IDX = []
    return _DIV_IDX


def _load_cams_list():
    global _CAMS_LIST
    if _CAMS_LIST is None:
        try:
            _CAMS_LIST = json.load(open(CAMS))["cameras"]
        except Exception:
            _CAMS_LIST = []
    return _CAMS_LIST


def _srn_roads():
    global _SRN_ROADS
    if _SRN_ROADS is None:
        r = set(ticker._SE_ROADS)
        for c in _load_cams_list():
            if c and len(c) > 1 and c[1]:
                r.add(ticker._norm_road(c[1]))
        for d in _load_div_idx():
            if d.get("road"):
                r.add(ticker._norm_road(d["road"]))
        r.discard("A329(M)")
        _SRN_ROADS = r
    return _SRN_ROADS


def _vms_signs_national(pages):
    """Extract all non-travel-time VMS signs nationally without the South East filter."""
    if not pages:
        return []
    raw = matrix.raw_lines_by_controller(pages)
    out = []
    for pg in pages:
        for ctl in sitrep.get_in(pg, "D2Payload", "vmsControllerStatus", default=[]):
            cid = sitrep.get_in(ctl, "vmsControllerReference", "idG")
            for vs in ctl.get("vmsStatus", []):
                s = vs.get("vmsStatus", {})
                ext = s.get("vmsStatusExtensionG", {})
                loc = get_in = sitrep.get_in(ext, "vmsLocation", "locPointLocation", default={})
                pc = sitrep.get_in(loc, "pointByCoordinates", "pointCoordinates", default={})
                spd = loc.get("supplementaryPositionalDescription", {})
                roads = [sitrep.norm_road(x.get("roadName")) for x in spd.get("roadInformation", []) if x.get("roadName")]
                desc = spd.get("locationDescription") or ""
                m = re.match(r"\s*(A\d+\(?M?\)?|M\d+)", desc.upper())
                if m:
                    r0 = sitrep.norm_road(m.group(1))
                    if r0 not in roads:
                        roads.insert(0, r0)
                lat, lon = pc.get("latitude"), pc.get("longitude")
                for vm in s.get("vmsMessage", []):
                    mm = vm.get("vmsMessage", {})
                    vtype = ",".join(mm.get("messageInformationType", []))
                    if "travelTime" in vtype:
                        continue
                    r = raw.get(cid, {"lines": [], "size": None})
                    lines = [matrix.clean(x) for x in r["lines"]]
                    while lines and not lines[-1]:
                        lines.pop()
                    if not lines:
                        continue
                    set_at = (sitrep.p_time(mm["timeLastSet"]).astimezone(sitrep.LON).isoformat(timespec="minutes")
                              if mm.get("timeLastSet") else None)
                    direction = sitrep.display_direction(desc, sitrep.get_in(spd, "supplementaryPositionalDescriptionExtensionG", "direction"))
                    out.append({
                        "sid": cid,
                        "road": roads[0] if roads else "",
                        "direction": direction or "",
                        "location": desc,
                        "lines": lines,
                        "set_at": set_at,
                        "lat": round(lat, 5) if lat is not None else None,
                        "lon": round(lon, 5) if lon is not None else None,
                    })
    return out


def _split_legend_segments(lines):
    """Split a VMS legend on blank lines so two-closure legends (e.g. M1 + A64) parse separately."""
    segs, cur = [], []
    for ln in lines or []:
        t = (ln or "").strip()
        if not t:
            if cur:
                segs.append(" ".join(cur))
                cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(" ".join(cur))
    return segs


def _parse_national_sign_closures(sign):
    """Return list of (road, kind, from_tok, to_tok, where_text, seg_legend) for live full/slip closures on a sign."""
    lines = sign.get("lines") or []
    full_t = ticker._legend_text(lines)
    if "CLOS" not in full_t or _SKIP_SIGN_RE.search(full_t):
        return []
    srn = _srn_roads()
    found = []
    for seg in _split_legend_segments(lines):
        t = re.sub(r"\s+", " ", seg).strip().upper()
        if "CLOS" not in t or _SKIP_SIGN_RE.search(t):
            continue
        matched = False
        # 1. Slip / exit / entry / link closure naming a road
        m = _NSIG_SLIP_ROAD.search(t)
        if m:
            road = ticker._norm_road(m.group(1))
            if road in srn:
                j = ticker._norm_j(m.group(3)) if m.group(3) else ""
                where = ("at " + j + " slip") if j else "slip road"
                found.append((road, "slip", j, "", where, t))
                matched = True
        if matched:
            continue
        # 2. Junction-to-junction full closure
        for rx in (_NSIG_A, _NSIG_B):
            m = rx.search(t)
            if m:
                road = ticker._norm_road(m.group(1))
                if road in srn:
                    a, b = ticker._norm_j(m.group(2)), ticker._norm_j(m.group(3))
                    kind = "slip" if fetch.SIGN_SLIP_RE.search(t) else "full"
                    found.append((road, kind, a, b, "between %s and %s" % (a, b), t))
                    matched = True
                    break
        if matched:
            continue
        # 3. Single junction full closure (e.g. M69 J1 / CLOSED)
        m = _NSIG_J1.search(t)
        if m:
            road = ticker._norm_road(m.group(1))
            if road in srn:
                a = ticker._norm_j(m.group(2))
                kind = "slip" if fetch.SIGN_SLIP_RE.search(t) else "full"
                found.append((road, kind, a, "", "at " + a, t))
                continue
        # 4. Named road / junction closure (e.g. A64 CLOSED A659, A52 closed after A6464, A249 CLOSED AFTER A2)
        m = _NSIG_AT.search(t)
        if m:
            road = ticker._norm_road(m.group(1))
            if road in srn:
                prep = (m.group(2) or "at").lower()
                tok = ticker._norm_road(m.group(3)) if not m.group(3).upper().startswith("J") else ticker._norm_j(m.group(3)[1:])
                kind = "slip" if fetch.SIGN_SLIP_RE.search(t) else "full"
                found.append((road, kind, tok, "", "%s %s" % (prep, tok), t))
                continue
        # 5. Local slip/exit closure on the sign's own road (e.g. EXIT CLOSED / TO M42 NORTH on M1)
        m = _NSIG_SLIP_LOCAL.search(t)
        if m:
            road = ticker._norm_road(sign.get("road"))
            if road in srn:
                s_kind = m.group(1).lower()
                dest = (m.group(2) or "").strip()
                dest_clean = re.sub(r"\s+", " ", dest).title() if dest else ""
                # keep road numbers uppercase in dest_clean (e.g. M42 North)
                dest_clean = re.sub(r"\b([am]\d+(?:\(m\))?)\b", lambda mm: mm.group(1).upper(), dest_clean, flags=re.I)
                where = ("%s to %s" % (s_kind, dest_clean)) if dest_clean else (s_kind + " slip")
                found.append((road, "slip", dest or s_kind.upper(), "", where, t))
    return found


def _junc_label(label, road):
    """Junction token from a diversion endpoint label, only if it belongs to this road.
    'J3' -> 'J3'; 'A14 J8' -> 'J8' on the A14; 'M1 J19' on the A14 -> None."""
    s = re.sub(r"\s+", "", (label or "").upper())
    m = re.fullmatch(r"(?:([AM]\d+(?:\(M\))?))?(J\d+[A-Z]?)", s)
    if not m:
        return None
    if m.group(1) and m.group(1) != road:
        return None
    return m.group(2)


def _junction_point(road, junc):
    """(lat, lon) of one junction on a road, from diversion route ends, else cameras labelled as that junction."""
    pts = []
    for d in _load_div_idx():
        if d.get("road") != road or not d.get("ends"):
            continue
        if _junc_label(d.get("from"), road) == junc:
            pts.append((d["ends"][0][1], d["ends"][0][0]))
        if len(d["ends"]) >= 2 and _junc_label(d.get("to"), road) == junc:
            pts.append((d["ends"][-1][1], d["ends"][-1][0]))
    rx = re.compile(r"^\s*" + re.escape(junc) + r"\b", re.I)
    cams = [(c[4], c[5]) for c in _load_cams_list() if len(c) >= 6 and c[1] == road and rx.search(c[2] or "")]
    # A camera labelled as the junction itself is more reliable than a diversion end, which can be the far end of a long route.
    if cams:
        pts = cams
    if not pts:
        return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _named_point(road, tok):
    """(lat, lon) where a named road meets this road, from diversion descriptions, else known public geometry."""
    tok = (tok or "").upper()
    if not tok:
        return None
    rx = re.compile(r"\b" + re.escape(tok) + r"\b", re.I)
    pts = []
    for d in _load_div_idx():
        if d.get("road") == road and d.get("ends") and rx.search(d.get("desc") or ""):
            pts.append((sum(e[1] for e in d["ends"]) / len(d["ends"]), sum(e[0] for e in d["ends"]) / len(d["ends"])))
    if pts:
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    # A249 meets the M2 / A2 corridor at Stockbury (markerposts/data/area34_a249.json).
    if road == "A249" and tok == "A2":
        try:
            p = json.load(open(os.path.join(ROOT, "markerposts", "data", "area34_a249.json")))["ends"]["stockbury"]
            return (p[0], p[1])
        except Exception:
            return None
    # A143 meets the A14 at Bury St Edmunds (OpenStreetMap).
    if road == "A14" and tok == "A143":
        return (52.2410, 0.7115)
    return None


def _pin_national_closure(road, a, b, on_road, all_signs):
    """Best (lat, lon) for a national sign-only closure. Never falls back to a sign on another road."""
    # 1. On-road sign inside the closed junction stretch
    na, nb = ticker._jnum(a), ticker._jnum(b)
    if na is not None and nb is not None:
        lo, hi = min(na, nb), max(na, nb)
        for s in on_road:
            js = [int(x) for x in re.findall(r"\bJ(\d+)", s.get("location") or "")]
            if js and lo <= min(js) and max(js) <= hi and s.get("lat") is not None:
                return round(s["lat"], 4), round(s["lon"], 4)
    # 2. SE gazetteer midpoint
    mid = ticker._junction_mid(road, a, b)
    if mid:
        return round(mid[0], 4), round(mid[1], 4)
    # 3. Junction points from national diversion ends / cameras
    pts = []
    for tok in (a, b):
        if not tok:
            continue
        t = re.sub(r"\s+", "", tok.upper())
        p = _junction_point(road, t) if re.fullmatch(r"J\d+[A-Z]?", t) else _named_point(road, t)
        if p:
            pts.append(p)
    if pts:
        return round(sum(p[0] for p in pts) / len(pts), 4), round(sum(p[1] for p in pts) / len(pts), 4)
    # 4. A sign on the closed road itself, if it is not far from the stretch when that is known.
    for s in on_road:
        if s.get("lat") is not None and s.get("lon") is not None:
            return round(s["lat"], 4), round(s["lon"], 4)
    # No reliable point: leave unpinned rather than pin the sign that merely displays the message.
    return None, None


def _feed_has_closure(feed_closures, road, a, b, kind):
    """True if the NH DATEX feed already lists a closure on the same road and junction(s)."""
    toks = [t for t in (a, b) if t and re.match(r"^(?:J\d+[A-Z]?|[AM]\d+(?:\(M\))?)$", t, re.I)]
    for c in feed_closures or []:
        roads = {ticker._norm_road(r) for r in str(c.get("road") or "").split(",") if r.strip()}
        if road not in roads:
            continue
        loc = (c.get("location") or "").upper()
        if toks:
            if any(re.search(r"\b" + re.escape(t.upper()) + r"\b", loc) for t in toks):
                return True
        elif c.get("kind") == kind:
            return True
    return False


def _national_sign_closures(vms_pages, feed_closures):
    """Derive current sign-only full and slip closures nationally, filtered to NH England SRN."""
    signs = closure_filter.sign_input(_vms_signs_national(vms_pages))
    closure_filter.mark_scope("national")
    groups = {}
    for s in signs:
        for road, kind, a, b, where, seg_t in _parse_national_sign_closures(s):
            key = (road, kind, frozenset(x for x in (a, b) if x))
            g = groups.setdefault(key, {
                "road": road, "kind": kind, "orders": {}, "where": where, "dirs": {},
                "n": 0, "on_road": [], "all_signs": [], "set_at": None, "legend": seg_t,
            })
            g["n"] += 1
            if a or b:
                g["orders"][(a, b, where)] = g["orders"].get((a, b, where), 0) + 1
            if len(seg_t) > len(g["legend"]):
                g["legend"] = seg_t
            if s.get("lat") is not None:
                g["all_signs"].append(s)
            if ticker._norm_road(s.get("road")) == road:
                dm = ticker._DIR_RX.search(s.get("location") or "") or ticker._DIR_RX.search(s.get("direction") or "")
                if dm:
                    d = dm.group(1).lower().replace("anticlockwise", "anti-clockwise")
                    g["dirs"][d] = g["dirs"].get(d, 0) + 1
                if s.get("lat") is not None:
                    g["on_road"].append(s)
            if closure_filter._state["active"]:
                g["set_at"] = closure_filter.earliest(g["set_at"], s.get("set_at"))
            elif s.get("set_at") and (g["set_at"] is None or s["set_at"] < g["set_at"]):
                g["set_at"] = s["set_at"]
    out = []
    for g in groups.values():
        a, b, where = "", "", g["where"]
        if g["orders"]:
            (a, b, where), _ = sorted(g["orders"].items(), key=lambda kv: -kv[1])[0]
        legacy = "signclosure/%s-%s-%s" % (g["road"], a, b)
        g["set_at"] = closure_filter.group_time("national", g["road"], g["kind"], a, b, g["set_at"], legacy)
        if _feed_has_closure(feed_closures, g["road"], a, b, g["kind"]):
            continue
        direction = sorted(g["dirs"].items(), key=lambda kv: -kv[1])[0][0] if g["dirs"] else ""
        lat, lon = _pin_national_closure(g["road"], a, b, g["on_road"], g["all_signs"])
        if lat is not None and g["road"] not in fetch.LONDON_EXEMPT and fetch.in_london(lat, lon):
            continue
        region, england = locate(lat, lon)
        if not england:
            continue
        item = {
            "src": "NH", "kind": g["kind"], "full": g["kind"] == "full", "planned": False,
            "road": g["road"], "direction": direction, "location": where,
            "lanes": [], "desc": "", "start": g["set_at"], "end": None,
            "sid": "signclosure/%s-%s-%s" % (g["road"], a, b),
            "from_signs": True, "sign_text": g["legend"], "signs_count": g["n"],
            "region": region or "Other",
        }
        if lat is not None:
            item["lat"], item["lon"] = lat, lon
        out.append(item)
    return out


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
        cands |= fetch.step_cameras(os.path.join(OUT_DIR, "cam_steps.json"), set(cands))
        cands -= set(dead or [])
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
def build(now, captured, se_status=None, vms_pages=None):
    os.makedirs(OUT_DIR, exist_ok=True)
    closure_filter.prepare(now, vms_pages if vms_pages is not None else fetch.CAPTURED_VMS)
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
    allc = closures
    # 26 Dec 2026: sign-derived closures say what the sign shows (slip road -> kind "slip") and are marked from_signs.
    try:
        se_signs = json.load(open(os.path.join(ROOT, "data.json"))).get("signs") or []
    except Exception:
        se_signs = []
    try:
        fetch.label_sign_closures(allc, {s.get("sid"): s.get("lines") for s in se_signs}, national_fallback=True,
                                  previous=fetch.previous_sign_texts((OUT, "closures"), (os.path.join(ROOT, "data.json"), "lanes")))
    except BaseException as ex:
        print("WARN national sign closures", (str(ex)[:60] or type(ex).__name__), file=sys.stderr)
    if not closure_filter._state.get("suppression_checked"):
        closure_filter.update_suppression(un_pages)
        closure_filter._state["suppression_checked"] = True
    partial_tunnels = []
    # A single closed tunnel bore is a partial closure, shown on the South East page as a lane closure.
    try:
        import sign_lanes
        for c in allc:
            if (c.get("src") == "NH" and not c.get("planned") and str(c.get("sid") or "").startswith("signs/")
                    and sign_lanes.tunnel_reason(c.get("sign_text") or "", ticker._norm_road(c.get("road")), c.get("direction"))):
                c["_partial_tunnel"] = True
        partial_tunnels = [dict(c) for c in allc if c.get("_partial_tunnel")]
        allc = [c for c in allc if not c.get("_partial_tunnel")]
    except Exception as ex:
        print("WARN national tunnel closures", str(ex)[:80], file=sys.stderr)
    closure_filter.adjust_datex(allc, available=un_pages is not None)
    # 28 Dec 2026 (Andrew): add roadside-sign-only full and slip closures nationally when not yet in the DATEX feed.
    try:
        vp = vms_pages if vms_pages is not None else fetch.CAPTURED_VMS
        if vp:
            allc.extend(_national_sign_closures(vp, allc))
    except BaseException as ex:
        print("WARN national sign-only closures", (str(ex)[:60] or type(ex).__name__), file=sys.stderr)
    # Filter only after deduplication so a hidden DATEX closure cannot reappear as a sign-only closure.
    allc = closure_filter.visible(allc, now)
    try:
        import sign_lanes
        se_data = closure_filter.load(os.path.join(ROOT, "data.json"), {}) or {}
        all_signs = list(closure_filter._state.get("vms_signs") or []) or se_signs
        allc = sign_lanes.national_fold_causeless_signals(allc, se_data, partial_tunnels, all_signs, now)
    except Exception as ex:
        print("WARN national duplicate signals", (str(ex)[:120] or type(ex).__name__), file=sys.stderr)
    closure_filter.strip_internal(allc)
    closure_filter.save_safely()
    rank = lambda x: (0 if not x["planned"] else 1, x["road"])
    allc.sort(key=rank)
    upcoming.sort(key=lambda x: (x["start"] or "", x["road"]))
    by_region = {r: {"unplanned": 0, "planned": 0, "upcoming": 0} for r in REGIONS}
    for c in allc:
        by_region.setdefault(c["region"], {"unplanned": 0, "planned": 0, "upcoming": 0})
        by_region[c["region"]]["planned" if c["planned"] else "unplanned"] += 1
    for c in upcoming:
        by_region.setdefault(c["region"], {"unplanned": 0, "planned": 0, "upcoming": 0})
        by_region[c["region"]]["upcoming"] += 1
    body = {"region": "National Highways England", "status": status,
            "counts": {"closures": len(allc), "unplanned": sum(1 for c in allc if not c["planned"]),
                       "planned": sum(1 for c in allc if c["planned"]),
                       "full": sum(1 for c in allc if c["kind"] == "full"), "slip": sum(1 for c in allc if c["kind"] == "slip"),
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
    vp, _ = sitrep.dedupe_vms_pages(api.pages(sitrep.HOST + "/dvms/v1.0/vms"))
    build(now, cap, vms_pages=vp)
