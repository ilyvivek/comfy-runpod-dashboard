#!/usr/bin/env python3
"""Pod-side boot-status reporter — runs INSIDE the RunPod pod during setup.

This file's SOURCE TEXT is embedded into the bootstrap script by
runpod_manager.generate_bootstrap_script() (read via _pod_status_helper_source)
and written to /tmp/pod_status.py on the pod before anything else happens.
It never runs on Windows — it exists so the dashboard can SEE setup progress
(download percent, speed, ETA) instead of staring at a blind health-check.

One file, five jobs (chosen by the first command-line argument):
  server    - serve /tmp/boot_status.json as JSON on 0.0.0.0:8189
  heartbeat - refresh the heartbeat timestamp (background loop, every 5 s)
  stage     - record the current setup stage (plain-English label)
  file      - record one model file's status (+ bytes/speed/ETA)
  watch     - follow ONE aria2c download: parse its console summary lines
              every 2 s and feed live numbers into the status file until
              the download process exits, then mark it done/failed.

Design rules:
  - Reporting must NEVER break the setup: every disk write is wrapped so a
    failure only costs us visibility, never the download itself.
  - Total size, downloaded bytes, speed, and ETA all come from aria2c's OWN
    summary output — nothing is invented.
"""
import json
import os
import re
import sys
import time

STATUS_FILE = "/tmp/boot_status.json"
PORT = 8189


def _read():
    try:
        with open(STATUS_FILE) as f:
            return json.load(f)
    except Exception:
        return {"stage": "starting", "files": [], "current_file": "", "heartbeat": time.time()}


def _write(d):
    d["heartbeat"] = time.time()
    tmp = STATUS_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, STATUS_FILE)
    except Exception:
        pass  # reporting must never break the setup itself


def cmd_heartbeat():
    d = _read()
    _write(d)


def cmd_stage(label):
    d = _read()
    d["stage"] = label
    d.setdefault("files", [])
    _write(d)


def cmd_file(name, status, *vals):
    d = _read()
    files = d.setdefault("files", [])
    entry = next((f for f in files if f.get("name") == name), None)
    if entry is None:
        entry = {"name": name}
        files.append(entry)
    entry["status"] = status
    for k, v in zip(("downloaded_mb", "total_mb", "speed_mbs", "eta_seconds"), vals):
        try:
            entry[k] = round(float(v), 1)
        except (TypeError, ValueError):
            pass
    active = [f for f in files if f.get("status") == "active"]
    d["current_file"] = active[0]["name"] if active else ""
    _write(d)


# aria2c prints periodic summary lines like:
#   [#8f1a2b 51MiB/6600MiB(0.8%)CN:16 DL:45MiB ETA:2m25s]
_UNITS = {"KiB": 1.0 / 1024, "MiB": 1.0, "GiB": 1024.0, "TiB": 1048576.0}
_LINE = re.compile(
    r"\[#\w+ ([\d.]+)([KMGT]iB)/([\d.]+)([KMGT]iB)\([\d.]+%\)CN:\d+ DL:([\d.]+)([KMGT]iB)(?:\s+ETA:([^\]]+)\])?"
)


def _eta_secs(text):
    if not text:
        return None
    secs = 0
    for num, unit in re.findall(r"(\d+)(h|m|s)", text):
        secs += int(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    return secs or None


def cmd_watch(name, logpath, pid, dest):
    cmd_file(name, "active")
    while True:
        try:
            os.kill(int(pid), 0)
            alive = True
        except OSError:
            alive = False
        if not alive:
            break
        done = total = speed = None
        eta = None
        try:
            with open(logpath, errors="ignore") as f:
                for line in f:
                    m = _LINE.search(line)
                    if m:
                        done = float(m.group(1)) * _UNITS[m.group(2)]
                        total = float(m.group(3)) * _UNITS[m.group(4)]
                        speed = float(m.group(5)) * _UNITS[m.group(6)]
                        eta = _eta_secs(m.group(7))
        except OSError:
            pass
        cmd_file(name, "active", done or 0, total or 0, speed or 0, eta or 0)
        time.sleep(2)
    # Process ended: success = destination present AND no .aria2 control file.
    if os.path.exists(dest + ".aria2") or not os.path.exists(dest):
        cmd_file(name, "failed", 0, 0, 0, 0)
    else:
        size_mb = round(os.path.getsize(dest) / (1024 * 1024), 1)
        cmd_file(name, "done", size_mb, size_mb, 0, 0)


def cmd_server():
    import http.server

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                data = open(STATUS_FILE, "rb").read()
            except Exception:
                data = b'{"stage":"starting"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    http.server.HTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "server":
        cmd_server()
    elif cmd == "heartbeat":
        cmd_heartbeat()
    elif cmd == "stage":
        cmd_stage(sys.argv[2])
    elif cmd == "file":
        cmd_file(sys.argv[2], sys.argv[3], *sys.argv[4:])
    elif cmd == "watch":
        cmd_watch(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
