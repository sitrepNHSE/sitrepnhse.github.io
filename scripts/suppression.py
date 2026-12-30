"""Manual suppression of one specific sign or signal setting.
scripts/suppressed_signs.json is the user-maintained list. The update workflow records lifted entries in
suppression_state.json; a lifted entry stays lifted unless the helper adds the sign again."""
import datetime as dt
import hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE_FILE = os.path.join(ROOT, "suppression_state.json")


def cf():
    import closure_filter
    return closure_filter


def write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write(chr(10))
    os.replace(tmp, path)


def valid(pages, field):
    if not isinstance(pages, list) or not pages:
        return False
    found = False
    for p in pages:
        if not isinstance(p, dict) or not isinstance(p.get("D2Payload"), dict):
            return False
        v = p["D2Payload"].get(field)
        if v is not None and not isinstance(v, list):
            return False
        if field == "situation" and ("version" in p["D2Payload"] or field in p["D2Payload"]):
            found = True
        if field == "vmsControllerStatus" and v:
            found = True
    return found


def parse_time(s):
    if not s or not isinstance(s, str):
        return None
    try:
        return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def snapshot(vms_pages=None, closure_pages=None, now=None):
    """Exact device id -> current setting. None means that feed is unavailable, not that its devices are clear."""
    c = cf()
    vms = datex = None
    devices = {}
    def device(cid):
        k = c.ident(cid)
        return devices.setdefault(k, {"sid": str(cid), "address": c.address(cid)})

    if valid(vms_pages, "vmsControllerStatus"):
        vms = {}
        for p in vms_pages:
            for ctl in p["D2Payload"].get("vmsControllerStatus") or []:
                cid = c.get(ctl, "vmsControllerReference", "idG")
                if not cid:
                    continue
                d = device(cid)
                for vs in ctl.get("vmsStatus") or []:
                    st = vs.get("vmsStatus") or {}
                    ext = c.get(st, "vmsStatusExtensionG", "externalIdentifier")
                    if ext:
                        d["external"] = str(ext)
                    for m in st.get("vmsMessage") or []:
                        mm = m.get("vmsMessage") or {}
                        legend = c.norm(c._lines(mm))
                        if legend:
                            vms.setdefault(c.ident(cid), set()).add(legend)
        vms = {k: " | ".join(sorted(v)) for k, v in vms.items()}

    if valid(closure_pages, "situation"):
        datex = {}
        for p in closure_pages:
            for sit in p["D2Payload"].get("situation") or []:
                sid = str(sit.get("idG") or "")
                if not sid.lower().startswith("signs/"):
                    continue
                device(sid)
                for rec in sit.get("situationRecord") or []:
                    for r in rec.values():
                        if not isinstance(r, dict):
                            continue
                        v = r.get("validity") or {}
                        if v.get("validityStatus") != "active":
                            continue
                        start = c.get(v, "validityTimeSpecification", "overallStartTime")
                        created = r.get("situationRecordCreationTime")
                        t = parse_time(start or created)
                        if now is not None and t is not None and t > now:
                            continue
                        item = {"created": created, "start": start,
                                "type": c.get(r, "roadOrCarriagewayOrLaneManagementType", "value")}
                        lst = datex.setdefault(c.ident(sid), [])
                        if item not in lst:
                            lst.append(item)
        for k in datex:
            datex[k].sort(key=lambda x: json.dumps(x, sort_keys=True))
    return {"vms": vms, "datex": datex, "devices": devices}


def capture(sid, snap):
    k = cf().ident(sid)
    fp = {}
    if snap.get("vms") is not None and k in snap["vms"]:
        fp["vms"] = {"legend": snap["vms"][k]}
    if snap.get("datex") is not None and k in snap["datex"]:
        fp["datex"] = snap["datex"][k]
    return fp


def change(fp, sid, snap):
    """Return a reason to lift, or None. Unavailable feeds never lift a suppression."""
    k = cf().ident(sid)
    reasons = []
    if "vms" in fp and snap.get("vms") is not None:
        cur = snap["vms"].get(k)
        old = fp["vms"].get("legend")
        if not cur:
            reasons.append("sign is blank or no longer in the VMS feed")
        elif cur != old:
            reasons.append("sign legend changed from '%s' to '%s'" % (old, cur))
    if "datex" in fp and snap.get("datex") is not None:
        cur = snap["datex"].get(k)
        if not cur:
            reasons.append("DATEX closure record is no longer active")
        elif cur != fp["datex"]:
            reasons.append("DATEX closure record changed (creation or start time, or closure type)")
    return "; ".join(reasons) or None


def entry_id(k, v):
    v = v if isinstance(v, dict) else {}
    raw = json.dumps([cf().ident(k), v.get("fingerprint"), v.get("added_at"), v.get("date_added"),
                      v.get("note")], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def state():
    s = cf().load(STATE_FILE, {}) or {}
    return {"lifted": list(s.get("lifted") or []), "captured": dict(s.get("captured") or {})}


def is_lifted(k, v, st):
    e = entry_id(k, v)
    return any(x.get("entry") == e for x in st["lifted"])
