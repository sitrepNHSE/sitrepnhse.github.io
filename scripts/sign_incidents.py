"""30 Dec 2026: reports of incidents derived from South East variable message signs.
A report confirmed by a nearby closure on the same road and direction is attached to that closure instead."""
import re
import sitrep, ticker, closure_filter as cf
import sign_lanes as sl

NEAR_KM = 2.0

WORKS_RX = re.compile(
    r"\b(?:ROAD\s*WORKS?|WORKS|TECH(?:NICAL)?\.?\s*REPAIRS?|REPAIRS?|MAINTENANCE|CONSTRUCTION|CONTRA\s*FLOW"
    r"|WORKFORCE|GRITTING|SURVEYING|LINE\s+MARKING|RESURFACING)\b")
WEATHER_RX = re.compile(
    r"\b(?:FOG\w*|ICE|ICY|SNOW\w*|RAIN\w*|HEAVY\s+RAIN|WET|WIND\w*|FLOOD\w*|WEATHER|SLIPPERY|VISIBILITY"
    r"|FROST\w*|STORM\w*|BLACK\s+ICE|AQUAPLAN\w*|THUNDER\w*)\b")
CAMPAIGN_RX = re.compile(
    r"\b(?:DART\s*CHARGE|DRINK\w*|DRUNK|DRUGS?|DRIVING\s+KILLS|KILLS?|COSTS?\s+LIVES|SAVE\s+LIVES"
    r"|PREVENT\w*|AVOID\s+ACCIDENTS?|CAUSES?\s+ACCIDENTS?|STAY\s+ALERT|TIRED\w*|FATIGUE|KEEP\s+(?:YOUR\s+)?DISTANCE"
    r"|TWO\s+SECONDS?|2\s+SECS?|SEAT\s*BELTS?|MOBILE\s+PHONES?|HAPPY|MERRY\s+CHRISTMAS|NEW\s+YEAR"
    r"|SYSTEM\s+TEST|TEST\s+MESSAGE|IF\s+YOU\b|IN\s+(?:AN?\s+)?EMERGENCY\s+CALL|REPORT\s+(?:INCIDENTS|ACCIDENTS)\s+(?:TO|BY))\b")
ENDED_RX = re.compile(
    r"\b(?:INCIDENTS?|ACCIDENTS?|OBSTRUCTIONS?|DEBRIS)\s+(?:IS\s+|HAS\s+BEEN\s+)?(?:OVER|ENDED|REMOVED|FINISHED|CLEAR)\b"
    r"|\bNO\s+(?:INCIDENTS?|ACCIDENTS?|OBSTRUCTIONS?|DEBRIS)\b|\bEND\s+OF\s+(?:INCIDENTS?|ACCIDENTS?)\b")
EXTRA = [
    (r"\b(?:VEHICLES?|LORR(?:Y|IES)|CARS?|HGVS?)\s+(?:ON\s+)?(?:FIRE|ABLAZE)\b|\bFIRE\b", "Vehicle fire"),
    (r"\bSPILL(?:AGE|ED|AGES)?\b|\bDIESEL\s+ON\b|\bOIL\s+ON\b", "Spillage"),
    (r"\b(?:ANIMALS?|HORSES?|CATTLE|SHEEP|DEER|DOGS?|COWS?|LIVESTOCK)\s+(?:ON|IN)\b|\bREPORT(?:S)?\s+OF\s+(?:ANIMALS?|HORSES?|CATTLE|SHEEP|DEER|DOGS?)\b", "Animal on road"),
    (r"\b(?:PEOPLE|PERSONS?|CHILDREN|WALKERS?)\s+(?:ON|IN)\b|\bREPORT(?:S)?\s+OF\s+(?:PEOPLE|PERSONS?|PEDESTRIANS?)\b", "Person on road"),
    (r"\bSTRANDED\b|\bBREAKDOWN\b|\bSTATIONARY\s+VEHICLES?\s+IN\s+(?:LIVE\s+)?LANES?\b", "stranded/broken down vehicle"),
    (r"\b(?:OBJECTS?|ITEMS?)\s+(?:ON|IN)\s+(?:THE\s+)?(?:ROAD|CARRIAGEWAY|MOTORWAY|LANES?)\b", "Obstruction"),
    (r"\bWRONG[\s-]*WAY\b|\bVEHICLES?\s+(?:DRIVING\s+)?(?:AGAINST|WRONG)\b", "Wrong-way vehicle"),
    (r"\bMEDICAL\s+EMERGENCY\b|\bEMERGENCY\s+(?:SERVICES|VEHICLES)\b", "Incident"),
    (r"\bBLOCKED\b", "Blocked lane"),
    (r"\bINCIDENTS?\b", "Incident"),
]
NON_INCIDENT_REPORT = re.compile(
    r"\bREPORT(?:S)?\s+OF\s+(?:(?:HEAVY|SLOW|LONG|SOME)\s+)?(?:QUEUES?|QUEUING|QUEUEING|CONGESTION|DELAYS?|TRAFFIC)\b")


