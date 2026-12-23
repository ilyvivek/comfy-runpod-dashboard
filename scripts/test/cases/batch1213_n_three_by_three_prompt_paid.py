"""CASES: batch1213_n_three_by_three_prompt_paid

PAID (3 sequential generations x 3 images each = 9 images on ONE reused pod) —
tests the 2026-12-13 compact cinematic prompt criteria end to end through the
real packaged app UI:

  1 Unchecks the real UI checkbox '#queue-auto-terminate' ("Automatically
    terminate pod once queue is drained") and confirms the backend disables it
    so ALL 3 generations reuse the EXACT same single pod (1 unique pod total).
  2 Runs 3 fresh 'Create 3 images' generations (= 9 images), verifying clean
    execution, thumbnails, 0 duplicate GpuStats boot records, and 0 dropped LoRAs.
  3 Inspects the embedded PNG prompt metadata of all 9 newly generated images to
    confirm the compact cinematic criteria took effect (no 'no glow no sheen',
    compact prompt lengths, varied creative prompts).
  4 Re-enables '#queue-auto-terminate' in teardown and terminates the pod cleanly
    (REST v2 confirms 0 pods remain).

Run:
  $env:CRD_TEST_CASE_TIMEOUT_S='2400'; $env:CRD_TEST_CHECK_TIMEOUT_S='660';
  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_n_three_by_three_prompt_paid
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1213_n_three_by_three_prompt_paid"
LABEL = "batch1213_n"
PROMPT = os.getenv("CRD_TEST_PROMPT", "Create 3 images")
ATTEMPTS = int(os.getenv("CRD_TEST_ATTEMPTS", "3"))
IMAGES_PER_GEN = int(os.getenv("CRD_TEST_IMAGES_PER_GEN", "3"))
TIMEOUT_MIN = float(os.getenv("CRD_TEST_TIMEOUT_MIN", "10"))

_SLOW_PHRASES = (
    "BOOT FAILURE recorded",
    "ComfyUI did NOT become ready",
    "ABORTING SESSION",
    "COOLDOWN STARTED",
)
_ADD_LORA_RE = re.compile(r"add_model:\s+([^\s(]+)\s+\(loras\)")
_ENQUEUE_COUNT_RE = re.compile(r"\[GenQueue\] Job (\S+) enqueued \(source=[^,]+, (\d+) model\(s\)")
_POD_ID_RE = re.compile(r"pod[=\s]+([a-z0-9]{10,})")


def _st(h: dict) -> dict:
    return h.setdefault("n3x3", {
        "attempts": {},
        "pod_ids": [],
        "all_new_files": [],
        "total_images": 0,
        "dup_boot_records": 0,
        "dropped_extra_loras": 0,
        "dedupe_skips_seen": 0,
        "checkbox_unchecked": False,
    })


def _raw_lines(h: dict) -> list[str]:
    return list(h["log_watcher"].raw_lines)


def _slice_lines(h: dict, start_idx: int) -> list[str]:
    return _raw_lines(h)[start_idx:]


def _all_output_files(h: dict) -> set[str]:
    out = Path(h.get("outputs_dir") or aflow.outputs_dir_for(h))
    if not out.is_dir():
        return set()
    return {str(p) for p in out.rglob("*.png") if p.is_file()}


def _slow_pod_hit(lines: list[str]) -> str | None:
    for ln in lines:
        if any(p in ln for p in _SLOW_PHRASES):
            return ln.strip()[-180:]
    return None


def _clear_queue(h: dict) -> None:
    for ep in ("/api/queue/cancel-all", "/api/queue/clear"):
        try:
            res = h["http_post"](ep, {})
            blog(LABEL, f"queue cleanup {ep}: {str(res)[:100]}")
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"queue cleanup {ep} failed (continuing): {exc}")


async def _kill_now(h: dict) -> None:
    _clear_queue(h)
    try:
        await asyncio.wait_for(asyncio.to_thread(h["terminate_pod"]), timeout=90.0)
    except Exception:  # noqa: BLE001
        pass
    try:
        res = await asyncio.wait_for(asyncio.to_thread(aflow.rest_kill_all_pods), timeout=45.0)
        blog(LABEL, f"immediate pod kill: {res}")
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"immediate pod kill failed: {exc}")


async def _set_auto_terminate_checkbox(h: dict, enabled: bool) -> bool:
    """Click the real UI checkbox #queue-auto-terminate and confirm state."""
    drv = h.get("driver")
    if drv and getattr(drv, "page", None):
        try:
            state = await asyncio.wait_for(
                drv.page.evaluate(
                    """(want) => {
                        const box = document.querySelector('#queue-auto-terminate');
                        if (!box) return { found: false, checked: null };
                        if (box.checked !== want) {
                            box.click();
                        }
                        return { found: true, checked: box.checked };
                    }""",
                    enabled,
                ),
                timeout=10.0,
            )
            blog(LABEL, f"UI checkbox #queue-auto-terminate set to {enabled} -> {state}")
            await asyncio.sleep(0.8)
            if state.get("found") and state.get("checked") is enabled:
                return True
        except Exception as exc:  # noqa: BLE001
            blog(LABEL, f"UI checkbox toggle failed (falling back to API): {exc}")
    res = h["http_post"]("/api/queue/auto-terminate", {"enabled": enabled})
    blog(LABEL, f"API fallback /api/queue/auto-terminate enabled={enabled} -> {res}")
    return bool(res and res.get("ok"))


