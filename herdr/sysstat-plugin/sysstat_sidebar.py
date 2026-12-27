#!/usr/bin/env python3
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

SOURCE_ID = "local.sysstat-sidebar"
INTERVAL_SEC = 5
TTL_MS = 15000
BAR_WIDTH = 10
SEP_LINE = "──────────────────"

PRIORITY_RANK = {
    "blocked": 0,
    "done": 1,
    "working": 2,
    "idle": 3,
    "unknown": 4,
}


def state_dir():
    d = f"/tmp/herdr-sysstat-sidebar-{os.getuid()}"
    os.makedirs(d, exist_ok=True)
    return d


def pid_file():
    return os.path.join(state_dir(), "daemon.pid")


def last_pane_file():
    return os.path.join(state_dir(), "last_pane.txt")


def find_herdr():
    candidates = [
        os.environ.get("HERDR_BIN_PATH"),
        os.path.expanduser("~/.local/bin/herdr"),
        "/opt/homebrew/bin/herdr",
        "/usr/local/bin/herdr",
        shutil.which("herdr"),
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def get_cpu_pct():
    if platform.system() == "Darwin":
        try:
            ncpu = int(subprocess.check_output(["sysctl", "-n", "hw.ncpu"], text=True, timeout=2).strip())
            out = subprocess.check_output(["ps", "-A", "-o", "%cpu"], text=True, timeout=2)
            total = 0.0
            for line in out.splitlines()[1:]:
                line = line.strip()
                if line:
                    try:
                        total += float(line)
                    except ValueError:
                        pass
            pct = total / max(ncpu, 1)
            return max(0, min(100, round(pct)))
        except Exception:
            return 0
    else:
        try:
            def read_stat():
                with open("/proc/stat", "r", encoding="utf-8") as f:
                    parts = [int(x) for x in f.readline().split()[1:]]
                idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                return sum(parts), idle

            t1, i1 = read_stat()
            time.sleep(0.2)
            t2, i2 = read_stat()
            dt = t2 - t1
            di = i2 - i1
            if dt <= 0:
                return 0
            return max(0, min(100, round((dt - di) * 100.0 / dt)))
        except Exception:
            return 0


def get_cpu_temp_c():
    if platform.system() == "Darwin":
        for cmd in (["osx-cpu-temp"], ["smctemp", "-c"]):
            exe = shutil.which(cmd[0])
            if not exe:
                for prefix in ("/opt/homebrew/bin", "/usr/local/bin"):
                    cand = os.path.join(prefix, cmd[0])
                    if os.path.isfile(cand) and os.access(cand, os.X_OK):
                        exe = cand
                        break
            if exe:
                try:
                    out = subprocess.check_output(
                        [exe] + cmd[1:],
                        stderr=subprocess.DEVNULL,
                        text=True,
                        timeout=2,
                    )
                    m = re.search(r"(\d+(?:\.\d+)?)", out)
                    if m:
                        c = float(m.group(1))
                        if 0 < c < 150:
                            return round(c)
                except Exception:
                    pass
        return None

    # Linux: prefer dedicated CPU hwmon drivers, then thermal zones
    driver_priority = {
        "k10temp": 0,
        "zenpower": 0,
        "coretemp": 0,
        "cpu_thermal": 1,
        "soc_thermal": 1,
        "acpitz": 2,
    }
    preferred_labels = ("tctl", "tdie", "package id 0", "cpu")
    candidates = []
    hwmon_root = "/sys/class/hwmon"
    if os.path.isdir(hwmon_root):
        for entry in sorted(os.listdir(hwmon_root)):
            d = os.path.join(hwmon_root, entry)
            try:
                with open(os.path.join(d, "name"), "r", encoding="utf-8") as f:
                    name = f.read().strip().lower()
            except OSError:
                continue
            if name not in driver_priority:
                continue
            prio = driver_priority[name]
            for fname in sorted(os.listdir(d)):
                if not (fname.startswith("temp") and fname.endswith("_input")):
                    continue
                inp = os.path.join(d, fname)
                lbl_path = os.path.join(d, fname[:-6] + "_label")
                label = ""
                try:
                    with open(lbl_path, "r", encoding="utf-8") as f:
                        label = f.read().strip().lower()
                except OSError:
                    pass
                try:
                    with open(inp, "r", encoding="utf-8") as f:
                        raw = int(f.read().strip())
                except Exception:
                    continue
                c = raw / 1000.0 if raw > 200 else float(raw)
                if 0 < c < 150:
                    lbl_prio = 0 if label in preferred_labels else 1
                    candidates.append((prio, lbl_prio, c))
    if candidates:
        candidates.sort(key=lambda x: (x[0], x[1]))
        return round(candidates[0][2])

    tz_root = "/sys/class/thermal"
    tz_types = ("x86_pkg_temp", "cpu-thermal", "coretemp", "k10temp", "acpitz")
    if os.path.isdir(tz_root):
        for entry in sorted(os.listdir(tz_root)):
            if not entry.startswith("thermal_zone"):
                continue
            d = os.path.join(tz_root, entry)
            try:
                with open(os.path.join(d, "type"), "r", encoding="utf-8") as f:
                    ztype = f.read().strip().lower()
                if ztype not in tz_types:
                    continue
                with open(os.path.join(d, "temp"), "r", encoding="utf-8") as f:
                    raw = int(f.read().strip())
                c = raw / 1000.0 if raw > 200 else float(raw)
                if 0 < c < 150:
                    return round(c)
            except Exception:
                continue
    return None


def get_ram_pct():
    if platform.system() == "Darwin":
        try:
            total_bytes = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=2).strip())
            out = subprocess.check_output(["vm_stat"], text=True, timeout=2)
            lines = out.splitlines()
            m = re.search(r"(\d+)", lines[0]) if lines else None
            pagesize = int(m.group(1)) if m else 16384
            stats = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    num = re.sub(r"[^0-9]", "", v)
                    if num:
                        stats[k.strip()] = int(num)
            anon = stats.get("Anonymous pages", 0)
            purge = stats.get("Pages purgeable", 0)
            wired = stats.get("Pages wired down", 0)
            comp = stats.get("Pages occupied by compressor", 0)
            used_bytes = max(0, (anon - purge + wired + comp) * pagesize)
            if total_bytes <= 0:
                return 0
            return max(0, min(100, round(used_bytes * 100.0 / total_bytes)))
        except Exception:
            return 0
    else:
        try:
            info = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        info[parts[0].rstrip(":")] = int(parts[1])
            total = info.get("MemTotal", 0)
            avail = info.get("MemAvailable", info.get("MemFree", 0))
            if total <= 0:
                return 0
            return max(0, min(100, round((total - avail) * 100.0 / total)))
        except Exception:
            return 0


