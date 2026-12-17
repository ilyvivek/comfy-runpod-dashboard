"""CASES: batch1217_c_live_preview_paid

PAID (ONE pod session, one image) — proves the LIVE PREVIEW while an image renders:

  a the app log shows the first-preview line ("First live preview received") during the render
  b GET /api/preview/latest returned an image at least once while the job was running
  c the Generation card's preview <img> pointed at /api/preview/latest during the render
  d a screenshot of the card mid-render is saved as scripts/test/results/batch1217_c_preview_midrender.png
  e the final image was saved and the preview was retired (faded out) afterwards

The harness teardown ALWAYS terminates the pod. Prompt: "Create image" (CRD_TEST_PROMPT may
override). Budget: 8 minutes from the send. The case sends the prompt (the standard setup auto-approves the plan) and polls
while the pod boots and renders.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_c_live_preview_paid
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1217_c_live_preview_paid"
retry_once_on_inconclusive = False
LABEL = "batch1217_c"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create image")
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "8"))
SHOT_DEST = ROOT / "scripts" / "test" / "results" / "batch1217_c_preview_midrender.png"


def _s(h: dict) -> dict:
    return h.setdefault("lp", {})


def _lines(h: dict) -> list[str]:
    return h["log_watcher"].raw_lines


def _base(h: dict) -> str:
    u = urlparse(str(h.get("app_url") or "http://127.0.0.1:8777/"))
    return f"{u.scheme}://{u.netloc}"


def _fetch_preview(base: str, prompt_id: str) -> tuple[int, int, str]:
    """(status, bytes, content-type) of GET /api/preview/latest; status 0 on error."""
    try:
        with urllib.request.urlopen(f"{base}/api/preview/latest?prompt_id={prompt_id}", timeout=8) as r:
            body = r.read()
            return r.status, len(body), r.headers.get("Content-Type", "")
    except Exception:  # noqa: BLE001
        return 0, 0, ""


_CARD_JS = """() => {
    const img = document.querySelector('.gen-progress-card .gen-live-preview-img, .status-card .gen-live-preview-img');
    const box = img ? img.closest('.gen-live-preview') : null;
    return {src: img ? (img.getAttribute('src') || '') : '',
            loaded: !!(img && img.naturalWidth > 0),
            shown: !!(box && !box.hidden)};
}"""


async def _poller(h: dict) -> None:
    st = _s(h)
    base = _base(h)
    drv = h["driver"]
    st.update(api_hits=0, api_sample="", card_hits=0, card_src="", shot="")
    while not st.get("stop"):
        try:
            q = await asyncio.to_thread(h["http_get"], "/api/queue") or {}
            running = [j for j in (q.get("jobs") or []) if j.get("status") == "generating"]
            pid = str(running[0].get("prompt_id") or "") if running else ""
            if pid:
                code, size, ctype = await asyncio.to_thread(_fetch_preview, base, pid)
                if code == 200 and size > 0 and ctype.startswith("image/"):
                    st["api_hits"] += 1
                    st["api_sample"] = f"HTTP 200, {size} bytes, {ctype}"
            info = await asyncio.wait_for(drv.page.evaluate(_CARD_JS), 10.0)
            if "/api/preview/latest" in str(info.get("src", "")) and info.get("loaded") and info.get("shown"):
                st["card_hits"] += 1
                st["card_src"] = str(info.get("src"))[:120]
                if not st["shot"]:
                    try:
                        path = await drv.screenshot("batch1217_c_preview_midrender")
                        SHOT_DEST.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, SHOT_DEST)
                        st["shot"] = str(SHOT_DEST)
                    except Exception as exc:  # noqa: BLE001
                        st["shot"] = f"(screenshot failed: {exc})"
        except Exception as exc:  # noqa: BLE001
            st["last_err"] = str(exc)[:120]
        await asyncio.sleep(1.0)


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    harness["lp"] = {}


async def teardown(harness: dict) -> None:
    _s(harness)["stop"] = True
    t = _s(harness).get("task")
    if t:
        try:
            await asyncio.wait_for(t, 5.0)
        except Exception:  # noqa: BLE001
            pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_send_and_approve(harness: dict) -> dict:
    _s(harness)["send_idx"] = len(_lines(harness))
    _s(harness)["task"] = asyncio.create_task(_poller(harness))
    model = await aflow.step_send_prompt(harness, PROMPT, LABEL, TIMEOUT_MIN)
    return {"ok": True, "evidence": f"prompt {PROMPT!r} sent; AI model {model}; polling started"}


async def _check_image_saved(harness: dict) -> dict:
    path = await aflow.step_wait_image(harness, LABEL)
    st = _s(harness)
    await asyncio.sleep(3.0)  # let the card finish fading the preview out
    st["stop"] = True
    try:
        await asyncio.wait_for(st["task"], 10.0)
    except Exception:  # noqa: BLE001
        pass
    if not path:
        return {"ok": False, "evidence": "no new file appeared in outputs/"}
    try:
        after = await asyncio.wait_for(harness["driver"].page.evaluate(
            "() => { const b = document.querySelector('.gen-live-preview'); return {retired: !b || b.hidden || b.classList.contains('fading')}; }"), 10.0)
    except Exception:  # noqa: BLE001
        after = {"retired": False}
    st["retired"] = bool(after.get("retired"))
    return {"ok": True, "evidence": f"final image saved: {Path(path).name}"}


async def _check_first_preview_line(harness: dict) -> dict:
    idx = _s(harness).get("send_idx", 0)
    hits = [l for l in _lines(harness)[idx:] if "First live preview received" in l]
    if not hits:
        return {"ok": False, "evidence": "no '[ComfyClient] First live preview received' line in this run's log (the pod may not have been launched with --preview-method, or ComfyUI sent no previews)"}
    ends = [l for l in _lines(harness)[idx:] if "preview frame(s) received" in l]
    return {"ok": True, "evidence": hits[0].strip()[-150:] + (" | " + ends[-1].strip()[-120:] if ends else "")}


async def _check_api_returned_image(harness: dict) -> dict:
    st = _s(harness)
    if st.get("api_hits", 0) < 1:
        return {"ok": False, "evidence": f"/api/preview/latest never returned an image while the job ran (last error: {st.get('last_err', 'none')})"}
    return {"ok": True, "evidence": f"/api/preview/latest returned an image {st['api_hits']} time(s); e.g. {st['api_sample']}"}


async def _check_card_img(harness: dict) -> dict:
    st = _s(harness)
    if st.get("card_hits", 0) < 1:
        return {"ok": False, "evidence": "the Generation card's preview image never pointed at /api/preview/latest (loaded and visible) during the render"}
    return {"ok": True, "evidence": f"card preview <img> src was {st['card_src']!r} on {st['card_hits']} poll(s)"}


async def _check_screenshot(harness: dict) -> dict:
    shot = _s(harness).get("shot", "")
    if not shot or shot.startswith("("):
        return {"ok": False, "evidence": f"no mid-render screenshot was saved ({shot or 'never captured'})"}
    return {"ok": True, "evidence": f"mid-render screenshot to review: {shot}"}


async def _check_final_replaced(harness: dict) -> dict:
    if not _s(harness).get("retired"):
        return {"ok": False, "evidence": "the preview box was still showing after the final image landed"}
    status = await aflow.step_wait_run_done(harness, LABEL, extra_wait_s=120.0)
    return {"ok": status == "done", "evidence": f"final image replaced the preview (preview retired); agent run status {status!r}"}


checks = [
    {"name": "setup: send the prompt; start polling", "fn": _check_send_and_approve},
    {"name": "final image saved", "fn": _check_image_saved},
    {"name": "a: log shows the first live preview line", "fn": _check_first_preview_line},
    {"name": "b: /api/preview/latest returned an image while running", "fn": _check_api_returned_image},
    {"name": "c: the progress card's img pointed at /api/preview/latest", "fn": _check_card_img},
    {"name": "d: mid-render screenshot saved", "fn": _check_screenshot},
    {"name": "e: the final image replaced the preview", "fn": _check_final_replaced},
]
