"""30 Dec 2026 (Andrew): tunnel closures are lane closures and also appear on the red closure banner."""
import re
import closure_filter as cf
import sign_lanes as sl
import ticker

SIDE = r"(?:NORTHBOUND|SOUTHBOUND|EASTBOUND|WESTBOUND|WESTERN|EASTERN|NORTHERN|SOUTHERN|LEFT|RIGHT|WEST|EAST|NORTH|SOUTH)"
NORM_SIDE = {"WESTERN": "WEST", "EASTERN": "EAST", "NORTHERN": "NORTH", "SOUTHERN": "SOUTH"}
CLOSE = r"(?:CLOSED|CLOSURES?|SHUT)"
RX = re.compile(
    r"\b(?:(?P<a>" + SIDE + r")\s+)?(?:TUNNELS?|BORES?)\s+(?:(?:IS|ARE|NOW|REMAINS?)\s+)*" + CLOSE + r"\b"
    r"|\bCLOS(?:ED|URES?)\s+(?:OF\s+)?(?:THE\s+)?(?:(?P<b>" + SIDE + r")\s+)?(?:(?:DARTFORD|HINDHEAD|SOUTHWICK|ROUNDHILL)\s+)?"
    r"(?:(?P<c>" + SIDE + r")\s+)?(?:TUNNELS?|BORES?)\b"
)
DARTFORD = (51.465, 0.258)
HINDHEAD = (51.113, -0.733)


def parse(legend, road, d, datex=False):
    """Tunnel closure description, or ''. Generic signs count as one tunnel; both bores are kept separate."""
    t = cf.norm([legend or ""])
    # Canonical display wording written by this site: "Left (west) tunnel closed".
    t = re.sub(r"\b(LEFT|RIGHT) \((?:WEST|EAST)\) (?=TUNNEL|BORE)", r"\1 ", t)
    if not t:
        return ""
    if re.search(r"\b(?:EURO\s*TUNNEL|CHANNEL\s+TUNNEL|LE\s*SHUTTLE)\b", t):
        return ""
    if re.search(r"\b(?:NO|NOT)\s+(?:\w+\s+){0,2}(?:TUNNELS?|BORES?)\b|\b(?:TUNNELS?|BORES?)\s+(?:IS\s+|ARE\s+)?NOT\b", t):
        return ""
    if not datex and sl.excluded_message(t):
        return ""
    if datex and re.search(r"\b(?:TUNNELS?|BORES?)\s+(?:NOW\s+)?(?:RE-?OPEN\w*|OPEN)\b", t) and not RX.search(t):
        return ""
    ms = list(RX.finditer(t))
    if not ms:
        # DATEX can name the tunnel in the location and say "tunnel closure" separately.
        return ""
    if re.search(r"\b(?:BOTH|ALL)\s+(?:\w+\s+)?(?:TUNNELS|BORES)\b|\b(?:TUNNELS|BORES)\s+(?:ARE\s+)?CLOSED\b", t):
        # Plural without "both" is still a tunnel closure; both/all means the whole crossing or carriageway is closed.
        if re.search(r"\b(?:BOTH|ALL)\s+(?:\w+\s+)?(?:TUNNELS|BORES)\b", t):
            return "Both tunnels closed"
    sides = []
    for m in ms:
        s = m.group("a") or m.group("b") or m.group("c")
        if s:
            s = NORM_SIDE.get(s, s)
            if road == "A282" and sl._dir(d) in ("northbound", ""):
                s = {"LEFT": "LEFT (WEST)", "WEST": "LEFT (WEST)", "RIGHT": "RIGHT (EAST)", "EAST": "RIGHT (EAST)"}.get(s, s)
            label = s.lower() + " tunnel closed"
            label = label[0].upper() + label[1:]
            if label not in sides:
                sides.append(label)
    if len(sides) > 1:
        return "Both tunnels closed"
    if sides:
        return sides[0]
    return "Tunnel closed"


def explicit_single(label):
    return bool(label) and label not in ("Tunnel closed", "Both tunnels closed")


