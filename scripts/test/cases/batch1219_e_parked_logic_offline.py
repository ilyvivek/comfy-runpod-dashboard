"""CASES: batch1219_e_parked_logic_offline

OFFLINE (no app, no pod, $0) - real RunPodManager code with a fake RunPod API, covering the
2026-12-19 parked-pod fixes:
  1 A woken parked pod gets the user's 3-minute ready limit, is marked as "woken" (not a fresh
    boot) while it is checked, and is DELETED when it never gets ready (no double billing).
  2 A wake-up RunPod refuses ("not enough free GPUs") leaves the pod PARKED (the user's
    design: no deletion, no pool cap) and nothing is deleted.
  3 Keep-warm reuse checks graphics memory: a warm 24 GB pod is parked (not reused) for a
    request that needs 48 GB, and reused for one that needs 16 GB.
  4 The 5 boot failures caused by the 12:18 bug are gone from dist\\gpu_stats.json and the
    4090 Community cooldown they caused is cleared (read-only on dist\\).

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_e_parked_logic_offline
"""
from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1219_e_parked_logic_offline"
needs_app = False


class _Resp:
    def __init__(self, code: int, body: dict | None = None, text: str = "") -> None:
        self.status_code = code
        self._body = body or {}
        self.text = text or json.dumps(self._body)

    def json(self) -> dict:
        return self._body


def _fake_httpx(calls: list, start_code: int, start_text: str = ""):
    """AsyncClient stand-in: 'start' action answers start_code; status GET answers RUNNING with 1 GPU."""

    class _Client:
        def __init__(self, *a, **k) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a) -> None:
            return None

        async def post(self, url, json=None, headers=None):
            calls.append(("POST", url, json))
            if (json or {}).get("action") == "start":
                return _Resp(start_code, text=start_text)
            return _Resp(200, {})

        async def get(self, url, headers=None):
            calls.append(("GET", url, None))
            return _Resp(200, {"status": "RUNNING", "gpu": {"count": 1}, "cost": 0.27})

        async def delete(self, url, headers=None):
            calls.append(("DELETE", url, None))
            return _Resp(204, {})

    return _Client


def _fresh_manager():
    # Never import the real web server in an offline test: stand in for the two names used.
    fake_main = types.ModuleType("backend.main")

    async def _noop(*a, **k):
        return None

    fake_main._relay_boot_progress = _noop
    fake_main.broadcast = _noop
    sys.modules.setdefault("backend.main", fake_main)
    import backend.runpod_manager as rm
    import backend.pod_logs_archive as pla

    pla.start = lambda *a, **k: None
    mgr = rm.RunPodManager()
    mgr._broadcast_event = _noop  # type: ignore[assignment]
    mgr._start_session_tasks = lambda *a, **k: mgr.state  # type: ignore[assignment]
    return rm, mgr


def _parked_entry(pid: str) -> dict:
    return {
        "pod_id": pid, "gpu_id": "NVIDIA RTX A5000", "gpu_label": "RTX A5000 · 24 GB VRAM",
        "vram_gb": 24.0, "disk_gb": 32, "models": ["krea2_turbo_fp8_scaled.safetensors"],
        "parked_at": time.time(), "cloud_type": "SECURE", "cost_per_hr": 0.27,
        "hourly_storage_usd": 0.0088, "template_id": "tpl_test",
    }


async def check_woken_pod_limit_and_cleanup(harness: dict) -> dict:
    rm, mgr = _fresh_manager()
    calls: list = []
    deleted: list = []
    seen: dict = {}
    orig_client = rm.httpx.AsyncClient
    try:
        rm.httpx.AsyncClient = _fake_httpx(calls, 200)
        mgr._parked_pods = [_parked_entry("podwake1")]

        async def fake_wait(timeout=900.0, interval=5.0, on_boot=None, on_progress=None):
            seen["timeout"] = timeout
            seen["marked_woken"] = (mgr.state.pod_id or "") in mgr._woken_pod_ids
            seen["pod_during_wait"] = mgr.state.pod_id
            return False

        async def fake_delete(pid):
            deleted.append(pid)
            return True

        mgr.wait_until_comfy_ready = fake_wait  # type: ignore[assignment]
        mgr._delete_one_pod = fake_delete  # type: ignore[assignment]
        result = await mgr._try_resume_parked_pod(models=[])
    finally:
        rm.httpx.AsyncClient = orig_client

    problems = []
    if seen.get("timeout") != 180.0:
        problems.append(f"expected a 180 s ready limit, found {seen.get('timeout')}")
    if not seen.get("marked_woken"):
        problems.append("the pod was not marked as woken while it was checked (would count as a fresh boot)")
    if deleted != ["podwake1"]:
        problems.append(f"expected the not-ready pod podwake1 to be deleted, deleted={deleted}")
    if mgr.state.pod_id or mgr.state.status != "offline":
        problems.append(f"expected no active pod afterwards, found pod={mgr.state.pod_id} status={mgr.state.status}")
    if "podwake1" in mgr._woken_pod_ids or "podwake1" in mgr._all_pod_ids:
        problems.append("the deleted pod is still tracked")
    if result is not None:
        problems.append("expected the resume to report failure (None) so a fresh pod launches")
    return {
        "ok": not problems,
        "evidence": ("; ".join(problems) if problems else
                     f"ready limit {seen['timeout']:.0f} s, marked woken during the check={seen['marked_woken']}, "
                     f"not-ready pod deleted={deleted}, state afterwards={mgr.state.status}, fake API calls={len(calls)}"),
    }


