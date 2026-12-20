"""CASES: batch1220_f_race_stop_paid

PAID but SHORT (a race pod, if one is accepted at all, lives for seconds): a deliberate stop must end the GPU race at once and leave NO pod.
  1 start the early launch (the real GPU race), as soon as "PARALLEL LAUNCH RACE: firing" is logged press Terminate
    (/api/pod/terminate) -> "GPU race stopped by terminate" (or the in-flight "RACE: cancelled" line) in the log, no pod on the RunPod account (REST)
  2 same, stopped with Terminate-ALL (/api/pods/terminate-all) -> "GPU race stopped by terminate-all"
  Agent cancel maps to kind "cancel" (offline case batch1220_e) and ends in terminate_pod; with no stock the race keeps racing (no give-up) - not asserted.
Teardown: terminate, REST kill + verify 0 pods, parked settings and provider restored.

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_f_race_stop_paid
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import blog, log_lines  # noqa: E402

name = "batch1220_f_race_stop_paid"
LABEL = "batch1220_f"
needs_app = True
retry_once_on_inconclusive = False


def _s(h: dict) -> dict:
    return h.setdefault("b1220f", {})


def _list_pods() -> list[str]:
    import httpx
    from backend import config
    hdr = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
    out, params = [], {}
    with httpx.Client(timeout=30.0) as c:
        for _ in range(10):
            r = c.get("https://api.runpod.io/v2/pods", headers=hdr, params=params)
            r.raise_for_status()
            b = r.json()
            out += [p.get("id") for p in (b.get("pods") if isinstance(b, dict) else b) or []]
            pg = (b.get("pagination") or {}) if isinstance(b, dict) else {}
            if not pg.get("hasNextPage") or not pg.get("nextCursor"):
                break
            params = {"cursor": pg["nextCursor"]}
    return out


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    s = _s(harness)
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    pre = await asyncio.to_thread(_list_pods)
    s["pre_pods"] = pre
    blog(LABEL, f"setup: provider runpod_pod (was {s['orig_provider']}), parking off, pods on the account before: {pre}")


async def teardown(harness: dict) -> None:
    s = _s(harness)
    try:
        try:
            await asyncio.wait_for(asyncio.to_thread(harness["terminate_pod"]), timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"terminate_pod note: {exc}")
        try:
            blog(LABEL, "rest_kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=60.0))
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"rest_kill note: {exc}")
        try:
            harness["http_post"]("/api/pods/parked/terminate-all", {}, timeout=60.0)
        except Exception:  # noqa: BLE001
            pass
        orig = (s.get("orig_parked") or {}).get("settings") or {}
        if orig:
            harness["http_post"]("/api/pods/parked/settings", orig)
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
    finally:
        await aflow.standard_teardown(harness, LABEL)


async def _wait_line(harness: dict, needles: tuple[str, ...], start: int, timeout_s: float) -> str:
    end = time.time() + timeout_s
    while time.time() < end:
        for ln in log_lines(harness)[start:]:
            if any(n in ln for n in needles):
                return ln
        await asyncio.sleep(0.4)
    return ""


async def _one(harness: dict, tag: str, stop) -> dict:
    start = len(log_lines(harness))
    t0 = time.time()
    r = await asyncio.to_thread(lambda: harness["http_post"]("/api/pod/early-start", {}, timeout=30.0))
    blog(LABEL, f"{tag}: early-start -> {str(r)[:140]}")
    fired = await _wait_line(harness, ("PARALLEL LAUNCH RACE: firing",), start, 120.0)
    if not fired:
        harness["terminate_pod"]()
        return {"ok": False, "evidence": f"{tag}: the race never started within 120 s ({str(r)[:160]})"}
    t_fire = time.time()
    await stop()
    t_stop = time.time()
    stopped = await _wait_line(harness, ("GPU race stopped by", "GPU launch stopped by", "RACE: cancelled"), start, 60.0)
    # no pod may remain: poll the account via REST for up to 40 s
    pods: list[str] = ["?"]
    for _ in range(14):
        pods = await asyncio.to_thread(_list_pods)
        if not pods:
            break
        await asyncio.sleep(3.0)
    st = harness["http_get"]("/api/pod/status") or {}
    lines = log_lines(harness)[start:]
    extra = [ln.strip()[-170:] for ln in lines if "RACE" in ln and ("ACCEPTED" in ln or "cancelled" in ln or "WINNER" in ln)][:3]
    winner = any("RACE WINNER" in ln for ln in lines)
    probs = []
    if not stopped:
        probs.append("no 'GPU race stopped by ...' line within 60 s of the stop")
    if pods:
        probs.append(f"pods still on the account after the stop: {pods}")
    if str(st.get("status")) not in ("offline", "none", "terminated", "None", ""):
        probs.append(f"app pod status after the stop is {st.get('status')!r}")
    if winner:
        probs.append("a RACE WINNER was registered although the stop came first")
    return {"ok": not probs, "evidence": ("; ".join(probs) + " | " if probs else "") + f"{tag}: race fired {t_fire - t0:.1f} s after start, stop pressed {t_stop - t_fire:.1f} s later; stop line: {stopped.strip()[-200:]!r}; account pods: {pods}; app status {st.get('status')}; race lines: {extra}"}


async def check_terminate_during_race(harness: dict) -> dict:
    return await _one(harness, "terminate", lambda: asyncio.to_thread(lambda: harness["http_post"]("/api/pod/terminate", {}, timeout=60.0)))


async def check_terminate_all_during_race(harness: dict) -> dict:
    await asyncio.sleep(5.0)
    return await _one(harness, "terminate-all", lambda: asyncio.to_thread(lambda: harness["http_post"]("/api/pods/terminate-all", {}, timeout=90.0)))


checks = [
    {"name": "1 Terminate during the GPU race stops it and leaves no pod", "fn": check_terminate_during_race},
    {"name": "2 Terminate-all during the GPU race stops it and leaves no pod", "fn": check_terminate_all_during_race},
]
