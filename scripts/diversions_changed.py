#!/usr/bin/env python3
"""Exit 0 if diversions/data changed against HEAD, ignoring the "generated" timestamp."""
import json, subprocess, sys


def head(path):
    try:
        return json.loads(subprocess.check_output(["git", "show", "HEAD:" + path], stderr=subprocess.DEVNULL))
    except Exception:
        return None


def strip(d):
    if isinstance(d, dict) and isinstance(d.get("meta"), dict):
        d = dict(d)
        m = dict(d["meta"])
        m.pop("generated", None)
        d["meta"] = m
    return d


changed = False
for path in ("diversions/data/diversions.json", "diversions/data/index.json", "national/diversions.json", "national/diversions_index.json"):
    try:
        with open(path) as fh:
            new = strip(json.load(fh))
    except FileNotFoundError:
        continue
    if new != strip(head(path)):
        changed = True
print("changed" if changed else "unchanged")
sys.exit(0 if changed else 1)
