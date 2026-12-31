"""Shared live-site filter for old unplanned full and slip road closures, suppressed signs and faulty signs.
History persists in closure_history.json, which the update workflow commits, including closures that are hidden."""
import datetime as dt
import json, os, re, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SUPPRESSED_FILE = os.path.join(HERE, "suppressed_signs.json")
NATIONAL_FILE = os.path.join(ROOT, "national", "data.json")
SE_FILE = os.path.join(ROOT, "data.json")
TIMES_FILE = os.path.join(ROOT, "tm-check", "times.json")
HISTORY_FILE = os.path.join(ROOT, "closure_history.json")
UTC = dt.timezone.utc
LON = ZoneInfo("Europe/London")
STALE_UNPLANNED_DAYS = 5
GRACE = dt.timedelta(minutes=15)
HISTORY = "closure_first_seen"

_state = {"now": None, "signs": {}, "history": {}, "suppressed": set(), "active": False}


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def parse(s):
    if not s or not isinstance(s, str):
        return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None
    return t.astimezone(UTC)


def earliest(*values, now=None):
    now = now or _state.get("now") or dt.datetime.now(UTC)
    ts = [parse(v) for v in values]
    ts = [t for t in ts if t is not None and t <= now]
    return min(ts).astimezone(LON).isoformat(timespec="seconds") if ts else None


def old(s, now=None):
    now = now or _state.get("now") or dt.datetime.now(UTC)
    t = parse(s)
    return t is not None and now.astimezone(UTC) - t > dt.timedelta(hours=24 * STALE_UNPLANNED_DAYS)


def norm(lines):
    t = " ".join(str(x or "") for x in (lines or []))
    t = re.sub(r"\[hca\d*\]", "", t)
    return " ".join(t.replace("/", " ").upper().split())


def ident(s):
    s = str(s or "").strip().upper()
    if s.startswith("SIGNS/"):
        s = s[6:]
    return s


def address(s):
    """Geographic address, e.g. signs/A2-M8420A and A2/8420A -> A2/8420A."""
    s = ident(s)
    m = re.fullmatch(r"([AM]\d+(?:\(M\))?)[-/][MS]?(\d+[A-Z]*)", s)
    return m.group(1) + "/" + m.group(2) if m else s


def is_fault(status):
    s = re.sub(r"[^a-z]", "", str(status or "").lower())
    return s in {"notworking", "fault", "faulty", "faulted", "failed", "failure", "offline",
                 "outofservice", "outoforder", "unavailable", "communicationfailure",
                 "communicationlost", "nocommunication", "lostcomms", "error"}