def tunnel_sides_compatible(a, b):
    return not a or not b or a == b or a == "Tunnel closed" or b == "Tunnel closed"


def roads(c):
    return {ticker._norm_road(r.strip()) for r in str(c.get("road") or "").split(",") if r.strip()}


def dist(a, b):
    if None in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")):
        return 9999
    return sl.km((a["lat"], a["lon"]), (b["lat"], b["lon"]))


def original_locations(c):
    if c.get("merged_locations"):
        return list(c["merged_locations"])
    if c.get("tunnel_extent"):
        return list(c["tunnel_extent"])
    return [p.strip() for p in str(c.get("location") or "").split(";") if p.strip()]


def own_tunnel(c):
    """Tunnel closure stated by the closure record itself."""
    known = c.get("tunnel") or ""
    if known and known != "Tunnel closed":
        return known
    road = ticker._norm_road(str(c.get("road") or "").split(",")[0])
    d = sl.direction(c)
    sign = c.get("sign_text") or ""
    found = []
    for part in str(sign).split(" | "):
        p = parse(part, road, d)
        if p and p not in found:
            found.append(p)
    if len(found) == 1:
        if found[0] != "Tunnel closed":
            return found[0]
        known = "Tunnel closed"
    if len(found) > 1:
        specific = [p for p in found if p != "Tunnel closed"]
        return specific[0] if len(specific) == 1 else "Both tunnels closed"
    datex_text = " . ".join(str(c.get(k) or "") for k in ("tunnel_datex", "desc", "reason", "location", "from", "to"))
    events = " . ".join(str(e) for e in c.get("events") or [])
    datex_text += " . " + events
    p = parse(datex_text, road, d, datex=True)
    if p:
        return p
    if known:
        return known
    if c.get("src") == "TomTom":
        # TomTom may give the location as a tunnel and the event simply as "closed".
        if any(re.fullmatch(r"(?i)\s*(road closed|closed)\s*", str(e)) for e in c.get("events") or []):
            loc = "%s %s" % (c.get("from") or "", c.get("to") or "")
            if re.search(r"(?i)\b(?:tunnel|bore)\b", loc):
                return parse(loc + " closed", road, d, datex=True)
    return ""


def named(c, texts=""):
    road = ticker._norm_road(str(c.get("road") or "").split(",")[0])
    t = (str(texts) + " " + " ".join(str(c.get(k) or "") for k in ("sign_text", "tunnel_datex", "desc", "location"))).upper()
    pt = (c.get("lat"), c.get("lon"))
    has = None not in pt
    if road == "A282" and (not has or sl.km(pt, DARTFORD) <= 12):
        return "Dartford"
    if road == "A3" and ("HINDHEAD" in t or (has and sl.km(pt, HINDHEAD) <= 10)):
        return "Hindhead"
    for name in ("Southwick", "Roundhill"):
        if name.upper() in t:
            return name
    return ""


def connected(a, b, limit=8):
    distance = dist(a, b)
    if distance > limit and distance != 9999:
        return False
    na, nb = named(a), named(b)
    if na and na == nb and distance != 9999:
        return True
    ea = sl.extents({"road": a.get("road"), "location": "; ".join(original_locations(a))})
    eb = sl.extents({"road": b.get("road"), "location": "; ".join(original_locations(b))})
    if ea and eb and set(ea["nodes"]) & set(eb["nodes"]):
        return True
    return distance <= 2.0


def directional(road, a, b):
    return sl.compatible(road, sl._dir(a), sl._dir(b))


