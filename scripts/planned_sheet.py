#!/usr/bin/env python3
"""Planned closures page data (seroc.uk/planned/).

Downloads National Highways' published "Roadworks status" spreadsheet (the 7-day closure report,
linked from https://nationalhighways.co.uk/roads-and-travel/live-travel-updates/road-closure-report/
as "Roadworks status XLSX"), parses it with the standard library only, keeps the South East closures
using the same SE road filter as the live page (sitrep.SE_ROADS, sitrep.in_se_box, sitrep.wscc_drop,
sitrep.m25_in_scope), works out coordinates for each closure from the marker post gazetteer /
junction index (scripts/planned_places.json holds a few hand-checked places the gazetteer lacks),
and writes planned/data.json.

The spreadsheet has no coordinates and no region column, so locations are matched by junction number
or place name. A closure on a road that also runs outside the South East is only kept when its
location can be placed.

On any failure the previous planned/data.json is kept and marked status "stale" (exit code 0 so the
workflow carries on).

Usage: python3 scripts/planned_sheet.py [--file report.xlsx] [--out planned/data.json]
"""
import datetime as dt
import io
import json
import math
import os
import re
import sys
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sitrep  # noqa: E402  (SE filter functions shared with the live page)

LON = ZoneInfo("Europe/London")
PAGE = "https://nationalhighways.co.uk/roads-and-travel/live-travel-updates/road-closure-report/"
XLSX = "https://nationalhighways.co.uk/media/hhkhbzvr/7-day-closure-report.xlsx"
UA = "Mozilla/5.0 (compatible; seroc.uk planned closures; personal project)"
OUT = os.path.join(ROOT, "planned", "data.json")
GAZ = os.path.join(ROOT, "markerposts", "data", "gazetteer.json")
JUNC = os.path.join(ROOT, "implied_junctions.json")
PLACES = os.path.join(HERE, "planned_places.json")

# Andrew 14 Dec 2026: roads dropped entirely from the South East outputs.
DROPPED_ROADS = {"M4", "M40", "A33", "A26", "A30", "A228", "A329", "A329(M)", "A22", "A229", "A299"}
# Roads whose South East stretches are only part of the road (or that run into Greater London):
# keep only when the location can be placed and passes the geographic checks.
NEEDS_LOCATION = {"A2", "A20", "A3", "A27", "A259", "A31", "A40", "A24", "A34", "A303", "A404", "M25", "M3"}

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), dict(r.headers)


def find_xlsx_url():
    """The media link can change when NH re-uploads; read it from the report page, fall back to the known URL."""
    try:
        html = get(PAGE)[0].decode("utf-8", "replace")
        m = re.search(r'href="([^"]+\.xlsx)"', html, re.I)
        if m:
            u = m.group(1)
            return u if u.startswith("http") else "https://nationalhighways.co.uk" + u
    except Exception:
        pass
    return XLSX


# ---------------------------------------------------------------- xlsx (stdlib)
def read_xlsx(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            ss.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    rmap = {r.get("Id"): r.get("Target") for r in rels}
    sheets = []
    for s in wb.find("m:sheets", NS):
        tgt = rmap[s.get("{%s}id" % NS["r"])]
        path = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
        rows = []
        for row in ET.fromstring(z.read(path)).iter("{%s}row" % NS["m"]):
            cells = {}
            for c in row.findall("m:c", NS):
                ref = c.get("r") or ""
                col = re.match(r"[A-Z]+", ref).group(0)
                t = c.get("t")
                v = c.find("m:v", NS)
                if t == "s" and v is not None:
                    val = ss[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
                elif v is not None:
                    val = v.text
                    if t is None:
                        try:
                            val = float(val)
                        except ValueError:
                            pass
                else:
                    val = None
                cells[col] = val
            rows.append(cells)
        sheets.append((s.get("name"), rows))
    return sheets


def xl_time(v):
    if isinstance(v, (int, float)):
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v)) + dt.timedelta(seconds=30)).replace(second=0, microsecond=0)
    if isinstance(v, str) and v.strip():
        for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
            try:
                return dt.datetime.strptime(v.strip(), f)
            except ValueError:
                pass
    return None


def parse_rows(sheets):
    out, days = [], []
    for name, rows in sheets:
        hdr = None
        for i, r in enumerate(rows):
            vals = [str(x).strip().lower() if x is not None else "" for x in r.values()]
            if "road number" in vals:
                hdr = {str(v).strip().lower().replace("\n", " "): k for k, v in r.items() if v is not None}
                break
        if hdr is None:
            continue
        days.append(name)
        col = lambda key: next((c for h, c in hdr.items() if h.startswith(key)), None)
        c_road, c_dir, c_loc = col("road"), col("direction"), col("location")
        c_start, c_end, c_det = col("scheduled start"), col("scheduled end"), col("closure details")
        for r in rows[i + 1:]:
            road = r.get(c_road)
            if not road or not re.match(r"^\s*[AM]\d", str(road), re.I):
                continue
            extra = [str(v) for k, v in r.items() if k not in (c_road, c_dir, c_loc, c_start, c_end, c_det) and v]
            out.append({
                "day": name,
                "road": sitrep.norm_road(str(road).strip()),
                "direction": str(r.get(c_dir) or "").strip(),
                "location": re.sub(r"\s+", " ", str(r.get(c_loc) or "")).strip(),
                "start": xl_time(r.get(c_start)),
                "end": xl_time(r.get(c_end)),
                "details": str(r.get(c_det) or "").strip(),
                "note": "; ".join(extra),
            })
    return out, days


