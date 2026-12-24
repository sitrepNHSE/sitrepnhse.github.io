#!/usr/bin/env python3
"""Cost-efficient X API v2 poller for the SE TRAVEL ticker (runs in GitHub Actions update.yml).

Reads Bearer token from env X_BEARER_TOKEN only. Never prints, logs or commits any token.
Uses ONE recent-search call per poll with since_id persisted in x_ticker_state.json
(empty results cost $0; $0.005 per post returned). Enforces a 10-min minimum interval guard
so the 5-min workflow only polls X every ~10 min. Writes x_ticker.json & x_ticker_state.json
in the repo root so update.yml commits them alongside data.json with zero clobbering.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

UTC = dt.timezone.utc
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT_JSON = os.path.join(ROOT, "x_ticker.json")
STATE_PATH = os.path.join(ROOT, "x_ticker_state.json")

POLL_MIN_INTERVAL_MIN = 9.5  # workflow runs every ~5 min -> polls X every ~10 min
BACKFILL_HOURS = 12
MAX_RESULTS = 20
DISRUPTION_MAX_AGE_H = 6
POD_FALLBACK_MAX_AGE_H = 24
CACHE_KEEP_HOURS = 26

# Verified user IDs (hardcoded so we never pay for /2/users/by lookups again)
AUTHORS = {
    "3115136104": ("PoD_travelnews", "Port of Dover"),
    "434844586": ("NATS", "NATS"),
    "2444061570": ("DFDSLiveUpdates", "DFDS"),
    "115631816": ("POferriesupdate", "P&O"),
    "33875003": ("Gatwick_Airport", "Gatwick"),
    "20823928": ("HeathrowAirport", "Heathrow"),
}
POD_ID = "3115136104"
DFDS_ID = "2444061570"

# Cost-optimised query (430 chars, <= 512 limit):
# - PoD, NATS, Gatwick, Heathrow: low volume, kept unfiltered
# - DFDS: gated to Dover / disruption terms to drop ETA/promo posts
# - P&O: gated to disruption terms and excludes non-Dover routes (Cairnryan/Larne/Hull/Rotterdam)
QUERY = (
    "(from:PoD_travelnews OR from:NATS OR from:Gatwick_Airport OR from:HeathrowAirport "
    "OR (from:DFDSLiveUpdates (Dover OR delay OR delayed OR queue OR queues OR cancelled OR suspended OR disruption OR closed)) "
    "OR (from:POferriesupdate (delay OR delayed OR disruption OR cancelled OR suspended OR queue OR queues OR weather OR closed) "
    "-POCairnryan -POLarne -POHull -PORotterdam -Cairnryan -Larne -Hull -Rotterdam)) "
    "-is:reply -is:retweet"
)

DISRUPTION_RX = re.compile(
    r"\b(?:"
    r"delay|delays|delayed|queue|queues|queuing|queueing|closed|closure|"
    r"suspended|cancelled|canceled|disruption|disrupted|weather|wind|winds|fog|"
    r"strike|brock|tap|buffer|wait|waiting|congestion|restriction|restrictions|"
    r"atc|air\s+traffic|outage|technical|issue|issues|problem|problems"
    r")\b",
    re.I,
)
SEVERE_RX = re.compile(
    r"\b(?:closed|closure|suspended|cancelled|canceled|outage|strike)\b",
    re.I,
)
# Red banner only for an actual port / airport / tunnel closure, not any post containing "closed"
CLOSURE_RX = re.compile(
    r"(?:\b(?:port(?: of dover)?|harbour|terminal|airport|runway|all (?:sailings|crossings|flights|services)|services (?:between|to and from) dover)\b[^.!?\n]{0,40}\b(?:closed|closure|suspended|cancelled|canceled|shut)\b"
    r"|\b(?:closed|closure|suspended|cancelled|canceled|shut)\b[^.!?\n]{0,25}\b(?:port|harbour|terminal|airport|runway)\b)",
    re.I,
)
# Routine customer-service posts (contact centre hours, festive greetings) are not travel news
NOISE_RX = re.compile(
    r"\b(?:contact cent(?:re|er)|customer (?:service|support|care)|call cent(?:re|er)|phone lines?|lines (?:will )?(?:re)?open|opening hours|merry christmas|happy (?:new year|holidays))\b",
    re.I,
)
RESOLVED_RX = re.compile(
    r"\b(?:back\s+up\s+and\s+running|resolved|reopened|cleared)\b",
    re.I,
)
POD_CALM_RX = re.compile(
    r"\b(?:free[-\s]?flowing|no\s+delays?|flowing\s+freely|running\s+smoothly|"
    r"normal\s+service|clear\s+at|minimal\s+wait|no\s+wait|fluid)\b",
    re.I,
)
TCO_RX = re.compile(r"https?://t\.co/\S+", re.I)


def _iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def _parse_iso(s):
    if not s:
        return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)
    except Exception:
        return None


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj, compact=True):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
        else:
            json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _focus_dover(raw, aid):
    if aid == DFDS_ID:
        m = re.search(r"\b(DOVER\s*:.*)$", raw, re.I | re.S)
        if m:
            return m.group(1).strip()
    return raw


def _clean_text(raw, limit=140):
    s = html.unescape(raw or "")
    s = TCO_RX.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    cut = s[: limit - 1].rsplit(" ", 1)[0]
    return (cut or s[: limit - 1]).rstrip(" ,;:-–") + "…"


def _fetch_recent(token, now, since_id):
    params = {
        "query": QUERY,
        "max_results": str(MAX_RESULTS),
        "tweet.fields": "created_at,author_id,note_tweet",
    }
    if since_id:
        params["since_id"] = str(since_id)
    else:
        start = now - dt.timedelta(hours=BACKFILL_HOURS)
        params["start_time"] = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    url = "https://api.x.com/2/tweets/search/recent?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={"Authorization": "Bearer " + token, "User-Agent": "sitrepnhse-ticker"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = json.loads(r.read().decode("utf-8"))
            return 200, body, None
    except urllib.error.HTTPError as e:
        err_txt = ""
        try:
            err_txt = e.read().decode("utf-8", "replace")[:140]
        except Exception:
            pass
        return e.code, None, "HTTP %s: %s" % (e.code, err_txt)
    except BaseException as ex:
        return 0, None, type(ex).__name__ + ": " + str(ex)[:100]


def _classify_post(p, now):
    aid = str(p.get("author_id") or "")
    if aid not in AUTHORS:
        return None
    username, label = AUTHORS[aid]
    created = _parse_iso(p.get("created_at"))
    if not created:
        return None
    age_h = (now - created).total_seconds() / 3600.0
    if age_h < -0.25 or age_h > POD_FALLBACK_MAX_AGE_H:
        return None

    full_text = ((p.get("note_tweet") or {}).get("text") or p.get("text") or "").strip()
    if not full_text:
        return None

    is_pod = (aid == POD_ID)
    is_calm = is_pod and bool(POD_CALM_RX.search(full_text))
    has_disruption = bool(DISRUPTION_RX.search(full_text))
    if is_calm and not SEVERE_RX.search(full_text) and not re.search(
        r"\b(?:queues?|waiting|wait\s+time|buffer|tap|brock|congestion)\b", full_text, re.I
    ):
        has_disruption = False

    if not has_disruption and not is_calm:
        return None
    if NOISE_RX.search(full_text) and not CLOSURE_RX.search(full_text):
        return None

    if has_disruption:
        sev = "red" if (CLOSURE_RX.search(full_text) and not RESOLVED_RX.search(full_text)) else "amber"
    else:
        sev = "ok"

    return {
        "id": str(p["id"]),
        "author_id": aid,
        "username": username,
        "source": "X",
        "label": label,
        "severity": sev,
        "text": _clean_text(_focus_dover(full_text, aid), 140),
        "time": _iso(created),
        "url": "https://x.com/%s/status/%s" % (username, p["id"]),
        "age_h": age_h,
        "is_pod": is_pod,
        "created_dt": created,
    }


def _build_items(cached_posts, now):
    classified = []
    for p in cached_posts:
        c = _classify_post(p, now)
        if c:
            classified.append(c)
    classified.sort(key=lambda x: x["time"], reverse=True)

    selected, seen_ids, seen_texts = [], set(), set()
    pod_included = False

    for c in classified:
        if c["age_h"] > DISRUPTION_MAX_AGE_H:
            continue
        nt = re.sub(r"\W+", "", c["text"].lower())
        if c["id"] in seen_ids or nt in seen_texts:
            continue
        seen_ids.add(c["id"])
        seen_texts.add(nt)
        if c["is_pod"]:
            pod_included = True
        exp = c["created_dt"] + dt.timedelta(hours=POD_FALLBACK_MAX_AGE_H if c["is_pod"] else DISRUPTION_MAX_AGE_H)
        selected.append((c, exp))

    if not pod_included:
        # Fallback: show only Port of Dover's NEWEST post, so an old disruption post never
        # outlives later updates (24 Dec 2026: PoD now often posts image-only updates).
        newest = None
        for p in cached_posts:
            if str(p.get("author_id") or "") != POD_ID:
                continue
            created = _parse_iso(p.get("created_at"))
            if created and (newest is None or created > newest[0]):
                newest = (created, p)
        if newest and (now - newest[0]).total_seconds() / 3600.0 <= POD_FALLBACK_MAX_AGE_H:
            created, p = newest
            c = next((x for x in classified if x["is_pod"] and x["id"] == str(p["id"])), None)
            if c is None:
                full_text = ((p.get("note_tweet") or {}).get("text") or p.get("text") or "").strip()
                txt = _clean_text(_focus_dover(full_text, POD_ID), 140)
                if len(re.sub(r"\W+", "", txt)) < 12:
                    txt = "Latest traffic update posted as an image, tap to view"
                c = {"id": str(p["id"]), "label": AUTHORS[POD_ID][1], "severity": "ok", "text": txt,
                     "time": _iso(created), "url": "https://x.com/%s/status/%s" % (AUTHORS[POD_ID][0], p["id"]),
                     "created_dt": created}
            exp = created + dt.timedelta(hours=DISRUPTION_MAX_AGE_H)
            selected.append((c, exp))

    sev_rank = {"red": 0, "amber": 1, "ok": 2}
    selected.sort(key=lambda pair: (sev_rank.get(pair[0]["severity"], 1), -pair[0]["created_dt"].timestamp()))

    return [
        {
            "source": "X",
            "label": c["label"],
            "severity": c["severity"],
            "text": c["text"],
            "time": c["time"],
            "url": c["url"],
            "expires": _iso(exp),
        }
        for c, exp in selected
    ]


def main():
    now = dt.datetime.now(UTC)
    state = _load_json(STATE_PATH, {"since_id": None, "last_poll": None, "posts": [], "usage": {"runs": 0, "total_posts": 0}})
    usage = state.get("usage") if isinstance(state.get("usage"), dict) else {"runs": 0, "total_posts": 0}
    last_poll = _parse_iso(state.get("last_poll"))
    due = (not last_poll) or ((now - last_poll).total_seconds() >= POLL_MIN_INTERVAL_MIN * 60)

    token = (os.environ.get("X_BEARER_TOKEN") or "").strip()
    error = None
    posts_returned = 0
    polled = False

    if due:
        if not token:
            error = "no X_BEARER_TOKEN"
            print("x_ticker: skipped (no X_BEARER_TOKEN in env)")
        else:
            polled = True
            code, body, err = _fetch_recent(token, now, state.get("since_id"))
            if code == 200 and isinstance(body, dict):
                new_posts = body.get("data") or []
                posts_returned = len(new_posts)
                newest_id = (body.get("meta") or {}).get("newest_id")
                if newest_id and (not state.get("since_id") or int(newest_id) > int(state["since_id"])):
                    state["since_id"] = str(newest_id)
                by_id = {str(p["id"]): p for p in (state.get("posts") or []) if p.get("id")}
                for p in new_posts:
                    if p.get("id"):
                        by_id[str(p["id"])] = p
                cutoff = now - dt.timedelta(hours=CACHE_KEEP_HOURS)
                kept = [p for p in by_id.values() if (_parse_iso(p.get("created_at")) or dt.datetime.min.replace(tzinfo=UTC)) >= cutoff]
                kept.sort(key=lambda p: p.get("created_at") or "", reverse=True)
                state["posts"] = kept
                state["last_poll"] = _iso(now)
                usage["runs"] = int(usage.get("runs", 0)) + 1
                usage["total_posts"] = int(usage.get("total_posts", 0)) + posts_returned
                usage["last_posts"] = posts_returned
                usage["last_http"] = 200
                usage["last_run"] = _iso(now)
                state["usage"] = usage
            else:
                error = err or ("HTTP %s" % code)
                usage["last_http"] = code
                usage["last_error"] = error
                usage["last_run"] = _iso(now)
                state["usage"] = usage
                print("WARN x_ticker:", error, file=sys.stderr)
            _save_json(STATE_PATH, state, compact=True)
    else:
        print("x_ticker: skip poll (last polled %.1f min ago)" % ((now - last_poll).total_seconds() / 60.0))

    items = _build_items(state.get("posts") or [], now)
    prev_out = _load_json(OUT_JSON, {})
    new_payload = {
        "updated_at": _iso(now),
        "items": items,
        "counts": {
            "total": len(items),
            "by_label": {
                lbl: sum(1 for x in items if x["label"] == lbl)
                for _, lbl in AUTHORS.values()
                if any(x["label"] == lbl for x in items)
            },
        },
        "error": error,
    }
    if prev_out.get("items") != new_payload["items"] or prev_out.get("error") != new_payload["error"] or not os.path.exists(OUT_JSON):
        _save_json(OUT_JSON, new_payload, compact=True)

    if polled:
        print("x_ticker: polled=true posts=%d cached=%d active=%d total_posts=%d err=%s" % (
            posts_returned, len(state.get("posts") or []), len(items), usage.get("total_posts", 0), error or "none"
        ))


if __name__ == "__main__":
    main()