def overlaps(ss, c):
    """Whether an existing closure covers any of these tunnel signs."""
    if not ss:
        return False
    road = ticker._norm_road(ss[0].get("road"))
    if road not in roads(c):
        return False
    sd = sl._dir(sl.direction(ss[0]))
    cd = sl._dir(sl.direction(c))
    if not directional(road, sd, cd):
        return False
    locs = original_locations(c)
    ce = sl.extents({"road": road, "location": "; ".join(locs)}) if locs else None
    for s in ss:
        distance = dist(s, c)
        name_s, name_c = named(s), named(c)
        if name_s and name_s == name_c and own_tunnel(c) and distance <= 8:
            return True
        se = sl.extents({"road": road, "location": s.get("location") or ""})
        if se and ce:
            if se["nodes"] and ce["nodes"]:
                a, b = set(se["nodes"]), set(ce["nodes"])
                if a & b and (distance <= 5 or distance == 9999):
                    if se["edges"] and ce["edges"]:
                        x = {frozenset(e) for e in se["edges"]}
                        y = {frozenset(e) for e in ce["edges"]}
                        if x & y:
                            return True
                        # Adjacent stretches at a shared junction: only when the record itself is a tunnel closure.
                        if own_tunnel(c) or c.get("datex_sign_lane"):
                            return True
                        continue
                    return True
        ids = {cf.ident(x) for x in [c.get("sid")] + list(c.get("signal_ids") or []) if x}
        if s.get("sid") and cf.ident(s.get("sid")) in ids:
            return True
        if distance <= 1.5 and (not ce or not se):
            return True
        if distance <= 1.0 and (own_tunnel(c) or c.get("datex_sign_lane")):
            return True
    return False


def full_road_wording(c):
    t = cf.norm([c.get("tunnel_datex") or "", c.get("desc") or "", c.get("sign_text") or ""])
    return bool(re.search(
        r"\b(?:ROAD|MOTORWAY|CARRIAGEWAY)\s+(?:IS\s+)?(?:FULLY\s+)?CLOSED\b"
        r"|\b(?:M\d{1,3}|A\d{1,4})\s+(?:(?:NORTH|SOUTH|EAST|WEST)BOUND\s+)?(?:IS\s+)?CLOSED\b"
        r"|\bFULL\s+(?:ROAD\s+)?CLOSURE\b|\bBOTH\s+(?:TUNNELS|BORES)\b", t))


def normalize_existing(items, signs, now):
    """Recognise DATEX tunnel descriptions while leaving genuine full road closures as full closures."""
    for c in items or []:
        if c.get("src") != "NH":
            continue
        label = own_tunnel(c)
        if not label:
            continue
        if (c.get("full") or c.get("kind") in ("full", "slip")):
            if explicit_single(label) and not full_road_wording(c):
                c.update(kind="lane", full=False)
                c.pop("slip_from_signs", None)
                if not c.get("lanes"):
                    c["generic_lane"] = True
            else:
                c["tunnel"] = label
                continue
        if c.get("kind") == "lane":
            c["tunnel"] = label
    return items


def display(c, label):
    road = ticker._norm_road(str(c.get("road") or "").split(",")[0])
    d = sl._dir(sl.direction(c))
    head = " ".join(x for x in (road, d) if x)
    name = named(c)
    if name:
        base = (head + " " + name).strip()
    else:
        base = str(c.get("location") or "").split(";")[0].strip()
        if not base and c.get("src") == "TomTom":
            base = str(c.get("from") or head)
        if not base:
            base = head
        elif road and not base.upper().startswith(road):
            base = (head + " " + base).strip()
    wording = label[:1].lower() + label[1:]
    return "%s — %s" % (base, wording)


def mark(c, label):
    c["tunnel"] = label
    c["tunnel_display"] = display(c, label)
    return c


