#!/usr/bin/env python3
"""Primary, box-independent timer for publishing live road data."""
import json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

INTERVAL = 300
LIFETIME = 5 * 3600 + 45 * 60
MAX_FAILURES = 5
TIMER = "update-timer.yml"
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
FAILED = {"failure", "timed_out", "startup_failure"}


def log(message):
    print(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), message, flush=True)


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def api(path, body=None):
    url = os.environ.get("GITHUB_API_URL", "https://api.github.com") + "/repos/" + os.environ["GITHUB_REPOSITORY"] + path
    attempts = 4 if body is None else 1
    for attempt in range(attempts):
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
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read()
                return json.loads(data) if data else {}
        except urllib.error.HTTPError as e:
            if attempt + 1 == attempts or (e.code != 429 and e.code < 500):
                raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 == attempts:
                raise
        time.sleep(2 ** (attempt + 1))


def runs(workflow):
    data = api("/actions/workflows/%s/runs?branch=main&per_page=100" % workflow)
    return sorted(data["workflow_runs"], key=lambda r: r["id"], reverse=True)


def active_timers(exclude=()):
    excluded = {str(x) for x in exclude if x}
    return sorted(
        [r for r in runs(TIMER) if r.get("status") in ACTIVE and str(r["id"]) not in excluded],
        key=lambda r: r["id"],
    )


def timer_state(run):
    jobs = api("/actions/runs/%s/jobs?filter=latest&per_page=20" % run["id"])["jobs"]
    looping = [j for j in jobs if j.get("name") == "timer"]
    if looping:
        return "done" if looping[-1].get("status") == "completed" else "timer"
    checks = [j for j in jobs if j.get("name") == "check"]
    if checks and checks[-1].get("status") == "completed":
        if checks[-1].get("conclusion") != "success":
            return "done"
    return "checking"


def output(name, value):
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a") as f:
            f.write("%s=%s\n" % (name, value))


def dispatch(workflow, inputs=None):
    body = {"ref": "main"}
    if inputs:
        body["inputs"] = {k: str(v) for k, v in inputs.items()}
    api("/actions/workflows/%s/dispatches" % workflow, body)


def check():
    me = int(os.environ["GITHUB_RUN_ID"])
    previous = os.environ.get("PREVIOUS_TIMER", "").strip()
    for other in active_timers([me, previous]):
        state = timer_state(other)
        if state == "timer" or (state == "checking" and int(other["id"]) < me):
            if state == "checking":
                # Allow a short duplicate-check job to finish before deciding.
                time.sleep(15)
                current = api("/actions/runs/%s" % other["id"])
                if current.get("status") == "completed" or timer_state(other) == "done":
                    continue
            log("Timer workflow %s is already active; this start will exit." % other["id"])
            output("start", "false")
            return
    output("start", "true")
    log("No other timer is active; starting timer.")


def failure_count(items, since):
    n = 0
    for r in items:
        if ts(r["created_at"]) < since:
            break
        if r.get("status") != "completed":
            continue
        conclusion = r.get("conclusion")
        if conclusion in FAILED:
            n += 1
        elif conclusion == "success":
            break
    return n


def loop():
    started = time.time()
    deadline = time.monotonic() + LIFETIME
    since = int(started)
    next_tick = started
    dispatch_failures = 0
    loop_errors = 0
    last_dispatch = 0

    while time.monotonic() < deadline:
        now = time.time()
        if now < next_tick:
            time.sleep(min(60, next_tick - now, max(0, deadline - time.monotonic())))
            continue

        try:
            items = runs("update.yml")
            failures = failure_count(items, since)
            if failures >= MAX_FAILURES or dispatch_failures >= MAX_FAILURES:
                log("Stopping timer after repeated update or dispatch failures. GitHub schedule will restart it later.")
                output("stop", "true")
                return 1

            now = time.time()
            active = [r for r in items if r.get("status") in ACTIVE]
            recent = [r for r in items
                      if r.get("conclusion") not in FAILED | {"cancelled"}
                      and -60 <= now - ts(r["created_at"]) < INTERVAL]

            if active:
                log("Update %s is still active; checking again in one minute." % active[0]["id"])
                next_tick = now + 60
                loop_errors = 0
                continue
            if recent:
                latest = ts(recent[0]["created_at"])
                next_tick = latest + INTERVAL
                log("Update %s started %ds ago; waiting until its next cycle." % (recent[0]["id"], now - latest))
                loop_errors = 0
                continue
            if last_dispatch and now - last_dispatch < INTERVAL - 15:
                # Maintain the interval after a failed update as well.
                next_tick = last_dispatch + INTERVAL
                loop_errors = 0
                continue

            if any(r.get("status") in ACTIVE for r in runs("planned.yml")):
                log("Planned closures update is active; checking again in one minute.")
                next_tick = now + 60
                loop_errors = 0
                continue

            loop_errors = 0
            try:
                dispatch("update.yml", {"timer_run": os.environ["GITHUB_RUN_ID"]})
                dispatch_failures = 0
                last_dispatch = time.time()
                log("Dispatched Update data.")
                next_tick = last_dispatch + INTERVAL
            except Exception as e:
                dispatch_failures += 1
                log("Could not dispatch update (%s); failure %d." % (type(e).__name__, dispatch_failures))
                # The next iteration checks whether the request nevertheless created a run.
                next_tick = time.time() + 60
        except Exception as e:
            loop_errors += 1
            log("Timer check failed (%s); consecutive errors %d." % (type(e).__name__, loop_errors))
            if loop_errors >= 10:
                log("Ending this timer loop and handing over to a new timer.")
                return 1
            next_tick = time.time() + 60

    log("Timer reached its time limit; handing over.")
    return 0


def handover():
    if os.environ.get("STOP_TIMER") == "true":
        log("Not starting a successor because updates repeatedly failed.")
        return 0
    me = os.environ["GITHUB_RUN_ID"]
    for attempt in range(5):
        try:
            others = active_timers([me])
            successors = [r for r in others if int(r["id"]) > int(me) and timer_state(r) == "timer"]
            if successors:
                log("Successor timer %s is already waiting." % successors[0]["id"])
                return 0
            dispatch(TIMER, {"previous": me})
            log("Dispatched successor timer.")
            return 0
        except Exception as e:
            log("Handover attempt %d failed (%s)." % (attempt + 1, type(e).__name__))
            if attempt < 4:
                time.sleep(10 * (attempt + 1))
    log("Could not hand over; GitHub schedule will restart the timer.")
    return 1


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "check":
        check()
    elif command == "loop":
        sys.exit(loop())
    elif command == "handover":
        sys.exit(handover())
    else:
        sys.exit("unknown command")