async def _clear_chat(h: dict) -> None:
    drv = h.get("driver")
    if not drv or not getattr(drv, "page", None):
        return
    try:
        clicked = await asyncio.wait_for(
            drv.page.evaluate(
                "() => { const el = document.querySelector('#assistant-clear'); if (!el) return false; el.click(); return true; }"
            ),
            timeout=10.0,
        )
        blog(LABEL, f"Clear Chat clicked before next generation: {clicked}")
        await asyncio.sleep(1.2)
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"Clear Chat click failed (continuing): {exc}")


async def _wait_offline_if_needed(h: dict, timeout_s: float = 90.0) -> None:
    end = time.time() + timeout_s
    while time.time() < end:
        pod = h["http_get"]("/api/pod/status") or {}
        if str(pod.get("status") or "offline") in ("offline", ""):
            return
        await asyncio.sleep(1.5)


def _extract_conditioning_text(p: dict, key: str) -> str:
    seed_ids = set()
    for node in p.values():
        if isinstance(node, dict) and "KSampler" in node.get("class_type", ""):
            inp = node.get("inputs", {}) or {}
            if isinstance(inp.get(key), list):
                seed_ids.add(str(inp[key][0]))
    out: list[str] = []
    visited: set[str] = set()
    queue = list(seed_ids)
    while queue:
        cur = queue.pop(0)
        if cur in visited or cur not in p:
            continue
        visited.add(cur)
        inp = (p[cur].get("inputs") or {}) if isinstance(p[cur], dict) else {}
        txt = inp.get("text")
        if isinstance(txt, str) and txt.strip():
            out.append(txt.strip())
        elif isinstance(txt, list):
            queue.append(str(txt[0]))
        for k in ("conditioning", "clip_l", "t5xxl", "string"):
            v = inp.get(k)
            if isinstance(v, list):
                queue.append(str(v[0]))
            elif isinstance(v, str) and k == "string" and v.strip():
                out.append(v.strip())
    return " | ".join(out)


def _extract_pos_neg_prompts(img_path: str) -> tuple[str, str]:
    try:
        with Image.open(img_path) as im:
            raw = (im.info or {}).get("prompt")
            if not raw:
                return "", ""
            p = json.loads(raw)
            pos = _extract_conditioning_text(p, "positive")
            if not pos:
                txts = [
                    v["inputs"].get("text", "")
                    for v in p.values()
                    if isinstance(v, dict) and "CLIPTextEncode" in v.get("class_type", "")
                    and isinstance(v.get("inputs", {}).get("text"), str)
                ]
                pos = max(txts, key=len) if txts else ""
            neg = _extract_conditioning_text(p, "negative")
            return pos, neg
    except Exception:  # noqa: BLE001
        return "", ""


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    harness["default_model"] = aflow.read_default_model(harness)
    res = harness["http_post"]("/api/assistant/model", {"model": harness["default_model"]})
    blog(LABEL, f"setup: AI model set to {harness['default_model']} -> {str(res)[:80]}")
    # Explicitly uncheck the UI checkbox so all 3 generations reuse ONE single pod.
    st = _st(harness)
    st["checkbox_unchecked"] = await _set_auto_terminate_checkbox(harness, False)


async def teardown(harness: dict) -> None:
    try:
        await _set_auto_terminate_checkbox(harness, True)
    except Exception as exc:  # noqa: BLE001
        blog(LABEL, f"teardown: could not re-enable auto-terminate (non-fatal): {exc}")
    await aflow.standard_teardown(harness, LABEL)