def build(signs, existing, closures_live, now):
    """Sign-only tunnel closures, merged across contiguous sections and subordinate to NH DATEX."""
    import fetch
    filtered = cf.sign_input(signs or [])
    candidates = []
    for s in filtered:
        if s.get("journey") or "travelTime" in (s.get("type") or ""):
            continue
        raw = " / ".join(str(x or "") for x in (s.get("lines") or []))
        if re.search(r"\b\d{1,2}\s*/\s*\d{1,2}\b", raw):
            continue
        road = ticker._norm_road(s.get("road"))
        d = sl._dir(sl.direction(s))
        label = parse(raw, road, d)
        if not label or cf.old(s.get("set_at"), now):
            continue
        # A named road in the legend (e.g. "A3 TUNNEL CLOSED") identifies the affected road.
        m = re.match(r"^\s*(" + sl.ROAD + r")\s+(?:" + SIDE + r"\s+)?(?:TUNNEL|BORE)", cf.norm([raw]))
        if m:
            named_road = ticker._norm_road(m.group(1))
            if named_road != road:
                # Don't place an advance warning on a different road at the warning sign's position.
                continue
        lat, lon = s.get("lat"), s.get("lon")
        if not sl.in_scope(road, lat, lon, s.get("location") or ""):
            continue
        if fetch.on_old_local_stretch([road], lon):
            continue
        if road not in fetch.LONDON_EXEMPT and fetch.in_london(lat, lon):
            continue
        candidates.append(dict(s, road=road, _tunnel=label, _d=d))

    clusters = []
    for s in candidates:
        clusters.append([s])

    def joinable(a, b, generic=False):
        x, y = a[0], b[0]
        if (x["road"], x["_d"]) != (y["road"], y["_d"]):
            return False
        if generic:
            if x["_tunnel"] == y["_tunnel"] or not tunnel_sides_compatible(x["_tunnel"], y["_tunnel"]):
                return False
            if "Both tunnels closed" in (x["_tunnel"], y["_tunnel"]):
                return False
        elif x["_tunnel"] != y["_tunnel"]:
            return False
        if any(dist(p, q) > 10 and dist(p, q) != 9999 for p in a for q in b):
            return False
        return any(connected(p, q) for p in a for q in b)

    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if joinable(clusters[i], clusters[j]):
                    clusters[i].extend(clusters.pop(j))
                    changed = True
                    break
            if changed:
                break

    # A generic "TUNNEL CLOSED" sign joins a neighbouring specific bore when there is only one such bore.
    for cl in list(clusters):
        if not any(cl is x for x in clusters) or cl[0]["_tunnel"] != "Tunnel closed":
            continue
        targets = [x for x in clusters if x is not cl and explicit_single(x[0]["_tunnel"]) and joinable(cl, x, generic=True)]
        if len(targets) == 1:
            targets[0].extend(cl)
            clusters = [x for x in clusters if x is not cl]

    fulls = []
    for c in closures_live or []:
        fulls.append({"src": "NH", "kind": "full", "full": True, "road": c.get("road"),
                      "direction": c.get("direction") or "",
                      "location": ("between %s and %s" % (c.get("from"), c.get("to"))) if c.get("from") and c.get("to")
                                  else (c.get("location") or c.get("from") or c.get("to") or ""),
                      "lat": c.get("lat"), "lon": c.get("lon"), "start": c.get("start"), "end": None})

    out = []
    for group in clusters:
        group.sort(key=lambda s: str(s.get("sid") or s.get("location") or ""))
        first = group[0]
        road, d = first["road"], first["_d"]
        label = first["_tunnel"]
        for s in group:
            if explicit_single(s["_tunnel"]):
                label = s["_tunnel"]
                break
        both = label == "Both tunnels closed"
        pin = sl.downstream(group, road, d, "") or group[0]
        sections = []
        texts, reasons = [], []
        for s in group:
            sec = sl.section(dict(s, lines=[]))
            if sec[4] not in sections:
                sections.append(sec[4])
            tx = " / ".join(str(x).strip() for x in (s.get("lines") or []) if str(x).strip())
            if tx.upper() not in [v.upper() for v in texts]:
                texts.append(tx)
            r = sl.incident(s)
            if r and r not in reasons:
                reasons.append(r)
        location = sections[0]
        if len(group) > 1:
            ext = [{"road": road, "direction": d, "location": s.get("location") or ""} for s in group]
            if all(sl.extents(e) for e in ext):
                location = sl._span(ext) or location

        start = cf.earliest(*(s.get("set_at") for s in group), now=now)
        name = named(pin, " ".join(texts))
        if cf._state.get("active"):
            cf.mark_scope("SE")
        times = []
        for s in group:
            sec = sl.section(dict(s, lines=[]))
            key = name or sec[5]
            times.append(cf.group_time("SE", road, "lane-" + (d or "unknown") + "-tunnel-" + s["_tunnel"].lower(),
                                       key, "", start))
        start = cf.earliest(start, *times, now=now) or start

        both_kind = "full" if both else "lane"
        item = {"src": "NH", "kind": both_kind, "full": both, "planned": False, "road": road, "direction": d,
                "location": location, "lanes": [], "desc": "", "start": start, "end": None,
                "sid": "signlane/%s-%s-tunnel-%s-%s" % (road, d, re.sub(r"[^a-z]+", "-", label.lower()).strip("-"),
                                                       name or sl.section(dict(first, lines=[]))[5]),
                "from_signs": True, "sign_lane": True, "sign_text": " | ".join(texts),
                "signs_count": len(group), "lat": pin.get("lat"), "lon": pin.get("lon"),
                "merged_locations": [str(s.get("location") or "") for s in group],
                "reason": "; ".join([label] + reasons)}
        if both:
            # Both bores closed is a full closure, kept out of the ordinary lane merge.
            item.pop("sign_lane", None)
            item["sign_tunnel_full"] = True
        if cf.hidden(item, now):
            continue
        mark(item, label)
        item["location"] = item["tunnel_display"]

        covered_by = None
        for c in existing or []:
            if c.get("src") != "NH" or not sl.active(c, now):
                continue
            other = own_tunnel(c)
            if other and not tunnel_sides_compatible(label, other):
                continue
            if not overlaps(group, c):
                continue
            if c.get("full") or c.get("kind") == "full":
                covered_by = c
                break
            if other:
                covered_by = c
                break
            # An unrelated planned roadworks or slip closure must not hide a live tunnel closure.
            if c.get("planned") or c.get("kind") in ("slip", "shoulder"):
                continue
            if c.get("kind") == "lane" and (c.get("datex_sign_lane") or c.get("from_signs")):
                covered_by = c
                break
            if c.get("kind") == "lane":
                # A DATEX lane closure in the same stretch confirms the closure; DATEX takes priority.
                if any(sl.covered(_group(s), c) for s in group):
                    covered_by = c
                    break
        if covered_by is not None:
            continue
        suppressed_by_full = False
        for c in fulls:
            if not conflicts_full(c, label) and overlaps(group, c):
                suppressed_by_full = True
                break
        if suppressed_by_full:
            continue
        out.append(item)
    out.sort(key=lambda c: c["sid"])
    return out