def clean_lines(s):
    out = []
    for line in s.get("lines") or []:
        t = re.sub(r"\[hca\d*\]", "", str(line or ""), flags=re.I).strip()
        if t:
            out.append(t)
    return out


def detect(s):
    """Plain label for an active incident legend, otherwise ''."""
    if s.get("journey") or "travelTime" in (s.get("type") or ""):
        return ""
    lines = clean_lines(s)
    t = sl.text(lines).replace("’", "'")
    if not t or sitrep.significance(t, s.get("type") or "") == 0:
        return ""
    if sl.excluded_message(t) or any(re.search(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", x) for x in lines):
        return ""
    if re.search(r"\b(?:UNTIL|FROM|AT)\s+(?:[01]?\d|2[0-3])[0-5]\d\b", t):
        return ""
    if WORKS_RX.search(t) or CAMPAIGN_RX.search(t) or ENDED_RX.search(t):
        return ""
    import sign_tunnels
    if sign_tunnels.RX.search(cf.norm([t])):
        return ""
    if WEATHER_RX.search(t) and not re.search(r"\bINCIDENTS?\b", t):
        return ""
    corroborated = cf.corroborating_legend(dict(s, lines=lines))
    if not corroborated and not any(re.search(rx, t) for rx, _ in EXTRA):
        return ""
    # Police alone is not necessarily an incident; keep police reports and police incidents.
    for rx, label in sl.INCIDENTS:
        if label == "Police incident":
            continue
        if re.search(rx, t):
            return label
    for rx, label in EXTRA:
        if re.search(rx, t):
            return label
    if re.search(r"\bPOLICE\s+(?:INCIDENT|ACCIDENT|CLOSURE)\b|\bREPORT\s+OF\s+POLICE\b", t):
        return "Police incident"
    if re.search(r"\bREPORT(?:S)?\s+OF\b", t) and not NON_INCIDENT_REPORT.search(t):
        return "Incident"
    return ""


def _display(s):
    return " / ".join(clean_lines(s))


def _roads(c):
    return {ticker._norm_road(r.strip()) for r in str(c.get("road") or "").split(",") if r.strip()}


def _distance(a, b):
    if None in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")):
        return 9999
    return sl.km((a["lat"], a["lon"]), (b["lat"], b["lon"]))


def _incident_cause(c):
    words = " ".join(str(c.get(k) or "") for k in ("reason", "desc", "sign_text"))
    words += " " + " ".join(str(x) for x in c.get("events") or [])
    t = sl.text([words])
    return bool(re.search(r"\b(?:INCIDENTS?|ACCIDENTS?|COLLISIONS?|CRASH|OBSTRUCTIONS?|DEBRIS|STRANDED|BROKEN[\s-]*DOWN)\b", t))


def confirms(c, now):
    """Active closures can confirm a report. Unrelated planned roadworks do not confirm an incident."""
    if not sl.active(c, now):
        return False
    if c.get("kind") not in (None, "", "full", "lane", "slip", "shoulder") and not c.get("full"):
        return False
    if c.get("planned") and not _incident_cause(c):
        return False
    return True


def _match(g, ss, c):
    """(rank, distance) if closure c confirms this section, else None."""
    if (c.get("sign_tunnel_full") or (c.get("sign_lane") and c.get("tunnel"))) and c.get("merged_locations"):
        # Match against the sections where the tunnel signs are actually set.
        hits = []
        for loc in c.get("merged_locations") or []:
            part = dict(c, location=loc)
            part.pop("merged_locations", None)
            hit = _match(g, ss, part)
            if hit is not None:
                hits.append(hit)
        if hits:
            return min(hits)
    road, d = g["road"], sl._dir(g["direction"])
    if road not in _roads(c):
        return None
    cd = sl._dir(sl.direction(c))
    if not sl.compatible(road, d, cd):
        return None
    parts = [p.strip() for p in str(c.get("location") or "").split(";") if p.strip()]
    usable = []
    for p in parts:
        pd = sl.DIR.search(p)
        if pd and not sl.compatible(road, d, sl._dir(pd.group(1))):
            continue
        usable.append(p)
    if parts and not usable:
        return None
    mine = sl.extents({"road": road, "location": g["location"]}) or sl.extents(ss[0])
    # For M25, compass-labelled and clockwise-labelled records are only treated as compatible when nearby.
    dists = [_distance(s, c) for s in ss] + [_distance(g, c)]
    dist = min(dists)
    cc = dict(c, location="; ".join(usable))
    exact = sl.covered(dict(g, slip=True), cc)
    adjacent = False
    for p in usable:
        if sl.same_section(g["a"], g["b"], g["location"], p, road):
            exact = True
        other = sl.extents({"road": road, "location": p})
        if mine and other:
            a, b = set(mine["nodes"]), set(other["nodes"])
            if mine["edges"] and other["edges"]:
                me = {frozenset(e) for e in mine["edges"]}
                oe = {frozenset(e) for e in other["edges"]}
                if me & oe:
                    exact = True
            elif a & b and (not mine["edges"] or not other["edges"]):
                # Same junction, or a junction at either end of the section.
                if not mine["edges"] and not other["edges"]:
                    exact = True
            if a & b:
                adjacent = True
    m25_mixed = road == "M25" and d and cd and ((d in ("clockwise", "anticlockwise")) != (cd in ("clockwise", "anticlockwise")))
    if m25_mixed and dist > NEAR_KM:
        return None
    if exact:
        return 0, dist
    if adjacent and dist <= 8:
        return 1, dist
    if dist <= NEAR_KM:
        return 2, dist
    return None


def _label_cap(label):
    return label[:1].upper() + label[1:] if label else "Incident"


def build(signs, closures, now):
    """Return unconfirmed reports and attach confirmed report wording to the matching entries in closures."""
    import fetch
    for c in closures or []:
        previous = c.pop("incident_report", None)
        if previous and "previous_reason" in previous:
            if previous["previous_reason"] is None:
                c.pop("reason", None)
            else:
                c["reason"] = previous["previous_reason"]

    filtered = cf.sign_input(signs or [])
    groups = {}
    seen_signs = set()
    for s in filtered:
        label = detect(s)
        if not label:
            continue
        lines = clean_lines(s)
        t = sl.text(lines)
        shown = _display(s)
        start = cf.earliest(s.get("set_at"), now=now)
        sid = s.get("sid")
        if cf._state.get("active") and sid:
            start = cf.remember("v|%s|incident:%s" % (sid, cf.norm(lines)), start)
        if cf.old(start, now):
            continue
        unique = (sid, shown, s.get("location"))
        if unique in seen_signs:
            continue
        seen_signs.add(unique)

        road, d, a, b, loc, key = sl.section(s)
        source = ticker._norm_road(s.get("road"))
        lat, lon = s.get("lat"), s.get("lon")
        if not sl.in_scope(source, lat, lon, s.get("location") or ""):
            continue
        if fetch.on_old_local_stretch([source], lon):
            continue
        if road == source:
            remote = False
        else:
            remote = True
            mid = ticker._junction_mid(road, a, b)
            if not mid:
                continue
            lat, lon = mid
        if not sl.in_scope(road, lat, lon, loc or s.get("location") or ""):
            continue
        if road not in fetch.LONDON_EXEMPT and fetch.in_london(lat, lon):
            continue
        d = sl._dir(d)
        k = (road, d, key, remote)
        g = groups.setdefault(k, {"road": road, "direction": d, "a": a, "b": b, "location": loc,
                                  "key": key, "slip": False, "remote": remote, "signs": [], "labels": [], "starts": []})
        g["signs"].append(dict(s, lat=lat, lon=lon, set_at=start))
        g["labels"].append(label)
        if start:
            g["starts"].append(start)

    synthetic = []
    by_id = {}
    for n, k in enumerate(sorted(groups, key=lambda v: tuple(str(x) for x in v))):
        g = groups[k]
        ss = g["signs"]
        pin = sl.downstream(ss, g["road"], g["direction"], g["b"])
        g["lat"], g["lon"] = (pin["lat"], pin["lon"]) if pin else (None, None)
        ident = "signincident/%s-%s-%s" % (g["road"], g["direction"], g["key"])
        if ident in by_id:
            ident += "/%d" % n
        by_id[ident] = g
        # Known reason is identical so neighbouring signs describing one event with different wording still merge.
        synthetic.append({
            "src": "NH", "kind": "lane", "full": False, "planned": False, "sign_lane": True,
            "road": g["road"], "direction": g["direction"], "location": g["location"], "lanes": [],
            "start": cf.earliest(*g["starts"], now=now), "end": None, "sid": ident,
            "reason": "", "lat": g["lat"], "lon": g["lon"], "signs_count": len(ss),
        })
    merged = sl.merge_contiguous(synthetic, [], now)

    candidates = list(closures or [])

    out = []
    for m in merged:
        ids = [m["sid"]] if not m.get("merged_sids") else list(m["merged_sids"])
        if m.get("merged_sids") and m["sid"] not in ids:
            ids.append(m["sid"])
        gs = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        if not gs:
            continue
        pairs = [(s, lab) for g in gs for s, lab in zip(g["signs"], g["labels"])]
        ss = [s for s, _ in pairs]
        labels, texts, setters = [], [], []
        ordered = sorted(pairs, key=lambda p: cf.parse(p[0].get("set_at")).timestamp() if cf.parse(p[0].get("set_at")) else 0,
                         reverse=False)
        for s, lab in ordered:
            if lab not in labels:
                labels.append(lab)
            tx = _display(s)
            if tx.upper() not in [v.upper() for v in texts]:
                texts.append(tx)
            who = str(s.get("set_by") or "").strip()
            if who and who not in setters:
                setters.append(who)
        specific = [x for x in labels if x != "Incident"] or labels
        reason = "; ".join(_label_cap(x) for x in specific)
        location = m["location"]
        pin = {"lat": m.get("lat"), "lon": m.get("lon")}
        if len(gs) > 1:
            # Pin at the downstream-most sign of the merged extent.
            end = re.search(r"\s(\S+) to (\S+)$", location or "")
            end_node = end.group(2) if end else ""
            p = sl.downstream(ss, m["road"], m["direction"], end_node)
            if p:
                pin = {"lat": p["lat"], "lon": p["lon"]}
        start = cf.earliest(*(s.get("set_at") for s in ss), now=now)
        item = {
            "src": "NH", "kind": "incident", "type": "Incident", "full": False, "planned": False,
            "from_signs": True, "sign_incident": True, "confirmed": False,
            "road": m["road"], "direction": m["direction"], "location": location,
            "sid": "signincident/" + "|".join(sorted(g["key"] for g in gs)) + "/" + m["road"] + "/" + m["direction"],
            "reason": reason, "sign_text": " | ".join(texts), "signs_count": len(ss),
            "start": start, "end": None, "set_by": ", ".join(setters),
            "lat": pin["lat"], "lon": pin["lon"],
            "signs": [{"sid": s.get("sid"), "location": s.get("location"), "message": _display(s),
                       "set_at": s.get("set_at"), "set_by": s.get("set_by")} for s, _ in ordered],
        }

        def best(pool):
            found = None
            for idx, c in enumerate(pool):
                if not confirms(c, now):
                    continue
                for g in gs:
                    hit = _match(g, g["signs"], c)
                    if hit is not None:
                        score = (1 if c.get("planned") else 0, hit[0], hit[1], idx)
                        if found is None or score < found[0]:
                            found = (score, c)
            return found[1] if found else None

        target = best(candidates)
        if target is not None:
            rep = target.get("incident_report")
            if not rep:
                old_reason = target.get("reason")
                rep = {"previous_reason": old_reason, "reasons": [], "texts": [], "signs_count": 0,
                       "start": start, "set_by": []}
                target["incident_report"] = rep
            for x in specific:
                x = _label_cap(x)
                if x not in rep["reasons"]:
                    rep["reasons"].append(x)
            for x in texts:
                if x.upper() not in [v.upper() for v in rep["texts"]]:
                    rep["texts"].append(x)
            for x in setters:
                if x not in rep["set_by"]:
                    rep["set_by"].append(x)
            rep["signs_count"] += len(ss)
            rep["start"] = cf.earliest(rep.get("start"), start, now=now) or start
            rs = [x for x in rep["reasons"] if x != "Incident"] or rep["reasons"]
            wording = "%s — sign reads: %s" % ("; ".join(rs), " | ".join(rep["texts"]))
            old = str(rep["previous_reason"] or "").strip()
            if old and not old.lower().startswith("set from roadside") and old.lower() not in wording.lower():
                wording = "%s; %s" % (old, wording)
            rep["text"] = wording
            target["reason"] = wording
            continue
        out.append(item)
    return out


def ticker_items(items):
    out = []
    for x in items or []:
        loc = re.sub(r"\s+to\s+", "-", x.get("location") or x.get("road") or "", flags=re.I)
        out.append({
            "source": "NH signs", "label": "REPORT OF INCIDENT", "severity": "amber",
            "text": ticker._clean("%s: INCIDENT (SIGNS)" % loc.upper(), 140),
            "time": x.get("start"),
            "url": ("https://www.google.com/maps/@?api=1&map_action=map&center=%s,%s&zoom=15&layer=traffic" % (x["lat"], x["lon"])
                    if x.get("lat") is not None and x.get("lon") is not None else "https://seroc.uk/#sec-sign-incidents"),
            "expires": None,
        })
    return out


def add_to_ticker(tk, items):
    if not items:
        return tk
    entries = ticker_items(items)
    current = list(tk.get("items") or [])
    counts = dict(tk.get("counts") or {})
    n = int(counts.get("nh") or 0)
    n = max(0, min(n, len(current)))
    current[n:n] = entries
    counts["nh"] = n + len(entries)
    tk["items"] = current
    tk["counts"] = counts
    return tk
