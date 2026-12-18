"""CASES: batch1218_f_look_offline

OFFLINE and free (no pod, no AI spend, temp data folders only). Tests the 2026-12-18 look batch:

  1 no hard-coded accent colours left in the look files (a scan with a small allow-list)
  2 background albums API round trip on a temp data folder (create, list, upload, patch, image, delete)
  3 the app-icon tint renders for two different accents (different hue, cached, fast)
  4 cheapest-provider + per-session estimate maths with real-format OpenRouter data
  5 the usage popover bug: numbers from another engine / another chat are never shown
  6 toast + notification + reports source markers (stacking, hover pause, reduced motion, errors stay)
  7 taskbar progress call works (ITaskbarList3 through ctypes, run in a child process)

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_f_look_offline
"""
from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, noop  # noqa: E402

name = "batch1218_f_look_offline"
needs_app = False

setup = noop
teardown = noop

FE = ROOT / "frontend"
AH = FE / "ah"


# ---------------------------------------------------------------- 1 colour scan
RAW = re.compile(r"#F4A9B8|#F7D3B0|#FF6FAE|#9E2F4A|244,\s?169,\s?184|247,\s?211,\s?176|rgba\(52,\s?211,\s?153,|#34d399", re.I)
# lines that are ALLOWED to hold a raw colour: the token defaults themselves, the four drawn
# presets, the readable() fallbacks and CSS var() fallbacks.
ALLOW = re.compile(r"var\(--[a-z0-9-]+,|\baccent2?:\s*\"|PRESETS|\"#F4A9B8\" : \"#9E2F4A\"|\"#9E2F4A\" : theme|--accent2?:|--accent-rgb:|--ai-accent|--accent-dim:|/\*|\*/", re.I)