async def check_refused_wake_stays_parked(harness: dict) -> dict:
    rm, mgr = _fresh_manager()
    calls: list = []
    deleted: list = []
    orig_client = rm.httpx.AsyncClient
    try:
        rm.httpx.AsyncClient = _fake_httpx(
            calls, 400, '{"detail":"There are not enough free GPUs on the host machine to start this pod."}'
        )
        mgr._parked_pods = [_parked_entry("podbusy1"), _parked_entry("podbusy2")]

        async def fake_delete(pid):
            deleted.append(pid)
            return True

        mgr._delete_one_pod = fake_delete  # type: ignore[assignment]
        result = await mgr._try_resume_parked_pod(models=[])
    finally:
        rm.httpx.AsyncClient = orig_client

    still = [p["pod_id"] for p in mgr._parked_pods]
    tried = [c[1].split("/pods/")[1].split("/")[0] for c in calls if c[0] == "POST"]
    ok = result is None and still == ["podbusy1", "podbusy2"] and not deleted and sorted(tried) == ["podbusy1", "podbusy2"]
    return {
        "ok": ok,
        "evidence": f"both parked pods tried={tried}; still parked={still} (expected both); deleted={deleted} (expected none); resume result={result}",
    }


async def check_keep_warm_vram_guard(harness: dict) -> dict:
    rm, mgr = _fresh_manager()
    parked_calls: list = []

    async def fake_stop(reason="parked"):
        parked_calls.append(reason)
        return mgr.state

    mgr.stop_pod_to_pool = fake_stop  # type: ignore[assignment]
    mgr.state = rm.PodState(pod_id="warm1", status="running", gpu_id="NVIDIA RTX A5000", gpu_label="RTX A5000 · 24 GB VRAM")
    big = await mgr._keep_warm_pod_too_small(models=[], per_job_sets=None, per_job_resolutions=None, per_job_frames=None, min_vram_gb=48.0)
    after_big = list(parked_calls)
    small = await mgr._keep_warm_pod_too_small(models=[], per_job_sets=None, per_job_resolutions=None, per_job_frames=None, min_vram_gb=16.0)
    ok = big is True and len(after_big) == 1 and small is False and len(parked_calls) == 1
    return {
        "ok": ok,
        "evidence": f"needs 48 GB on a 24 GB warm pod -> too small={big}, parked it={len(after_big) == 1}; "
                    f"needs 16 GB -> too small={small} (reused), extra parks={len(parked_calls) - len(after_big)}",
    }


async def check_gpu_records_cleaned(harness: dict) -> dict:
    dist = ROOT / "dist"
    stats = json.loads((dist / "gpu_stats.json").read_text(encoding="utf-8"))["pairs"]
    cools = json.loads((dist / "gpu_cooldowns.json").read_text(encoding="utf-8"))["pairs"]
    a5 = stats.get("NVIDIA RTX A5000|SECURE", {})
    g4 = stats.get("NVIDIA GeForce RTX 4090|COMMUNITY", {})
    c4 = cools.get("NVIDIA GeForce RTX 4090|COMMUNITY", {})
    backups = sorted(p.name for p in dist.glob("gpu_stats.json.bak-20261219-*"))
    problems = []
    if int(a5.get("boot_failures", -1)) != 0:
        problems.append(f"A5000 Secure: expected 0 boot failures, found {a5.get('boot_failures')}")
    if int(g4.get("boot_failures", -1)) > 4:
        problems.append(f"4090 Community: expected at most 4 boot failures (2 bug ones removed), found {g4.get('boot_failures')}")
    if float(c4.get("cooldown_until_ts") or 0) > time.time() and "not ready at the 180 s mark" in str(c4.get("last_reason")) and int(g4.get("boot_failures", 0)) <= 4:
        problems.append(f"4090 Community cooldown still active from the bug: {c4}")
    if not backups:
        problems.append("no backup of gpu_stats.json from today was found")
    return {
        "ok": not problems,
        "evidence": ("; ".join(problems) if problems else
                     f"A5000 Secure launches={a5.get('launches')} boot_failures={a5.get('boot_failures')}; "
                     f"4090 Community launches={g4.get('launches')} boot_failures={g4.get('boot_failures')}, cooldown level={c4.get('level')} "
                     f"until={c4.get('cooldown_until_ts')}; backups={backups}"),
    }


checks = [
    {"name": "woken pod gets 3-minute limit, is not a fresh boot, and is deleted if never ready", "fn": check_woken_pod_limit_and_cleanup},
    {"name": "refused wake-up leaves every parked pod parked", "fn": check_refused_wake_stays_parked},
    {"name": "keep-warm reuse checks graphics memory", "fn": check_keep_warm_vram_guard},
    {"name": "bug-caused GPU failures removed from the records", "fn": check_gpu_records_cleaned},
]
