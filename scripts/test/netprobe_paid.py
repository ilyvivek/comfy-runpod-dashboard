"""PAID network probe (2026-12-19): measure WHY Community pods download models
~10x slower than Secure pods, without the app (so the app's boot rules can't
cut it short).

For each target (GPU id + cloud) it creates a tiny template + pod that runs a
fixed list of timed download tests on the SAME 13.1 GB file (krea2_turbo_fp8,
identical SHA256 on HuggingFace and ModelScope), then serves the results at
<pod>-8189.proxy.runpod.net/probe.txt. The script reads them, records the
pod's location/data center, and ALWAYS deletes every pod and template it made
(try/finally + a hard wall-clock limit).

Usage:  .\\venv\\Scripts\\python.exe scripts\\test\\netprobe_paid.py
        [--targets "NVIDIA GeForce RTX 3090|COMMUNITY,NVIDIA RTX A5000|SECURE"]
Output: scripts/test/results/netprobe-<timestamp>.txt (+ printed summary).
Secrets: reads RUNPOD_API_KEY from dist/.env; never prints it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
REST = "https://api.runpod.io/v2"
IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"  # same as backend BASE_IMAGE
PORT = 8189
HARD_LIMIT_S = 15 * 60
HF_RESOLVE = "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_turbo_fp8_scaled.safetensors"
MS_URL = "https://www.modelscope.ai/vingoo/Alice/resolve/master/krea2_turbo_fp8_scaled.safetensors"

PROBE = r'''
set -u
mkdir -p /tmp/www /tmp/p
cd /tmp/www && (python3 -m http.server 8189 >/dev/null 2>&1 &)
log(){ echo "$*" | tee -a /tmp/www/probe.txt; }
log "START $(date -u +%FT%TZ)"
log "IPINFO $(curl -s -m 10 https://ipinfo.io/json | tr -d '\n ')"
log "NPROC $(nproc) MEM $(free -g | awk '/Mem/{print $2}')G"
T0=$(date +%s)
apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq aria2 >/dev/null 2>&1
log "APT_SECS $(( $(date +%s) - T0 )) aria2=$(aria2c --version 2>/dev/null | head -1)"
T0=$(date +%s)
pip install -q "huggingface_hub[hf_xet]" >/dev/null 2>&1
log "PIP_SECS $(( $(date +%s) - T0 ))"
measure(){
  name=$1; dur=$2; shift 2
  rm -rf /tmp/p; mkdir -p /tmp/p
  s=$(date +%s.%N)
  timeout "$dur" bash -c "$*" >/tmp/m.log 2>&1
  e=$(date +%s.%N)
  b=$(( $(du -sk /tmp/p | cut -f1) * 1024 ))  # REAL bytes on disk (aria2 segments make the file sparse; -b would count its end offset)
  log "RESULT $name bytes=$b secs=$(python3 -c "print(round($e-$s,1))") MiBps=$(python3 -c "print(round($b/1048576/($e-$s),1))") err=$(grep -m1 -io 'error.*' /tmp/m.log | head -c 160 | tr '\n' ' ')"
}
A="aria2c --file-allocation=none --console-log-level=warn --summary-interval=0 -d /tmp/p"
measure hf_single_conn 15 "$A -x1 -s1 -o f.bin '$HF_RESOLVE'"
measure hf_x4 20 "$A -x4 -s4 -k1M -o f.bin '$HF_RESOLVE'"
measure hf_x8 20 "$A -x8 -s8 -k1M -o f.bin '$HF_RESOLVE'"
measure hf_pod_resolves_x16 20 "$A -x16 -s16 -k1M -o f.bin '$HF_RESOLVE'"
measure hf_pre_resolved_x16 20 "$A -x16 -s16 -k1M -o f.bin '$URL_PRE'"
measure modelscope_x16 20 "$A -x16 -s16 -k1M -o f.bin '$MS_URL'"
measure hf_plus_ms_s32 20 "$A -x16 -s32 -k1M -o f.bin '$HF_RESOLVE' '$MS_URL'"
measure hf_3_files_x16 20 "$A -x16 -s16 -k1M -o a.bin '$HF_RESOLVE' & $A -x16 -s16 -k1M -o b.bin '$HF_RESOLVE' & $A -x16 -s16 -k1M -o c.bin '$HF_RESOLVE' & wait"
measure cloudflare_1_stream 15 "curl -s -A netprobe -o /tmp/p/cf.bin 'https://speed.cloudflare.com/__down?bytes=2000000000'"
rm -rf /tmp/p
log "DONE $(date -u +%FT%TZ)"
sleep 3600
'''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--targets", default="NVIDIA GeForce RTX 3090|COMMUNITY,NVIDIA GeForce RTX 4090|COMMUNITY,NVIDIA RTX A5000|COMMUNITY,NVIDIA RTX A5000|SECURE")
    args = ap.parse_args()
    env = dotenv_values(ROOT / "dist" / ".env")
    key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not key:
        print("No RUNPOD_API_KEY in dist/.env — stopping.")
        return 2
    H = {"Authorization": f"Bearer {key}"}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = ROOT / "scripts" / "test" / "results" / f"netprobe-{stamp}.txt"
    lines: list[str] = []

    def say(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        lines.append(line)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    c = httpx.Client(timeout=30.0, headers=H)
    # Verify GPU ids against the live catalog (never invent identifiers).
    cat = c.get(f"{REST}/catalog/gpus")
    cat_ids = set()
    if cat.status_code == 200:
        data = cat.json()
        items = data if isinstance(data, list) else (data.get("gpus") or data.get("items") or data.get("data") or [])
        cat_ids = {str(g.get("id")) for g in items if isinstance(g, dict)}
    say(f"Catalog: HTTP {cat.status_code}, {len(cat_ids)} GPU ids.")
    # Resolve the HF link HERE (as the app does) so test 1 reproduces the app's behaviour.
    r = httpx.head(HF_RESOLVE, follow_redirects=False, timeout=30.0)
    url_pre = r.headers.get("Location") or HF_RESOLVE
    say(f"App-style pre-resolved link host: {httpx.URL(url_pre).host}")
    script = PROBE.replace("$URL_PRE", url_pre).replace("$HF_RESOLVE", HF_RESOLVE).replace("$MS_URL", MS_URL)

    made: list[tuple[str, str]] = []  # (pod_id, template_id)
    started = time.time()
    try:
        tpl = c.post(f"{REST}/templates", json={
            "name": f"netprobe-{stamp}", "image": IMAGE, "ports": [f"{PORT}/http"], "disk": 40,
            "env": {}, "cmd": ["bash", "-lc", script], "startJupyter": False,
        })
        if tpl.status_code not in (200, 201):
            say(f"Template creation failed: HTTP {tpl.status_code} {tpl.text[:300]}")
            return 1
        tpl_id = tpl.json()["id"]
        say(f"Template {tpl_id} created.")
        pods: dict[str, dict] = {}
        for t in [x.strip() for x in args.targets.split(",") if x.strip()]:
            gid, cloud = t.split("|")
            if cat_ids and gid not in cat_ids:
                say(f"SKIP {gid}: not in the live catalog.")
                continue
            resp = c.post(f"{REST}/pods", json={
                "name": f"netprobe-{gid.split()[-1]}-{cloud.lower()}", "templateId": tpl_id,
                "gpu": {"id": gid, "count": 1}, "cloud": cloud, "disk": 40,
                "ports": [f"{PORT}/http"], "env": {}, "startJupyter": False,
            })
            if resp.status_code >= 400:
                say(f"Deploy {gid} {cloud}: HTTP {resp.status_code} {resp.text[:200]}")
                continue
            pid = resp.json()["id"]
            made.append((pid, tpl_id))
            pods[pid] = {"gpu": gid, "cloud": cloud, "done": False, "t": time.time()}
            say(f"Deployed {gid} {cloud} -> pod {pid}")
        if not pods:
            say("No pod deployed.")
            return 1
        seen_info: set[str] = set()
        while time.time() - started < HARD_LIMIT_S and not all(p["done"] for p in pods.values()):
            time.sleep(10)
            for pid, p in pods.items():
                if p["done"]:
                    continue
                if pid not in seen_info:
                    g = c.get(f"{REST}/pods/{pid}")
                    if g.status_code == 200:
                        d = g.json()
                        loc = {k: v for k, v in d.items() if any(s in k.lower() for s in ("datacenter", "machine", "location", "country", "region"))}
                        if loc or d.get("desiredStatus") == "RUNNING":
                            seen_info.add(pid)
                            say(f"{pid} pod fields: {sorted(d.keys())}")
                            say(f"{pid} location fields: {json.dumps(loc)[:600]}")
                try:
                    pr = httpx.get(f"https://{pid}-{PORT}.proxy.runpod.net/probe.txt", timeout=15.0)
                except Exception:
                    continue
                if pr.status_code != 200:
                    continue
                txt = pr.text
                if txt != p.get("last"):
                    new = txt[len(p.get("last", "")):] if txt.startswith(p.get("last", "")) else txt
                    for ln in new.strip().splitlines():
                        say(f"{pid} [{p['gpu']} {p['cloud']}] {ln}")
                    p["last"] = txt
                if "DONE " in txt:
                    p["done"] = True
                    c.delete(f"{REST}/pods/{pid}")
                    say(f"{pid} finished — pod deleted after {int(time.time() - p['t'])} s.")
        if not all(p["done"] for p in pods.values()):
            say("Hard time limit reached — deleting the remaining pods.")
    finally:
        for pid, _ in made:
            try:
                resp = c.delete(f"{REST}/pods/{pid}")
                say(f"Cleanup: delete pod {pid} -> HTTP {resp.status_code}")
            except Exception as exc:
                say(f"Cleanup: delete pod {pid} FAILED: {exc} — delete it in the RunPod console!")
        tids = {t for _, t in made}
        for tid in tids:
            try:
                c.delete(f"{REST}/templates/{tid}")
            except Exception:
                pass
        left = c.get(f"{REST}/pods")
        try:
            data = left.json()
            items = data if isinstance(data, list) else (data.get("pods") or data.get("items") or data.get("data") or [])
            probe_left = [x.get("id") for x in items if isinstance(x, dict) and str(x.get("name", "")).startswith("netprobe")]
            say(f"Pods named netprobe* still on the account: {probe_left or 'none'}")
        except Exception:
            say(f"Could not list pods after cleanup (HTTP {left.status_code}) — check the RunPod console.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
