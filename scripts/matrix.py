#!/usr/bin/env python3
"""
matrix.py - data for the "Matrix - South East signs" Page (Andrew's on-demand "matrix" function).

Fetches the Digital VMS feed (/dvms/v1.0/vms, South East bBox) with Andrew's personal Developer Portal
key, applies the same South East filters as sitrep.py (road allowlist + bounding box, M4 and M40
excluded, M25 junctions 1-14 only incl. J1a/J1b, A282 kept as its own road), keeps every sign that is
showing a text message, removes repeated sign records (the feed lists some controllers more than once,
with identical content), and writes the data the Page needs.

Usage:
  python3 /workspace/nh/matrix.py              # live fetch (about 2 API calls), summary on stdout
  python3 /workspace/nh/matrix.py --from-raw   # reuse the VMS pages saved by the last live run (no API calls)
  python3 /workspace/nh/matrix.py --json       # print the Page data JSON on stdout

Outputs (in /workspace/nh/matrix/):
  matrix_data.json  full data: groups of identical legends, each with the raw legend lines, the signs
                    showing it (road, direction, location, set time), flags, and totals.
  matrix_page.txt   compact literal for the Page's DATA constant (paste/replace it when refreshing).
  raw_vms.json      raw VMS pages from the last live run (for --from-raw).

Key: read by sitrep.load_key() from /home/box/.secrets/nh_api_key. Never printed.
"""
import argparse, collections, json, os, re, sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sitrep

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "matrix")
STALE_DAYS = 3

SAFETY_RE = re.compile(r"CLOSED|CLOSURE|ACCIDENT|INCIDENT|COLLISION|BROKEN|DEBRIS|OBSTRUCTION|DANGER|POLICE|"
                       r"FOG|ICE|ICY|SNOW|FLOOD|WIND|QUEUE|QUEUING|CONGESTION|DELAY|SLOW|SPEED|\bMPH\b|LANE|CAUTION", re.I)
TRAVEL_TEXT_RE = re.compile(r"\bMINS?\b", re.I)


def dedupe(pages):
    """Shared helper (sitrep.dedupe_vms_pages): drop repeated identical controller records."""
    return sitrep.dedupe_vms_pages(pages)


def raw_lines_by_controller(pages):
    raw = {}
    for p in pages:
        for c in p.get("D2Payload", {}).get("vmsControllerStatus", []):
            cid = sitrep.get_in(c, "vmsControllerReference", "idG")
            for vs in c.get("vmsStatus", []):
                st = vs.get("vmsStatus", {})
                for m in st.get("vmsMessage", []):
                    items = []
                    for da in m.get("vmsMessage", {}).get("displayAreaSettings", []):
                        for tl in da.get("displayAreaSettings", {}).get("vmsTextDisplay", {}).get("textLine", []):
                            items.append((tl.get("lineIndex", 0), tl.get("textLine", {}).get("textLine") or ""))
                    items.sort()
                    lines = []
                    if items:
                        top = items[0][0]
                        pos = {i: t for i, t in items}
                        for i in range(top, items[-1][0] + 1):
                            lines.append(pos.get(i, ""))      # keep blank rows (gaps in lineIndex)
                    raw[cid] = {"lines": lines, "size": st.get("vmsStatusExtensionG", {}).get("description")}
    return raw


def clean(line):
    return re.sub(r"\s*\[hca\d*\]", "", line).strip()


def fmt_set(iso, now):
    dt = datetime.fromisoformat(iso)
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%a %d %b %H:%M")


