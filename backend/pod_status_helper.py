#!/usr/bin/env python3
"""Pod-side boot-status reporter — runs INSIDE the RunPod pod during setup.

This file's SOURCE TEXT is embedded into the bootstrap script by
runpod_manager.generate_bootstrap_script() (read via _pod_status_helper_source)
and written to /tmp/pod_status.py on the pod before anything else happens.
It never runs on Windows — it exists so the dashboard can SEE setup progress
(download percent, speed, ETA) instead of staring at a blind health-check.

One file, six jobs (chosen by the first command-line argument):
  server    - serve /tmp/boot_status.json as JSON on 0.0.0.0:8189
  heartbeat - refresh the heartbeat timestamp (background loop, every 5 s)
  stage     - record the current setup stage (plain-English label)
  detail    - record a SUB-stage detail line (e.g. "cloning ComfyUI",
              "installing pip deps", "cloning custom node X") so a slow
              stage reads clearly instead of looking stuck (fix 2026-08-27)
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
import fcntl
import json
import os
import re
import subprocess
import sys
import time

STATUS_FILE = "/tmp/boot_status.json"
PORT = 8189
# FAST-BOOT (2026-11-29): with a network volume attached (FAST_BOOT=1) ComfyUI,
# models, and the venv live on the volume at /workspace/ComfyUI, so every helper
# path (live downloads, disk checks, model listings) must follow.
COMFYUI_DIR = os.environ.get("COMFYUI_DIR") or ("/workspace/ComfyUI" if os.environ.get("FAST_BOOT") == "1" else "/ComfyUI")
# OUTPUTS STAY EPHEMERAL (2026-11-29): generated files go to the container disk,
# NEVER the volume — otherwise every session's images would accumulate on the
# paid volume. ComfyUI is launched with --output-directory /tmp/comfy-output.
OUTPUT_DIR = "/tmp/comfy-output"
# RACE FIX (2026-10-01, seen live 14:46 run pod adthk5e0gcgyer): the bootstrap
# launches N download watchers in parallel and EVERY one of them
# read-modify-writes the SAME status file. A plain read-then-write lets two
# watchers read the same state and then overwrite each other, so a finished
# download's final "done" write could be LOST — the entry stayed "active" at
# ~100% forever, and the queue's partial-file race guard then blocked the job
# for its full 300 s timeout even though the model was already on disk. This
# lock makes each read-modify-write atomic so no write is ever lost.
_LOCK_FILE = "/tmp/pod_status.lock"


class _StatusLock:
    """Exclusive lock around a status-file read-modify-write (see _LOCK_FILE)."""

    def __enter__(self):
        self._fh = None
        try:
            self._fh = open(_LOCK_FILE, "w")
            fcntl.flock(self._fh, fcntl.LOCK_EX)
        except Exception:
            self._fh = None  # locking must never break the setup itself
        return self

    def __exit__(self, *exc):
        try:
            if self._fh is not None:
                fcntl.flock(self._fh, fcntl.LOCK_UN)
                self._fh.close()
        except Exception:
            pass
        return False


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
    with _StatusLock():
        d = _read()
        _write(d)


# Setup stages in the order the bootstrap reaches them. The reporter only ever
# ADVANCES forward through this list — it never regresses. This stops the UI
# from showing a false "Downloading models -> Launching ComfyUI" loop when the
# dashboard polls a pod whose status file is momentarily stale (seen live
# 2026-08-25: the stage flipped back to "Downloading models" after "Launching
# ComfyUI" because two pods were created at once and the dashboard polled both).
_STAGE_ORDER = [
    "Preparing pod (installing download tools)",
    "Downloading ComfyUI itself",
    "Downloading models",
    "Installing custom nodes",
    "Launching ComfyUI",
]


def cmd_stage(label):
    with _StatusLock():
        d = _read()
        d.setdefault("files", [])
        current = d.get("stage") or ""
        # TRUE STEP TIMES (2026-12-19, setup timeline showed 0:00 for every
        # finished step): record the pod-clock time each stage label is FIRST
        # reached, so the dashboard can show real per-step durations instead of
        # the moment its (slower) poll happened to notice the change.
        st = d.setdefault("stage_times", {})
        if label not in st:
            st[label] = time.time()
        # Only move FORWARD through the known stages. Unknown labels (e.g. a future
        # bootstrap) are always allowed through so we never block a real advance.
        if current in _STAGE_ORDER and label in _STAGE_ORDER:
            if _STAGE_ORDER.index(label) < _STAGE_ORDER.index(current):
                _write(d)  # keep the recorded step time, but never regress the stage
                return  # never regress — keep the furthest stage reached
        d["stage"] = label
        _write(d)


def cmd_mark_last(label):
    """Like cmd_mark, but the LAST call wins (several installs finishing one after another)."""
    with _StatusLock():
        d = _read()
        d.setdefault("stage_times", {})[label] = time.time()
        _write(d)


def cmd_mark(label):
    """Record WHEN a background step began/ended (TRUE STEP TIMES, 2026-12-19) without
    changing the displayed stage — for steps that overlap others (ComfyUI source,
    Python packages), which have no stage of their own."""
    with _StatusLock():
        d = _read()
        st = d.setdefault("stage_times", {})
        if label not in st:
            st[label] = time.time()
        _write(d)


def cmd_detail(text):
    """Record a SUB-stage detail line so a slow stage reads clearly.

    The dashboard shows this under the current stage (e.g. "cloning ComfyUI",
    "installing pip deps", "cloning custom node X", "installing node deps for
    X"). It is purely informational — it never changes the stage itself.
    """
    with _StatusLock():
        d = _read()
        d["detail"] = text
        _write(d)


def cmd_file(name, status, *vals):
    with _StatusLock():
        d = _read()
        files = d.setdefault("files", [])
        entry = next((f for f in files if f.get("name") == name), None)
        if entry is None:
            entry = {"name": name}
            files.append(entry)
        entry["status"] = status
        # 5th value slot (2026-09-01): "stalled" — a 0/1 flag set by cmd_watch when
        # a download trips a stall threshold. It is POPUP-ONLY: it never kills the
        # download or the pod. The backend relays it to the frontend so the user
        # sees WHICH model stalled and can act (replace URL / blacklist / upload).
        for k, v in zip(("downloaded_mb", "total_mb", "speed_mbs", "eta_seconds", "stalled"), vals):
            try:
                entry[k] = round(float(v), 1)
            except (TypeError, ValueError):
                pass
        active = [f for f in files if f.get("status") == "active"]
        d["current_file"] = active[0]["name"] if active else ""
        _write(d)


# aria2c summary lines look like "[#8f1a2b 51MiB/6600MiB(0.8%)CN:16 DL:45MiB
# ETA:2m25s]" but are BLOCK-BUFFERED when stdout is redirected to a file, so
# they may only appear at exit (seen live 2026-08-25). PRIMARY progress source
# is therefore the DESTINATION FILE SIZE itself (aria2c runs with
# --file-allocation=none so the file grows as bytes arrive); the log is only a
# bonus source for total size / speed / ETA.
_UNITS = {"KiB": 1.0 / 1024, "MiB": 1.0, "GiB": 1024.0, "TiB": 1048576.0}
_RE_DONE = re.compile(r"\[#\w+ ([\d.]+)([KMGT]iB)/")
_RE_TOTAL = re.compile(r"/([\d.]+)([KMGT]iB)\(")
_RE_SPEED = re.compile(r"DL:([\d.]+)([KMGT]iB)")
_RE_ETA = re.compile(r"ETA:([^\]]+)\]")


def _eta_secs(text):
    if not text:
        return None
    secs = 0
    for num, unit in re.findall(r"(\d+)(h|m|s)", text):
        secs += int(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    return secs or None


def _content_length_mb(url):
    """Total file size in MB from a HEAD request (presigned R2 / HF both allow it)."""
    if not url:
        return None
    try:
        import urllib.request

        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as r:
            cl = r.headers.get("Content-Length")
            if cl:
                return float(cl) / (1024 * 1024)
    except Exception:
        pass
    return None


def _dest_size_mb(dest):
    try:
        st = os.stat(dest)
        alloc = getattr(st, "st_blocks", 0) * 512
        bytes_val = min(alloc, st.st_size) if alloc > 0 else st.st_size
        return bytes_val / (1024 * 1024)
    except OSError:
        return 0.0


def _append_download(filename, status, **extra):
    """Track a post-launch download in /tmp/pod_downloads.json (served by the server).

    LIVE-DOWNLOAD PROGRESS (fix 2026-09-01, seen live 08:20 run): the old
    entries were just {name, ts} — no bytes, no speed, no stall flag — so a
    live download that stalled was INVISIBLE (no stall popup, no progress).
    Now each entry carries downloaded_mb / total_mb / speed_mbs / eta_seconds /
    stalled so the dashboard can show live progress and the stall popup can
    fire for live downloads exactly like boot downloads.
    """
    try:
        with _StatusLock():
            data = {"active": [], "done": [], "failed": []}
            try:
                with open("/tmp/pod_downloads.json") as f:
                    data = json.load(f)
            except Exception:
                pass
            for bucket in ("active", "done", "failed"):
                data[bucket] = [x for x in data.get(bucket, []) if x.get("name") != filename]
            entry = {"name": filename, "ts": time.time()}
            entry.update(extra)
            data.setdefault(status, []).append(entry)
            with open("/tmp/pod_downloads.json", "w") as f:
                json.dump(data, f)
    except Exception:
        pass


def cmd_watch_live(name, logpath, pid, dest, url=""):
    """Follow ONE post-launch (live) download and write progress + stall flags.

    Mirrors cmd_watch but writes to /tmp/pod_downloads.json (the live-download
    store served at /downloads) instead of boot_status.json. This is what makes
    a live download VISIBLE: the dashboard can show "downloading X (Y MB/s)"
    and the stall popup can fire when a live download stalls (fix 2026-09-01,
    seen live 08:20 run: the generate hung with no stall popup because live
    downloads had no watcher at all).
    """
    total_mb = _content_length_mb(url)
    _append_download(name, "active", downloaded_mb=0, total_mb=round(total_mb or 0, 1), speed_mbs=0, eta_seconds=0, stalled=0)
    last_size = 0.0
    last_disk_speed = 0.0
    last_t = time.time()
    # SLOW-DOWNLOAD WINDOW REMOVED (user request 2026-11-27, report "Model
    # blacklisting"): the pod-side stall flag is gone; live progress is still
    # reported, but a download is never flagged as "stalled".
    while True:
        time.sleep(1)
        try:
            os.kill(int(pid), 0)
            alive = True
        except OSError:
            alive = False
        if not alive:
            break
        disk_done = _dest_size_mb(dest)
        done_parsed = total_parsed = speed_parsed = None
        eta_text = None
        try:
            with open(logpath, errors="ignore") as f:
                for line in f:
                    m = _RE_DONE.search(line)
                    if m:
                        done_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_TOTAL.search(line)
                    if m and total_parsed is None:
                        total_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_SPEED.search(line)
                    if m:
                        speed_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_ETA.search(line)
                    if m:
                        eta_text = m.group(1)
        except OSError:
            pass
        # TOTAL-SIZE FIX (2026-09-21, seen live 18:39 run): the HEAD size can
        # be WRONG (a Civitai URL reported 31065.6 MB while aria2c's own
        # summary showed the real 24 GiB), which made the reporter show a false
        # "100%" while the download was still at 86% — the app then moved to
        # "Waiting for ComfyUI" and the boot deadline expired. The aria2c
        # summary total is the GROUND TRUTH for the actual download, so prefer
        # it whenever it is available.
        if total_parsed:
            if total_mb is None or abs(total_parsed - total_mb) > 1.0:
                if total_mb is not None:
                    _log_download(logpath, f"TOTAL-SIZE MISMATCH {name}: HEAD said {total_mb:.1f} MB, aria2c says {total_parsed:.1f} MB — using aria2c's total.")
                total_mb = total_parsed
        now = time.time()
        try:
            log_fresh = (now - os.path.getmtime(logpath)) <= 6.0
        except OSError:
            log_fresh = False
        dt = now - last_t
        if dt >= 1.0:
            disk_speed = max(0.0, (disk_done - last_size) / dt)
            last_size, last_t = disk_done, now
            last_disk_speed = disk_speed
        else:
            disk_speed = last_disk_speed
        done = done_parsed if (log_fresh and done_parsed is not None) else disk_done
        speed = speed_parsed if (log_fresh and speed_parsed is not None) else disk_speed
        eta = None
        if log_fresh and eta_text:
            eta = _eta_secs(eta_text)
            if eta is None and total_mb and speed > 0.01:
                eta = max(0, (total_mb - done) / speed)
        elif total_mb and speed > 0.01:
            eta = max(0, (total_mb - done) / speed)
        elif eta_text:
            eta = _eta_secs(eta_text)
        # ---- STALL DETECTION REMOVED (user request 2026-11-27) ----
        # NEVER report 100% while the download is still running (fix 2026-09-21):
        # a false "done" made the app move to "Waiting for ComfyUI" mid-download.
        shown_done = done
        if total_mb and shown_done >= total_mb:
            shown_done = max(0.0, total_mb - 0.1)
        _append_download(name, "active", downloaded_mb=round(shown_done, 1), total_mb=round(total_mb or 0, 1), speed_mbs=round(speed, 1), eta_seconds=round(eta or 0), stalled=0)
    # Process ended: success = destination present AND no .aria2 control file.
    if os.path.exists(dest + ".aria2") or not os.path.exists(dest):
        _append_download(name, "failed", downloaded_mb=0, total_mb=round(total_mb or 0, 1), speed_mbs=0, eta_seconds=0, stalled=0)
    else:
        size_mb = round(_dest_size_mb(dest), 1)
        _append_download(name, "done", downloaded_mb=size_mb, total_mb=size_mb, speed_mbs=0, eta_seconds=0, stalled=0)


def _is_downloading_now(name, dest):
    """Return True if *name* / *dest* is already actively downloading (boot or live)."""
    try:
        d = _read()
        if any(f.get("name") == name and f.get("status") == "active" for f in (d.get("files") or [])):
            return True
    except Exception:
        pass
    try:
        with open("/tmp/pod_downloads.json") as f:
            data = json.load(f)
        if any(x.get("name") == name for x in (data.get("active") or [])):
            return True
    except Exception:
        pass
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    raw = f.read()
                args = [a for a in raw.decode("utf-8", "ignore").split("\x00") if a]
                if any(a == "aria2c" or a.endswith("/aria2c") for a in args) and (dest in args or name in args):
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def cmd_download(name, mtype, url):
    """Download ONE model file NOW (after the pod is already running).

    Runs aria2c in the background exactly like the bootstrap does, with the
    same --file-allocation=none so progress is measured from file growth.
    Auth headers use the pod env vars (HF_TOKEN / CIVITAI_API_KEY) — never a
    secret in a URL. This powers "add a model after pod launch" (user mandate
    2026-08-25, confirmed design).

    LIVE-DOWNLOAD WATCHER (fix 2026-09-01, seen live 08:20 run): after
    launching aria2c, a background `watch_live` process follows the download
    and writes progress + stall flags into /tmp/pod_downloads.json, so the
    dashboard can show live progress and the stall popup can fire for live
    downloads too.
    """
    import shlex
    import subprocess

    # Args arrive shell-unescaped from the backend HTTP call.
    safe_name = shlex.quote(name)
    safe_mtype = shlex.quote(mtype)
    safe_url = shlex.quote(url)
    destdir = f"{COMFYUI_DIR}/models/{mtype}"
    dest = f"{destdir}/{name}"
    # ALREADY-PRESENT SKIP (fix 2026-09-28, seen live 00:55 run pod
    # 3gwmmzwtk8or7f): a live download of a file that is ALREADY fully on the
    # pod is pure waste — and worse, it makes the queue's partial-file race
    # guard (_wait_downloads_settle) wait for a redundant re-download of a
    # multi-GB model before it will submit the workflow, so the job sits in
    # "preparing" and never generates. The agent's add_model re-queues a live
    # download for EVERY model whenever a pod is running (even ones already on
    # disk), so this skip is what stops that. A file counts as "already
    # present" when it exists, is non-empty, and has NO aria2 control file
    # (aria2c removes the .aria2 file only on a COMPLETE download; a
    # killed/partial download leaves it, so a partial file is still
    # re-downloaded).
    try:
        if os.path.exists(dest) and os.path.getsize(dest) > 0 and not os.path.exists(dest + ".aria2"):
            _mb = round(os.path.getsize(dest) / (1024 * 1024), 1)
            _append_download(name, "done", downloaded_mb=_mb, total_mb=_mb, speed_mbs=0, eta_seconds=0, stalled=0)
            _log_download("/tmp/dl_post.log", f"{name} already present on the pod — skipping redundant download.")
            return "present"
    except Exception:
        pass
    try:
        if _is_downloading_now(name, dest):
            _log_download("/tmp/dl_post.log", f"{name} is already downloading on the pod — skipping duplicate live download.")
            return "downloading"
    except Exception:
        pass
    headers = []
    # HF AUTH ON RESOLVED CDN URLS (fix 2026-11-07): the app pre-resolves a
    # `huggingface.co` link to its Xet CDN address (us.aws.cdn.hf.co /
    # cas-bridge.xethub.hf.co), which no longer contains "huggingface.co", so
    # match the raw link AND every resolved HF/Xet CDN domain. The header is
    # attached ONLY when the matching token is set on the pod (the same guard
    # the bootstrap uses), and it is QUOTED so bash passes
    # "Authorization: Bearer $TOKEN" to aria2c as ONE word — unquoted, bash
    # split it and aria2c tried to fetch a URL literally named "Bearer"
    # ("Unrecognized URI or unsupported protocol: Bearer"), which failed every
    # live HuggingFace and Civitai download (fix 2026-11-25).
    _hf = (
        "huggingface.co" in url
        or ".cdn.hf.co" in url
        or ".xethub.hf.co" in url
        or "cas-bridge.xethub.hf.co" in url
        or url.startswith("https://")
        and "hf.co" in url
    )
    if _hf and os.environ.get("HF_TOKEN"):
        headers.append('--header="Authorization: Bearer $HF_TOKEN"')
    elif ("civitai.com" in url or "civitai.red" in url) and os.environ.get("CIVITAI_API_KEY"):
        # Match ANY Civitai domain (civitai.com, civitai.red, ...). VERIFIED
        # LIVE 2026-08-27: civitai.red gated models answer 401 without the
        # bearer token and 307 (redirect) with it.
        headers.append('--header="Authorization: Bearer $CIVITAI_API_KEY"')
    header_str = " ".join(headers)
    cmd = (
        f"mkdir -p {shlex.quote(destdir)} && "
        f"aria2c -x8 -s8 -k2M --lowest-speed-limit=256K --timeout=15 --connect-timeout=10 --max-tries=8 --retry-wait=2 --file-allocation=none --summary-interval=2 {header_str} "
        f"-d {shlex.quote(destdir)} -o {safe_name} {safe_url} > /tmp/dl_post.log 2>&1 & echo $!"
    )
    try:
        proc = subprocess.run(["bash", "-c", cmd], check=False, capture_output=True, text=True)
        pid = (proc.stdout or "").strip()
        _append_download(name, "active", downloaded_mb=0, total_mb=0, speed_mbs=0, eta_seconds=0, stalled=0)
        # Spawn the live-download watcher in the background (same pattern the
        # bootstrap uses for boot downloads). It writes progress + stall flags
        # into /tmp/pod_downloads.json until aria2c exits.
        if pid:
            watch_cmd = (
                f"nohup python3 /tmp/pod_status.py watch_live {shlex.quote(name)} "
                f"/tmp/dl_post.log {shlex.quote(pid)} {shlex.quote(dest)} {shlex.quote(url)} "
                f"> /tmp/dl_watch.log 2>&1 &"
            )
            subprocess.run(["bash", "-c", watch_cmd], check=False)
    except Exception:
        _append_download(name, "failed", downloaded_mb=0, total_mb=0, speed_mbs=0, eta_seconds=0, stalled=0)
    return "queued"


def _log_download(logpath, msg):
    """Append a plain-English note to a download's log (visible in /alllogs)."""
    try:
        with open(logpath, "a") as f:
            f.write(f"\n[download] {msg}\n")
    except Exception:
        pass


def _boot_t0_from_status(fallback_t):
    try:
        with open(STATUS_FILE) as f:
            st = json.load(f)
        times = [float(v) for v in (st.get("stage_times") or {}).values() if isinstance(v, (int, float))]
        if times:
            return min(times)
    except Exception:
        pass
    return fallback_t


def _kill_pid(pid, child_proc=None):
    import signal
    try:
        if child_proc is not None:
            if child_proc.poll() is not None:
                return
            child_proc.terminate()
            try:
                child_proc.wait(timeout=2.0)
                return
            except Exception:
                child_proc.kill()
                try:
                    child_proc.wait(timeout=1.0)
                except Exception:
                    pass
                return
        os.kill(int(pid), signal.SIGTERM)
    except OSError:
        return
    for _ in range(10):
        time.sleep(0.2)
        try:
            os.kill(int(pid), 0)
        except OSError:
            return
    try:
        os.kill(int(pid), signal.SIGKILL)
    except OSError:
        pass


def _spawn_aria2c_resume(dest, url, logpath):
    headers = []
    _hf = (
        "huggingface.co" in url
        or ".cdn.hf.co" in url
        or ".xethub.hf.co" in url
        or "cas-bridge.xethub.hf.co" in url
        or (url.startswith("https://") and "hf.co" in url)
    )
    if _hf and os.environ.get("HF_TOKEN"):
        headers.append(f"--header=Authorization: Bearer {os.environ['HF_TOKEN']}")
    elif ("civitai.com" in url or "civitai.red" in url) and os.environ.get("CIVITAI_API_KEY"):
        headers.append(f"--header=Authorization: Bearer {os.environ['CIVITAI_API_KEY']}")
    cmd = [
        "aria2c", "-c", "-x8", "-s8", "-k2M",
        "--lowest-speed-limit=256K", "--timeout=15", "--connect-timeout=10",
        "--max-tries=8", "--retry-wait=2", "--file-allocation=none",
        "--summary-interval=2",
        *headers,
        "-d", os.path.dirname(dest) or ".",
        "-o", os.path.basename(dest),
        url,
    ]
    lf = open(logpath, "a")
    try:
        return subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT)
    finally:
        lf.close()


