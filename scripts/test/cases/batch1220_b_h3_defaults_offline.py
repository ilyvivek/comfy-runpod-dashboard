"""CASES: batch1220_b_h3_defaults_offline

OFFLINE ($0, no app, no pod). Real backend code with the data folder redirected to a TEMP folder (dist\\ is not touched):
  E  video boot limit: migration adds 180 s (user decision 2026-12-20, same as images), getters/setters, bounds, image limit untouched, watchdog picks by _boot_is_video
  D  _describe_submit_error: empty-message exception and an HTTP error body give a non-empty reason
  D  video timing normalisation math, legacy samples moved once, averages
  A  recipe default 2048x1152 and the instruction texts carry the new rules

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_b_h3_defaults_offline
"""
from __future__ import annotations

import ast
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_b_h3_defaults_offline"
needs_app = False


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


def _redirect(tmp: Path):
    import backend.data_paths as dp
    orig = dp.data_file
    dp.data_file = lambda fn: tmp / fn  # type: ignore[assignment]
    return lambda: setattr(dp, "data_file", orig)


async def check_video_boot_limit(harness: dict) -> dict:
    import backend.gpu_preferences as gp
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        undo = _redirect(tmp)
        try:
            # an OLD prefs file without the video key
            (tmp / "gpu_preferences.json").write_text(json.dumps({"blacklist": {}, "boot_failure_threshold_s": 150.0}), encoding="utf-8")
            d = gp.load()
            mig = d.get("boot_failure_threshold_video_s")
            on_disk = json.loads((tmp / "gpu_preferences.json").read_text(encoding="utf-8")).get("boot_failure_threshold_video_s")
            if mig != 180.0 or on_disk != 180.0:
                return {"ok": False, "evidence": f"migration: expected 180.0 in memory and on disk, found {mig} / {on_disk}"}
            if gp.boot_failure_threshold_s() != 150.0:
                return {"ok": False, "evidence": f"image limit changed by the migration: found {gp.boot_failure_threshold_s()}, expected 150.0"}
            if gp.boot_failure_threshold_video_s() != 180.0:
                return {"ok": False, "evidence": "getter did not return 180"}
            r = gp.set_boot_failure_threshold_video_s(420)
            if not r.get("ok") or gp.boot_failure_threshold_video_s() != 420.0 or gp.boot_failure_threshold_s() != 150.0:
                return {"ok": False, "evidence": f"set 420 failed or touched the image limit: {r}, vid={gp.boot_failure_threshold_video_s()}, img={gp.boot_failure_threshold_s()}"}
            bad = [gp.set_boot_failure_threshold_video_s(v) for v in (30, 99999, "abc")]
            if any(b.get("ok") for b in bad) or gp.boot_failure_threshold_video_s() != 420.0:
                return {"ok": False, "evidence": f"out-of-range / non-number accepted: {bad}"}
            gp.set_boot_failure_threshold_s(200)
            if gp.boot_failure_threshold_video_s() != 420.0:
                return {"ok": False, "evidence": "setting the image limit changed the video limit"}
            fresh = tempfile.TemporaryDirectory()
            undo2 = _redirect(Path(fresh.name))
            try:
                fd = gp.boot_failure_threshold_video_s()
            finally:
                undo2(); _redirect(tmp); fresh.cleanup()
            if fd != 180.0:
                return {"ok": False, "evidence": f"fresh store default expected 180, found {fd}"}
        finally:
            undo()
    # the watchdog picks the limit by _boot_is_video
    src = (ROOT / "backend" / "runpod_manager.py").read_text(encoding="utf-8")
    need = ['if getattr(self, "_boot_is_video", False):', "_fail_threshold_s = _thr_vid_s()", '_thr_kind = "video"', "_fail_threshold_s = _thr_s()", '_thr_kind = "image"',
            "self._boot_is_video = bool(_is_video_launch)"]
    miss = [n for n in need if n not in src]
    if miss:
        return {"ok": False, "evidence": f"runpod_manager selection code missing: {miss}"}
    return {"ok": True, "evidence": "old file -> video 180 s added (image 150 s kept); set 420 ok; 30/99999/'abc' refused; image and video independent; fresh default 180; watchdog selects by _boot_is_video (video->video limit, else image limit)"}


async def check_describe_submit_error(harness: dict) -> dict:
    src = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_describe_submit_error")
    ns: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "main.py", "exec"), ns)
    f = ns["_describe_submit_error"]

    class _Resp:
        status_code = 400
        text = '{"error": "prompt_outputs_failed_validation", "detail": "Value not in list: ckpt_name"}'

    class _HttpErr(Exception):
        def __init__(self) -> None:
            super().__init__("")
            self.response = _Resp()

    class ReadTimeout(Exception):
        pass

    a = f(ReadTimeout())
    b = f(_HttpErr())
    c = f(RuntimeError("Value not in list"))
    problems = []
    if not a.strip() or "ReadTimeout" not in a or "did not answer" not in a:
        problems.append(f"empty-message exception: {a!r}")
    if "HTTP 400" not in b or "prompt_outputs_failed_validation" not in b:
        problems.append(f"HTTP error body: {b!r}")
    if c != "Value not in list":
        problems.append(f"normal message changed: {c!r}")
    if problems:
        return {"ok": False, "evidence": "; ".join(problems)}
    return {"ok": True, "evidence": f"empty exc -> {a[:90]!r}...; HTTP error -> {b[:100]!r}...; normal text unchanged"}