async def _check_no_hardcoded_accent(harness: dict) -> dict:
    files = [AH / "ah.css", AH / "ah_shell.js", AH / "ah_appearance.js", AH / "ah_layout.js", AH / "ai_config.js", AH / "ai_config.css",
             AH / "app_icon_picker.js", AH / "app_icon_picker.css", FE / "style.css", FE / "agent_mode.css"]
    bad: list[str] = []
    scanned = 0
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            scanned += 1
            if RAW.search(line) and not ALLOW.search(line):
                bad.append(f"{f.name}:{i}: {line.strip()[:90]}")
    if bad:
        return {"ok": False, "evidence": f"{len(bad)} hard-coded accent colour line(s): " + " | ".join(bad[:8])}
    # the palette must now be derived from the accent hue
    js = (AH / "ah_appearance.js").read_text(encoding="utf-8")
    if "function palette(" not in js or '"--ah-card"' not in js:
        return {"ok": False, "evidence": "palette(theme, hue) with --ah-card is missing from ah_appearance.js"}
    # every blur in the look files goes through --blur
    leftovers = []
    for f in (AH / "ah.css", AH / "ai_config.css"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "backdrop-filter" in line and re.search(r"blur\(\d", line):
                leftovers.append(f"{f.name}:{i}")
    if leftovers:
        return {"ok": False, "evidence": "fixed blur(px) still in " + ", ".join(leftovers[:6])}
    return {"ok": True, "evidence": f"scanned {scanned} lines in {len(files)} files: no raw accent colours, every backdrop-filter uses --blur"}


# ---------------------------------------------------------------- 2 albums
@contextlib.contextmanager
def _temp_appearance():
    import backend.appearance as ap
    saved = (ap.data_dir, ap.data_file, ap._outputs_dir)
    with tempfile.TemporaryDirectory(prefix="crd_albums_") as td:
        p = Path(td)
        outs = p / "outputs" / "2026-12-18"
        outs.mkdir(parents=True)
        from PIL import Image
        for n, col in (("a.png", (200, 60, 60)), ("b.png", (60, 200, 60)), ("c.png", (60, 60, 200))):
            Image.new("RGB", (64, 36), col).save(outs / n)
        ap.data_dir = lambda: p
        ap.data_file = lambda fn: p / fn
        ap._outputs_dir = lambda: p / "outputs"
        try:
            yield p
        finally:
            ap.data_dir, ap.data_file, ap._outputs_dir = saved


async def _check_albums_roundtrip(harness: dict) -> dict:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import backend.appearance as ap
    with _temp_appearance() as p:
        app = FastAPI()
        app.include_router(ap.router)
        c = TestClient(app)
        imgs = [{"date": "2026-12-18", "name": n} for n in ("a.png", "b.png", "c.png")] + [{"date": "2026-12-18", "name": "../evil.png"}]
        r = c.post("/api/appearance/albums", json={"name": "  Candle   lit ", "images": imgs})
        j = r.json()
        if r.status_code != 200 or not j.get("ok") or j["album"]["count"] != 3 or j["album"]["name"] != "Candle lit":
            return {"ok": False, "evidence": f"create failed (the unsafe name must be dropped): {r.status_code} {j}"}
        aid = j["album"]["id"]
        lst = c.get("/api/appearance/albums").json()["albums"]
        if len(lst) != 1 or len(lst[0]["images"]) != 3:
            return {"ok": False, "evidence": f"list wrong: {lst}"}
        r = c.patch(f"/api/appearance/albums/{aid}", json={"seconds": 3, "name": "Candlelit"})
        if r.json()["album"]["seconds"] != 10:
            return {"ok": False, "evidence": f"interval must clamp to the 10 s minimum: {r.json()}"}
        c.patch(f"/api/appearance/albums/{aid}", json={"seconds": 45})
        from PIL import Image
        import io
        buf = io.BytesIO(); Image.new("RGB", (32, 18), (9, 9, 9)).save(buf, "PNG")
        r = c.post(f"/api/appearance/albums/{aid}/upload?name=mine.png", content=buf.getvalue(), headers={"Content-Type": "application/octet-stream"})
        if r.status_code != 200 or r.json()["album"]["count"] != 4:
            return {"ok": False, "evidence": f"upload failed: {r.status_code} {r.text[:120]}"}
        saved = list((p / "backgrounds" / "albums").glob("mine_*.png"))
        i0 = c.get(f"/api/appearance/albums/{aid}/image/0")
        i3 = c.get(f"/api/appearance/albums/{aid}/image/3")
        i9 = c.get(f"/api/appearance/albums/{aid}/image/9")
        if not saved or i0.status_code != 200 or i3.status_code != 200 or i9.status_code != 404:
            return {"ok": False, "evidence": f"image routes wrong: uploads={len(saved)}, 0->{i0.status_code}, 3->{i3.status_code}, 9->{i9.status_code}"}
        st = c.get("/api/appearance").json()["settings"]
        if st["albums"][0]["seconds"] != 45 or st.get("blur") != 24 or st.get("tint_app_icon") is not True:
            return {"ok": False, "evidence": f"settings missing album seconds/blur/tint defaults: {st}"}
        c.post("/api/appearance", json={"blur": 99, "albums": [], "app": {"theme": "day"}})
        st = c.get("/api/appearance").json()["settings"]
        if st["blur"] != 60 or len(st["albums"]) != 1:
            return {"ok": False, "evidence": f"blur must clamp to 60 and albums only change through their routes: blur={st['blur']} albums={len(st['albums'])}"}
        r = c.delete(f"/api/appearance/albums/{aid}")
        gone = not list((p / "backgrounds" / "albums").glob("mine_*.png"))
        if r.status_code != 200 or c.get("/api/appearance/albums").json()["albums"] or not gone:
            return {"ok": False, "evidence": f"delete failed or left the uploaded file: {r.status_code}, files gone={gone}"}
    return {"ok": True, "evidence": "album created (unsafe name dropped), listed, interval clamped to 10 s and set to 45 s, upload saved and served, missing index 404, blur clamped, delete removed the uploaded file"}


# ---------------------------------------------------------------- 3 icon tint
async def _check_icon_tint(harness: dict) -> dict:
    import colorsys
    from PIL import Image
    from backend import app_icon
    with tempfile.TemporaryDirectory(prefix="crd_tint_") as td:
        cache = Path(td)
        res = {}
        for acc in ("#c08a5a", "#5aa0c0"):
            t0 = time.time()
            ico, png = app_icon.tinted_files("silk", acc, cache)
            first_ms = int((time.time() - t0) * 1000)
            t1 = time.time()
            app_icon.tinted_files("silk", acc, cache)
            again_ms = int((time.time() - t1) * 1000)
            im = Image.open(png).convert("RGBA")
            px = [im.getpixel((x, y)) for x in range(64, 192, 16) for y in range(64, 192, 16) if im.getpixel((x, y))[3] > 200]
            hs = []
            for r, g, b, a in px:
                h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
                if s > 0.25 and v > 0.2:
                    hs.append(h)
            want = colorsys.rgb_to_hsv(*(int(acc[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0]
            avg = sum(hs) / len(hs) if hs else -1
            res[acc] = (round(avg, 2), round(want, 2), first_ms, again_ms, ico.stat().st_size)
            if not hs or abs(avg - want) > 0.06:
                return {"ok": False, "evidence": f"accent {acc}: tinted hue {avg:.2f} is not near the wanted {want:.2f}"}
            if again_ms > 100:
                return {"ok": False, "evidence": f"the cached copy took {again_ms} ms (should be instant)"}
        if res["#c08a5a"][0] == res["#5aa0c0"][0]:
            return {"ok": False, "evidence": "two accents gave the same hue"}
        if app_icon.clean_hex("zzz") != "" or app_icon.clean_hex("#ABCDEF") != "#abcdef":
            return {"ok": False, "evidence": "clean_hex wrong"}
    return {"ok": True, "evidence": "(avg hue, wanted hue, first ms, cached ms, ico bytes): " + json.dumps(res)}


# ---------------------------------------------------------------- 4 prices
async def _check_price_maths(harness: dict) -> dict:
    from backend import ai_config_api as api
    from backend.model_catalog import ModelCatalog
    now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    rows = []
    for cid, n in (("c1", 3), ("c2", 2)):
        for k in range(n):
            rows.append({"request_id": f"{cid}-{k}", "conversation_id": cid, "status": "success", "record_type": "request", "ts": now,
                         "tokens": {"prompt_tokens": 100_000, "cached_tokens": 40_000, "completion_tokens": 5_000}})
    rows.append({"request_id": "x", "conversation_id": "", "status": "success", "ts": now, "tokens": {"prompt_tokens": 9_999_999}})
    avg = api.session_averages(rows)
    # c1: 3 calls = 300k in / 120k cached / 15k out ; c2: 2 calls = 200k / 80k / 10k -> averages 250k / 100k / 12.5k
    if (avg["sessions"], avg["input"], avg["cached"], avg["output"]) != (2, 250_000, 100_000, 12_500):
        return {"ok": False, "evidence": f"session averages wrong: {avg}"}
    cat = ModelCatalog()
    raw = [
        {"provider_name": "ExpensiveCo", "tag": "expensive/fp16", "pricing": {"prompt": "0.0000010", "completion": "0.0000040", "input_cache_read": "0.0000005"}},
        {"provider_name": "CheapCo", "tag": "cheap/fp8", "pricing": {"prompt": "0.0000004", "completion": "0.0000012", "input_cache_read": "0.0000001", "input_cache_write": "0.0000005"}},
        {"provider_name": "NoCacheCo", "tag": "nocache/fp8", "pricing": {"prompt": "0.0000003", "completion": "0.0000020"}},
    ]
    eps = [cat._normalize_endpoint(e, "x/model", True) for e in raw]
    best = api.cheapest_endpoint(eps, avg)
    # CheapCo: 150k*0.4e-6 + 100k*0.1e-6 + 12.5k*1.2e-6 = 0.06 + 0.01 + 0.015 = 0.085
    # NoCacheCo: 150k*0.3e-6 + 100k*0.3e-6 + 12.5k*2e-6 = 0.045 + 0.03 + 0.025 = 0.10  -> CheapCo wins on the REAL session, not on the list price alone
    if not best or best["provider"] != "CheapCo" or abs(best["per_session"] - 0.085) > 1e-6:
        return {"ok": False, "evidence": f"cheapest provider wrong: {best}"}
    if best["price_cache_read"] is None or abs(best["price_cache_read"] - 0.1) > 1e-6 or abs(best["price_in"] - 0.4) > 1e-6:
        return {"ok": False, "evidence": f"per-1M prices wrong: {best}"}
    none_avg = api.session_averages([])
    if api.session_cost({"prompt": "0.000001"}, none_avg) is not None:
        return {"ok": False, "evidence": "with no history the estimate must be None (shown as a dash)"}
    return {"ok": True, "evidence": f"averages {avg['input']}/{avg['cached']}/{avg['output']} over {avg['sessions']} sessions; cheapest = {best['provider']} at ${best['per_session']} per session (in ${best['price_in']}/M, cache read ${best['price_cache_read']}/M)"}


# ---------------------------------------------------------------- 5 usage popover bug
async def _check_live_usage_filter(harness: dict) -> dict:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend import ai_config_api as api
    from backend.ai_engines import router as eng_router
    app = FastAPI(); app.include_router(api.router)
    leftover = {"request_id": "r1", "conversation_id": "chatA", "status": "success", "record_type": "request", "engine": "openrouter", "served_by": "Relace",
                "provider": "Relace", "model_resolved": "x/y", "tokens": {"prompt_tokens": 73451, "completion_tokens": 100}, "cost_actual": 0.01, "ts": "2026-12-17T10:00:00+00:00"}
    mine = {"request_id": "r2", "conversation_id": "chatB", "status": "success", "record_type": "request", "engine": "claude_cli", "served_by": "Claude subscription",
            "provider": "Claude subscription", "model_resolved": "claude-sonnet-5-5", "tokens": {"prompt_tokens": 1200, "completion_tokens": 80}, "cost_actual": 0.0, "ts": "2026-12-17T10:05:00+00:00"}
    cfg = {"id": "claude-sonnet", "name": "Claude Sonnet", "thinking": {"engine": "claude_cli", "model": "sonnet"}, "looking": {"engine": "claude_cli", "model": "sonnet"}}
    out = {}
    with mock.patch.object(api, "_ledger_tail", return_value=[leftover, mine]), mock.patch.object(eng_router, "active_config", return_value=cfg):
        c = TestClient(app)
        empty_chat = c.get("/api/ai/live?conversation=brandNewChat").json()
        old_chat = c.get("/api/ai/live?conversation=chatA").json()
        right_chat = c.get("/api/ai/live?conversation=chatB").json()
    if empty_chat.get("last") is not None or (empty_chat.get("context") or {}).get("used"):
        return {"ok": False, "evidence": f"an empty chat must show no usage, got last={empty_chat.get('last')} context={empty_chat.get('context')}"}
    if old_chat.get("last") is not None:
        return {"ok": False, "evidence": f"OpenRouter numbers leaked into a subscription configuration: {old_chat.get('last')}"}
    last = right_chat.get("last") or {}
    if last.get("input_tokens") != 1200 or last.get("served_by") != "Claude subscription":
        return {"ok": False, "evidence": f"this chat's own numbers missing: {last}"}
    return {"ok": True, "evidence": "new chat -> no numbers; OpenRouter row (Relace, 73,451 tokens) never shown for a Claude subscription configuration; this chat's own 1,200 tokens shown"}


# ---------------------------------------------------------------- 6 source markers
async def _check_toast_markers(harness: dict) -> dict:
    sh = (AH / "ah_shell.js").read_text(encoding="utf-8")
    css = (AH / "ah.css").read_text(encoding="utf-8")
    app = (FE / "app.js").read_text(encoding="utf-8")
    need = {
        "stacking (max visible)": "TOAST_MAX" in sh and "dismissToast(old" in sh,
        "pause on hover": 'addEventListener("mouseenter"' in sh and ".ah-toast.hold .ah-toast-bar" in css,
        "auto-close ~4 s": "TOAST_MS = 4000" in sh,
        "errors stay until dismissed + action": 'kd !== "error") { armToast' in sh and "Open logs" in sh,
        "placed from the search pill": 'getElementById("ah-search")' in sh.replace("$(", "getElementById(") or '$("ah-search")' in sh,
        "app.js toast routes through AH.pushToast": "AH.pushToast(message, kind, opts)" in app,
        "reduced motion": "prefers-reduced-motion" in css and ".ah-toast" in css,
        "legacy toast hidden in the new look": "html.ah #toast { display: none" in css,
        "glass-safe entrance (no opacity on glass)": "@keyframes ahToastIn { from { transform" in css and "@keyframes ahRise { from { transform" in css,
        "reports entry in the top bar": 'id="ah-btn-reports"' in sh and "File or review reports" in sh and '"Reports"' in sh,
        "Launch button gone": "ah-btn-launch" not in sh,
        "desktopNotify + taskbar bridge": "AH.desktopNotify" in sh and "set_taskbar_progress" in sh,
    }
    missing = [k for k, v in need.items() if not v]
    if missing:
        return {"ok": False, "evidence": "missing: " + ", ".join(missing)}
    return {"ok": True, "evidence": "all " + str(len(need)) + " markers present: " + ", ".join(need)}


# ---------------------------------------------------------------- 7 taskbar progress
async def _check_taskbar_progress(harness: dict) -> dict:
    code = (
        "import sys, ctypes\n"
        f"sys.path.insert(0, r'{ROOT}')\n"
        "import desktop_app as d\n"
        "d._find_main_hwnd = lambda: ctypes.windll.user32.GetDesktopWindow()\n"
        "a = d._set_taskbar_progress(0.4)\n"
        "b = d._set_taskbar_progress(None)\n"
        "print('RESULT', a, b)\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90, cwd=str(ROOT))
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")), "")
    if line != "RESULT True True":
        return {"ok": False, "evidence": f"taskbar call failed: {line or r.stdout[-300:]} {r.stderr[-300:]}"}
    return {"ok": True, "evidence": "ITaskbarList3 SetProgressState/SetProgressValue returned success (HRESULT 0) for 40% and for clear"}


checks = [
    {"name": "no hard-coded accent colours; every blur uses --blur", "fn": _check_no_hardcoded_accent},
    {"name": "albums API round trip on a temp folder", "fn": _check_albums_roundtrip},
    {"name": "app icon tint renders for two accents", "fn": _check_icon_tint},
    {"name": "cheapest provider + per-session estimate maths", "fn": _check_price_maths},
    {"name": "usage popover shows only this engine and this chat", "fn": _check_live_usage_filter},
    {"name": "notification / reports / launch-button markers", "fn": _check_toast_markers},
    {"name": "taskbar progress call", "fn": _check_taskbar_progress},
]