def cmd_watch(name, logpath, pid, dest, url=""):
    total_mb = _content_length_mb(url)
    cmd_file(name, "active", 0, round(total_mb or 0, 1), 0, 0)
    last_size = 0.0
    last_disk_speed = 0.0
    last_t = time.time()
    try:
        boot_limit_s = float(os.environ.get("BOOT_LIMIT_S") or 0)
    except (TypeError, ValueError):
        boot_limit_s = 0.0
    watch_t0 = last_t
    boot_t0 = _boot_t0_from_status(watch_t0)
    slow_eta_since = None
    resets = 0
    last_reset_t = 0.0
    MAX_RESETS = 3
    SUSTAINED_S = 10.0
    COOLDOWN_S = 20.0
    cur_pid = int(pid)
    child_proc = None
    # SLOW-DOWNLOAD WINDOW REMOVED (user request 2026-11-27, report "Model
    # blacklisting"): the pod-side stall detection that flagged a model as
    # "stalled" (speed / no-growth / hard-timeout) is gone. Downloads fail
    # because of bad GPU nodes, not bad model hosts, so this per-model window
    # and its stall popup were removed. The backend's 5-minute zero-byte
    # auto-terminate (runpod_manager) remains the ONLY kill.
    while True:
        time.sleep(1)
        if child_proc is not None:
            alive = child_proc.poll() is None
        else:
            try:
                os.kill(cur_pid, 0)
                alive = True
            except OSError:
                alive = False
        if not alive:
            break
        # PRIMARY: allocated bytes on disk (sparse-aware via st_blocks).
        disk_done = _dest_size_mb(dest)
        # BONUS: parse whatever summary lines have been flushed so far.
        done_parsed = total_parsed = speed_parsed = None
        eta_text = None
        try:
            with open(logpath, errors="ignore") as f:
                for line in f:
                    m = _RE_DONE.search(line)
                    if m:
                        done_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_TOTAL.search(line)
                    if m and total_parsed is None:
                        total_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_SPEED.search(line)
                    if m:
                        speed_parsed = float(m.group(1)) * _UNITS[m.group(2)]
                    m = _RE_ETA.search(line)
                    if m:
                        eta_text = m.group(1)
        except OSError:
            pass
        # TOTAL-SIZE FIX (2026-09-21, seen live 18:39 run): the HEAD size can
        # be WRONG (a Civitai URL reported 31065.6 MB while aria2c's own
        # summary showed the real 24 GiB), which made the reporter show a false
        # "100%" while the download was still at 86% — the app then moved to
        # "Waiting for ComfyUI" and the boot deadline expired. The aria2c
        # summary total is the GROUND TRUTH for the actual download, so prefer
        # it whenever it is available.
        if total_parsed:
            if total_mb is None or abs(total_parsed - total_mb) > 1.0:
                if total_mb is not None:
                    _log_download(logpath, f"TOTAL-SIZE MISMATCH {name}: HEAD said {total_mb:.1f} MB, aria2c says {total_parsed:.1f} MB — using aria2c's total.")
                total_mb = total_parsed
        # Prefer aria2c's own fresh summary values when logpath was updated
        # recently; fall back to allocated disk growth otherwise.
        now = time.time()
        try:
            log_fresh = (now - os.path.getmtime(logpath)) <= 6.0
        except OSError:
            log_fresh = False
        dt = now - last_t
        if dt >= 1.0:
            disk_speed = max(0.0, (disk_done - last_size) / dt)
            last_size, last_t = disk_done, now
            last_disk_speed = disk_speed
        else:
            disk_speed = last_disk_speed
        done = done_parsed if (log_fresh and done_parsed is not None) else disk_done
        speed = speed_parsed if (log_fresh and speed_parsed is not None) else disk_speed
        eta = None
        if log_fresh and eta_text:
            eta = _eta_secs(eta_text)
            if eta is None and total_mb and speed > 0.01:
                eta = max(0, (total_mb - done) / speed)
        elif total_mb and speed > 0.01:
            eta = max(0, (total_mb - done) / speed)
        elif eta_text:
            eta = _eta_secs(eta_text)
        # NEVER report 100% while the download is still running (fix 2026-09-21):
        # a false "done" made the app move to "Waiting for ComfyUI" mid-download.
        shown_done = done
        if total_mb and shown_done >= total_mb:
            shown_done = max(0.0, total_mb - 0.1)
        cmd_file(name, "active", round(shown_done, 1), round(total_mb or 0, 1), round(speed, 1), round(eta or 0))

        # ETA-BASED CONNECTION RESET (2026-12-21): if a download's ETA + elapsed
        # boot time exceeds the boot limit for 10 s continuously, restart aria2c -c
        # (up to 3 times with 20 s cooldown) to drop throttled CDN connections.
        if (
            boot_limit_s > 0
            and url
            and (now - watch_t0) >= 10.0
            and total_mb
            and total_mb > 0
            and eta is not None
            and speed > 0
            and done < total_mb * 0.995
        ):
            elapsed = now - boot_t0
            if elapsed + eta > boot_limit_s:
                if slow_eta_since is None:
                    slow_eta_since = now
                if (now - slow_eta_since) >= SUSTAINED_S and resets < MAX_RESETS and (now - last_reset_t) >= COOLDOWN_S:
                    resets += 1
                    last_reset_t = now
                    slow_eta_since = None
                    msg = (
                        f"[watch] ETA reset {resets}/{MAX_RESETS} for {name}: "
                        f"speed {speed:.1f} MB/s, ETA {eta:.0f} s + elapsed {elapsed:.0f} s > {boot_limit_s:.0f} s boot limit "
                        f"— restarting aria2c -c (resuming from {done:.1f} MB)."
                    )
                    print(msg, flush=True)
                    _log_download(logpath, msg)
                    try:
                        _kill_pid(cur_pid, child_proc)
                        time.sleep(1.0)
                        child_proc = _spawn_aria2c_resume(dest, url, logpath)
                        cur_pid = child_proc.pid
                        last_t = time.time()
                        last_size = _dest_size_mb(dest)
                    except Exception as exc:
                        err_msg = f"[watch] ETA reset {resets}/{MAX_RESETS} failed for {name}: {exc}"
                        print(err_msg, flush=True)
                        _log_download(logpath, err_msg)
            else:
                slow_eta_since = None
        else:
            slow_eta_since = None

        # ---- STALL DETECTION REMOVED (user request 2026-11-27) ----
        # The slow-download window no longer flags a model as "stalled"; only
        # live progress is written. The backend's 5-minute zero-byte
        # auto-terminate (runpod_manager) remains the ONLY kill.
    # Process ended: success = destination present AND no .aria2 control file.
    if os.path.exists(dest + ".aria2") or not os.path.exists(dest):
        cmd_file(name, "failed", 0, round(total_mb or 0, 1), 0, 0)
    else:
        size_mb = round(_dest_size_mb(dest), 1)
        cmd_file(name, "done", size_mb, size_mb, 0, 0)


