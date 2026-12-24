"""CASES: batch1224_a_wanh3_still_paid

PAID (own run, one pod). WanH3 Hybrid film (2 scenes, ~5 s each) that STARTS FROM AN OPENING STILL (commit 550c0b6), plus
anatomy plan rules (91b20c7), film shot model name + outputs-panel own-session filter (c2695c8).
Prompt: scripts/test/results/b1222_prompts.json key wanh3still (explicit, not committed).
Run (GPU pinned): CRD_TEST_GPU=L40S CRD_TEST_GPU_FALLBACK=... .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1224_a_wanh3_still_paid
Budget: ~516 s/clip x 2 + Wan I2V pair download (~28.6 GB) + image still + joins -> case cap 4500 s.
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import lf1222 as lf  # noqa: E402

name = "batch1224_a_wanh3_still_paid"
LABEL = "batch1224_a_"
KEY = "b1224a"
needs_app = True
case_timeout_s = 4800
check_timeout_s = 4200
retry_once_on_inconclusive = False
allow_boot_rerace = True
SIZES = lf.SIZES
ROOT = lf.ROOT
RES = ROOT / "scripts" / "test" / "results"
_state: dict = {"console": []}


async def setup(harness: dict) -> None:
    await lf.paid_setup(harness, LABEL, KEY)
    await lf.setup_gpu(harness, LABEL, _state)
    page = harness["driver"].page
    try:
        page.on("console", lambda m: _state["console"].append(m.text))
    except Exception as exc:  # noqa: BLE001
        print(f"[harness {LABEL}] console hook failed: {exc}", flush=True)


async def teardown(harness: dict) -> None:
    await lf.paid_teardown(harness, LABEL, KEY)


checks = lf.build_checks(KEY, LABEL, "wanh3still", {
    'expect_card': True, 'auto_approve_test': True, 'sound': True, 'min_pieces': 1, 'timeout_s': 4200.0,
    'render_canvas': (2048, 1152), 'full_size': True, 'final_fps': 24,
    'what': 'WanH3 Hybrid film from an opening still (2 scenes)',
    'must_log': [('[VideoStitch]', 'film join')]})


def _lines(harness: dict) -> list[str]:
    s = lf.st(harness, KEY)
    return lf.log_lines(harness)[s.get("log_start", 0):]


async def _still_start(harness: dict) -> dict:
    L = _lines(harness)
    start = [x.strip()[-230:] for x in L if "starting from still" in x]
    floor = [x.strip()[-200:] for x in L if "hybrid" in x.lower() and "VRAM floor" in x][:2]
    fam = [x.strip()[-160:] for x in L if "wani2vh3" in x.lower() and "model_choice" in x][:2]
    dl = [x.strip()[-200:] for x in L if re.search(r"(I2V|i2v).*(download|Download|queued)|(download|Download).*(I2V|i2v)", x)][:4]
    t2v = [x.strip()[-160:] for x in L if re.search(r"t2v.*(download|queued)", x, re.I)][:3]
    probs = []
    if not start:
        probs.append("no '[RecipeLib] WanH3 Hybrid: starting from still' line")
    if fam:
        probs.append(f"family wani2vh3 chosen: {fam}")
    return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") +
            f"start lines {len(start)}: {start[:2]} || floor {floor} || I2V dl {dl} || T2V mentions {t2v}"}


def _frame0(clip: Path, out: Path) -> bool:
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-frames:v", "1", str(out)], capture_output=True)
    return r.returncode == 0 and out.exists()


async def _first_frame(harness: dict) -> dict:
    from PIL import Image
    import numpy as np
    s = lf.st(harness, KEY)
    group, rec = lf.film_group(harness, float(s.get("t0") or 0))
    if not group:
        return {"ok": False, "evidence": "no film this run"}
    probs, notes = [], []
    for sh in rec.get("shots") or []:
        n = sh.get("shot")
        still = ROOT / "dist" / "outputs" / str(sh.get("still_file") or "x")
        clip = ROOT / "dist" / "outputs" / str(sh.get("clip_file") or "x")
        if not still.is_file() or not clip.is_file():
            probs.append(f"shot {n}: still {still.name} exists={still.is_file()}, clip {clip.name} exists={clip.is_file()}")
            continue
        f0 = RES / f"b1224a_shot{n}_frame0.png"
        if not _frame0(clip, f0):
            probs.append(f"shot {n}: ffmpeg could not extract frame 0")
            continue
        a = Image.open(still).convert("RGB")
        b = Image.open(f0).convert("RGB")
        notes.append(f"shot {n}: still {a.size}, clip frame0 {b.size}")
        a2 = a.resize(b.size, Image.LANCZOS) if a.size != b.size else a
        d = np.abs(np.asarray(a2, dtype=np.int16) - np.asarray(b, dtype=np.int16))
        mad = float(d.mean())
        notes.append(f"shot {n}: mean abs pixel difference {mad:.2f}/255, max {int(d.max())}, share of pixels differing >16: {float((d.max(axis=2) > 16).mean())*100:.1f}%")
        sbs = Image.new("RGB", (b.size[0] * 2, b.size[1]))
        sbs.paste(a2, (0, 0))
        sbs.paste(b, (b.size[0], 0))
        sp = RES / f"b1224a_shot{n}_still_vs_frame0.jpg"
        sbs.resize((sbs.size[0] // 2, sbs.size[1] // 2)).save(sp, quality=85)
        notes.append(f"side-by-side {sp}")
        if mad > 12:
            probs.append(f"shot {n}: frame 0 differs from the still (mean abs diff {mad:.1f} > 12)")
    try:
        for i, p in enumerate(lf.collect_media(harness, KEY, since=float(s.get('t0') or 0))["clips"], 1):
            notes.append("clip " + lf.fmt(lf.probe(p)))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"probe note {exc}")
    return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}


async def _anatomy_naming(harness: dict) -> dict:
    L = _lines(harness)
    plan = [x.strip() for x in L if "enqueue_generation" in x and "STEP" in x]
    txt = " ".join(plan)
    negs = re.findall(r'"negative_prompt": "(.*?)"(?:,|\})', txt)
    probs, notes = [], []
    for i, n in enumerate(negs, 1):
        has = {w: (w in n.lower()) for w in ("floating", "extra", "misplaced")}
        notes.append(f"negative {i} ({len(n)} ch) has {has}")
    if not negs:
        probs.append("no negative_prompt found in the logged plan steps")
    loras = [x.strip()[-170:] for x in L if re.search(r"ADDED|LoRA '", x)][:6]
    notes.append(f"LoRA lines: {loras}")
    pseudo = [x.strip()[-200:] for x in L if re.search(r"pseudo.?hybrid|wani2vh3", x, re.I) and re.search(r"Assistant|reply|reason|AgentLoop|thought", x)][:5]
    notes.append(f"naming hits (AI text) {len(pseudo)}: {pseudo}")
    if pseudo:
        probs.append("AI/log text mentions pseudo-hybrid or wani2vh3")
    (RES / "b1224a_plan_lines.txt").write_text("\n".join(plan), encoding="utf-8")
    notes.append("full plan lines saved to scripts/test/results/b1224a_plan_lines.txt (judge genital attribution by reading)")
    return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}


async def _film_model_and_outputs(harness: dict) -> dict:
    s = lf.st(harness, KEY)
    L = _lines(harness)
    shots = [x.strip()[-230:] for x in L if "[Film] Shot" in x and "registered" in x]
    probs, notes = [], [f"film shot lines: {shots}"]
    if not shots:
        probs.append("no '[Film] Shot N ... registered' line")
    for x in shots:
        if re.search(r"model ''", x):
            probs.append("a film shot has an empty model")
    page = harness["driver"].page
    await page.evaluate("() => window.AH.openPage('create')")
    await asyncio.sleep(2.5)
    notes.append("outputs panel screens: " + str(await lf.shots(harness, LABEL, "outputs_after_film")))
    opened = await page.evaluate("() => { const b=document.querySelector('[data-tl-open]'); if(b){b.click();return true;} return false; }")
    await asyncio.sleep(2.5)
    if opened:
        notes.append("timeline screens: " + str(await lf.shots(harness, LABEL, "film_timeline_model")))
        txt = await page.evaluate("() => (document.getElementById('tl-overlay')||{}).innerText || ''")
        notes.append("timeline text mentions 'model not set': " + str("not set" in txt.lower()))
        if "model not set" in txt.lower():
            probs.append("timeline still says 'model not set'")
        await page.keyboard.press("Escape")
    else:
        probs.append("no timeline button")
    con = [m for m in _state["console"] if "session" in m and ("NOT shown" in m or "now belongs" in m)]
    notes.append(f"console session-filter lines {len(con)}: {[m[:240] for m in con[:12]]}")
    return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}


checks.insert(1, {"name": f"{LABEL} still start log (family wanh3, I2V draft, H3 opening native)", "fn": _still_start})
checks.insert(2, {"name": f"{LABEL} exact first frame (frame 0 vs opening still)", "fn": _first_frame})
checks.insert(3, {"name": f"{LABEL} anatomy plan + naming", "fn": _anatomy_naming})
checks.insert(4, {"name": f"{LABEL} film shot model + outputs panel own-session", "fn": _film_model_and_outputs})