def build(pages, now):
    pages, dropped = dedupe(pages)
    signs, stats, unknown = sitrep.process_vms(pages, now)
    raw = raw_lines_by_controller(pages)
    now_lon = now.astimezone(sitrep.LON)
    groups = collections.OrderedDict()
    for s in signs:
        r = raw.get(s["controller"], {"lines": [], "size": None})
        lines = [clean(x) for x in r["lines"]]
        while lines and not lines[-1]:
            lines.pop()
        tt = "travelTime" in s["type"] or bool(TRAVEL_TEXT_RE.search(" ".join(lines)) and re.search(r"\bTO\b|\bMINS?\b", " ".join(lines), re.I) and not SAFETY_RE.search(" ".join(lines)))
        key = (s["road"], tuple(lines), tt)
        g = groups.setdefault(key, {"road": s["road"], "lines": lines, "tt": tt, "size": r["size"], "signs": []})
        set_dt = datetime.fromisoformat(s["set_at"]) if s["set_at"] else None
        age_d = (now_lon - set_dt).total_seconds() / 86400 if set_dt else 0
        g["signs"].append({
            "id": (s["controller"] or "").replace("signs/", ""),
            "dir": s["direction"] or "",
            "loc": s["location"] or "",
            "set": fmt_set(s["set_at"], now_lon) if s["set_at"] else "",
            "set_iso": s["set_at"],
            "stale": age_d > STALE_DAYS,
        })
    merged = collections.OrderedDict()
    for g in groups.values():
        key = (tuple(g["lines"]), g["tt"])
        m = merged.setdefault(key, {"lines": g["lines"], "tt": g["tt"], "sizes": [], "signs": []})
        if g["size"] and g["size"] not in m["sizes"]:
            m["sizes"].append(g["size"])
        for x in g["signs"]:
            x = dict(x)
            x["road"] = g["road"]
            m["signs"].append(x)
    out = []
    for g in merged.values():
        text = " / ".join(g["lines"])
        g["signs"].sort(key=lambda x: (x["road"], x["dir"], x["loc"], x["id"]))
        rc = collections.Counter(x["road"] for x in g["signs"])
        g["roads"] = sorted(rc, key=lambda r: (-rc[r], r))
        g["road"] = g["roads"][0] if len(g["roads"]) == 1 else "Several roads"
        g["test"] = bool(re.search(r"SYSTEM\s*/?\s*TEST", text.upper()))
        g["safety"] = (not g["tt"]) and bool(SAFETY_RE.search(text)) and not g["test"]
        g["rank"] = 0 if g["safety"] else (2 if g["test"] else 1)
        out.append(g)
    msgs = [g for g in out if not g["tt"]]
    travel = [g for g in out if g["tt"]]
    msgs.sort(key=lambda g: (g["rank"], -len(g["signs"]), " / ".join(g["lines"])))
    travel.sort(key=lambda g: (g["road"], " / ".join(g["lines"])))
    roads = sorted({x["road"] for g in msgs + travel for x in g["signs"]})
    return {
        "as_of": now_lon.strftime("%H:%M"),
        "as_of_text": now_lon.strftime("%a %d %b %Y, %H:%M"),
        "roads": roads,
        "messages": msgs,
        "travel": travel,
        "totals": {
            "message_legends": len(msgs), "message_signs": sum(len(g["signs"]) for g in msgs),
            "travel_legends": len(travel), "travel_signs": sum(len(g["signs"]) for g in travel),
            "repeated_records_removed": dropped,
            "stale_signs": sum(1 for g in out for s in g["signs"] if s["stale"]),
        },
        "unknown_display_fields": unknown,
        "stats": stats,
    }


def page_literal(D):
    """Compact data for the Page: G = [road, lines, size, rank, test, [[id, dir, loc, set, stale], ...]]"""
    def grp(g):
        return [g["road"], g["lines"], "/".join(g["sizes"]), g["rank"], 1 if g["test"] else 0,
                [[s["road"], s["id"], s["dir"], s["loc"], s["set"], 1 if s["stale"] else 0] for s in g["signs"]]]
    P = {"at": D["as_of"], "atText": D["as_of_text"], "M": [grp(g) for g in D["messages"]], "T": [grp(g) for g in D["travel"]]}
    return json.dumps(P, separators=(",", ":"), ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-raw", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    raw_path = os.path.join(OUT_DIR, "raw_vms.json")
    meta_path = os.path.join(OUT_DIR, "raw_meta.json")
    if a.from_raw:
        pages = json.load(open(raw_path))
        now = datetime.fromisoformat(json.load(open(meta_path))["fetched_at"])
    else:
        now = datetime.now(sitrep.UTC)
        api = sitrep.Api()
        b = ",".join(str(x) for x in sitrep.VMS_BOX)
        pages = api.pages(sitrep.HOST + "/dvms/v1.0/vms?bBox=" + b)
        json.dump(pages, open(raw_path, "w"))
        json.dump({"fetched_at": now.isoformat(), "api_calls": api.calls}, open(meta_path, "w"))
    D = build(pages, now)
    json.dump(D, open(os.path.join(OUT_DIR, "matrix_data.json"), "w"), indent=1, ensure_ascii=False)
    lit = page_literal(D)
    open(os.path.join(OUT_DIR, "matrix_page.txt"), "w").write(lit)
    if a.json:
        print(json.dumps(D, indent=1, ensure_ascii=False))
        return
    t = D["totals"]
    print("MATRIX - South East signs (data as of %s Europe/London)" % D["as_of_text"])
    print("Message legends: %d on %d signs | travel-time legends: %d on %d signs | repeated records removed: %d | signs set >%d days ago: %d"
          % (t["message_legends"], t["message_signs"], t["travel_legends"], t["travel_signs"], t["repeated_records_removed"], STALE_DAYS, t["stale_signs"]))
    for g in D["messages"]:
        flags = (" [test]" if g["test"] else "") + (" [safety]" if g["safety"] else "")
        stale = sum(1 for s in g["signs"] if s["stale"])
        print("  %s [%dx]%s %s%s" % ("+".join(g["roads"]), len(g["signs"]), " (possibly stale %d)" % stale if stale else "", " / ".join(l if l else "(blank)" for l in g["lines"]), flags))
    print("Page literal: %s (%d bytes)" % (os.path.join(OUT_DIR, "matrix_page.txt"), len(lit)))


if __name__ == "__main__":
    main()
