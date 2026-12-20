#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys
import time

CACHE_PATH = f"/tmp/herdr-agyusage-{os.getuid()}.json"
CACHE_TTL = 55


def read_cache():
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def write_cache(data):
    try:
        tmp = f"{CACHE_PATH}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "data": data}, f)
        os.replace(tmp, CACHE_PATH)
    except Exception:
        pass


def find_agy():
    candidates = [
        os.path.expanduser("~/.local/bin/agy"),
        "/opt/homebrew/bin/agy",
        "/usr/local/bin/agy",
        shutil.which("agy"),
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def fetch_usage():
    agy = find_agy()
    if not agy:
        return None
    raw = subprocess.check_output(
        [agy, "usage", "--json"],
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=15,
    )
    payload = json.loads(raw)
    groups = ((payload.get("command") or {}).get("data") or {}).get("groups") or []
    buckets = {}
    for g in groups:
        for b in g.get("buckets") or []:
            bid = b.get("id")
            rem = b.get("remaining_fraction")
            if bid and rem is not None:
                used = max(0, min(100, round((1.0 - float(rem)) * 100)))
                buckets[bid] = used
    return buckets or None


def format_output(buckets):
    g5 = buckets.get("gemini-5h")
    gw = buckets.get("gemini-weekly")
    t5 = buckets.get("3p-5h")
    tw = buckets.get("3p-weekly")
    if g5 is None and gw is None and t5 is None and tw is None:
        return None
    g_str = f"{g5 if g5 is not None else '-'}%/{gw if gw is not None else '-'}%"
    if (t5 or 0) > 0 or (tw or 0) > 0:
        t_str = f"{t5 if t5 is not None else '-'}%/{tw if tw is not None else '-'}%"
        return f"Agy G:{g_str} 3P:{t_str}"
    return f"Agy {g_str}"


def main():
    cached = read_cache()
    now = time.time()
    if cached and (now - cached.get("ts", 0)) < CACHE_TTL:
        out = format_output(cached.get("data") or {})
        if out:
            print(out)
            return

    data = None
    try:
        data = fetch_usage()
        if data:
            write_cache(data)
    except Exception:
        data = None

    if data is None and cached:
        data = cached.get("data")

    if data:
        out = format_output(data)
        if out:
            print(out)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
