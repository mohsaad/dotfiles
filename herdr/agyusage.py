#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys
import time

CACHE_PATH = f"/tmp/herdr-agyusage-{os.getuid()}.json"
LOCK_PATH = f"{CACHE_PATH}.lock"
CACHE_TTL = 55
LOCK_TTL = 30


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


def lock_fresh():
    try:
        return (time.time() - os.path.getmtime(LOCK_PATH)) < LOCK_TTL
    except OSError:
        return False


def spawn_refresh():
    if lock_fresh():
        return
    try:
        with open(LOCK_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        return
    py = sys.executable or shutil.which("python3") or "/usr/bin/python3"
    with open(os.devnull, "rb") as devnull_in, open(os.devnull, "wb") as devnull_out:
        subprocess.Popen(
            [py, os.path.abspath(__file__), "--refresh"],
            stdin=devnull_in,
            stdout=devnull_out,
            stderr=devnull_out,
            start_new_session=True,
            close_fds=True,
        )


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
    if len(sys.argv) > 1 and sys.argv[1] == "--refresh":
        try:
            data = fetch_usage()
            if data:
                write_cache(data)
        finally:
            try:
                os.unlink(LOCK_PATH)
            except OSError:
                pass
        return

    cached = read_cache()
    now = time.time()
    if not cached or (now - cached.get("ts", 0)) >= CACHE_TTL:
        # Herdr kills status commands after 2s and `agy usage` takes ~2.3s;
        # refresh asynchronously so the tab bar stays fast and fresh.
        spawn_refresh()

    if cached:
        out = format_output(cached.get("data") or {})
        if out:
            print(out)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
