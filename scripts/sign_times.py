#!/usr/bin/env python3
"""Keeps tm-check/times.json: when each current sign setting was first seen. Run after fetch.py.
Entry: key -> [since (UTC), gone_at or null, marker post or null]. Entries cleared for over 15 minutes are pruned."""
import json, math, os, datetime as dt

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA = os.path.join(ROOT, "data.json")
OUT = os.path.join(ROOT, "tm-check", "times.json")
POSTS = os.path.join(ROOT, "markerposts", "data", "posts.json")
UTC = dt.timezone.utc
GRACE = dt.timedelta(minutes=15)


def ptime(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)
    except Exception:
        return None


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def nearest_post(posts, road, direction, lat, lon):
    """Nearest marker post within 400 m, preferring the sign's own carriageway."""
    r = (posts.get("roads") or {}).get(road)
    if not r or lat is None or lon is None:
        return None
    letters = {k for k, v in (posts.get("dirs", {}).get(road) or {}).items() if v == direction}
    k = math.cos(math.radians(lat))
    best = None
    for p in r["p"]:
        d = math.hypot(p[1] - lat, (p[2] - lon) * k) * 111320
        if letters and p[0][-1] not in letters:
            d += 150
        if best is None or d < best[0]:
            best = (d, p[0])
    return best[1].lstrip("P") if best and best[0] <= 400 else None


def current(data):
    """key -> (feed start time or None, road, direction, lat, lon). Keys must match key() in tm-check/rules.js."""
    out = {}
    for s in data.get("signs") or []:
        if s.get("journey"):
            continue
        out["v|%s|%s" % (s.get("sid"), "/".join(s.get("lines") or []))] = (s.get("set_at"), s.get("road"), s.get("direction"), s.get("lat"), s.get("lon"))
    for s in data.get("speed") or []:
        if s.get("kind") == "signals":
            out["s|%s|%s|%s" % (s.get("road"), s.get("location"), s.get("mph"))] = (s.get("since"), s.get("road"), s.get("direction"), None, None)
    for c in data.get("lanes") or []:
        if c.get("src") == "NH" and not c.get("planned") and str(c.get("sid") or "").startswith("signs/"):
            out["c|%s|%s|%s" % (c.get("sid"), c.get("road"), c.get("direction"))] = (c.get("start"), c.get("road"), c.get("direction"), c.get("lat"), c.get("lon"))
    return out


def update(items, data, now, posts):
    status = data.get("status") or {}
    ok = {"v": True, "s": status.get("speed", "ok") == "ok", "c": status.get("closures", "ok") == "ok"}
    cur = current(data)
    for key in list(items):
        e = items[key]
        gone = ptime(e[1]) if e[1] else None
        if key in cur:
            if gone and now - gone > GRACE:
                del items[key]
            else:
                e[1] = None
        elif ok.get(key[0], True):
            if not gone:
                e[1] = iso(now)
            elif now - gone > GRACE:
                del items[key]
    for key, (start, road, direction, lat, lon) in cur.items():
        t = ptime(start) if start else None
        if key not in items:
            items[key] = [iso(min(t, now) if t else now), None, nearest_post(posts, road, direction, lat, lon)]
    return items


def load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def main():
    data = load(DATA, None)
    if not data:
        return
    old = load(OUT, {}).get("items") or {}
    items = update(json.loads(json.dumps(old)), data, dt.datetime.now(UTC), load(POSTS, {}))
    if items != old or not os.path.exists(OUT):
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        json.dump({"v": 1, "items": items}, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    print("sign times:", len(items))


if __name__ == "__main__":
    main()
