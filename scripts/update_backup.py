#!/usr/bin/env python3
"""Skip duplicate live-data updates."""
import json, os, time
from datetime import datetime


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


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
    is_backup = event == "schedule" or number("BACKUP_HOP") > 0 or bool(os.environ.get("TIMER_RUN", "").strip())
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


if __name__ == "__main__":
    gate()