def cmd_server():
    import http.server

    class H(http.server.BaseHTTPRequestHandler):
        def _send_log_from_offset(self, log_path, missing_text):
            """FULL-LOG ARCHIVING (2026-12-18, user: "every single detail possible is tracked").
            With ?offset=N the reporter returns the file's bytes from N (at most 512 KB per call)
            plus X-Log-Size / X-Log-Offset headers, so the app can archive the WHOLE log in order.
            Without ?offset the endpoints keep their old last-8000-characters answer."""
            m = re.search(r"[?&]offset=(\d+)", self.path)
            if not m:
                return False
            off = int(m.group(1))
            size = 0
            data = b""
            try:
                size = os.path.getsize(log_path)
                if off > size:
                    off = 0  # the file was recreated on the pod: start again from the top
                with open(log_path, "rb") as fh:
                    fh.seek(off)
                    data = fh.read(512 * 1024)
            except Exception:
                data = b""
                size = 0
                off = 0
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("X-Log-Size", str(size))
            self.send_header("X-Log-Offset", str(off))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return True

        def do_GET(self):
            if self.path.startswith("/health"):
                # REPORTER LIVENESS (fix 2026-08-26): lets the dashboard
                # distinguish "reporter up, bootstrap running" from "reporter
                # dead". Always 200 while this server is alive.
                data = b'{"ok": true, "reporter": "alive"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/ls"):
                # DISK GROUND TRUTH (diagnosis mandate 2026-08-26): list the
                # model directories so the dashboard can compare "what is on
                # disk" against "what ComfyUI lists". This is how we catch
                # wrong-directory / shadowed-mount problems instantly.
                import json as _json
                import urllib.parse

                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                sub = (q.get("dir") or ["checkpoints"])[0]
                safe = sub.replace("/", "").replace("\\", "").replace("..", "")
                target = f"{COMFYUI_DIR}/models/{safe}"
                try:
                    entries = sorted(os.listdir(target))
                    data = _json.dumps({"dir": target, "entries": entries}).encode()
                except Exception as exc:
                    data = _json.dumps({"dir": target, "error": str(exc)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/outlist"):
                # FINISHED OUTPUT FILES (2026-11-24): seen live — a long clip is
                # written as ONE FILE PER SEGMENT, so when ComfyUI dies mid-clip
                # the finished segments are still on the pod's disk — but
                # ComfyUI's own /history dies with it, leaving the dashboard no
                # way to learn their names. This reporter is a SEPARATE process,
                # so it still answers after a ComfyUI crash and lists the output
                # directory for the dashboard's rescue pass.
                import glob as _glob
                import json as _json
                import urllib.parse

                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                prefix = (q.get("prefix") or [""])[0].replace("/", "").replace("\\", "").replace("..", "")
                out_dir = OUTPUT_DIR
                files = []
                try:
                    for path in sorted(_glob.glob(f"{out_dir}/{prefix}*")):
                        try:
                            st = os.stat(path)
                            files.append({
                                "name": os.path.basename(path),
                                "size": st.st_size,
                                "modified": st.st_mtime,
                            })
                        except Exception:
                            continue
                    data = _json.dumps({"ok": True, "dir": out_dir, "files": files}).encode()
                except Exception as exc:
                    data = _json.dumps({"ok": False, "dir": out_dir, "error": str(exc)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/outfile"):
                # RESCUE ONE FINISHED OUTPUT FILE (2026-11-24): streams a file
                # from the pod's output directory so a finished segment can be
                # downloaded even when ComfyUI itself is dead. Only a bare file
                # name is accepted — the path is always forced into the output
                # directory, so a request can never read anything else.
                import json as _json
                import shutil as _shutil
                import urllib.parse

                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                name = os.path.basename((q.get("name") or [""])[0])
                target = f"{OUTPUT_DIR}/{name}"
                if not name or not os.path.isfile(target):
                    data = _json.dumps({"ok": False, "error": "no output file named %r" % name}).encode()
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                size = os.path.getsize(target)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.end_headers()
                try:
                    with open(target, "rb") as fh:
                        _shutil.copyfileobj(fh, self.wfile)
                except Exception as exc:
                    print(f"[reporter] output file {name!r} stopped mid-send: {exc}", flush=True)
                return
            if self.path.startswith("/bootstraplog"):
                if self._send_log_from_offset("/tmp/bootstrap.log", "(no log yet)"):
                    return
                # FULL SETUP LOG (user mandate 2026-08-26): every process's
                # output — apt, pip, git, downloads, ComfyUI — captured by the
                # bootstrap's `exec > >(tee /tmp/bootstrap.log)`.
                try:
                    with open("/tmp/bootstrap.log", "rb") as f:
                        data = f.read()[-8000:]
                except Exception:
                    data = b"(no bootstrap.log yet)"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/comfylog"):
                if self._send_log_from_offset("/tmp/comfyui.log", "(no log yet)"):
                    return
                # LIVE COMFYUI LOG (diagnosis mandate 2026-08-26): the
                # bootstrap now tees ComfyUI's stdout/stderr to
                # /tmp/comfyui.log so failures (crash on startup, model scan
                # problems) are visible from the dashboard instead of being a
                # blind 502. Last 8000 chars are enough context.
                try:
                    with open("/tmp/comfyui.log", "rb") as f:
                        data = f.read()[-8000:]
                except Exception:
                    data = b"(no comfyui.log yet)"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/gpulog"):
                if self._send_log_from_offset("/tmp/gpu.log", "(no log yet)"):
                    return
                # LIVE GPU LOG (user request 2026-08-26): the bootstrap runs a
                # background nvidia-smi sampler that appends utilization, temp,
                # and VRAM to /tmp/gpu.log every few seconds. This is the ONLY
                # place GPU health is visible — without it a hot/throttled GPU
                # or an OOM is completely invisible. Last 8000 chars.
                try:
                    with open("/tmp/gpu.log", "rb") as f:
                        data = f.read()[-8000:]
                except Exception:
                    data = b"(no gpu.log yet - nvidia-smi may not be available)"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/alllogs"):
                # EVERYTHING (user request 2026-08-26): concatenate every log
                # file the pod produces — bootstrap, comfyui, and all aria2c
                # download logs — so nothing is ever hidden from diagnosis.
                import glob
                parts = []
                for path in ["/tmp/bootstrap.log", "/tmp/comfyui.log", "/tmp/train.log"] + sorted(glob.glob("/tmp/dl_*.log")):
                    try:
                        with open(path, "rb") as f:
                            parts.append(b"===== " + path.encode() + b" =====\n" + f.read()[-6000:])
                    except Exception:
                        pass
                data = b"\n".join(parts) if parts else b"(no logs yet)"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/dllog"):
                # ARIA2C DOWNLOAD LOG (user request 2026-08-26): the bootstrap
                # redirects each aria2c run to /tmp/dl_<N>.log, which contains
                # the ACTUAL download errors, retries, redirects, and per-
                # connection speed — the one log the dashboard was NOT seeing.
                # Serve the newest one (highest N) so a slow/failing download
                # is diagnosable from logs alone.
                import glob
                logs = sorted(glob.glob("/tmp/dl_*.log"))
                data = b"(no download log yet)"
                if logs:
                    try:
                        with open(logs[-1], "rb") as f:
                            data = f.read()[-8000:]
                    except Exception:
                        data = b"(could not read download log)"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/disk"):
                # POD DISK GROUND TRUTH (2026-10-01): the dashboard's ON-DEMAND
                # disk reclaim needs the pod's REAL free space before it
                # live-downloads new models — a full container disk freezes the
                # whole pod (seen live 2026-09-22), so the queue now checks free
                # space FIRST and only then deletes models no queued job needs.
                import json as _json
                import shutil as _shutil
                try:
                    usage = _shutil.disk_usage(COMFYUI_DIR)
                    payload = {
                        "ok": True,
                        "total_mb": round(usage.total / (1024 * 1024), 1),
                        "free_mb": round(usage.free / (1024 * 1024), 1),
                        "used_mb": round(usage.used / (1024 * 1024), 1),
                    }
                except Exception as exc:
                    payload = {"ok": False, "error": str(exc)}
                data = _json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/downloads"):
                try:
                    data = open("/tmp/pod_downloads.json", "rb").read()
                except Exception:
                    data = b'{"active":[],"done":[],"failed":[]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith("/download"):
                # POST-LAUNCH MODEL DOWNLOAD (user mandate 2026-08-25): the
                # dashboard asks the pod to download ONE model file onto the
                # ALREADY-RUNNING pod (a model added after launch). The backend
                # (runpod_manager.download_models_live) calls this route.
                # WITHOUT this route the request fell through to the catch-all
                # below, which returned the boot-status JSON with HTTP 200 — so
                # the app logged a FALSE "Queued live download ... (reporter
                # HTTP 200)" while NOTHING downloaded, and a job that needed a
                # new model waited forever (seen live 2026-10-01: the second
                # generation in a conversation needed a new LoRA and never
                # generated). NOTE: this MUST come AFTER the "/downloads"
                # handler above, because "/downloads" also starts with
                # "/download".
                import json as _json
                import urllib.parse
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                name = (q.get("name") or [""])[0]
                mtype = (q.get("type") or ["checkpoints"])[0]
                url = (q.get("url") or [""])[0]
                if name and url:
                    try:
                        _dl_state = cmd_download(name, mtype, url)
                        _present = (_dl_state == "present") or (_dl_state is True)
                        _already_dl = (_dl_state == "downloading")
                        data = _json.dumps({"ok": True, "queued": name, "present": _present, "already_downloading": _already_dl}).encode()
                    except Exception as exc:
                        data = _json.dumps({"ok": False, "error": str(exc)}).encode()
                else:
                    data = _json.dumps({"ok": False, "error": "missing name/url"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            # LORA TRAINING STATUS (Stage 3, 2026-10-02): the dashboard polls
            # this while a training run is active. running = the trainer is
            # still going; done = the trainer exited; log_tail = the last lines
            # of /tmp/train.log so progress is visible without SSH.
            if self.path.startswith("/train_status"):
                import json as _json
                running = os.path.isfile("/tmp/train_running")
                done = os.path.isfile("/tmp/train_done")
                tail = ""
                try:
                    with open("/tmp/train.log", "r", errors="replace") as f:
                        tail = "".join(f.readlines()[-80:])
                except Exception:
                    tail = ""
                data = _json.dumps({"running": running, "done": done, "log_tail": tail[-8000:]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            try:
                data = open(STATUS_FILE, "rb").read()
            except Exception:
                data = b'{"stage":"starting"}'
            # The pod's clock right now, so the app can place the stage times on its own clock.
            try:
                d = json.loads(data)
                d["pod_now"] = time.time()
                data = json.dumps(d).encode()
            except Exception:
                pass
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            # POD DISK RECLAIM (user mandate 2026-09-21): the dashboard asks
            # the pod to delete model files that NO pending queue job needs
            # anymore, so a long mixed-model queue fits in a small pod disk
            # (the disk is sized at launch for the launch-time set; later
            # jobs' models are live-downloaded and can fill it). The finished
            # image is already saved locally, so deleting pod-side files is
            # free. PATH-SAFETY: only files under /ComfyUI/models/ are ever
            # touched, and the type + filename are sanitized (no separators,
            # no "..") so a malicious request can never escape the models dir.
            if self.path.startswith("/delete"):
                import json as _json
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = _json.loads(self.rfile.read(length) or b"{}")
                except Exception:
                    body = {}
                files = body.get("files") or []
                deleted, errors = [], []
                for f in files:
                    mtype = str(f.get("type") or "").strip().replace("/", "").replace("\\", "").replace("..", "")
                    name = str(f.get("filename") or "").strip().replace("/", "").replace("\\", "").replace("..", "")
                    if not mtype or not name:
                        errors.append({"type": mtype, "filename": name, "error": "unsafe path"})
                        continue
                    target = f"{COMFYUI_DIR}/models/{mtype}/{name}"
                    try:
                        if os.path.isfile(target):
                            os.remove(target)
                            # ARIA2 CONTROL-FILE CLEANUP (2026-10-01): a leftover
                            # <file>.aria2 control file next to a deleted model
                            # would make the NEXT download of that model resume
                            # from a control file whose target no longer exists
                            # (aria2c error) — remove it with the model so a
                            # re-download always starts clean.
                            aria2 = target + ".aria2"
                            if os.path.isfile(aria2):
                                os.remove(aria2)
                                deleted.append({"type": mtype, "filename": name + ".aria2"})
                        else:
                            errors.append({"type": mtype, "filename": name, "error": "not found"})
                    except Exception as exc:
                        errors.append({"type": mtype, "filename": name, "error": str(exc)})
                data = _json.dumps({"ok": True, "deleted": deleted, "errors": errors}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            # LORA TRAINING (Stage 3, 2026-10-02): the dashboard asks the pod to
            # START a LoRA training run. The body carries the FULL ai-toolkit
            # config (YAML text) + the trainer command. The config is written to
            # /tmp/train_config.yaml and the trainer is spawned DETACHED (it
            # outlives this HTTP request) with its output teed to /tmp/train.log
            # (the dashboard tails that file through /train_status). A wrapper
            # script clears /tmp/train_running and touches /tmp/train_done when
            # the trainer exits, so completion is detectable without polling the
            # process. NOTHING here spends money — the pod is already running.
            if self.path.startswith("/train"):
                import json as _json
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = _json.loads(self.rfile.read(length) or b"{}")
                except Exception:
                    body = {}
                config_yaml = str(body.get("config_yaml") or "")
                train_cmd = str(body.get("train_cmd") or "")
                if not config_yaml or not train_cmd:
                    data = _json.dumps({"ok": False, "error": "missing config_yaml or train_cmd"}).encode()
                else:
                    try:
                        # Path safety: the command is executed via bash -c with a
                        # fixed wrapper; the config is written by python (never a
                        # shell), so neither value can inject shell metachars
                        # into a path. The command itself is app-generated.
                        with open("/tmp/train_config.yaml", "w") as f:
                            f.write(config_yaml)
                        # REDIRECT FIX (2026-11-26, seen live): a trailing
                        # `> /tmp/train.log 2>&1` binds to the LAST command of the
                        # `&&` chain ONLY — so the trainer's own output went to the
                        # status server's /dev/null and the REAL error was lost
                        # (the log held just the final cp error). Wrapping the WHOLE
                        # command in a brace group makes the redirect capture every
                        # step: the photo copies, the cd, run.py, and the final copy.
                        # The interpreter line records which python exists so a
                        # missing `python` shows up instead of failing silently.
                        wrapper = (
                            "#!/bin/bash\n"
                            "rm -f /tmp/train_done /tmp/train_running\n"
                            "touch /tmp/train_running\n"
                            "{\n"
                            "echo \"[train] python: $(command -v python || echo MISSING) | python3: $(command -v python3 || echo MISSING)\"\n"
                            f"{train_cmd}\n"
                            "} > /tmp/train.log 2>&1\n"
                            "rc=$?\n"
                            "rm -f /tmp/train_running\n"
                            "touch /tmp/train_done\n"
                            "echo \"[train] trainer exited with code $rc\" >> /tmp/train.log\n"
                            "exit $rc\n"
                        )
                        with open("/tmp/train_wrapper.sh", "w") as f:
                            f.write(wrapper)
                        os.chmod("/tmp/train_wrapper.sh", 0o755)
                        import subprocess as _subprocess
                        _subprocess.Popen(["bash", "/tmp/train_wrapper.sh"])
                        data = _json.dumps({"ok": True, "started": True}).encode()
                    except Exception as exc:
                        data = _json.dumps({"ok": False, "error": str(exc)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    # THREADED SERVER (2026-12-13): the app now sends ALL live /download requests at the
    # same time; a single-threaded server answered them one by one. Each request gets its
    # own thread (daemon threads, so they never block the pod's shutdown).
    _server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H)
    _server.daemon_threads = True
    _server.serve_forever()


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "server":
        cmd_server()
    elif cmd == "marklast" and len(sys.argv) > 2:
        cmd_mark_last(sys.argv[2])
    elif cmd == "heartbeat":
        cmd_heartbeat()
    elif cmd == "stage":
        cmd_stage(sys.argv[2])
    elif cmd == "detail":
        cmd_detail(sys.argv[2])
    elif cmd == "mark":
        cmd_mark(sys.argv[2])
    elif cmd == "file":
        cmd_file(sys.argv[2], sys.argv[3], *sys.argv[4:])
    elif cmd == "watch":
        cmd_watch(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6] if len(sys.argv) > 6 else "")
    elif cmd == "watch_live":
        cmd_watch_live(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6] if len(sys.argv) > 6 else "")