def get(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _lines(mm):
    out = []
    for da in mm.get("displayAreaSettings", []) or []:
        items = []
        for tl in get(da, "displayAreaSettings", "vmsTextDisplay", "textLine") or []:
            items.append((tl.get("lineIndex", 0), get(tl, "textLine", "textLine") or ""))
        out.extend(t for _, t in sorted(items))
    return out


def remember(key, *values):
    """Record a reliable time for a continuously present closure message; never invent a start time."""
    now = _state["now"]
    h = _state["history"]
    prev = h.get(key)
    if prev and prev.get("gone"):
        gone = parse(prev["gone"])
        if gone and now - gone > GRACE:
            prev = None
    first = earliest(prev.get("since") if prev else None, *values, now=now)
    if first:
        h[key] = {"since": first, "gone": None}
        _state["seen"].add(key)
    return first


def prepare(now, pages):
    import matrix
    if _state["active"]:
        _state["now"] = now
        if pages and not _state.get("has_vms"):
            # National fallback may supply signs that were unavailable during the SE run.
            pass
        else:
            return
        _state["pages"] = pages
        _state["has_vms"] = True
    else:
        saved = load(HISTORY_FILE, None)
        national = load(NATIONAL_FILE, {}) or {}
        se = load(SE_FILE, {}) or {}
        history = {}
        if isinstance(saved, dict):
            history = {k: dict(v) for k, v in saved.items() if isinstance(v, dict)}
        suppressed = load(SUPPRESSED_FILE, {}) or {}
        sup = set()
        import suppression
        sst = suppression.state()
        entries = {}
        for k, v in suppressed.items():
            if suppression.is_lifted(k, v, sst):
                continue
            entries[k] = v
            sup.add(ident(k))
            eid = suppression.entry_id(k, v)
            if (isinstance(v, dict) and v.get("fingerprint")) or eid in sst["captured"]:
                # Exact devices only: an S signal and an M variable message sign can share a geographic address.
                continue
            if "/" in str(k) and not str(k).lower().startswith("signs/"):
                sup.add(address(k))
            if isinstance(v, dict) and v.get("address"):
                sup.add(address(v["address"]))
        seed = {}
        if saved is None:
            for items in (national.get("closures") or [], se.get("lanes") or []):
                for c in items:
                    if str(c.get("sid") or "").startswith("signclosure/") and c.get("start"):
                        seed[c["sid"]] = earliest(seed.get(c["sid"]), c["start"], now=now)
        _state.update(now=now, history=history, signs={}, suppressed=sup, suppression_entries=entries, active=True, pages=pages,
                      seen=set(), has_vms=bool(pages), has_datex=False, seed=seed, scopes=set())
        if not pages:
            return
    tm = (load(TIMES_FILE, {}) or {}).get("items") or {}
    tracked = {}
    for k, v in tm.items():
        if not k.startswith("v|") or not isinstance(v, list) or len(v) < 2:
            continue
        parts = k.split("|", 2)
        gone = parse(v[1])
        if gone and now - gone > GRACE:
            continue
        if len(parts) == 3:
            kk = (parts[1], norm([parts[2]]))
            t = earliest(tracked.get(kk), v[0], now=now)
            if t:
                tracked[kk] = t

    try:
        _state["vms_signs"] = _vms_signs(pages) if pages else []
    except Exception as ex:
        _state["vms_signs"] = []
        _state["has_vms"] = False
        print("WARN corroborating signs", str(ex)[:80], file=sys.stderr)
    raw = matrix.raw_lines_by_controller(pages or [])
    statuses = {}
    for pg in pages or []:
        for ctl in get(pg, "D2Payload", "vmsControllerStatus") or []:
            cid = get(ctl, "vmsControllerReference", "idG")
            info = _state["signs"].setdefault(cid, {"times": [], "fault": False, "lines_time": None})
            for vs in ctl.get("vmsStatus", []) or []:
                st = vs.get("vmsStatus", {}) or {}
                statuses.setdefault(cid, []).append(is_fault(st.get("workingStatus")))
                ext = get(st, "vmsStatusExtensionG", "externalIdentifier")
                if ext:
                    info["address"] = address(ext)
                for m in st.get("vmsMessage", []) or []:
                    mm = m.get("vmsMessage", {}) or {}
                    if "travelTime" in ",".join(mm.get("messageInformationType", []) or []):
                        continue
                    text = norm(_lines(mm))
                    if "CLOS" not in text:
                        continue
                    displayed = norm((raw.get(cid) or {}).get("lines") or [])
                    # The existing parsers display the controller's last message; ignore a different earlier message's time.
                    feed = mm.get("timeLastSet")
                    if displayed and text != displayed:
                        continue
                    t = remember("v|%s|%s" % (cid, text), feed, tracked.get((cid, text)))
                    feed_t = earliest(feed, now=now)
                    info["times"].append(t or feed_t)
    for cid, vals in statuses.items():
        _state["signs"][cid]["fault"] = bool(vals) and all(vals)

def update_suppression(closure_pages=None):
    """Lift manual suppressions whose recorded setting has cleared or changed."""
    if not _state["active"]:
        return
    import suppression
    entries = _state.get("suppression_entries") or {}
    if not entries:
        return
    st = suppression.state()
    before = json.dumps(st, sort_keys=True)
    pages = _state.get("pages")
    snap = suppression.snapshot(pages, closure_pages, _state["now"])
    now = _state["now"]
    for k, v in list(entries.items()):
        eid = suppression.entry_id(k, v)
        fp = v.get("fingerprint") if isinstance(v, dict) else None
        fp = fp or st["captured"].get(eid)
        if not fp:
            # Entries added by hand without a fingerprint capture the first complete live state.
            if snap["vms"] is None or snap["datex"] is None:
                continue
            fp = suppression.capture(k, snap)
            if fp:
                st["captured"][eid] = fp
                reason = None
            else:
                reason = "sign or signal is no longer set"
        else:
            reason = suppression.change(fp, k, snap)
        if reason:
            vv = v if isinstance(v, dict) else {}
            lifted = {"sid": k, "note": vv.get("note", ""), "date_added": vv.get("date_added"),
                      "fingerprint": fp, "entry": eid,
                      "lifted_at": now.astimezone(LON).isoformat(timespec="seconds"), "reason": reason}
            st["lifted"].append(lifted)
            st["captured"].pop(eid, None)
            entries.pop(k, None)
            print("::notice::Suppression lifted: %s: %s" % (k, reason))
            _clear_lifted_history(k, closure_pages, pages)
    # Keep every lifted entry still referenced by the configuration, plus the latest 50 removed ones.
    configured = {suppression.entry_id(k, v) for k, v in (load(SUPPRESSED_FILE, {}) or {}).items()}
    recent = [x for x in st["lifted"] if x.get("entry") not in configured][-50:]
    st["lifted"] = [x for x in st["lifted"] if x.get("entry") in configured or x in recent]
    st["captured"] = {k: v for k, v in st["captured"].items() if k in configured}
    sup = set()
    for k, v in entries.items():
        sup.add(ident(k))
        if (isinstance(v, dict) and v.get("fingerprint")) or suppression.entry_id(k, v) in st["captured"]:
            continue
        if "/" in str(k) and not str(k).lower().startswith("signs/"):
            sup.add(address(k))
        if isinstance(v, dict) and v.get("address"):
            sup.add(address(v["address"]))
    _state["suppressed"] = sup
    if json.dumps(st, sort_keys=True) != before:
        suppression.write(suppression.STATE_FILE, st)


def _clear_lifted_history(k, closure_pages, pages):
    """A new setting must not inherit the age of the stuck setting that was suppressed."""
    h = _state["history"]
    kid = ident(k)
    locations = []
    for key in list(h):
        parts = key.split("|", 2)
        if parts[0] in ("d", "v") and len(parts) == 3 and ident(parts[1]) == kid:
            del h[key]
            _state["seen"].discard(key)
    import sign_lanes
    groups = set()
    for p in closure_pages or []:
        for sit in get(p, "D2Payload", "situation") or []:
            if ident(sit.get("idG")) == kid:
                for rec in sit.get("situationRecord") or []:
                    for r in rec.values():
                        if isinstance(r, dict):
                            import sitrep
                            for seg in sitrep.segments(r):
                                locations.append((seg.get("road"), sitrep.display_direction(seg.get("desc"), seg.get("direction")) or "",
                                                  seg.get("desc") or ""))
    for p in pages or []:
        for ctl in get(p, "D2Payload", "vmsControllerStatus") or []:
            if ident(get(ctl, "vmsControllerReference", "idG")) == kid:
                import sitrep
                for vs in ctl.get("vmsStatus") or []:
                    spd = get(vs, "vmsStatus", "vmsStatusExtensionG", "vmsLocation", "locPointLocation",
                              "supplementaryPositionalDescription") or {}
                    desc = spd.get("locationDescription") or ""
                    m = re.match(r"\s*(A\d+(?:\(M\))?|M\d+)", desc.upper())
                    if m:
                        locations.append((m.group(1), sitrep.display_direction(desc, None) or "", desc))
    for road, d, loc in locations:
        road = sign_lanes.ticker._norm_road(road)
        sec = sign_lanes.section({"road": road, "direction": d, "location": loc, "lines": []})
        d0 = sec[1] or "unknown"
        for slip in ("", "-slip"):
            for kind in ("datex-lane-", "lane-"):
                groups.add("g|SE|%s|%s|%s" % (road, kind + d0 + slip, str(sec[5]).upper()))
    for key in groups:
        h.pop(key, None)
        _state["seen"].discard(key)
        _state.get("seed", {}).pop(key, None)


def excluded_sign(sid):
    if not sid:
        return False
    info = _state["signs"].get(sid) or {}
    sup = _state["suppressed"]
    return ident(sid) in sup or address(sid) in sup or (bool(info.get("address")) and info["address"] in sup) or bool(info.get("fault"))


def sign_input(signs):
    """Copy of signs used only to derive closures. The published list of signs itself remains unchanged."""
    if not _state["active"]:
        return signs
    out = []
    for s in signs or []:
        sid = s.get("sid")
        if excluded_sign(sid):
            continue
        info = _state["signs"].get(sid) or {}
        t = earliest(s.get("set_at"), *info.get("times", []), now=_state["now"])
        x = dict(s)
        # Do not use sign timestamps as a substitute where the existing parser has no time and no history exists.
        if t:
            x["set_at"] = t
        else:
            x["set_at"] = None
        out.append(x)
    return out


def group_time(scope, road, kind, a, b, start, legacy_id=None):
    if not _state["active"]:
        return start
    tokens = sorted({str(x).upper() for x in (a, b) if x})
    key = "g|%s|%s|%s|%s" % (scope, road, kind, "|".join(tokens))
    seed = (_state.get("seed") or {}).get(legacy_id) if legacy_id else None
    _state["scopes"].add(scope)
    return remember(key, start, seed)


def mark_scope(scope):
    if _state["active"]:
        _state["scopes"].add(scope)


def in_scope(c):
    return not c.get("planned") and bool(c.get("full") or c.get("kind") in ("full", "slip") or c.get("sign_lane") or c.get("datex_sign_lane"))


def hidden(c, now=None):
    if not in_scope(c):
        return False
    sid = str(c.get("sid") or "")
    if c.get("from_signs") and sid.startswith("signs/") and excluded_sign(sid):
        return True
    if old(c.get("_age_start") or c.get("start"), now):
        return True
    return stale_signal(c, now)


def adjust_datex(items, available=True):
    """Use the earliest reliable time for unplanned DATEX closures set from signs."""
    if not _state["active"]:
        return items
    if available:
        _state["has_datex"] = True
    for c in items:
        exact = c.pop("_started_exact", None)
        if not in_scope(c) or c.get("src") != "NH":
            continue
        base = exact if exact is not None else c.get("start")
        sid = str(c.get("sid") or "")
        if (c.get("from_signs") or c.get("datex_sign_lane")) and sid.startswith("signs/"):
            info = _state["signs"].get(sid) or {}
            # Signals can refresh their DATEX start time while the same closure remains active.
            key = "d|%s|%s|%s" % (sid, c.get("road"), c.get("kind"))
            t = remember(key, base, *info.get("times", []))
            if t:
                base = t
        if base:
            c["_age_start"] = base
            old_t, new_t = parse(c.get("start")), parse(base)
            if old_t is None or (new_t is not None and new_t < old_t):
                c["start"] = new_t.astimezone(LON).isoformat(timespec="minutes") if new_t else c.get("start")
    return items


def strip_internal(items):
    for c in items or []:
        c.pop("_age_start", None)
        c.pop("_started_exact", None)


def visible(items, now=None):
    out = []
    for c in items:
        if hidden(c, now):
            print("Hidden unplanned closure: %s %s (start %s)" % (c.get("road"), c.get("location"), c.get("start")), file=sys.stderr)
        else:
            out.append(c)
    return out


def related(c, road, tokens=(), legend=""):
    """Whether a sign or secondary closure refers to the same stretch as a hidden closure."""
    roads = {r.strip().upper().replace(" ", "") for r in str(c.get("road") or "").split(",") if r.strip()}
    if road not in roads:
        return False
    text = " ".join(str(c.get(k) or "") for k in ("location", "sign_text", "from", "to")).upper()
    want = {str(t).upper().replace(" ", "") for t in tokens if t}
    have = set(re.findall(r"\b(?:J\d+[A-Z]?|[AM]\d+[A-Z]?)\b", re.sub(r"\bJ\s+(\d)", r"J\1", text)))
    have.discard(road)
    if want & have:
        return True
    if legend and c.get("sign_text") and norm([legend]) == norm([c["sign_text"]]):
        return True
    # If the hidden feed record has no junction reference, avoid recreating it from another source on that road.
    return not have


# 30 Dec 2026 (Andrew): leftover unplanned closure records set from roadside signals (situation id "signs/...", reason
# "set from roadside signs/signals - no cause given") can stay "active" in NH's feed long after the event has cleared.
# Such a record is hidden automatically once it is stale and no variable message sign nearby still reports a closure or
# incident. Manual suppression and the 5-day rule are unchanged.
STALE_SIGNAL_CREATED = dt.timedelta(minutes=30)   # record must be at least this old (since creation)
STALE_SIGNAL_UPDATED = dt.timedelta(minutes=30)   # and not updated by NH for this long
STALE_NEAR_KM = 2.0                              # signs this close on the same road and direction count as nearby
STALE_LOG_KEEP = dt.timedelta(days=14)
STALE_PREFIX = "stale|"

_CORROBORATE_RX = re.compile(
    r"\bCLOS(?:ED|URES?)\b|\bLANES?\s+\d\s+OF\s+\d\b"
    r"|\bSTRANDED\b|\bBROKEN[\s-]*DOWN\b|\bBREAKDOWN\b"
    r"|\bOBSTRUCTIONS?\b|\bACCIDENTS?\b|\bCOLLISIONS?\b|\bCRASH(?:ES)?\b|\bINCIDENTS?\b"
    r"|\bDEBRIS\b|\bBLOCKED\b|\bREPORT\s+OF\b"
    r"|\b(?:ANIMALS?|PEOPLE|PERSONS?|PEDESTRIANS?|HORSES?|CATTLE|SHEEP)\s+(?:ON|IN)\b"
    r"|\b(?:VEHICLES?|LORR(?:Y|IES)|CAR)\s+(?:ON\s+)?FIRE\b|\bSPILL(?:AGE)?\b|\bPOLICE\s+(?:INCIDENT|ACCIDENT|CLOSURE)\b"
)


def _vms_signs(pages):
    """Every non-travel-time VMS message nationally: road, direction, location, lines, position."""
    import matrix, sitrep
    raw = matrix.raw_lines_by_controller(pages or [])
    out = []
    for pg in pages or []:
        for ctl in get(pg, "D2Payload", "vmsControllerStatus") or []:
            cid = get(ctl, "vmsControllerReference", "idG")
            for vs in ctl.get("vmsStatus", []) or []:
                st = vs.get("vmsStatus", {}) or {}
                ext = st.get("vmsStatusExtensionG", {}) or {}
                loc = get(ext, "vmsLocation", "locPointLocation") or {}
                pc = loc.get("pointByCoordinates", {}) or {}
                spd = loc.get("supplementaryPositionalDescription", {}) or {}
                desc = spd.get("locationDescription") or ""
                roads = [sitrep.norm_road(x.get("roadName")) for x in spd.get("roadInformation", []) or [] if x.get("roadName")]
                m = re.match(r"\s*(A\d+\(?M?\)?|M\d+)", desc.upper())
                if m and sitrep.norm_road(m.group(1)) not in roads:
                    roads.insert(0, sitrep.norm_road(m.group(1)))
                lines = [matrix.clean(x) for x in (raw.get(cid) or {}).get("lines") or []]
                for vm in st.get("vmsMessage", []) or []:
                    mm = vm.get("vmsMessage", {}) or {}
                    if "travelTime" in ",".join(mm.get("messageInformationType", []) or []):
                        continue
                    set_at = mm.get("timeLastSet")
                    out.append({"sid": cid, "road": roads[0] if roads else "", "roads": roads,
                                "direction": sitrep.display_direction(desc, get(spd, "supplementaryPositionalDescriptionExtensionG", "direction")) or "",
                                "location": desc, "lines": lines, "set_at": set_at,
                                "lat": pc.get("latitude"), "lon": pc.get("longitude")})
    return out


def corroborating_legend(s):
    """The sign's legend if it reports a current closure or incident, else ""."""
    import sign_lanes
    if s.get("journey"):
        return ""
    lines = [x for x in (s.get("lines") or []) if str(x or "").strip()]
    if not lines:
        return ""
    t = sign_lanes.text(lines)
    if not t or sign_lanes.excluded_message(t):
        return ""
    if not _CORROBORATE_RX.search(t):
        return ""
    return " / ".join(str(x).strip() for x in lines)


def _roads_of(c):
    import ticker
    return {ticker._norm_road(r.strip()) for r in str(c.get("road") or "").split(",") if r.strip()}


def _near_section(c, s):
    """Sign on the same road and direction, in or next to the closure's section, or within STALE_NEAR_KM."""
    import sign_lanes, ticker
    roads = _roads_of(c)
    sroads = {ticker._norm_road(r) for r in (s.get("roads") or [s.get("road")]) if r}
    if s.get("location"):
        sec = sign_lanes.section({"road": s.get("road"), "direction": s.get("direction"), "location": s.get("location"),
                                  "lines": s.get("lines") or []})
        if sec[0]:
            sroads.add(sec[0])
    common = roads & sroads
    if not common:
        return False
    road = sorted(common)[0]
    cd, sd = sign_lanes.direction(c), sign_lanes.direction(s)
    if not sign_lanes.compatible(road, cd or "", sd or ""):
        return False
    ce = sign_lanes.extents(c)
    se = sign_lanes.extents({"road": road, "direction": s.get("direction"), "location": s.get("location") or ""})
    if ce and se and set(ce["nodes"]) & set(se["nodes"]):
        return True
    if None not in (c.get("lat"), c.get("lon"), s.get("lat"), s.get("lon")):
        return sign_lanes.km((c["lat"], c["lon"]), (s["lat"], s["lon"])) <= STALE_NEAR_KM
    return False


def corroboration(c):
    """Nearby signs currently showing a closure/incident legend for this record."""
    out = []
    for s in _state.get("vms_signs") or []:
        leg = corroborating_legend(s)
        if leg and _near_section(c, s):
            out.append("%s: %s" % (s.get("sid"), leg))
    return out


def signal_derived(c):
    """Unplanned NH closure record set from roadside signals, with no cause given."""
    if c.get("planned") or c.get("src", "NH") != "NH":
        return False
    ids = [str(c.get("sid") or "")] + [str(x) for x in c.get("signal_ids") or []]
    if not any(i.startswith("signs/") for i in ids):
        return False
    if c.get("sign_lane") or str(c.get("sid") or "").startswith(("signlane/", "signclosure/")):
        return False
    reason = str(c.get("reason") or "").strip().lower()
    # Reasons added from nearby signs (e.g. "stranded/broken down vehicle") still describe a signal record;
    # a cause supplied by NH itself would not start with "set from roadside" and is not expected on these records.
    return (not reason) or reason.startswith("set from roadside") or bool(c.get("datex_sign_lane") or c.get("from_signs"))


def _stale_key(c):
    ids = sorted({ident(x) for x in [c.get("sid")] + list(c.get("signal_ids") or []) if x})
    return STALE_PREFIX + "+".join(ids) + "|" + str(c.get("road") or "")


def stale_signal(c, now=None):
    """True when an unplanned signal-derived record is stale and uncorroborated. Fails open without the VMS feed."""
    if not _state.get("active") or not _state.get("has_vms"):
        return False
    if not signal_derived(c):
        return False
    now = (now or _state.get("now") or dt.datetime.now(UTC)).astimezone(UTC)
    created = parse(c.get("_age_start") or c.get("start"))
    updated = parse(c.get("upd")) or created
    if created is None:
        return False
    if now - created < STALE_SIGNAL_CREATED or (updated is not None and now - updated < STALE_SIGNAL_UPDATED):
        return False
    hidden_now = not corroboration(c)
    try:
        _log_stale(c, now, hidden=hidden_now)
    except Exception as ex:
        print("::warning::WARN stale closure history %s: %s %s"
              % (c.get("sid"), type(ex).__name__, str(ex)[:120]), file=sys.stderr)
    return hidden_now


def _log_stale(c, now, hidden):
    h = _state["history"]
    key = _stale_key(c)
    stamp = now.astimezone(LON).isoformat(timespec="minutes")
    prev = h.get(key)
    if not hidden:
        if prev and not prev.get("shown_again"):
            prev["shown_again"] = stamp
        return
    created = parse(c.get("_age_start") or c.get("start"))
    updated = parse(c.get("upd"))
    why = ("no closure or incident message on signs nearby; created %s, last updated by NH %s"
           % (created.astimezone(LON).strftime("%d %b %H:%M") if created else "?",
              updated.astimezone(LON).strftime("%d %b %H:%M") if updated else "not recorded"))
    if prev and not prev.get("shown_again"):
        prev["last_hidden"] = stamp
        return
    h[key] = {"road": c.get("road"), "direction": c.get("direction"), "location": c.get("location"),
              "kind": c.get("kind"), "hidden_at": stamp, "last_hidden": stamp, "why": why}
    print("Auto-hidden stale signal closure: %s %s (%s)" % (c.get("road"), c.get("location"), why), file=sys.stderr)


def save():
    if not _state["active"]:
        return
    now = _state["now"]
    h = _state["history"]
    # Work on a copy: saving twice in one run must not advance or delete history twice.
    out = {}
    for key, value in h.items():
        try:
            if not isinstance(key, str) or not isinstance(value, dict):
                out[key] = value
                raise ValueError("invalid history entry")
            e = out[key] = dict(value)
            if key in _state["seen"]:
                continue
            prefix = key[0]
            if key.startswith(STALE_PREFIX):
                last = parse(e.get("last_hidden")) or parse(e.get("hidden_at"))
                if last and now - last > STALE_LOG_KEEP:
                    del out[key]
                continue
            if prefix == "v" and not _state.get("has_vms"):
                continue
            if prefix == "d" and not _state.get("has_datex"):
                continue
            if prefix == "g":
                scope = key.split("|", 2)[1]
                if scope not in _state["scopes"] or not _state.get("has_vms"):
                    continue
            if not e.get("gone"):
                e["gone"] = now.isoformat(timespec="minutes")
            else:
                gone = parse(e["gone"])
                if gone and now - gone > GRACE:
                    del out[key]
        except Exception as ex:
            # Keep one unreadable history entry and continue with the rest.
            out[key] = value
            print("::warning::WARN closure history entry %s kept unchanged: %s %s"
                  % (str(key)[:120], type(ex).__name__, str(ex)[:120]), file=sys.stderr)
    out = dict(sorted(out.items(), key=lambda item: str(item[0])))
    if load(HISTORY_FILE, None) != out:
        data = json.dumps(out, separators=(",", ":"), ensure_ascii=False)
        with open(HISTORY_FILE, "w") as f:
            f.write(data)


def save_safely():
    """History is bookkeeping: a failure to save it must not prevent publishing fresh road data."""
    try:
        save()
    except Exception as ex:
        print("::warning::WARN closure history not saved: %s %s" % (type(ex).__name__, str(ex)[:160]), file=sys.stderr)


def reset():
    _state.clear()
    _state.update(now=None, signs={}, history={}, suppressed=set(), active=False)