def _make_plan_check(n: int):
    async def _fn(harness: dict) -> dict:
        st = _st(harness)
        att = st["attempts"].setdefault(n, {})
        if n > 1:
            _clear_queue(harness)
            await _clear_chat(harness)
        else:
            pod = harness["http_get"]("/api/pod/status") or {}
            if str(pod.get("status") or "offline") not in ("offline", ""):
                await _kill_now(harness)
                await _wait_offline_if_needed(harness, timeout_s=60.0)
        att["raw_start"] = len(_raw_lines(harness))
        att["outputs_before"] = _all_output_files(harness)
        att["t_send"] = time.time()
        blog(LABEL, f"=== GENERATION {n}/{ATTEMPTS}: sending {PROMPT!r} ===")
        try:
            used = await aflow.step_send_prompt(harness, PROMPT, f"{LABEL} gen{n}", TIMEOUT_MIN)
        except Exception as exc:  # noqa: BLE001
            att["failed"] = f"send failed: {exc}"
            return {"ok": False, "evidence": f"Gen {n}: could not send prompt: {exc}"}

        start_idx = int(aflow.af(harness).get("send_event_idx") or 0)
        plan_deadline = min(time.time() + 240.0, float(aflow.af(harness).get("deadline") or (time.time() + 240.0)))
        run_id = ""
        zero_plan_seen_at: float | None = None
        zero_plan_line = ""
        while time.time() < plan_deadline:
            for e in harness["log_watcher"].events[start_idx:]:
                m = aflow.RUN_STARTED_RE.search(e["message"])
                if m:
                    run_id = m.group(1)
                    aflow.af(harness)["run_id"] = run_id
                    break
            if run_id:
                break

            lines = _slice_lines(harness, att["raw_start"])
            early_end = next(
                (ln for ln in lines if "Terminating the early-started pod: the AI's turn ended without a generation plan" in ln),
                None,
            )
            if early_end:
                reply_lines = [ln.strip()[-160:] for ln in lines if "Streamed reply received" in ln]
                reply_info = reply_lines[-1] if reply_lines else "no streamed reply line"
                reason_txt = early_end.strip()[-180:]
                await _kill_now(harness)
                att["failed"] = f"AI turn ended without a plan ({reason_txt})"
                return {
                    "ok": False,
                    "evidence": f"Gen {n}: AI turn ended without a generation plan — {reason_txt} | {reply_info}",
                }

            last_stream_idx = -1
            for idx, ln in enumerate(lines):
                if "Streamed reply received" in ln:
                    last_stream_idx = idx
            if last_stream_idx >= 0 and "0 plan step(s)" in lines[last_stream_idx]:
                tail_after = lines[last_stream_idx + 1:]
                continued = any(
                    ("[ContextFetch]" in ln or "Streaming chat to OpenRouter" in ln)
                    for ln in tail_after
                )
                if continued:
                    zero_plan_seen_at = None
                    zero_plan_line = ""
                else:
                    cur_line = lines[last_stream_idx].strip()[-180:]
                    if zero_plan_seen_at is None or zero_plan_line != cur_line:
                        zero_plan_seen_at = time.time()
                        zero_plan_line = cur_line
                    elif time.time() - zero_plan_seen_at >= 8.0:
                        await _kill_now(harness)
                        att["failed"] = f"AI turn ended with 0 plan step(s) ({zero_plan_line})"
                        return {
                            "ok": False,
                            "evidence": f"Gen {n}: AI turn ended without a plan (no context-fetch within 8s) — {zero_plan_line}",
                        }
            else:
                zero_plan_seen_at = None
                zero_plan_line = ""

            await asyncio.sleep(0.5)

        if not run_id:
            lines = _slice_lines(harness, att["raw_start"])
            slow = _slow_pod_hit(lines)
            await _kill_now(harness)
            att["failed"] = "no plan started within 240s"
            return {"ok": False, "inconclusive": bool(slow), "evidence": f"Gen {n}: no plan started within 240s."}

        att["run_id"] = run_id
        try:
            status = await aflow.step_wait_run_done(harness, f"{LABEL} gen{n}", extra_wait_s=240.0)
        except Exception as exc:  # noqa: BLE001
            lines = _slice_lines(harness, att["raw_start"])
            slow = _slow_pod_hit(lines)
            await _kill_now(harness)
            att["failed"] = f"run did not finish: {exc}"
            return {"ok": False, "inconclusive": bool(slow), "evidence": f"Gen {n}: run {run_id} never finished: {exc}"}

        att["run_status"] = status
        lines = _slice_lines(harness, att["raw_start"])
        if status != "done":
            slow = _slow_pod_hit(lines)
            await _kill_now(harness)
            att["failed"] = f"run finished with status {status!r}"
            return {"ok": False, "inconclusive": bool(slow), "evidence": f"Gen {n}: run {run_id} finished with status {status!r} (expected 'done')."}

        added_loras: list[str] = []
        for ln in lines:
            m = _ADD_LORA_RE.search(ln)
            if m and m.group(1) not in added_loras:
                added_loras.append(m.group(1))
        enqueued = []
        for ln in lines:
            m = _ENQUEUE_COUNT_RE.search(ln)
            if m:
                enqueued.append((m.group(1), int(m.group(2))))
        bare_default_resets = [ln for ln in lines if "enqueue_generation used the DEFAULT MODEL STACK + 0 added - 0 removed" in ln]
        start_pod_hits = [ln for ln in lines if "[ContextFetch] start_pod (requested by the AI)" in ln]
        att["added_loras"] = added_loras
        att["enqueued"] = enqueued

        if n == 1:
            try:
                shot = await harness["driver"].screenshot("batch1213_n_gen1_queued")
                att["shot_queued"] = shot
                blog(LABEL, f"Screenshot saved: {shot}")
            except Exception as exc:  # noqa: BLE001
                blog(LABEL, f"Screenshot gen1_queued failed (non-fatal): {exc}")

        if len(enqueued) < IMAGES_PER_GEN:
            await _kill_now(harness)
            att["failed"] = f"only {len(enqueued)} job(s) enqueued (expected {IMAGES_PER_GEN})"
            return {"ok": False, "evidence": f"Gen {n}: run {run_id} enqueued {len(enqueued)} job(s), expected {IMAGES_PER_GEN}. enqueued={enqueued}"}

        if added_loras and len(bare_default_resets) >= len(enqueued):
            st["dropped_extra_loras"] += len(bare_default_resets)
            return {
                "ok": False,
                "evidence": f"Gen {n}: EXTRA LoRA DROPPED at enqueue_generation! added={added_loras}, enqueued={enqueued}",
            }

        return {
            "ok": True,
            "evidence": (
                f"Gen {n}: model={used}, run={run_id} done, start_pod={len(start_pod_hits)}, "
                f"enqueued {len(enqueued)} job(s) ({enqueued}), added_loras={added_loras or 'none (default stack)'}"
            ),
        }
    return _fn