async def check_video_timing_normalisation(harness: dict) -> dict:
    import backend.gpu_stats as gs
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        undo = _redirect(tmp)
        try:
            gid, cloud = "NVIDIA TEST GPU", "COMMUNITY"
            # pre-existing OLD samples (no video_norm_v2 flag)
            key = gs._key(gid, cloud)
            data = gs.load()
            p = gs._pair(data, key)
            p["video_first_samples"] = [111.0, 222.0]
            p["video_extra_samples"] = [333.0]
            gs.save(data)
            # 2K, 8 steps, 81 frames: factor = 1 * (2048*1152 / 1344*768) * 1 = 2.2857
            gs.record_generation_timing(gid, cloud, 457.14, media="video", is_first=True, steps=8, width=2048, height=1152, frames=81)
            # 1344x768, 4 steps, 81 frames: factor 0.5 -> 100 s raw = 200 s normalised
            gs.record_generation_timing(gid, cloud, 100.0, media="video", is_first=True, steps=4, width=1344, height=768, frames=81)
            # 73 frames extra, 1344x768, 8 steps
            gs.record_generation_timing(gid, cloud, 90.0, media="video", is_first=False, steps=8, width=1344, height=768, frames=73)
            gs.record_generation_timing(gid, cloud, 90.0, media="video", is_first=False, steps=8, width=1344, height=768, frames=73)
            p = gs._pair(gs.load(), key)
            first = p.get("video_first_samples")
            extra = p.get("video_extra_samples")
            leg = p.get("video_legacy_samples")
            problems = []
            exp_first = [round(457.14 / (2048 * 1152 / (1344 * 768)), 2), 200.0]
            if first != exp_first:
                problems.append(f"first samples expected {exp_first}, found {first}")
            f73 = 73 / 81
            exp_extra = [round(90.0 / f73, 2)] * 2
            if extra != exp_extra:
                problems.append(f"extra samples expected {exp_extra}, found {extra}")
            if leg != {"first": [111.0, 222.0], "extra": [333.0]}:
                problems.append(f"legacy samples expected moved once, found {leg}")
            if not p.get("video_norm_v2"):
                problems.append("flag video_norm_v2 missing")
            avg = sum(first) / len(first) if first else 0
            if first and abs(avg - (exp_first[0] + 200.0) / 2) > 0.01:
                problems.append(f"average mismatch {avg}")
            if problems:
                return {"ok": False, "evidence": "; ".join(problems)}
            return {"ok": True, "evidence": f"first={first} (2K/8 and 768p/4 steps both ~200 s standard), extra={extra}, old samples moved once to video_legacy_samples, video_norm_v2=True, avg first {avg:.1f} s"}
        finally:
            undo()


async def check_h3_defaults_texts(harness: dict) -> dict:
    from backend import recipe_library as rl
    d = rl._VIDEO_FAMILY_DEFAULTS["minimax"]
    problems = []
    if (d.get("width"), d.get("height")) != (2048, 1152):
        problems.append(f"recipe default expected 2048x1152, found {d.get('width')}x{d.get('height')}")
    cf = (ROOT / "backend" / "context_fetchers.py").read_text(encoding="utf-8")
    ak = (ROOT / "backend" / "assistant_knowledge.md").read_text(encoding="utf-8")
    t0 = (ROOT / "backend" / "tier0_creative_process.md").read_text(encoding="utf-8")
    import re
    def norm(s: str) -> str:
        return re.sub(r"[\s\"]+", " ", s)
    for label, text in (("context_fetchers", cf), ("assistant_knowledge", ak), ("tier0_creative_process", t0)):
        n = norm(text)
        for must in ("2048x1152", "4-step turbo"):
            if must not in n:
                problems.append(f"{label}: missing {must}")
    ncf, nak = norm(cf), norm(ak)
    for label, n in (("context_fetchers", ncf), ("assistant_knowledge", nak)):
        for must in ("1344x768", "NEVER use the 8-step turbo LoRA", "framing", "minimax_h3_fl2va_pruned_fp8_scaled"):
            if must not in n:
                problems.append(f"{label}: missing {must!r}")
    n0 = norm(t0)
    if "DRAFT" not in n0 and "draft" not in n0:
        problems.append("tier0: no draft rule")
    for label, n in (("context_fetchers", ncf), ("assistant_knowledge", nak), ("tier0", n0)):
        if re.search(r"864x480[^.]{0,60}(draft)", n, re.I) and "3.5/10" not in n:
            problems.append(f"{label}: still suggests 864x480 as a draft")
    # the only 8-step turbo mention must be a prohibition
    for label, n in (("context_fetchers", ncf), ("assistant_knowledge", nak), ("tier0", n0)):
        for m in re.finditer(r"turbo_8step|8-step turbo", n):
            ctx = n[max(0, m.start() - 80): m.end() + 60].lower()
            if not any(w in ctx for w in ("never", "no faster", "worse", "not ", "/10")):
                problems.append(f"{label}: 8-step turbo mentioned without a prohibition: ...{ctx}...")
    if problems:
        return {"ok": False, "evidence": "; ".join(problems)[:700]}
    return {"ok": True, "evidence": "recipe default 2048x1152; all three instruction texts: 2K 8 steps fp8 default, 1344x768 4-step turbo draft + framing-check warning, 8-step turbo only as a prohibition, no 864x480 draft"}


checks = [
    {"name": "E video boot limit migration, setters, selection", "fn": check_video_boot_limit},
    {"name": "D _describe_submit_error non-empty", "fn": check_describe_submit_error},
    {"name": "D video timing normalisation and legacy move", "fn": check_video_timing_normalisation},
    {"name": "A H3 defaults in recipe and instruction texts", "fn": check_h3_defaults_texts},
]