def get_gpu_pct():
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            out = subprocess.check_output(
                [nvidia_smi, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            )
            first = out.splitlines()[0].strip() if out.splitlines() else ""
            if first:
                return max(0, min(100, round(float(first))))
        except Exception:
            pass
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            )
            m = re.search(r'"Device Utilization %"=(\d+)', out)
            if m:
                return max(0, min(100, int(m.group(1))))
        except Exception:
            pass
    return None


def get_disk_pct():
    target = "/System/Volumes/Data" if platform.system() == "Darwin" and os.path.isdir("/System/Volumes/Data") else "/"
    try:
        out = subprocess.check_output(["df", "-k", target], stderr=subprocess.DEVNULL, text=True, timeout=2)
        lines = out.splitlines()
        if len(lines) >= 2:
            parts = lines[1].split()
            if len(parts) >= 5:
                pct = int(re.sub(r"[^0-9]", "", parts[4]))
                return max(0, min(100, pct))
    except Exception:
        pass
    return 0


def render_bar(pct):
    filled = max(0, min(BAR_WIDTH, round(pct * BAR_WIDTH / 100.0)))
    return ("█" * filled) + ("░" * (BAR_WIDTH - filled))


def run_herdr(herdr, args):
    return subprocess.run(
        [herdr] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=4,
    )


def clean_agy_title(title):
    if not title:
        return None
    cleaned = re.sub(r"^Antigravity(?:\s+CLI)?\s*[·•:\-–—|]\s*", "", title).strip()
    if not cleaned or cleaned.lower() in ("antigravity", "antigravity cli"):
        return None
    return cleaned


def pick_bottom_agent(agents):
    def sort_key(a):
        status = a.get("agent_status") or "unknown"
        rank = PRIORITY_RANK.get(status, 4)
        seq = a.get("state_change_seq") or a.get("completion_seq") or 0
        return (rank, -int(seq), a.get("pane_id") or "")

    return sorted(agents, key=sort_key)[-1]