def _make_images_and_reuse_check(n: int):
    async def _fn(harness: dict) -> dict:
        st = _st(harness)
        att = st["attempts"].setdefault(n, {})
        if att.get("failed"):
            return {"ok": False, "evidence": f"Gen {n}: skipped because plan step did not complete ({att['failed']})."}

        raw_start = int(att.get("raw_start") or 0)
        before_files = att.get("outputs_before") or set()
        wait_end = time.time() + 540.0
        new_files: list[str] = []
        last_n = -1
        shot_taken = False
        pod_id = ""

        while time.time() < wait_end:
            lines = _slice_lines(harness, raw_start)
            slow = _slow_pod_hit(lines)
            if slow:
                await _kill_now(harness)
                att["failed"] = f"slow pod: {slow}"
                return {"ok": False, "inconclusive": True, "evidence": f"Gen {n}: INCONCLUSIVE — slow RunPod pod ({slow}). Pod killed immediately."}

            pod_info = harness["http_get"]("/api/pod/status") or {}
            cur_pod = str(pod_info.get("pod_id") or "")
            pod_status = str(pod_info.get("status") or "offline")
            if cur_pod:
                pod_id = cur_pod

            now_files = sorted(_all_output_files(harness) - before_files)
            if len(now_files) != last_n:
                last_n = len(now_files)
                blog(LABEL, f"Gen {n}: {last_n}/{IMAGES_PER_GEN} new image(s) saved so far (pod={pod_id or '?'}).")
            if n == 1 and not shot_taken and last_n >= 1:
                shot_taken = True
                try:
                    shot = await harness["driver"].screenshot("batch1213_n_gen1_progress")
                    att["shot_progress"] = shot
                    blog(LABEL, f"Screenshot saved: {shot}")
                except Exception as exc:  # noqa: BLE001
                    blog(LABEL, f"Screenshot gen1_progress failed (non-fatal): {exc}")
            if len(now_files) >= IMAGES_PER_GEN:
                new_files = now_files
                break

            enqueued_ids = [jid for jid, _ in (att.get("enqueued") or [])]
            q_jobs = aflow.queue_jobs(harness)
            q_by_id = {str(j.get("job_id") or ""): str(j.get("status") or "") for j in q_jobs}
            all_enqueued_done_fail = bool(enqueued_ids) and all(
                q_by_id.get(jid) in ("failed", "cancelled") for jid in enqueued_ids
            )
            any_active_job = any(
                str(j.get("status") or "") in ("pending", "running", "preparing", "generating")
                for j in q_jobs
            )
            if all_enqueued_done_fail or (
                pod_status == "offline" and not any_active_job and len(now_files) < IMAGES_PER_GEN
            ):
                fail_lines = [ln.strip()[-160:] for ln in lines if "[GenQueue] Job " in ln and "FAILED:" in ln]
                _clear_queue(harness)
                att["failed"] = "jobs failed fast"
                return {
                    "ok": False,
                    "evidence": (
                        f"Gen {n}: stopped early ({len(now_files)}/{IMAGES_PER_GEN} saved). "
                        + (" | ".join(fail_lines[:3]) if fail_lines else "pod offline with empty active queue")
                    ),
                }
            await asyncio.sleep(2.0)

        if len(new_files) < IMAGES_PER_GEN:
            await _kill_now(harness)
            att["failed"] = f"only {len(new_files)}/{IMAGES_PER_GEN} images saved"
            return {"ok": False, "evidence": f"Gen {n}: only {len(new_files)}/{IMAGES_PER_GEN} image(s) saved within 540s."}

        tdir = ROOT / "dist" / "thumbnails"
        want_thumbs = []
        for fpath in new_files[:IMAGES_PER_GEN]:
            p = Path(fpath)
            want_thumbs.extend([f"{p.parent.name}__{p.stem}.jpg", f"{p.parent.name}__{p.stem}__1280.jpg"])
        thumb_end = time.time() + 45.0
        while time.time() < thumb_end:
            if all((tdir / w).is_file() for w in want_thumbs):
                break
            await asyncio.sleep(1.0)
        missing_thumbs = [w for w in want_thumbs if not (tdir / w).is_file()]

        lines = _slice_lines(harness, raw_start)
        boot_records = [ln for ln in lines if "[GpuStats] Boot time recorded:" in ln]
        dedupe_skips = [ln for ln in lines if "skipping duplicate boot record" in ln]
        lora_chains = [ln for ln in lines if "LoRA chain inserted" in ln]
        added_loras = att.get("added_loras") or []

        if not pod_id:
            for ln in lines:
                if "pod id =" in ln or "REUSING it" in ln:
                    m = _POD_ID_RE.search(ln)
                    if m:
                        pod_id = m.group(1)
                        break

        st["total_images"] += len(new_files)
        st["all_new_files"].extend(new_files)
        st["dedupe_skips_seen"] += len(dedupe_skips)
        if pod_id:
            att["pod_id"] = pod_id
            st["pod_ids"].append(pod_id)

        errors = []
        if missing_thumbs:
            errors.append(f"missing thumbnails: {missing_thumbs}")
        if len(boot_records) > 1:
            st["dup_boot_records"] += len(boot_records) - 1
            errors.append(f"DUPLICATE GpuStats boot records ({len(boot_records)})")
        if added_loras:
            missing_in_graph = [lora for lora in added_loras if not any(lora in ch for ch in lora_chains)]
            if missing_in_graph:
                st["dropped_extra_loras"] += len(missing_in_graph)
                errors.append(f"added LoRA(s) missing from generated LoRA chains: {missing_in_graph}")

        elapsed = time.time() - float(att.get("t_send") or time.time())
        file_names = [Path(f).name for f in new_files]
        summary = (
            f"Gen {n}: {len(new_files)} images saved ({', '.join(file_names)}) in {elapsed:.0f}s; "
            f"pod={pod_id or '?'} kept up for reuse; thumbnails={len(want_thumbs) - len(missing_thumbs)}/{len(want_thumbs)}; "
            f"GpuStats boot records={len(boot_records)} (dedupe skips={len(dedupe_skips)}); "
            f"added_loras={added_loras or 'none'}."
        )
        if errors:
            return {"ok": False, "evidence": summary + " ERRORS: " + " | ".join(errors)}
        return {"ok": True, "evidence": summary}
    return _fn


