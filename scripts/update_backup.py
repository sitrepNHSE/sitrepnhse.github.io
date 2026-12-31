#!/usr/bin/env python3
"""Bounded GitHub-side backup for site updates when the box stops dispatching."""
import json, os, sys, time, urllib.request, urllib.error
from datetime import datetime

MAX_HOPS = 24
MAX_SECONDS = 2 * 60 * 60
BOX_STALE_SECONDS = 7 * 60
INTERVAL = 5 * 60
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def api(path, body=None):
    url = os.environ.get("GITHUB_API_URL", "https://api.github.com") + "/repos/" + os.environ["GITHUB_REPOSITORY"] + path
    req = urllib.request.Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "POST",
        headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
        return json.loads(data) if data else {}


def runs(workflow="update.yml"):
    data = api("/actions/workflows/%s/runs?branch=main&per_page=30" % workflow)
    return sorted(data["workflow_runs"], key=lambda r: (r["created_at"], r["id"]), reverse=True)


def dispatch(workflow, inputs):
    api("/actions/workflows/%s/dispatches" % workflow, {"ref": "main", "inputs": {k: str(v) for k, v in inputs.items()}})


def box_runs(items):
    return [r for r in items if r.get("event") == "workflow_dispatch"
            and (r.get("actor") or {}).get("login") not in (None, "github-actions[bot]")]


def latest_box(items):
    b = box_runs(items)
    return ts(b[0]["created_at"]) if b else 0


def box_returned(items, since):
    return latest_box(items) > since


def failures(items):
    n = 0
    for r in items:
        if r.get("status") != "completed" or r.get("conclusion") in ("cancelled", "skipped", "neutral", None):
            continue
        if r.get("conclusion") in ("failure", "timed_out", "startup_failure"):
            n += 1
        else:
            break
    return n


def active_backups(exclude=None):
    return [r for r in runs("update-backup.yml")
            if r.get("status") in ACTIVE and str(r["id"]) != str(exclude)]


def output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write("%s=%s\n" % (name, value))


def number(name, default=0):
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


def gate():
    event = os.environ.get("GITHUB_EVENT_NAME")
    is_backup = event == "schedule" or number("BACKUP_HOP") > 0
    skip = False
    # Box dispatches always reach GitHub so they signal that the box is active.
    # If a backup has only just refreshed the data, avoid fetching it again immediately.
    threshold = 240 if is_backup else 120
    try:
        with open("data.json") as f:
            age = time.time() - ts(json.load(f)["updated_at"])
        skip = 0 <= age < threshold
        if skip:
            print("Skipping duplicate update: data was refreshed %d seconds ago." % age)
    except (OSError, ValueError, KeyError, TypeError):
        skip = False
    output("skip", "true" if skip else "false")


def arm():
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        return
    event = os.environ.get("GITHUB_EVENT_NAME")
    hop = number("BACKUP_HOP")
    deadline = number("BACKUP_DEADLINE")
    anchor = number("BACKUP_ANCHOR")
    if event != "schedule" and hop == 0:
        return
    now = time.time()
    items = runs()
    if hop == 0:
        anchor = int(latest_box(items))
        if now - anchor < BOX_STALE_SECONDS:
            print("Box dispatch is recent; no backup chain needed.")
            return
        deadline = int(now + MAX_SECONDS)
    elif box_returned(items, anchor):
        print("Box dispatch has resumed; stopping backup chain.")
        return

    failed = failures(items)
    if os.environ.get("UPDATE_STATUS") == "failure":
        failed += 1
    if failed >= 3:
        print("Stopping backup chain after repeated update failures.")
        return
    if hop >= MAX_HOPS or now + INTERVAL >= deadline:
        print("Backup chain reached its limit; the GitHub schedule can start another later.")
        return
    for _ in range(3):
        if not active_backups():
            break
        time.sleep(5)
    else:
        if active_backups():
            print("A backup watcher is already active.")
            return
    # Space updates from the start of the current update, normally every five minutes.
    current = api("/actions/runs/" + os.environ["GITHUB_RUN_ID"])
    due = max(int(now) + 30, int(ts(current["created_at"])) + INTERVAL)
    dispatch("update-backup.yml", {
        "hop": hop + 1,
        "deadline": deadline,
        "anchor": anchor,
        "due": due,
    })
    print("Started backup check %d of %d." % (hop + 1, MAX_HOPS))


def watch():
    hop = number("BACKUP_HOP")
    deadline = number("BACKUP_DEADLINE")
    anchor = number("BACKUP_ANCHOR")
    due = number("BACKUP_DUE")
    now = time.time()
    if not (1 <= hop <= MAX_HOPS) or not deadline or now >= deadline or deadline > now + MAX_SECONDS + 60:
        print("Invalid or expired backup chain; stopping.")
        return

    me = int(os.environ["GITHUB_RUN_ID"])
    hard_end = min(now + 8 * 60, deadline)
    target = min(due or now, now + INTERVAL)

    while True:
        older = [r for r in active_backups(exclude=me) if int(r["id"]) < me]
        if older:
            # Give a preceding watcher time to finish after handing over.
            time.sleep(10)
            still = [r for r in active_backups(exclude=me) if int(r["id"]) < me]
            if still:
                print("An earlier backup watcher is active; stopping this duplicate.")
                return

        items = runs()
        now = time.time()
        if box_returned(items, anchor):
            print("Box dispatch has resumed; stopping backup chain.")
            return
        if now >= deadline:
            print("Backup chain expired.")
            return

        active = any(r.get("status") in ACTIVE for r in items)
        recent = [r for r in items if r.get("conclusion") == "success"
                  and now - ts(r["created_at"]) < INTERVAL - 30]
        if now >= target and not active and not recent:
            break
        if now >= hard_end:
            # An existing GitHub update will normally start the next backup check.
            print("Waiting limit reached; leaving continuation to the active or scheduled update.")
            return
        time.sleep(15 if now >= target else min(30, max(1, target - now)))

    if failures(items) >= 3:
        print("Stopping backup chain after repeated update failures.")
        return

    dispatch("update.yml", {"backup_hop": hop, "backup_deadline": deadline, "backup_anchor": anchor})
    print("Dispatched backup update %d of %d." % (hop, MAX_HOPS))


if __name__ == "__main__":
    {"gate": gate, "arm": arm, "watch": watch}[sys.argv[1]]()
