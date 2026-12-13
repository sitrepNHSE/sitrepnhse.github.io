#!/usr/bin/env python3
"""Convert @HighwaysSEAST posts to the live page's x_posts.json and push it to the repo.
Usage: bash -lc 'python3 /workspace/nh/livepage/push_x_posts.py [SOURCE] [--no-push]'
SOURCE defaults to /workspace/nh/exports/x_posts.json (X API format {"data":[...]}) and may also be
{"posts":[...]} or a plain list. Each post needs id, created_at, text (url optional).
Keeps posts from the last 24 hours before the fetch; if there are none, keeps the latest 5, marked older.
Pushes with GITHUB_PAGE_TOKEN (never printed). The token expires around 12 Jan 2027; after that a new token is needed.
"""
import json, os, subprocess, sys
from datetime import datetime, timezone, timedelta

REPO = "/workspace/nh/livepage"
SRC = "/workspace/nh/exports/x_posts.json"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
if args: SRC = args[0]
push = "--no-push" not in sys.argv

raw = json.load(open(SRC))
items = raw.get("data") or raw.get("posts") or [] if isinstance(raw, dict) else raw
now = datetime.now(timezone.utc)
posts, seen = [], set()
for p in items:
    pid = str(p.get("id") or "")
    if not pid.isdigit() or pid in seen or not p.get("created_at"): continue
    refs = [r.get("type") for r in (p.get("referenced_tweets") or p.get("referenced_posts") or [])]
    if "retweeted" in refs or "replied_to" in refs or p.get("in_reply_to_user_id"): continue
    if (p.get("text") or "").startswith("RT @"): continue
    seen.add(pid)
    text = ((p.get("note_tweet") or p.get("note_post") or {}).get("text")) or p.get("text") or ""
    posts.append({"id": pid, "created_at": p["created_at"], "text": text, "url": "https://x.com/HighwaysSEAST/status/" + pid})
posts.sort(key=lambda p: p["created_at"], reverse=True)
cut = now - timedelta(hours=24)
recent = [p for p in posts if datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")) >= cut]
older = not recent
keep = recent if recent else posts[:5]
out = {"account": "HighwaysSEAST", "fetched_at": now.replace(microsecond=0).isoformat(), "older": older, "posts": keep}
json.dump(out, open(os.path.join(REPO, "x_posts.json"), "w"), ensure_ascii=False, indent=1)
print("posts kept:", len(keep), "(older fallback)" if older else "(last 24h)",
      (keep[-1]["created_at"] + " to " + keep[0]["created_at"]) if keep else "")

if push:
    tok = os.environ.get("GITHUB_PAGE_TOKEN", "")
    if not tok: sys.exit("GITHUB_PAGE_TOKEN not set (run with bash -lc)")
    import base64
    env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
               GIT_CONFIG_VALUE_0="Authorization: basic " + base64.b64encode(("x-access-token:" + tok).encode()).decode())
    def git(*a):
        r = subprocess.run(["git", "-C", REPO, *a], env=env, capture_output=True, text=True)
        if r.returncode: sys.exit("git %s failed: %s" % (a[0], (r.stderr or r.stdout).replace(tok, "***")[-400:]))
        return r.stdout.strip()
    git("pull", "-q", "--rebase", "--autostash", "origin", "main")
    git("add", "x_posts.json")
    if git("status", "--porcelain", "x_posts.json"):
        git("commit", "-q", "-m", "Update X posts")
        git("push", "-q", "origin", "main")
        print("pushed")
    else:
        print("no change, nothing pushed")