# ---------------------------------------------------------------- locating
def norm_name(s):
    s = (s or "").lower().replace("'", "").replace("\u2019", "")
    s = s.replace("&", " and ")
    s = re.sub(r"\b(rbt|roundabout|interchange|junction|jct|the)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


class Locator:
    def __init__(self):
        self.gaz = []
        try:
            for g in json.load(open(GAZ))["g"]:
                n = norm_name(g[0])
                if len(n) >= 4:
                    self.gaz.append((n, g[2], g[3], g[4]))
        except Exception:
            pass
        try:
            self.j = json.load(open(JUNC)).get("j", {})
        except Exception:
            self.j = {}
        try:
            self.places = json.load(open(PLACES))
        except Exception:
            self.places = {}

    def junction(self, road, j):
        for key in ("%s|j%s" % (road, j.lower()),):
            if key in self.j:
                return tuple(self.j[key])
        return None

    def find(self, road, text):
        """-> list of (lat, lon, label) for places named in text."""
        t = " " + norm_name(text) + " "
        hits = []
        # junction numbers of this road, e.g. "Jct 9", "Jct 1A"
        for m in re.finditer(r"\b(?:jct|j)\s*(\d+\s*[a-z]?)\b", (text or "").lower()):
            p = self.junction(road, m.group(1).replace(" ", ""))
            if p:
                hits.append((p[0], p[1], "J" + m.group(1).replace(" ", "").upper(), m.start()))
        for key, p in self.places.items():
            if "|" not in key:
                continue
            rd, nm = key.split("|", 1)
            if rd == road and (" " + nm + " ") in t:
                hits.append((p[0], p[1], nm, t.find(" " + nm + " ")))
        for n, rd, lat, lon in self.gaz:
            if rd != road:
                continue
            k = t.find(" " + n + " ")
            if k >= 0:
                hits.append((lat, lon, n, k))
        # drop names contained in a longer matched name (e.g. "darenth" inside "darenth interchange")
        labels = [h[2] for h in hits]
        hits = [h for h in hits if not any(o != h[2] and h[2] in o for o in labels)]
        hits.sort(key=lambda h: h[3])
        uniq, seen = [], set()
        for h in hits:
            if h[2] in seen:
                continue
            seen.add(h[2])
            uniq.append(h)
        return uniq


def km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- classification
def classify(loc, details):
    l = loc.lower()
    if re.search(r"between (the )?exit and entry slip", l):
        return "full"
    if re.search(r"slip road|link road|\bslip\b", l):
        return "slip"
    if re.search(r"lane closure|lane closed|\blanes?\b", l) and "carriageway" not in l:
        return "lane"
    return "full"


def direction(d):
    d = (d or "").strip()
    low = d.lower()
    if low.startswith("both"):
        return "both directions"
    if low.startswith("anti"):
        return "anti-clockwise"
    return low


def clean_details(s):
    s = re.sub(r"^\s*Overall Scheme Details:\s*", "", s or "", flags=re.I)
    return re.sub(r"[ \t]+", " ", s).strip()


def iso(t):
    return t.replace(tzinfo=LON).isoformat(timespec="minutes") if t else None


def build(blob, headers, now):
    sheets = read_xlsx(blob)
    rows, days = parse_rows(sheets)
    if not rows:
        raise ValueError("no closure rows found in spreadsheet")
    # report date from the front page (first date cell) or Last-Modified
    report_date = None
    for name, rs in sheets:
        if name.lower().startswith("front"):
            for r in rs:
                for v in r.values():
                    t = xl_time(v) if isinstance(v, (int, float)) else None
                    if t:
                        report_date = t.date()
                        break
                if report_date:
                    break
    lm = headers.get("Last-Modified")
    updated = None
    if lm:
        try:
            from email.utils import parsedate_to_datetime
            updated = parsedate_to_datetime(lm).astimezone(LON)
        except Exception:
            updated = None

    loc = Locator()
    uniq = {}
    for r in rows:
        k = (r["road"], r["direction"], r["location"], r["start"], r["end"])
        if k not in uniq:
            uniq[k] = dict(r, days=[r["day"]])
        elif r["day"] not in uniq[k]["days"]:
            uniq[k]["days"].append(r["day"])

    items, dropped = [], []
    today = now.date()
    for r in uniq.values():
        road = r["road"]
        why = None
        if road in DROPPED_ROADS:
            why = "road dropped from SE filter"
        elif road not in sitrep.SE_ROADS:
            why = "not a South East road"
        hits = loc.find(road, r["location"]) if why is None else []
        if why is None and road == "M25" and not sitrep.m25_in_scope(r["location"]):
            why = "M25 beyond J14"
        pts = [(h[0], h[1]) for h in hits]
        if why is None and pts:
            ok = [p for p in pts if sitrep.in_se_box(p[0], p[1], road) and not sitrep.wscc_drop(road, p[0], p[1])]
            if not ok:
                why = "outside South East scope"
        if why is None and not pts and road in NEEDS_LOCATION:
            why = "location could not be placed on this road"
        if why is None and r["end"] and r["end"].replace(tzinfo=LON) < now:
            why = "already ended"
        if why:
            if road in sitrep.SE_ROADS and road not in DROPPED_ROADS:
                dropped.append({"road": road, "location": r["location"], "why": why})
            continue
        lat = lon = None
        if pts:
            lat = round(sum(p[0] for p in pts) / len(pts), 5)
            lon = round(sum(p[1] for p in pts) / len(pts), 5)
        kind = classify(r["location"], r["details"])
        st, en = r["start"], r["end"]
        # night the closure belongs to: a closure starting after midnight (before noon) belongs to the evening before
        night = None
        if st:
            night = st.date() - dt.timedelta(days=1) if st.hour < 12 else st.date()
        continuing = bool(st and st.replace(tzinfo=LON) <= now)
        if night and night < today:
            night = today
            continuing = True
        items.append({
            "road": road, "direction": direction(r["direction"]), "location": r["location"],
            "kind": kind, "full": kind == "full", "planned": True, "src": "NH",
            "start": iso(st), "end": iso(en),
            "night": night.isoformat() if night else None,
            "continuing": continuing,
            "long_running": bool(st and en and (en - st) > dt.timedelta(hours=24)),
            "details": clean_details(r["details"]),
            "note": r["note"] or None,
            "lat": lat, "lon": lon,
            "located_by": [h[2] for h in hits] or None,
            "days": r["days"],
        })
    items.sort(key=lambda x: (x["night"] or "9999", 0 if x["full"] else 1, x["start"] or "", x["road"]))
    week = now + dt.timedelta(days=7)
    full7 = [x for x in items if x["full"] and x["start"] and dt.datetime.fromisoformat(x["start"]) <= week
             and (not x["end"] or dt.datetime.fromisoformat(x["end"]) >= now)]
    return {
        "status": "ok",
        "source": "National Highways planned roadworks spreadsheet (Roadworks status XLSX, 7-day closure report)",
        "source_page": PAGE,
        "source_url": headers.get("_url") or XLSX,
        "source_updated": updated.isoformat(timespec="minutes") if updated else None,
        "report_date": report_date.isoformat() if report_date else None,
        "fetched_at": now.isoformat(timespec="minutes"),
        "days_in_sheet": days,
        "counts": {
            "rows_in_sheet": len(rows),
            "unique_in_sheet": len(uniq),
            "south_east": len(items),
            "full": sum(1 for x in items if x["full"]),
            "slip": sum(1 for x in items if x["kind"] == "slip"),
            "lane": sum(1 for x in items if x["kind"] == "lane"),
            "full_next_7_days": len(full7),
        },
        "items": items,
        "dropped_se_road_rows": dropped,
    }


def main():
    args = sys.argv[1:]
    out = OUT
    if "--out" in args:
        out = args[args.index("--out") + 1]
    now = dt.datetime.now(LON)
    try:
        if "--file" in args:
            blob, headers = open(args[args.index("--file") + 1], "rb").read(), {}
        else:
            url = find_xlsx_url()
            blob, headers = get(url)
            headers["_url"] = url
        data = build(blob, headers, now)
    except Exception as e:
        print("planned_sheet: failed:", e)
        if os.path.exists(out):
            try:
                old = json.load(open(out))
                old["status"] = "stale"
                old["last_error"] = str(e)[:200]
                old["last_attempt"] = now.isoformat(timespec="minutes")
                json.dump(old, open(out, "w"), ensure_ascii=False, indent=1)
                print("planned_sheet: kept previous data, marked stale")
            except Exception as e2:
                print("planned_sheet: could not update previous data:", e2)
        return 0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(data, open(out, "w"), ensure_ascii=False, indent=1)
    print("planned_sheet:", json.dumps(data["counts"]))
    for x in data["items"]:
        print("  ", x["night"], x["road"], x["direction"], "|", x["location"][:90], "|", x["kind"], "|", x["lat"], x["lon"], x["located_by"])
    for d in data["dropped_se_road_rows"]:
        print("   dropped:", d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
