"""Shared pieces of the 2026-12-22 long-form FINAL test cases (batch1222_*).

Everything here READS evidence (logs, queue, files, screenshots); the checks decide PASS/FAIL from it.
Prompts live in scripts/test/results/b1222_prompts.json (explicit, NOT committed).
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from helpers import agent_flow as aflow
from helpers.b1213 import ROOT, blog, lines_since, log_lines

SIZES = [(1920, 1080), (2560, 1440)]
PROMPTS = ROOT / "scripts" / "test" / "results" / "b1222_prompts.json"
FINISHED = re.compile(r"\[AgentLoop\] Run (\S+) finished with status '([^']+)'")


def st(h: dict, key: str) -> dict:
    return h.setdefault(key, {})


async def shots(harness: dict, label: str, tag: str, scroll_sel: str = "") -> list[str]:
    """One screenshot per screen size (the real window is never resized; AppDriver routes it)."""
    out = []
    page = harness["driver"].page
    for w, hh in SIZES:
        try:
            await page.set_viewport_size({"width": w, "height": hh})
            await asyncio.sleep(1.5)
            if scroll_sel:
                await page.evaluate("(sel) => { const l=[...document.querySelectorAll(sel)]; const e=l[l.length-1]; if(e) e.scrollIntoView({block:'center'}); }", scroll_sel)
                await asyncio.sleep(0.8)
            out.append(await harness["driver"].screenshot(f"{label}_{tag}_{w}"))
        except Exception as exc:  # noqa: BLE001
            blog(label, f"screenshot {tag} {w} failed: {exc}")
    return out


async def paid_setup(harness: dict, label: str, key: str) -> None:
    await aflow.standard_setup(harness, label)
    s = st(harness, key)
    page = harness["driver"].page
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); window.AH.openPage && window.AH.openPage('create'); }")
    harness["default_model"] = aflow.read_default_model(harness)
    harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    prov = harness["http_get"]("/api/settings/compute-provider") or {}
    s["orig_provider"] = str(prov.get("selected") or "modal")
    s["orig_parked"] = harness["http_get"]("/api/pods/parked") or {}
    qs = harness["http_get"]("/api/queue/settings") or {}
    s["orig_auto_terminate"] = bool(qs.get("auto_terminate", True))
    aflow.pending_update(provider=s["orig_provider"], parked_settings=(s["orig_parked"].get("settings") or {}))
    harness["http_post"]("/api/settings/compute-provider", {"provider": "runpod_pod"})
    harness["http_post"]("/api/pods/parked/settings", {"park_enabled": False, "keep_warm_enabled": False, "keep_warm_minutes": 5, "parked_idle_terminate_minutes": 60})
    harness["http_post"]("/api/queue/auto-terminate", {"enabled": False})
    s["prompts"] = json.loads(PROMPTS.read_text(encoding="utf-8"))
    s["log_start"] = len(log_lines(harness))
    s["t0"] = time.time()
    blog(label, f"setup done: provider runpod_pod (was {s['orig_provider']}), parking off")


async def paid_teardown(harness: dict, label: str, key: str) -> None:
    s = st(harness, key)
    try:
        for fn, tmo in ((harness["terminate_pod"], 30.0),):
            try:
                await asyncio.wait_for(asyncio.to_thread(fn), timeout=tmo)
            except Exception as exc:  # noqa: BLE001
                blog(label, f"terminate_pod note: {exc}")
        try:
            await aflow.step_wait_pod_gone(harness, label, timeout_s=150.0)
        except Exception as exc:  # noqa: BLE001
            blog(label, f"wait pod gone note: {exc}")
        try:
            blog(label, "rest_kill: " + await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=60.0))
        except Exception as exc:  # noqa: BLE001
            blog(label, f"rest_kill note: {exc}")
        try:
            harness["http_post"]("/api/pods/parked/terminate-all", {}, timeout=60.0)
        except Exception:  # noqa: BLE001
            pass
        orig = (s.get("orig_parked") or {}).get("settings") or {}
        if orig:
            harness["http_post"]("/api/pods/parked/settings", orig)
        harness["http_post"]("/api/queue/auto-terminate", {"enabled": s.get("orig_auto_terminate", True)})
        harness["http_post"]("/api/settings/compute-provider", {"provider": s.get("orig_provider") or "modal"})
        aflow.pending_clear("provider", "parked_settings")
    finally:
        await aflow.standard_teardown(harness, label)


async def _card_info(page) -> dict:
    return await page.evaluate("""() => {
      const cards = [...document.querySelectorAll('.action-card')];
      const lf = cards.find(c => (c.querySelector('.action-title')||{}).textContent && c.querySelector('.action-title').textContent.includes('Long-form plan'));
      const plan = cards.find(c => !c.classList.contains('agent-readonly') && [...c.querySelectorAll('button')].some(b => /Approve Plan/.test(b.textContent) && !b.disabled));
      const lfBtn = lf ? [...lf.querySelectorAll('button')].find(b => b.textContent.trim() === 'Approve') : null;
      return {lf: !!lf, lfText: lf ? lf.innerText.slice(0, 3500) : '', lfApproveEnabled: !!(lfBtn && !lfBtn.disabled),
              lfStatus: lf ? ((lf.querySelector('.action-status')||{}).textContent||'') : '', plan: !!plan};
    }""")


async def drive_run(harness: dict, label: str, key: str, prompt: str, tag: str, timeout_s: float, auto_approve_test: bool = False) -> dict:
    """Send the prompt, handle the long-form card + the plan card, wait for the run to finish. Never fails on AI choices; returns the evidence."""
    s = st(harness, key)
    page = harness["driver"].page
    start = s.get("sent_idx")
    if start is None and harness.get("_ladder_attempt_log_start") is not None and aflow.queue_jobs(harness):
        start = harness["_ladder_attempt_log_start"]   # a job of this run is already queued: do not send again
        s["sent_idx"] = start
    resumed = start is not None
    if resumed and harness.get("_ladder_attempt_log_start") is not None:
        start = max(start, harness["_ladder_attempt_log_start"])   # the last attempt's own start
        s["sent_idx"] = start
    if not resumed:
        start = len(log_lines(harness))
        s["sent_idx"] = start   # set BEFORE sending: a retry_check (even mid-send) must never send the prompt again
    ev = {"start_idx": start, "card_text": "", "card_seen_at": None, "card_status_after": "", "approved_by": "", "run_status": None}
    if not resumed:
        await aflow.send_with_refusal_ladder(
            harness, label, prompt, tag,
            lambda: bool(lines_since(harness, start, "STEP ")) or any(True for _ in aflow.queue_jobs(harness)),
            new_session=True,
        )
        # only log lines of the LAST attempt count (refused attempts also print "Run ... finished")
        start = harness.get("_ladder_attempt_log_start", start)
        s["sent_idx"] = start
        ev["start_idx"] = start
    else:
        blog(label, f"{tag}: resuming the wait for the already-sent prompt (log index {start})")
    t0 = time.time()
    nudged = False
    lf_done = False
    plan_clicks = 0
    seen_jobs = False
    idle_since = None
    while time.time() - t0 < timeout_s:
        info = await _card_info(page)
        if info["lf"] and not lf_done:
            if ev["card_seen_at"] is None:
                ev["card_seen_at"] = time.time()
                ev["card_text"] = info["lfText"]
                ev["screens"] = await shots(harness, label, f"{tag}_longform_card")
                blog(label, "long-form approval card is on screen")
            if auto_approve_test:
                if time.time() - ev["card_seen_at"] > 50:
                    ev["card_status_after"] = info["lfStatus"]
                    ev["approved_by"] = "auto (no click)"
                    lf_done = True
            elif info["lfApproveEnabled"]:
                await page.evaluate("""() => { const c=[...document.querySelectorAll('.action-card')].find(c=>c.querySelector('.action-title')&&c.querySelector('.action-title').textContent.includes('Long-form plan'));
                    const b=[...c.querySelectorAll('button')].find(b=>b.textContent.trim()==='Approve'); if(b) b.click(); }""")
                ev["approved_by"] = "click"
                lf_done = True
                await asyncio.sleep(2.0)
                ev["screens_after"] = await shots(harness, label, f"{tag}_longform_approved")
        elif info["plan"] and plan_clicks < 3:
            await harness["driver"].click_approve_plan(timeout_s=10.0)
            plan_clicks += 1
            blog(label, "clicked Approve Plan")
        for ln in log_lines(harness)[start:]:
            m = FINISHED.search(ln)
            if m:
                ev["run_status"] = m.group(2)
                break
        # "Run finished" only means the AI's plan is done; the generation runs on in the queue.
        # Finish when the AI run is done AND the queue has been seen with jobs AND is empty again.
        try:
            jobs = aflow.queue_jobs(harness)
        except Exception:  # noqa: BLE001
            jobs = ["?"]
        if jobs:
            seen_jobs = True
            idle_since = None
        elif ev["run_status"]:
            idle_since = idle_since or time.time()
        if ev["run_status"] and ((seen_jobs and idle_since and time.time() - idle_since > 20)
                                 or (not seen_jobs and time.time() - t0 > 240 and not info["lf"])):
            break
        if not nudged and time.time() - t0 > 200 and not aflow.queue_jobs(harness) and not info["lf"]:
            blog(label, f"{tag}: nothing after 200 s; answering once with 'go ahead'")
            await harness["driver"].send_prompt("Yes, go ahead with your best choices.", timeout_s=20.0)
            nudged = True
        await asyncio.sleep(3.0)
    ev["elapsed_s"] = round(time.time() - t0)
    ev["lines"] = log_lines(harness)[start:]
    return ev


def grep(ev: dict, *needles: str, tail: int = 8, width: int = 230) -> list[str]:
    out = [ln.strip()[-width:] for ln in ev.get("lines", []) if any(n in ln for n in needles)]
    return out[-tail:] if tail else out


def bad_lines(ev: dict) -> list[str]:
    return [ln.strip()[-230:] for ln in ev.get("lines", []) if re.search(r"\b(ERROR|FAILED|Traceback)\b", ln) and "uvicorn" not in ln][:12]


def media_review(harness: dict, label: str, key: str) -> list[str]:
    """Find videos made since the run started, report duration/audio (ffmpeg -i), extract frames:
    opening, middle, last and a pair around every guessed join (n pieces from the plan), plus a contact sheet."""
    import subprocess
    s = st(harness, key)
    t0 = s.get("t0", 0) - 5
    out_dir = ROOT / "scripts" / "test" / "results" / "frames" / f"{label}{key}"
    out_dir.mkdir(parents=True, exist_ok=True)
    ff = "ffmpeg"
    vids = sorted([p for p in (ROOT / "dist" / "outputs").rglob("*.mp4") if p.stat().st_mtime >= t0], key=lambda p: p.stat().st_mtime)
    res = []
    for v in vids:
        r = subprocess.run([ff, "-hide_banner", "-i", str(v)], capture_output=True, text=True)
        txt = r.stderr
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", txt)
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
        audio = "Audio:" in txt
        fps = re.search(r"(\d+(?:\.\d+)?) fps", txt)
        res.append(f"{v.name}: {dur:.2f}s audio={audio} fps={fps.group(1) if fps else '?'}")
        if dur <= 0:
            continue
        pcs = max([int(x) for x in re.findall(r"expected (\d+) piece", " ".join((s.get('ev') or {}).get('lines', [])))] or [1])
        pts = {"first": 0.05, "mid": dur / 2, "last": max(dur - 0.1, 0)}
        for i in range(1, pcs):
            j = dur * i / pcs
            pts[f"join{i}a"] = max(j - 0.25, 0)
            pts[f"join{i}b"] = j + 0.25
        for tag, t in pts.items():
            subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(v), "-frames:v", "1", str(out_dir / f"{v.stem}_{tag}.png")])
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(v), "-vf", f"fps=8/{max(dur,1):.2f},scale=320:-1,tile=4x2", "-frames:v", "1", str(out_dir / f"{v.stem}_sheet.png")])
    res.append(f"frames in {out_dir}")
    blog(label, "media review: " + " | ".join(res))
    return res


def build_checks(harness_key: str, label: str, prompt_key: str, cfg: dict) -> list[dict]:
    """Two checks: the paid run (evidence per feature) and the UI review screenshots of the finished work."""

    async def check_run(harness: dict) -> dict:
        s = st(harness, harness_key)
        ev = await drive_run(harness, label, harness_key, s["prompts"][prompt_key], prompt_key, cfg.get("timeout_s", 1500.0),
                             auto_approve_test=bool(cfg.get("auto_approve_test")))
        s["ev"] = ev
        probs, notes = [], []
        notes.append(f"run status={ev['run_status']} after {ev.get('elapsed_s')} s")
        if ev["run_status"] != "done":
            probs.append(f"run did not finish 'done' (status {ev['run_status']})")
        exp = grep(ev, "[Recipe] expected", tail=4)
        notes.append("pieces: " + " | ".join(exp))
        m = re.findall(r"expected (\d+) piece", " ".join(exp))
        n_pieces = max([int(x) for x in m] or [1])
        if cfg.get("min_pieces", 1) > n_pieces:
            probs.append(f"expected >= {cfg['min_pieces']} pieces, plan has {n_pieces}")
        joins = grep(ev, "[VideoStitch] join", tail=0)
        notes.append(f"joins: {len(joins)} {joins[:3]}")
        if n_pieces > 1 and len(joins) < n_pieces - 1:
            probs.append(f"{n_pieces} pieces but only {len(joins)} '[VideoStitch] join' lines")
        if any("could not drop" in j for j in joins):
            probs.append("a join could not drop the overlap frames")
        for needle, why in cfg.get("must_log", []):
            hits = grep(ev, needle, tail=2)
            notes.append(f"{why}: {hits[:1] or 'NOT SEEN'}")
            if not hits:
                probs.append(f"missing log evidence: {why} ('{needle}')")
        if cfg.get("pseudo_per_piece"):
            ph = grep(ev, "pseudo-hybrid from previous last frame", tail=0)
            notes.append(f"pseudo-hybrid piece lines: {len(ph)} {ph[:4]}")
            if n_pieces > 1 and len(ph) < n_pieces - 1:
                probs.append(f"{n_pieces} pieces but only {len(ph)} pseudo-hybrid piece lines (need >= {n_pieces-1})")
            seeds = re.findall(r"seeds Wan (\d+) / refine (\d+) / sound (\d+)", " ".join(ph))
            notes.append(f"seeds per piece: {seeds}")
            if len(set(x[0] for x in seeds)) < len(seeds):
                probs.append("Wan seeds not distinct per piece")
            rife = grep(ev, "rife_v4.26", tail=2)
            notes.append(f"rife queued: {rife[:1] or 'NOT SEEN'}")
            if n_pieces > 1 and not rife:
                probs.append("rife_v4.26 not seen though >1 piece")
        notes.append("early/floor: " + " | ".join(grep(ev, "Early VIDEO pod start", "Per-job VRAM floor", tail=3, width=200)))
        notes.append("boot: " + " | ".join(grep(ev, "boot limit", "Boot limit", "became ready", "Pod is ready", tail=3, width=200)))
        notes.append("timing: " + " | ".join(grep(ev, "Video render timing", tail=3, width=200)))
        notes.append("seeds: " + " | ".join(grep(ev, "noise_seed", "per-piece seed", tail=2, width=160)))
        notes.append("film: " + " | ".join(grep(ev, "[Films]", "[FilmStore]", tail=4, width=180)))
        notes.append("sound/refine: " + " | ".join(grep(ev, "pseudo_sound", "sound pass", "Pseudo-hybrid", tail=4, width=180)))
        bl = bad_lines(ev)
        if bl:
            notes.append("ERROR/FAILED lines: " + " || ".join(bl))
            probs.append(f"{len(bl)} ERROR/FAILED log line(s)")
        card = ev.get("card_text") or ""
        if cfg.get("expect_card"):
            if not card:
                probs.append("the long-form approval card never appeared")
            else:
                notes.append("card: " + card.replace("\n", " / ")[:600])
        if cfg.get("auto_approve_test"):
            starts = grep(ev, "auto-approv", "Auto-approv", tail=2)
            notes.append(f"auto-approve lines: {starts or 'NOT SEEN'}")
            if not starts:
                probs.append("no auto-approve log line after the 30 s wait")
        return {"ok": not probs, "evidence": ("PROBLEMS: " + "; ".join(probs) + " || " if probs else "") + " || ".join(notes)}

    async def check_ui(harness: dict) -> dict:
        s = st(harness, harness_key)
        page = harness["driver"].page
        files = []
        await page.evaluate("() => window.AH.openPage('create')")
        await asyncio.sleep(2.0)
        files += await shots(harness, label, "outputs_panel")
        try:
            await page.evaluate("() => window.AH.openPage('gallery')")
            await asyncio.sleep(3.0)
            files += await shots(harness, label, "gallery")
            await page.evaluate("() => window.AH.openPage('create')")
            await asyncio.sleep(1.5)
        except Exception as exc:  # noqa: BLE001
            blog(label, f"gallery shot failed: {exc}")
        opened = await page.evaluate("""() => { const b=document.querySelector('[data-tl-open]'); if(b){ b.click(); return true;} return false; }""")
        await asyncio.sleep(2.5)
        if opened:
            files += await shots(harness, label, "timeline")
        media = await asyncio.to_thread(media_review, harness, label, harness_key)
        files += [f"MEDIA {m}" for m in media]
        films = harness["http_get"]("/api/films") or {}
        return {"ok": True, "evidence": f"timeline button present={opened}; /api/films -> {json.dumps(films)[:300]}; screenshots: {files}"}

    return [{"name": f"{label} paid run: {cfg.get('what', prompt_key)}", "fn": check_run},
            {"name": f"{label} UI review screenshots", "fn": check_ui}]


# live timing: wrap every public helper action (scripts/test/live.py)
try:
    import live as _live
    _live.instrument(__name__)
except Exception:  # noqa: BLE001
    pass
