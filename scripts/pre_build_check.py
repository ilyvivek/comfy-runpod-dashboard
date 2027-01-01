"""Pre-flight build safety guard for ComfyRunPodDashboard.exe.

Checks for active RunPod pods, parked pods, queued/running generations,
Nano Banana jobs, LoRA training, AI/agent runs, or active transfers before
build_exe.bat is allowed to close ComfyRunPodDashboard.exe.

AI assistants must NEVER pass --force or set CRD_FORCE_BUILD=1 without
explicit user go-ahead.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DIST_ENV_PATH = ROOT_DIR / "dist" / ".env"
APP_BASE_URL = "http://127.0.0.1:8777"


def evaluate(state: dict[str, Any]) -> dict[str, list[str]]:
    """Pure evaluation of a pre-build state dict -> {'blockers': [...], 'warnings': [...]}."""
    blockers: list[str] = []
    warnings: list[str] = []

    if state.get("app_unreachable"):
        blockers.append(
            "App is running but its local server did not respond; refusing to force-close it."
        )

    pod = state.get("pod") or {}
    if pod.get("active"):
        status = pod.get("status") or "active"
        pod_id = pod.get("pod_id") or "unknown"
        gpu = pod.get("gpu")
        gpu_part = f" ({gpu})" if gpu else ""
        blockers.append(f"Active RunPod pod {pod_id}{gpu_part} is {status}.")

    if state.get("runpod_unreadable"):
        warnings.append("RunPod could not be reached, so live pods on the account were NOT checked.")

    runpod_pods = state.get("runpod_pods") or []
    for rp in runpod_pods:
        rp_id = rp.get("id") or "unknown"
        rp_status = str(rp.get("desiredStatus") or rp.get("status") or "").upper()
        rp_name = rp.get("name") or rp_id
        gpu_name = (rp.get("machine") or {}).get("gpuDisplayName") or rp.get("gpu") or ""
        gpu_part = f" ({gpu_name})" if gpu_name else ""
        if rp_status in ("RUNNING", "STARTING", "CREATED", "EXITED", "PAUSED", "STOPPED"):
            blockers.append(f"RunPod account has pod {rp_name} [{rp_id}]{gpu_part} in state {rp_status}.")

    parked = state.get("parked_pods") or {}
    parked_count = int(parked.get("count") or 0)
    if parked_count > 0:
        ids = ", ".join(str(x) for x in (parked.get("ids") or []))
        id_part = f" ({ids})" if ids else ""
        blockers.append(f"{parked_count} parked pod(s) in pool{id_part}.")

    queue = state.get("queue") or {}
    q_active = int(queue.get("active") or 0)
    q_pending = int(queue.get("pending") or 0)
    if q_active > 0 or q_pending > 0:
        job_name = queue.get("running_job")
        job_part = f" (running: {job_name})" if job_name else ""
        blockers.append(f"Generation queue has {q_active} active and {q_pending} pending job(s){job_part}.")

    nb = state.get("nano_banana") or {}
    if nb.get("active"):
        detail = f" ({nb['detail']})" if nb.get("detail") else ""
        blockers.append(f"Nano Banana job is active{detail}.")

    training = state.get("lora_training") or {}
    if training.get("active"):
        detail = f" ({training['detail']})" if training.get("detail") else ""
        blockers.append(f"LoRA training is active{detail}.")

    agent = state.get("agent_or_ai") or {}
    if agent.get("active"):
        runs = int(agent.get("active_runs") or 1)
        detail = f" ({agent['detail']})" if agent.get("detail") else ""
        blockers.append(f"AI/agent run is active ({runs} run(s)){detail}.")

    xfer = state.get("uploads_downloads") or {}
    if xfer.get("active"):
        detail = f" ({xfer['detail']})" if xfer.get("detail") else ""
        blockers.append(f"Upload or download is active{detail}.")

    return {"blockers": blockers, "warnings": warnings}


def _is_app_running() -> bool:
    try:
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq ComfyRunPodDashboard.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return "ComfyRunPodDashboard.exe" in (res.stdout or "")
    except Exception:
        return False


def _load_runpod_api_key() -> str:
    key = os.environ.get("RUNPOD_API_KEY", "").strip()
    if key:
        return key
    if DIST_ENV_PATH.exists():
        try:
            for line in DIST_ENV_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "RUNPOD_API_KEY":
                    return v.strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


def _fetch_runpod_pods(api_key: str) -> list[dict[str, Any]] | None:
    """Live pods on the account; None when RunPod could not be read (not the same as zero)."""
    if not api_key:
        return []
    gql_url = f"https://api.runpod.io/graphql?api_key={api_key}"
    payload = json.dumps({"query": "{ myself { pods { id name desiredStatus machine { gpuDisplayName } } } }"}).encode("utf-8")
    req = urllib.request.Request(
        gql_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "crd-pre-build-check"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            pods = ((data.get("data") or {}).get("myself") or {}).get("pods")
            if isinstance(pods, list):
                return pods
    except Exception:
        pass

    rest_req = urllib.request.Request(
        "https://rest.runpod.io/v1/pods",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": "crd-pre-build-check"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(rest_req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("pods"), list):
                return data["pods"]
    except Exception:
        pass
    return None


def _http_get_json(path: str, timeout: float = 3.0) -> tuple[int, dict[str, Any] | None]:
    url = f"{APP_BASE_URL}{path}"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return 0, None


def _fetch_legacy_app_state() -> dict[str, Any] | None:
    code, pod_st = _http_get_json("/api/pod/status")
    if code == 0:
        return None
    _, parked = _http_get_json("/api/pods/parked")
    _, queue = _http_get_json("/api/queue")
    _, nb = _http_get_json("/api/nano-banana/status")
    _, agent = _http_get_json("/api/agent/runs")
    _, training = _http_get_json("/api/training/status")

    pod_status_str = str((pod_st or {}).get("status") or "idle").lower()
    # "offline" is the app's normal no-pod state; it only counts as active if a
    # pod id is still attached.
    pod_active = pod_status_str not in ("offline", "idle", "stopped", "terminated", "error", "failed", "")
    if pod_status_str == "offline" and (pod_st or {}).get("pod_id"):
        pod_active = True

    parked_list = (parked or {}).get("parked") or (parked or {}).get("pods") or []
    parked_ids = [str(p.get("pod_id") or p.get("id")) for p in parked_list if isinstance(p, dict) and (p.get("pod_id") or p.get("id"))]

    jobs = (queue or {}).get("jobs") or []
    active_jobs = [j for j in jobs if str(j.get("status") or "").lower() in ("running", "preparing", "generating")]
    pending_jobs = [j for j in jobs if str(j.get("status") or "").lower() == "pending"]

    runs = (agent or {}).get("runs") or []
    active_runs = [r for r in runs if str(r.get("status") or "").lower() not in ("done", "completed", "failed", "cancelled", "error", "")]

    tr_status = str((training or {}).get("status") or "idle").lower()
    tr_active = tr_status not in ("done", "completed", "failed", "cancelled", "error", "idle", "")

    return {
        "pod": {
            "active": pod_active,
            "status": pod_status_str,
            "pod_id": (pod_st or {}).get("pod_id"),
            "gpu": (pod_st or {}).get("gpu") or (pod_st or {}).get("gpu_name"),
        },
        "parked_pods": {"count": len(parked_ids), "ids": parked_ids},
        "queue": {
            "active": len(active_jobs),
            "pending": len(pending_jobs),
            "running_job": (active_jobs[0].get("name") or active_jobs[0].get("id")) if active_jobs else None,
        },
        "nano_banana": {
            "active": bool((nb or {}).get("busy") or (nb or {}).get("generating") or (nb or {}).get("active")),
            "detail": (nb or {}).get("detail"),
        },
        "lora_training": {
            "active": tr_active,
            "detail": tr_status if tr_active else None,
        },
        "agent_or_ai": {
            "active": len(active_runs) > 0,
            "active_runs": len(active_runs),
            "detail": None,
        },
        "uploads_downloads": {
            "active": pod_status_str in ("downloading", "setup", "booting"),
            "detail": f"pod {pod_status_str}" if pod_status_str in ("downloading", "setup", "booting") else None,
        },
    }


def main(argv: list[str] | None = None) -> int:
    # A note in this file means the source is half-finished and cannot start; no override.
    blocked = Path(__file__).resolve().parent / "BUILD_BLOCKED.txt"
    if blocked.exists():
        print("STOP: " + blocked.read_text(encoding="utf-8").strip())
        return 1
    args = argv if argv is not None else sys.argv[1:]
    # AI assistants must NEVER set --force or CRD_FORCE_BUILD=1 without explicit user go-ahead.
    force = ("--force" in args) or (os.environ.get("CRD_FORCE_BUILD", "").strip() == "1")

    print("=== Comfy RunPod Dashboard pre-build safety check ===")

    state: dict[str, Any] = {}
    api_key = _load_runpod_api_key()
    if api_key:
        pods = _fetch_runpod_pods(api_key)
        state["runpod_pods"] = pods or []
        state["runpod_unreadable"] = pods is None

    if _is_app_running():
        # The first call can wait on a cold Nano Banana status check (up to ~20 s).
        code, data = _http_get_json("/api/pre-build-state", timeout=30.0)
        if code == 200 and isinstance(data, dict):
            state.update(data)
        elif code == 404:
            legacy = _fetch_legacy_app_state()
            if legacy is None:
                state["app_unreachable"] = True
            else:
                state.update(legacy)
        else:
            state["app_unreachable"] = True

    result = evaluate(state)
    blockers = result["blockers"]
    for w in result["warnings"]:
        print(f"WARNING: {w}")

    if blockers:
        if force:
            print("OVERRIDE (CRD_FORCE_BUILD=1): proceeding despite:")
            for b in blockers:
                print(f"  - {b}")
            return 0
        print("STOP: a rebuild would force-close the app and interrupt or lose this active work:")
        for b in blockers:
            print(f"  - {b}")
        print("Save or finish the work above, then run the build again.")
        return 1

    print("OK: no active pods, jobs, or disruptable work found — rebuild can proceed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
