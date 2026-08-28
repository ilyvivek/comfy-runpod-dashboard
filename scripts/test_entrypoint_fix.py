"""Test the ENTRYPOINT [] fix with a SMALL image before rebuilding the full ComfyUI image.

Builds a tiny image FROM runpod/pytorch with `ENTRYPOINT []` (the fix) and a
simple `sleep` command, pushes it to GHCR, then launches a REAL RunPod pod from
it. If the fix works, the pod stays RUNNING (the sleep keeps it alive) instead
of EXITING ~2s after create.

The user runs this script (AGENTS.md 8a — the AI never launches pods itself).

Usage:
    .\\venv\\Scripts\\python.exe scripts\\test_entrypoint_fix.py

What it does:
  1. Builds a tiny image: FROM runpod/pytorch + ENTRYPOINT [] + CMD sleep 600
  2. Pushes it to ghcr.io/<user>/comfy-entrypoint-test:latest (public)
  3. Launches a pod from it on the cheapest available GPU
  4. Waits ~60s and reports whether the pod is RUNNING (fix works) or EXITED
     (fix does NOT work — the NVIDIA entrypoint wrapper still runs first)
  5. Terminates the pod ($0 idle guarantee)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

# Load .env (same as the app does).
def _load_env() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        print("[test] ERROR: .env not found — copy .env.example to .env first.")
        sys.exit(1)
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _redact(text: str) -> str:
    """Never print tokens/keys in logs (AGENTS.md 15)."""
    for pat in ("rpa_", "hf_", "ghp_", "gho_", "github_pat_", "sk-or-"):
        idx = text.find(pat)
        if idx != -1:
            text = text[:idx] + pat + "***REDACTED***"
    return text


def main() -> int:
    _load_env()
    user = os.environ.get("GHCR_USER", "").lower()
    token = os.environ.get("GHCR_TOKEN", "")
    runpod_key = os.environ.get("RUNPOD_API_KEY", "")
    if not user or not token or not runpod_key:
        print("[test] ERROR: GHCR_USER, GHCR_TOKEN, and RUNPOD_API_KEY must be set in .env.")
        return 1

    image = f"ghcr.io/{user}/comfy-entrypoint-test:latest"
    print(f"[test] === ENTRYPOINT [] fix test — image {image} ===")

    # 1. Build the tiny image.
    with tempfile.TemporaryDirectory(prefix="entrypoint-test-") as tmp:
        ctx = Path(tmp)
        (ctx / "Dockerfile").write_text(
            "FROM runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404\n"
            "ENTRYPOINT []\n"
            "CMD [\"sleep\", \"600\"]\n",
            encoding="utf-8",
        )
        print("[test] Building tiny image (FROM runpod/pytorch + ENTRYPOINT [] + CMD sleep 600)...")
        build = subprocess.run(["docker", "build", "-t", image, str(ctx)], capture_output=True, text=True, timeout=600)
        if build.returncode != 0:
            print(f"[test] BUILD FAILED:\n{build.stderr[-2000:]}")
            return 1
        print("[test] Build OK.")

        # 2. Login + push.
        login = subprocess.run(["docker", "login", "ghcr.io", "-u", user, "--password-stdin"],
                               input=token, capture_output=True, text=True, timeout=60)
        if login.returncode != 0:
            print(f"[test] LOGIN FAILED:\n{_redact(login.stderr[-1000:])}")
            return 1
        print("[test] GHCR login OK.")
        push = subprocess.run(["docker", "push", image], capture_output=True, text=True, timeout=600)
        if push.returncode != 0:
            print(f"[test] PUSH FAILED:\n{_redact(push.stderr[-2000:])}")
            return 1
        print("[test] Push OK.")

    # 3. Verify the pushed image has ENTRYPOINT [] (empty).
    print("[test] Verifying the pushed image config has an EMPTY entrypoint...")
    insp = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", image, "--format", "{{json .Image}}"],
        capture_output=True, text=True, timeout=60,
    )
    if insp.returncode == 0:
        try:
            cfg = json.loads(insp.stdout)
            ep = cfg.get("config", {}).get("Entrypoint")
            print(f"[test] Pushed image Entrypoint = {ep!r}")
            if ep not in (None, [], [""]):
                print(f"[test] WARNING: entrypoint is NOT empty ({ep!r}) — the fix is NOT in the image!")
        except json.JSONDecodeError:
            print("[test] Could not parse image config (best-effort).")

    # 4. Launch a pod from the image.
    print("[test] Launching a pod from the test image (cheapest available GPU)...")
    headers = {"Authorization": f"Bearer {runpod_key}"}
    with httpx.Client(timeout=30.0) as client:
        # Get the GPU catalog to pick the cheapest.
        gpus = client.get("https://rest.runpod.io/v1/gpus", headers=headers).json()
        cheapest = None
        for g in gpus:
            if g.get("securePrice") and g.get("communityPrice"):
                price = min(float(g["securePrice"]), float(g["communityPrice"]))
                if cheapest is None or price < cheapest[0]:
                    cheapest = (price, g["id"])
        if not cheapest:
            print("[test] ERROR: no GPU available.")
            return 1
        gpu_id = cheapest[1]
        print(f"[test] Using GPU {gpu_id} (${cheapest[0]:.2f}/hr).")

        payload = {
            "name": f"entrypoint-test-{int(time.time())}",
            "imageName": image,
            "gpuTypeIds": [gpu_id],
            "cloudType": "COMMUNITY",
            "containerDiskInGb": 10,
            "volumeInGb": 0,
            "ports": ["22/tcp"],
            "env": {},
            "dockerStartCmd": ["sleep", "600"],
        }
        resp = client.post("https://rest.runpod.io/v1/pods", json=payload, headers=headers)
        if resp.status_code not in (200, 201):
            print(f"[test] POD CREATE FAILED: HTTP {resp.status_code} — {_redact(resp.text[:500])}")
            return 1
        pod = resp.json()
        pod_id = pod.get("id")
        print(f"[test] Pod created: {pod_id}")

    # 5. Wait and check status.
    print("[test] Waiting 60s for the pod to boot, then checking status...")
    time.sleep(60)
    with httpx.Client(timeout=30.0) as client:
        status = client.get(f"https://rest.runpod.io/v1/pods/{pod_id}", headers=headers).json()
        desired = status.get("desiredStatus")
        runtime = status.get("runtime", {})
        uptime = runtime.get("uptimeInSeconds", 0)
        print(f"[test] Pod {pod_id}: desiredStatus={desired}, uptime={uptime}s")
        if desired == "RUNNING" and uptime > 30:
            print("[test] ✅ PASS — the pod stayed RUNNING. The ENTRYPOINT [] fix WORKS.")
            result = 0
        else:
            print("[test] ❌ FAIL — the pod did NOT stay running. The ENTRYPOINT conflict is NOT fixed.")
            result = 1

    # 6. Terminate (always — $0 idle).
    with httpx.Client(timeout=30.0) as client:
        term = client.delete(f"https://rest.runpod.io/v1/pods/{pod_id}", headers=headers)
        print(f"[test] Pod terminated (HTTP {term.status_code}). Billing stopped.")
    return result


if __name__ == "__main__":
    sys.exit(main())