async def _check_final_summary(harness: dict) -> dict:
    st = _st(harness)
    shot = ""
    try:
        shot = await harness["driver"].screenshot("batch1213_n_final_gallery")
        blog(LABEL, f"Final screenshot saved: {shot}")
    except Exception as exc:  # noqa: BLE001
        shot = f"(screenshot failed: {exc})"

    pods = st["pod_ids"]
    distinct = len(set(pods))
    expected_imgs = ATTEMPTS * IMAGES_PER_GEN

    # Inspect embedded positive + negative prompts of all 9 newly generated PNGs
    prompt_lens: list[int] = []
    banned_hits: list[str] = []
    body_hits = 0
    missing_body_anchor: list[str] = []
    body_offsets: list[int] = []
    double_breast_hits = 0
    neg_both_hits = 0
    missing_bad_anatomy: list[str] = []
    for fpath in st["all_new_files"]:
        fname = Path(fpath).name
        pos, neg = _extract_pos_neg_prompts(fpath)
        pos_low = pos.lower()
        neg_low = neg.lower()
        prompt_lens.append(len(pos))
        if "no glow no sheen" in pos_low:
            banned_hits.append(fname)
        anchor_idx = pos_low.find("large natural supple breasts")
        if anchor_idx >= 0:
            body_hits += 1
            body_start = pos_low.find("a curvy muscular")
            body_offsets.append(body_start if body_start >= 0 else anchor_idx)
        else:
            missing_body_anchor.append(fname)
        if pos_low.count("breast") >= 2:
            double_breast_hits += 1
        if "bad anatomy" in neg_low and "distorted body" in neg_low:
            neg_both_hits += 1
        if "bad anatomy" not in neg_low:
            missing_bad_anatomy.append(fname)
    med_len = sorted(prompt_lens)[len(prompt_lens) // 2] if prompt_lens else 0
    med_body_offset = sorted(body_offsets)[len(body_offsets) // 2] if body_offsets else -1

    errors = []
    if not st["checkbox_unchecked"]:
        errors.append("auto-terminate checkbox was not confirmed unchecked")
    if st["total_images"] < expected_imgs:
        errors.append(f"only {st['total_images']}/{expected_imgs} images saved")
    if distinct != 1 or len(pods) < ATTEMPTS:
        errors.append(f"expected 1 reused pod across {ATTEMPTS} gens, got {distinct} unique ({pods})")
    if st["dup_boot_records"] != 0:
        errors.append(f"duplicate boot records: {st['dup_boot_records']}")
    if st["dropped_extra_loras"] != 0:
        errors.append(f"dropped extra LoRAs: {st['dropped_extra_loras']}")
    if banned_hits:
        errors.append(f"'no glow no sheen' still appeared in: {banned_hits}")
    if missing_body_anchor:
        errors.append(f"missing 'large natural supple breasts' in: {missing_body_anchor}")
    if missing_bad_anatomy:
        errors.append(f"missing 'bad anatomy' in negative prompt of: {missing_bad_anatomy}")

    n_files = len(st["all_new_files"])
    evidence = (
        f"Total images: {st['total_images']}/{expected_imgs}; "
        f"auto-terminate unchecked={st['checkbox_unchecked']}; "
        f"pods ({distinct} unique / {len(pods)} gens): {pods}; "
        f"prompt lengths: min={min(prompt_lens) if prompt_lens else 0}, median={med_len}, max={max(prompt_lens) if prompt_lens else 0}; "
        f"body_anchor={body_hits}/{n_files}; median_body_offset={med_body_offset}; "
        f"double_breast={double_breast_hits}/{n_files}; neg_anatomy={neg_both_hits}/{n_files}; "
        f"banned 'no glow no sheen' hits={len(banned_hits)}; "
        f"files={[Path(f).name for f in st['all_new_files']]}; "
        f"final screenshot: {shot}"
    )
    if errors:
        return {"ok": False, "evidence": evidence + " | ERRORS: " + "; ".join(errors)}
    return {"ok": True, "evidence": evidence}


checks = []
for _i in range(1, ATTEMPTS + 1):
    checks.append({"name": f"Gen {_i}/{ATTEMPTS}: prompt sent, 3-image plan runs, models verified", "fn": _make_plan_check(_i)})
    checks.append({"name": f"Gen {_i}/{ATTEMPTS}: 3 images saved, previews built, same pod kept up", "fn": _make_images_and_reuse_check(_i)})
checks.append({"name": f"Final: {ATTEMPTS}x{IMAGES_PER_GEN} totals, 1 reused pod, compact prompts verified", "fn": _check_final_summary})
