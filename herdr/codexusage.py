#!/usr/bin/env python3
import glob
import json
import os
import sys
import time
import urllib.request

CACHE_PATH = f"/tmp/herdr-codexusage-{os.getuid()}.json"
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


def fetch_api():
    auth_path = os.path.expanduser("~/.codex/auth.json")
    with open(auth_path, "r", encoding="utf-8") as f:
        auth = json.load(f)
    tokens = auth.get("tokens") or {}
    tok = tokens.get("access_token")
    acct = tokens.get("account_id")
    if not tok:
        return None
    headers = {
        "Authorization": f"Bearer {tok}",
        "Accept": "application/json",
        "User-Agent": "herdr-status/1.0",
    }
    if acct:
        headers["ChatGPT-Account-Id"] = acct
    req = urllib.request.Request("https://chatgpt.com/backend-api/wham/usage", headers=headers)
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rl = data.get("rate_limit") or {}
    p5 = (rl.get("primary_window") or {}).get("used_percent")
    p7 = (rl.get("secondary_window") or {}).get("used_percent")
    if p5 is None and p7 is None:
        return None
    return {"five_hour": p5, "seven_day": p7}


def fallback_session_logs():
    files = sorted(glob.glob(os.path.expanduser("~/.codex/sessions/*/*/*/*.jsonl")))
    for path in reversed(files[-10:]):
        last_rl = None
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    if "token_count" not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    payload = obj.get("payload") or {}
                    if obj.get("type") == "event_msg" and payload.get("type") == "token_count":
                        rl = payload.get("rate_limits")
                        if rl:
                            last_rl = rl
        except Exception:
            continue
        if last_rl:
            p5 = (last_rl.get("primary") or {}).get("used_percent")
            p7 = (last_rl.get("secondary") or {}).get("used_percent")
            if p5 is not None or p7 is not None:
                return {"five_hour": p5, "seven_day": p7}
    return None


def format_output(data):
    p5 = data.get("five_hour")
    p7 = data.get("seven_day")
    if p5 is None and p7 is None:
        return None
    s5 = f"{round(p5)}%" if p5 is not None else "-"
    s7 = f"{round(p7)}%" if p7 is not None else "-"
    return f"Codex {s5}/{s7}"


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
        data = fetch_api()
        if data:
            write_cache(data)
    except Exception:
        data = None

    if data is None:
        data = fallback_session_logs()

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
