#!/usr/bin/env python3
"""Suppress only the current setting of a sign or signal.
Usage: python3 scripts/suppress_sign.py signs/M25-S4838B "Stuck signal per Andrew"
Commit and push scripts/suppressed_signs.json afterwards."""
import argparse, datetime as dt, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import closure_filter as cf
import suppression


def resolve(arg, snap):
    arg = arg.strip()
    devices = snap["devices"]
    k = cf.ident(arg)
    if k in devices:
        return devices[k]
    # A geographic address such as M25/4838B can refer to two different devices.
    matches = [d for d in devices.values()
               if cf.address(d["sid"]) == cf.address(arg) or cf.address(d.get("external")) == cf.address(arg)]
    active = [d for d in matches if suppression.capture(d["sid"], snap)]
    if k.rsplit("-", 1)[-1] and re.fullmatch(r"[AM]\d+(?:\(M\))?-[MS]\d+[A-Z0-9]*", k):
        raise SystemExit("%s was not found in the current feeds; nothing changed." % arg)
    if len(active) == 1:
        return active[0]
    if len(active) > 1:
        raise SystemExit("Ambiguous address; use one exact id: " + ", ".join(sorted(d["sid"] for d in active)))
    raise SystemExit("%s was not found in the current feeds; nothing changed." % arg)


def add(arg, note, snap, now=None):
    now = now or dt.datetime.now(cf.UTC)
    if snap.get("vms") is None or snap.get("datex") is None:
        raise SystemExit("Could not read both National Highways feeds; nothing changed.")
    d = resolve(arg, snap)
    sid = d["sid"] if str(d["sid"]).lower().startswith("signs/") else "signs/" + str(d["sid"])
    fp = suppression.capture(sid, snap)
    if not fp:
        raise SystemExit("%s is not currently set; nothing changed." % sid)
    path = cf.SUPPRESSED_FILE
    with open(path) as f:
        entries = json.load(f)
    for k in list(entries):
        if cf.ident(k) == cf.ident(sid):
            del entries[k]
    legend = fp.get("vms", {}).get("legend")
    entry = {"address": d.get("external") or d["address"], "note": note,
             "date_added": now.astimezone(cf.LON).date().isoformat(),
             "added_at": now.astimezone(cf.LON).isoformat(timespec="microseconds"),
             "message": legend or "Closure from signals", "fingerprint": fp}
    entries[sid] = entry
    suppression.write(path, entries)
    return sid, entry


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sid")
    ap.add_argument("note")
    args = ap.parse_args()
    import sitrep
    api = sitrep.Api()
    now = dt.datetime.now(cf.UTC)
    k = cf.ident(args.sid)
    f = "%Y-%m-%dT%H:%M:%S"
    url = sitrep.HOST + "/roads/v2.0/closures?closureType=unplanned&startDateTime=%s&endDateTime=%s" % (
        (now - dt.timedelta(hours=24)).strftime(f), (now + dt.timedelta(hours=24)).strftime(f))
    closures = api.pages(url)
    # Pure signal records (-S...) are not listed in the VMS feed; avoid downloading it when DATEX has the signal.
    if re.search(r"-S\d", k) and suppression.valid(closures, "situation"):
        snap = suppression.snapshot(None, closures, now)
        if suppression.capture(k, snap):
            snap["vms"] = {}
            sid, entry = add(args.sid, args.note, snap, now)
            print(json.dumps({sid: entry}, indent=2, ensure_ascii=False))
            return
    vms = api.pages(sitrep.HOST + "/dvms/v1.0/vms")
    snap = suppression.snapshot(vms, closures, dt.datetime.now(cf.UTC))
    sid, entry = add(args.sid, args.note, snap, now)
    print(json.dumps({sid: entry}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
