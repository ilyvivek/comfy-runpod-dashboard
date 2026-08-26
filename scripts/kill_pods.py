"""EMERGENCY CLEANUP: list and terminate ALL RunPod pods on the account.

Works across processes (unlike runpod_manager.terminate_pod, which only knows
pods created in its own session) by querying the REST API directly.
Run:  .\\venv\\Scripts\\python.exe scripts\\kill_pods.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / "dist" / ".env")

import httpx
from backend import config


def log(msg: str) -> None:
    print(f"[KILL {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    if not config.RUNPOD_API_KEY:
        log("FATAL: no RUNPOD_API_KEY loaded.")
        return 1
    headers = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
    with httpx.Client(timeout=30.0) as client:
        resp = client.get("https://rest.runpod.io/v1/pods", headers=headers)
        log(f"GET /v1/pods -> HTTP {resp.status_code}")
        if resp.status_code != 200:
            log(f"Body: {resp.text[:300]}")
            return 1
        pods = resp.json()
        if not isinstance(pods, list):
            log(f"Unexpected shape: {str(pods)[:300]}")
            return 1
        log(f"Found {len(pods)} pod(s): {[p.get('id') for p in pods]}")
        rc = 0
        for p in pods:
            pid = p.get("id")
            desired = p.get("desiredStatus", "?")
            log(f"Terminating {pid} (desiredStatus={desired})...")
            r = client.delete(f"https://rest.runpod.io/v1/pods/{pid}", headers=headers)
            log(f"  DELETE {pid} -> HTTP {r.status_code} (204 = success)")
            if r.status_code != 204:
                rc = 1
        log("Done." if not rc else "Some deletions failed — re-run this script.")
        return rc


if __name__ == "__main__":
    sys.exit(main())
