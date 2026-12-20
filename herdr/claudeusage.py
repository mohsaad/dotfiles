#!/usr/bin/env python3
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request

CACHE_PATH = f"/tmp/herdr-claudeusage-{os.getuid()}.json"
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


def get_token():
    if platform.system() == "Darwin":
        try:
            raw = subprocess.check_output(
                ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            creds = json.loads(raw)
            tok = (creds.get("claudeAiOauth") or {}).get("accessToken") or creds.get("accessToken")
            if tok:
                return tok
        except Exception:
            pass

    cred_path = os.path.expanduser("~/.claude/.credentials.json")
    try:
        with open(cred_path, "r", encoding="utf-8") as f:
            creds = json.load(f)
        return (creds.get("claudeAiOauth") or {}).get("accessToken") or creds.get("accessToken")
    except Exception:
        return None


def fetch_usage(token):
    req = urllib.request.Request(
        "https://api.anthropic.com/api/oauth/usage",
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "Accept": "application/json",
            "User-Agent": "herdr-status/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def format_output(data):
    five_h = (data.get("five_hour") or {}).get("utilization")
    seven_d = (data.get("seven_day") or {}).get("utilization")
    if five_h is None and seven_d is None:
        return None
    p5 = f"{round(five_h)}%" if five_h is not None else "-"
    p7 = f"{round(seven_d)}%" if seven_d is not None else "-"
    return f"Claude {p5}/{p7}"


def main():
    cached = read_cache()
    now = time.time()
    if cached and (now - cached.get("ts", 0)) < CACHE_TTL:
        out = format_output(cached.get("data") or {})
        if out:
            print(out)
            return

    data = None
    token = get_token()
    if token:
        try:
            data = fetch_usage(token)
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