def update_once(herdr):
    res = run_herdr(herdr, ["agent", "list"])
    if res.returncode != 0:
        return False
    data = json.loads(res.stdout)
    agents = (data.get("result") or {}).get("agents") or []
    if not agents:
        return True

    target = pick_bottom_agent(agents)
    target_id = target.get("pane_id")
    if not target_id:
        return True

    # Publish clean task titles for agy panes (stripping the "Antigravity CLI · " prefix)
    for agent in agents:
        if agent.get("agent") != "agy":
            continue
        pid = agent.get("pane_id")
        if not pid:
            continue
        raw_title = agent.get("terminal_title_stripped") or agent.get("terminal_title") or ""
        task = clean_agy_title(raw_title)
        if pid == target_id:
            continue
        if task:
            run_herdr(
                herdr,
                [
                    "pane",
                    "report-metadata",
                    pid,
                    "--source",
                    SOURCE_ID,
                    "--ttl-ms",
                    str(TTL_MS),
                    "--token",
                    f"task={task}",
                ],
            )
        else:
            run_herdr(
                herdr,
                [
                    "pane",
                    "report-metadata",
                    pid,
                    "--source",
                    SOURCE_ID,
                    "--clear-token",
                    "task",
                ],
            )

    prev_id = None
    try:
        with open(last_pane_file(), "r", encoding="utf-8") as f:
            prev_id = f.read().strip() or None
    except Exception:
        pass

    cpu = get_cpu_pct()
    tmp = get_cpu_temp_c()
    ram = get_ram_pct()
    gpu = get_gpu_pct()
    dsk = get_disk_pct()

    cpu_str = f"CPU {render_bar(cpu)} {cpu:2d}%"
    ram_str = f"RAM {render_bar(ram)} {ram:2d}%"
    dsk_str = f"DSK {render_bar(dsk)} {dsk:2d}%"

    args = [
        "pane",
        "report-metadata",
        target_id,
        "--source",
        SOURCE_ID,
        "--ttl-ms",
        str(TTL_MS),
        "--token",
        f"sys_sep={SEP_LINE}",
        "--token",
        f"cpu={cpu_str}",
        "--token",
        f"ram={ram_str}",
        "--token",
        f"dsk={dsk_str}",
    ]
    if target.get("agent") == "agy":
        raw_title = target.get("terminal_title_stripped") or target.get("terminal_title") or ""
        task = clean_agy_title(raw_title)
        if task:
            args.extend(["--token", f"task={task}"])
        else:
            args.extend(["--clear-token", "task"])
    if tmp is not None:
        tmp_str = f"TMP {render_bar(tmp)} {tmp:2d}°C"
        args.extend(["--token", f"tmp={tmp_str}"])
    else:
        args.extend(["--clear-token", "tmp"])
    if gpu is not None:
        gpu_str = f"GPU {render_bar(gpu)} {gpu:2d}%"
        args.extend(["--token", f"gpu={gpu_str}"])
    else:
        args.extend(["--clear-token", "gpu"])

    run_herdr(herdr, args)

    if prev_id and prev_id != target_id:
        existing_ids = {a.get("pane_id") for a in agents}
        if prev_id in existing_ids:
            run_herdr(
                herdr,
                [
                    "pane",
                    "report-metadata",
                    prev_id,
                    "--source",
                    SOURCE_ID,
                    "--clear-token",
                    "sys_sep",
                    "--clear-token",
                    "cpu",
                    "--clear-token",
                    "tmp",
                    "--clear-token",
                    "ram",
                    "--clear-token",
                    "gpu",
                    "--clear-token",
                    "dsk",
                ],
            )

    try:
        with open(last_pane_file(), "w", encoding="utf-8") as f:
            f.write(target_id)
    except Exception:
        pass

    return True


def read_pid():
    try:
        with open(pid_file(), "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def is_pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def stop_daemon():
    pid = read_pid()
    if pid and pid != os.getpid() and is_pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def spawn_daemon():
    stop_daemon()
    script = os.path.abspath(__file__)
    py = sys.executable or shutil.which("python3") or "/usr/bin/python3"
    with open(os.devnull, "rb") as devnull_in, open(os.devnull, "wb") as devnull_out:
        subprocess.Popen(
            [py, script, "daemon"],
            stdin=devnull_in,
            stdout=devnull_out,
            stderr=devnull_out,
            start_new_session=True,
            close_fds=True,
        )


def run_daemon():
    my_pid = os.getpid()
    try:
        with open(pid_file(), "w", encoding="utf-8") as f:
            f.write(str(my_pid))
    except Exception:
        pass

    herdr = find_herdr()
    if not herdr:
        return

    failures = 0
    while True:
        if read_pid() != my_pid:
            break
        try:
            ok = update_once(herdr)
        except Exception:
            ok = False
        if ok:
            failures = 0
        else:
            failures += 1
            if failures >= 6:
                break
        time.sleep(INTERVAL_SEC)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "once"
    if cmd == "start":
        herdr = find_herdr()
        if herdr:
            try:
                update_once(herdr)
            except Exception:
                pass
        spawn_daemon()
    elif cmd == "refresh":
        herdr = find_herdr()
        if herdr:
            try:
                update_once(herdr)
            except Exception:
                pass
        if not is_pid_alive(read_pid()):
            spawn_daemon()
    elif cmd == "daemon":
        run_daemon()
    elif cmd == "stop":
        stop_daemon()
    else:
        herdr = find_herdr()
        if herdr:
            update_once(herdr)


if __name__ == "__main__":
    main()
