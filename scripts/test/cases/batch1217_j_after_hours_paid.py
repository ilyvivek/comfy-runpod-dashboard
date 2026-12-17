"""CASES: batch1217_j_after_hours_paid

PAID (ONE pod session, one image) — verifies a real end-to-end generation in the After Hours UI:
  1 Sends "Create image" in the After Hours Create view and auto-approves the plan
  2 Captures booting screenshot (Outputs Pod card + top-bar Stop button)
  3 Captures mid-render screenshot (Outputs image card with live preview + stage chips)
  4 Verifies final image saved in outputs/ and captures completed Create screenshot
  5 Verifies agent run completes cleanly; teardown ALWAYS terminates the pod

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_j_after_hours_paid
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlparse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402

name = "batch1217_j_after_hours_paid"
retry_once_on_inconclusive = False
LABEL = "batch1217_j"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))


def _s(h: dict) -> dict:
    return h.setdefault("ah_paid", {})


def _base(h: dict) -> str:
    u = urlparse(str(h.get("app_url") or "http://127.0.0.1:8777/"))
    return f"{u.scheme}://{u.netloc}"


def _fetch_preview(base: str, prompt_id: str) -> tuple[int, int, str]:
    try:
        with urllib.request.urlopen(f"{base}/api/preview/latest?prompt_id={prompt_id}", timeout=8) as r:
            body = r.read()
            return r.status, len(body), r.headers.get("Content-Type", "")
    except Exception:
        return 0, 0, ""


_UI_JS = """() => {
    const stopBtn = document.getElementById('ah-btn-stop');
    const launchBtn = document.getElementById('ah-btn-launch');
    const podText = document.getElementById('ah-pod-text')?.textContent?.trim() || '';
    const podCard = document.querySelector('#ah-outputs-panel .ah-pod-card');
    const podTitle = podCard ? (podCard.querySelector('.ah-pod-title')?.textContent?.trim() || podCard.textContent.trim().slice(0, 80)) : '';
    const cards = document.querySelectorAll('#ah-outputs-panel .ah-out-card, #ah-outputs-panel article');
    const liveImg = document.querySelector('#ah-outputs-panel img[src*="/api/preview/latest"]');
    const pips = document.querySelectorAll('#ah-outputs-panel .ah-pip, #ah-outputs-panel .ah-stage-pip').length;
    const sesTitle = document.getElementById('ah-session-title')?.textContent?.trim() || '';
    return {
        stopShown: !!(stopBtn && !stopBtn.hidden),
        launchHidden: !!(launchBtn && launchBtn.hidden),
        podText,
        podTitle,
        cardCount: cards.length,
        livePreviewLoaded: !!(liveImg && liveImg.naturalWidth > 0),
        pips,
        sesTitle,
    };
}"""


async def _poller(h: dict) -> None:
    st = _s(h)
    base = _base(h)
    drv = h["driver"]
    st.update(api_hits=0, stop_seen=False, card_seen=False, live_ui_seen=False,
              boot_shot="", mid_shot="", last_ui={})
    while not st.get("stop"):
        try:
            q = await asyncio.to_thread(h["http_get"], "/api/queue") or {}
            running = [j for j in (q.get("jobs") or []) if j.get("status") == "generating"]
            pid = str(running[0].get("prompt_id") or "") if running else ""
            if pid:
                code, size, ctype = await asyncio.to_thread(_fetch_preview, base, pid)
                if code == 200 and size > 0 and ctype.startswith("image/"):
                    st["api_hits"] += 1
            ui = await asyncio.wait_for(drv.page.evaluate(_UI_JS), 10.0)
            st["last_ui"] = ui
            if ui.get("stopShown"):
                st["stop_seen"] = True
                if not st["boot_shot"]:
                    st["boot_shot"] = await drv.screenshot(f"{LABEL}_1_booting")
            if ui.get("cardCount", 0) > 0:
                st["card_seen"] = True
            if ui.get("livePreviewLoaded") or (pid and ui.get("cardCount", 0) > 0):
                if ui.get("livePreviewLoaded"):
                    st["live_ui_seen"] = True
                if not st["mid_shot"] and (ui.get("livePreviewLoaded") or st["api_hits"] >= 1):
                    st["mid_shot"] = await drv.screenshot(f"{LABEL}_2_midrender")
        except Exception as exc:
            st["last_err"] = str(exc)[:120]
        await asyncio.sleep(1.5)


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["ah_paid"] = {}


async def teardown(harness: dict) -> None:
    _s(harness)["stop"] = True
    t = _s(harness).get("task")
    if t:
        try:
            await asyncio.wait_for(t, 5.0)
        except Exception:
            pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_send_and_approve(harness: dict) -> dict:
    _s(harness)["send_idx"] = len(harness["log_watcher"].raw_lines)
    _s(harness)["task"] = asyncio.create_task(_poller(harness))
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    return {"ok": True, "evidence": f"prompt {PROMPT!r} sent in After Hours UI; AI model {model}"}


async def _check_image_saved(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    st = _s(harness)
    await asyncio.sleep(2.5)
    st["stop"] = True
    try:
        await asyncio.wait_for(st["task"], 10.0)
    except Exception:
        pass
    st["done_shot"] = await harness["driver"].screenshot(f"{LABEL}_3_done")
    if not path:
        return {"ok": False, "evidence": f"no new file appeared in outputs/ (last_ui={st.get('last_ui')})"}
    return {"ok": True, "evidence": f"final image saved: {Path(path).name}; done_shot={st['done_shot']}"}


async def _check_after_hours_live_ui(harness: dict) -> dict:
    st = _s(harness)
    idx = st.get("send_idx", 0)
    run_lines = harness["log_watcher"].raw_lines[idx:]
    thumb_422 = [l for l in run_lines if "/api/outputs/thumb" in l and " 422" in l]
    done_ui = await harness["driver"].page.evaluate("""() => {
        const imgs = Array.from(document.querySelectorAll('#ah-outputs-panel .ah-out-card img'));
        const loadedImgs = imgs.filter(i => i.naturalWidth > 0).length;
        const stalePlan = document.querySelectorAll('#ah-outputs-panel .ah-plan-mirror, #ah-outputs-panel .ah-plan-approval').length;
        return { imgCount: imgs.length, loadedImgs, stalePlan };
    }""")
    ok = bool(st.get("stop_seen") and st.get("card_seen") and not thumb_422 and done_ui.get("stalePlan", 0) == 0)
    return {
        "ok": ok,
        "evidence": (
            f"stop_seen={st.get('stop_seen')}; card_seen={st.get('card_seen')}; "
            f"api_preview_hits={st.get('api_hits')}; live_ui_seen={st.get('live_ui_seen')}; "
            f"thumb_422_count={len(thumb_422)}; done_ui={done_ui}; "
            f"boot_shot={st.get('boot_shot')}; mid_shot={st.get('mid_shot')}"
        ),
    }


async def _check_run_done(harness: dict) -> dict:
    status = await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    return {"ok": status == "done", "evidence": f"agent run status={status!r}"}


checks = [
    {"name": "send prompt in After Hours UI & auto-approve plan", "fn": _check_send_and_approve},
    {"name": "final image saved & completed screenshot captured", "fn": _check_image_saved},
    {"name": "After Hours top bar, Pod card & Outputs timeline updated live", "fn": _check_after_hours_live_ui},
    {"name": "agent run completed cleanly", "fn": _check_run_done},
]