def conflicts_full(c, label):
    other = own_tunnel(c)
    return bool(other and explicit_single(other) and explicit_single(label) and other != label)


def _group(s):
    road, d, a, b, loc, key = sl.section(dict(s, lines=[]))
    return {"road": road, "direction": d, "a": a, "b": b, "location": loc, "key": key,
            "slip": False, "lat": s.get("lat"), "lon": s.get("lon")}


def annotate(lanes, signs, now):
    """Mark authoritative and signal-derived tunnel closures before the ticker and page are written."""
    filtered = [s for s in cf.sign_input(signs or [])
                if not s.get("journey") and not cf.old(s.get("set_at"), now)]
    for c in lanes or []:
        if not sl.active(c, now):
            continue
        label = own_tunnel(c)
        if c.get("merged_locations") and label == "Tunnel closed":
            reason_label = parse(str(c.get("reason") or ""), ticker._norm_road(str(c.get("road") or "")), sl.direction(c), datex=True)
            if explicit_single(reason_label):
                label = reason_label
        if not label and c.get("src") == "NH" and not c.get("planned") and c.get("kind") == "lane":
            # A DATEX lane closure taking priority over nearby tunnel signs carries the tunnel wording.
            found = []
            for s in filtered:
                road = ticker._norm_road(s.get("road"))
                p = parse(" ".join(str(x or "") for x in s.get("lines") or []), road, sl.direction(s))
                if not p:
                    continue
                if overlaps([s], c) and (c.get("datex_sign_lane") or c.get("from_signs") or sl.covered(_group(s), c)):
                    if p not in found:
                        found.append(p)
            specific = [p for p in found if p != "Tunnel closed"]
            if len(specific) == 1:
                label = specific[0]
            elif len(specific) > 1:
                continue
            elif found:
                label = found[0]
        if label:
            mark(c, label)
    return lanes
