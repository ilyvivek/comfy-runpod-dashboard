"""PARALLEL speed / reliability / cost race across compute providers.

Run (PAID - starts one real machine per provider, always terminates them):

  .\\venv\\Scripts\\python.exe scripts\\providers\\race.py --providers runpod_pod,runpod_serverless,modal,vast --images 5 --video 0 --budget 10

Options:
  --providers  comma list (default: every provider whose configured() says ready)
  --images N   images per lane (default 5), fixed prompt, seeds 1..N, 12 steps, 1440x1440
  --video 0|1  also run ONE short MiniMax H3 text-to-video job per lane (adds the video models,
               their download time is recorded separately)
  --budget USD hard cap for the whole race (default 10); lanes are stopped + terminated when
               projected spend would pass it, and are marked "budget stop"
  --out FILE   full JSON result (default scripts/providers/results/race-<timestamp>.json)
  --accept-timeout-min  how long a lane keeps retrying for capacity before giving up (default 20)
  --lane-max-min        hard wall-clock cap for one lane (default 70)

ISOLATION: every lane runs in its OWN python subprocess (`race.py --lane <key> ...`), so module
globals (registry choice, RunPodManager singletons, env) can never leak between lanes. The parent
only reads each lane's state file, applies the budget, prints the table and writes the JSON.
Nothing under backend/ is edited; dist/ is read-only (default_models.json, recipe_library.json).
The runpod_pod lane monkeypatches registry.get_selected INSIDE its own subprocess only.

$0-IDLE: every lane terminates in a `finally` and verifies the machine is gone; the parent adds an
emergency terminate for any lane that dies/hangs, then calls terminate_all() on each non-pod
provider that was used. (RunPod pods are never swept account-wide - only this run's pod ids.)
Secrets are never printed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RESULTS = Path(__file__).resolve().parent / "results"

# Source runs read the root .env; the live keys may be in dist\.env. Fill gaps (values never printed).
for _envp in (ROOT / ".env", ROOT / "dist" / ".env"):
    if _envp.exists():
        for _line in _envp.read_text(encoding="utf-8", errors="replace").splitlines():
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                _k = _k.strip()
                if _k and not os.environ.get(_k):
                    os.environ[_k] = _v.strip().strip('"').strip("'")

import httpx  # noqa: E402

ALL_PROVIDERS = ["runpod_pod", "runpod_serverless", "modal", "vast"]
PROMPT = "a woman standing in a sunlit kitchen, photo"
STEPS = 12
SIZE = 1440  # the app requires >= 2 MP and multiples of 16 for Krea 2 (1024x1024 is rejected)
VIDEO_PROMPT = "a woman standing in a sunlit kitchen, slowly turning her head, photo"
VIDEO_FRAMES = 5           # the app's own MiniMax grid minimum (frame_min=5)
VIDEO_W, VIDEO_H = 512, 288  # small canvas on the 32-pixel grid
# MiniMax H3 text-to-video set: the smallest files the app's own rule demands (checkpoint + text
# encoder + video VAE + audio VAE). URLs always come from dist/recipe_library.json.
VIDEO_MODEL_NAMES = [
    "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "minimax_h3_video_vae_fp16.safetensors",
    "minimax_h3_audio_vae_fp32.safetensors",
]
VHS_URL = "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite"
MIN_VRAM_GB = 24.0
DISK_GB = 60
LOADER_CLASSES = ("UNETLoader", "CLIPLoader", "VAELoader", "LoraLoader", "LoraLoaderModelOnly", "CheckpointLoaderSimple")


def ts() -> str:
    return time.strftime("%H:%M:%S")


# =============================================================================
# LANE (runs in its own subprocess)
# =============================================================================
# ---- fail-fast limits for THIS TEST TOOL only (never the app's own thresholds) ----
IMAGE_JOB_CAP_S = 240        # one image normally takes 25-95 s; over 4 min = stuck
VIDEO_JOB_CAP_S = 900        # one video job
UNREACHABLE_FAIL_S = 60      # the machine stops answering for this long in a row = gone
MACHINE_CHECK_EVERY_S = 30   # how often a long wait asks the provider "is the machine still there?"
SILENT_LANE_KILL_S = 300     # the parent kills a lane whose log and state stay unchanged this long
HEARTBEAT_EVERY_S = 60       # a waiting lane writes a line at least this often (feeds the watchdog)


class BudgetStop(Exception):
    pass


class LaneFailure(Exception):
    pass


class Lane:
    def __init__(self, key: str, args: argparse.Namespace) -> None:
        self.key = key
        self.args = args
        self.t0 = time.time()
        self.run_dir = Path(args.run_dir)
        self.out_dir = self.run_dir / key
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = Path(args.state_file)
        self.stop_file = Path(args.stop_file)
        self.state: dict = {
            "lane": key, "phase": "starting", "handle": "", "gpu": "", "cost_per_hr": 0.0,
            "billing_start_ts": 0.0, "timeline": {}, "images": [], "video": None,
            "capacity_events": [], "error": "", "status": "running",
            "left_running": None, "terminate_ok": None, "verify": "", "billed_seconds": 0.0,
            "est_cost": 0.0, "note": "", "pod_id": "",
        }
        self.res = None            # DeployResult-like: comfy_url/status_url/headers
        self.headers: dict = {}
        self.comfy_url = ""
        self.status_url = ""
        self.rm = None             # RunPodManager (runpod_pod lane + bootstrap generation)
        self.prov = None
        self.models: list[dict] = []
        self.terminated = False

    # ---- logging / state ----------------------------------------------------
    def log(self, msg: str) -> None:
        print(f"[{ts()} +{time.time() - self.t0:7.1f}s {self.key}] {msg}", flush=True)

    def save(self) -> None:
        try:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
            tmp.replace(self.state_file)
        except Exception as exc:
            print(f"[{ts()} {self.key}] could not write the state file: {exc}", flush=True)

    def mark(self, name: str) -> None:
        if name not in self.state["timeline"]:
            self.state["timeline"][name] = round(time.time() - self.t0, 1)
            self.log(f"MILESTONE {name} at {self.state['timeline'][name]} s")
        self.save()

    def phase(self, name: str) -> None:
        self.state["phase"] = name
        self.log(f"phase: {name}")
        self.save()

    def stopped(self) -> bool:
        return self.stop_file.exists()

    def check_stop(self) -> None:
        if self.stopped():
            raise BudgetStop("the race budget would be exceeded")
        if time.time() - self.t0 > self.args.lane_max_min * 60:
            raise LaneFailure(f"lane wall-clock cap of {self.args.lane_max_min} min reached")

    async def wait_until(self, name: str, probe, timeout_s: float, interval: float = 6.0) -> bool:
        t_start = time.time()
        end = t_start + timeout_s
        last = None
        last_beat = t_start
        last_check = t_start
        while time.time() < end:
            self.check_stop()
            now = time.time()
            if now - last_check >= MACHINE_CHECK_EVERY_S:
                last_check = now
                await self.fail_if_machine_gone(f"waiting for {name}")
            if now - last_beat >= HEARTBEAT_EVERY_S:
                last_beat = now
                self.log(f"still waiting for {name}: {int(now - t_start)} s so far (limit {int(timeout_s)} s)")
            try:
                ok = await probe()
            except Exception as exc:
                ok = False
                if str(exc) != last:
                    last = str(exc)
                    self.log(f"waiting for {name}: probe error (normal while booting): {type(exc).__name__}: {str(exc)[:160]}")
            if ok:
                return True
            await asyncio.sleep(interval)
        return False

    async def fail_if_machine_gone(self, during: str) -> None:
        """Ask the provider whether the machine still exists; raise LaneFailure at once if not."""
        handle = str(self.state.get("handle") or "")
        if not handle:
            return
        st = ""
        try:
            if self.key == "runpod_pod":
                from backend.runpod_manager import REST_URL
                from backend import config
                async with httpx.AsyncClient(timeout=20.0) as c:
                    r = await c.get(f"{REST_URL}/pods/{handle}", headers={"Authorization": f"Bearer {config.RUNPOD_API_KEY}"})
                if r.status_code == 404:
                    st = "gone"
                elif r.status_code == 200:
                    raw = str((r.json() or {}).get("desiredStatus") or (r.json() or {}).get("status") or "")
                    st = "gone" if raw in ("EXITED", "TERMINATED") else raw.lower()
            elif self.prov is not None:
                st = str(await asyncio.wait_for(self.prov.status(handle), timeout=20))
        except Exception as exc:
            self.log(f"machine check during {during}: could not ask the provider ({type(exc).__name__}: {str(exc)[:120]}) - not treated as gone")
            return
        if st in ("gone", "error"):
            raise LaneFailure(f"the machine {handle} is {st!r} (provider status) during {during} - failing fast")

    # ---- http helpers ---------------------------------------------------------
    async def http_get(self, url: str, timeout: float = 12.0) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout, headers=self.headers or None) as c:
            return await c.get(url)

    async def helper_up(self) -> bool:
        r = await self.http_get(self.status_url + "/progress.json")
        return r.status_code == 200

    async def comfy_up(self) -> bool:
        r = await self.http_get(self.comfy_url + "/system_stats")
        return r.status_code == 200

    async def visible_files(self) -> str:
        """Lower-cased text of every loader's schema (the files ComfyUI can see)."""
        parts = []
        for cls in LOADER_CLASSES:
            try:
                r = await self.http_get(f"{self.comfy_url}/object_info/{cls}", timeout=20.0)
                if r.status_code == 200:
                    parts.append(r.text.lower())
            except Exception:
                pass
        return " ".join(parts)

    async def models_visible(self, models: list[dict]) -> tuple[bool, list[str]]:
        text = await self.visible_files()
        missing = [m["filename"] for m in models if m["filename"].lower() not in text]
        return (not missing and bool(text)), missing

    async def helper_says_done(self) -> bool:
        try:
            r = await self.http_get(self.status_url + "/progress.json")
            st = str(r.json().get("stage") or "")
            return st == "Models downloaded"
        except Exception:
            return False

    async def request_live_downloads(self, models: list[dict]) -> None:
        async def one(m: dict) -> None:
            url = f"{self.status_url}/download?{urlencode({'type': m['type'], 'name': m['filename'], 'url': m['url']})}"
            try:
                r = await self.http_get(url, timeout=30.0)
                self.log(f"live download requested for {m['filename']}: HTTP {r.status_code} {r.text[:100]!r}")
            except Exception as exc:
                self.log(f"live download request for {m['filename']} failed: {type(exc).__name__}: {str(exc)[:160]}")
        await asyncio.gather(*(one(m) for m in models))

    # ---- model sets -------------------------------------------------------------
    def load_default_models(self) -> list[dict]:
        from backend.default_models import resolve
        models, notes = resolve()
        for n in notes:
            self.log(f"default stack note: {n}")
        bad = [m.get("filename") for m in models if not m.get("url")]
        if bad:
            raise LaneFailure(f"default stack models without a URL in dist/recipe_library.json: {bad} (never inventing URLs)")
        self.log(f"default image stack: {len(models)} model(s): " + ", ".join(f"{m['filename']} ({m['type']})" for m in models))
        return models

    def load_video_models(self) -> list[dict]:
        from backend.default_models import load_library
        lib = (load_library().get("models") or {})
        out = []
        for fn in VIDEO_MODEL_NAMES:
            e = lib.get(fn)
            if not isinstance(e, dict) or not e.get("url"):
                raise LaneFailure(f"video model {fn} has no URL in the app's library")
            out.append({"filename": fn, "type": e.get("type") or "checkpoints", "url": e["url"]})
        return out

    # ---- deploy -------------------------------------------------------------------
    def record_capacity(self, reason: str) -> None:
        ev = {"at_s": round(time.time() - self.t0, 1), "reason": reason[:400]}
        self.state["capacity_events"].append(ev)
        self.log(f"CAPACITY REJECTION after {ev['at_s']} s: {ev['reason']}")
        self.save()

    def accepted(self, handle: str, gpu: str, cost: float) -> None:
        self.state["handle"] = handle
        self.state["gpu"] = gpu
        self.state["cost_per_hr"] = float(cost or 0.0)
        self.state["billing_start_ts"] = time.time()
        self.log(f"machine accepted: handle={handle} gpu={gpu} ${float(cost or 0.0):.4f}/hr")
        self.mark("machine_accepted")

    async def deploy_pod(self) -> None:
        from backend.providers import registry
        registry.get_selected = lambda: "runpod_pod"   # this subprocess only
        from backend.runpod_manager import RunPodManager
        self.rm = RunPodManager()
        gpus = await self.rm.list_gpu_types()
        elig = [g for g in gpus if float(g.get("vram_gb") or 0) >= MIN_VRAM_GB]
        elig.sort(key=lambda g: min(g.get("community_price") or g.get("cost_per_hr") or 9e9,
                                    g.get("secure_price") or g.get("cost_per_hr") or 9e9))
        if not elig:
            raise LaneFailure("RunPod returned no GPU with >= 24 GB VRAM")
        first = elig[0]
        self.log(f"RunPod pod: {len(elig)} eligible GPU type(s); cheapest first = {first.get('label')}")
        self.mark("deploy_requested")
        end = time.time() + self.args.accept_timeout_min * 60
        attempt = 0
        while True:
            self.check_stop()
            attempt += 1
            try:
                st = await self.rm.create_pod(
                    gpu_id=str(first["id"]), gpu_label=str(first.get("label") or ""),
                    cost_per_hr=float(first.get("cost_per_hr") or 0.0), models=self.models,
                    custom_nodes=[], container_disk_gb=DISK_GB, gpu_candidates=elig[:15],
                    fallback_strategy="cheapest_fit", use_baked_image=False, min_vram_gb=MIN_VRAM_GB)
                break
            except Exception as exc:
                self.record_capacity(f"create_pod attempt {attempt}: {type(exc).__name__}: {exc}")
                if time.time() > end:
                    raise LaneFailure(f"no RunPod pod accepted within {self.args.accept_timeout_min} min")
                # the app may have left partial state behind - make sure nothing is billing
                try:
                    await self.rm.terminate_pod("race retry cleanup")
                except Exception:
                    pass
                await asyncio.sleep(30)
        pod_id = str(st.pod_id or "")
        self.state["pod_id"] = pod_id
        self.comfy_url = str(st.proxy_base_url or "").rstrip("/")
        self.status_url = self.rm.status_base()
        self.headers = {}
        self.accepted(pod_id, st.gpu_label or first.get("label") or "", st.cost_per_hr or first.get("cost_per_hr") or 0.0)
        try:
            rep = await self.rm.launch_order_report()
            self.state["launch_order"] = rep
        except Exception:
            pass

    async def deploy_provider(self) -> None:
        from backend.providers import registry
        from backend.providers.base import DeployRequest, ProviderUnavailable
        from backend.runpod_manager import RunPodManager
        from backend import config
        self.prov = registry.get_provider(self.key)
        if self.prov is None:
            raise LaneFailure(f"provider {self.key} could not be loaded")
        ok, why = self.prov.configured()
        if not ok:
            raise LaneFailure(f"provider {self.key} is not configured: {why}")
        self.rm = RunPodManager()
        custom_nodes = [VHS_URL]
        # Same bootstrap the app builds in create_pod (Modal skips the packs its image carries).
        _manifest = None
        if self.key == "modal":
            from backend.image_builder import BAKED_CUSTOM_NODES
            _manifest = {"models": [], "custom_nodes": list(BAKED_CUSTOM_NODES)}
        bootstrap = await self.rm.generate_bootstrap_script(self.models, custom_nodes, baked_manifest=_manifest, fast_boot=False)
        env = {}
        if config.HF_TOKEN:
            env["HF_TOKEN"] = config.HF_TOKEN
        if config.CIVITAI_API_KEY:
            env["CIVITAI_API_KEY"] = config.CIVITAI_API_KEY
        env["TORCH_VARIANT"] = "cu128"
        req = DeployRequest(bootstrap=bootstrap, models=list(self.models), custom_nodes=custom_nodes,
                            min_vram_gb=MIN_VRAM_GB, container_disk_gb=DISK_GB, env=env)
        self.log(f"deploy request: bootstrap {len(bootstrap)} bytes, {len(self.models)} model(s), {len(env)} env var(s) (values not shown)")
        self.mark("deploy_requested")
        end = time.time() + self.args.accept_timeout_min * 60
        attempt = 0
        while True:
            self.check_stop()
            attempt += 1
            try:
                left_s = max(60.0, end - time.time())
                dtask = asyncio.ensure_future(self.prov.deploy(req))
                t_dep = time.time()
                # heartbeat: the provider may wait minutes per offer without logging; the
                # parent's silent-lane watchdog must not mistake that for a hang (the
                # deploy is still capped by left_s)
                while True:
                    done, _ = await asyncio.wait({dtask}, timeout=60.0)
                    if done:
                        break
                    if time.time() - t_dep >= left_s:
                        dtask.cancel()
                        raise asyncio.TimeoutError()
                    self.check_stop()
                    self.log(f"deploy still in progress: {int(time.time() - t_dep)} s (cap {int(left_s)} s)")
                res = dtask.result()
                break
            except asyncio.TimeoutError:
                self.record_capacity(f"attempt {attempt}: deploy call still running after {int(left_s)} s - cancelled (fail fast)")
            except ProviderUnavailable as exc:
                self.record_capacity(f"attempt {attempt}: {exc}")
            except Exception as exc:
                self.record_capacity(f"attempt {attempt} ERROR {type(exc).__name__}: {exc}")
            # a failed deploy may have left something billing: sweep before retrying
            try:
                n = await asyncio.wait_for(self.prov.terminate_all("race retry cleanup"), timeout=60)
                self.log(f"cleanup after the failed deploy stopped {n} item(s)")
            except Exception as exc:
                self.log(f"cleanup after the failed deploy FAILED: {exc}")
            if time.time() > end:
                raise LaneFailure(f"no machine accepted within {self.args.accept_timeout_min} min")
            await asyncio.sleep(30)
        self.res = res
        self.comfy_url = str(res.comfy_url).rstrip("/")
        self.status_url = str(res.status_url).rstrip("/")
        self.headers = dict(res.headers or {})
        self.state["detail"] = {k: v for k, v in (res.detail or {}).items() if "token" not in k.lower() and "key" not in k.lower()}
        self.accepted(str(res.handle), res.gpu_label, res.cost_per_hr)
        self.boot_via_live = (self.key == "runpod_serverless" or (res.detail or {}).get("runs_bootstrap") is False)

    # ---- generation -----------------------------------------------------------------
    async def fetch_outputs(self, pid: str, dest_prefix: Path, cap_s: float = IMAGE_JOB_CAP_S) -> tuple[list[Path], str]:
        """Poll /history until done. Returns (saved files, error text).
        Fails fast: over cap_s = stuck job; no answer for UNREACHABLE_FAIL_S in a row = machine gone (LaneFailure)."""
        t_start = time.time()
        end = t_start + cap_s
        err = ""
        bad_since = None
        last_check = t_start
        while time.time() < end:
            self.check_stop()
            now = time.time()
            if now - last_check >= MACHINE_CHECK_EVERY_S:
                last_check = now
                await self.fail_if_machine_gone(f"job {pid}")
            try:
                r = await self.http_get(f"{self.comfy_url}/history/{pid}", timeout=15.0)
                if r.status_code != 200:
                    raise RuntimeError(f"/history HTTP {r.status_code}")
                bad_since = None
                if r.status_code == 200:
                    h = (r.json() or {}).get(pid) or {}
                    st = h.get("status") or {}
                    outs = h.get("outputs") or {}
                    files = []
                    for node in outs.values():
                        for k in ("images", "gifs", "videos"):
                            for it in (node.get(k) or []):
                                if isinstance(it, dict) and it.get("filename"):
                                    files.append(it)
                    if str(st.get("status_str") or "") == "error":
                        msgs = [m for m in (st.get("messages") or []) if isinstance(m, list) and m and m[0] == "execution_error"]
                        err = json.dumps(msgs[-1][1] if msgs else st)[:500]
                        return [], f"ComfyUI reported an error: {err}"
                    if files:
                        saved = []
                        for i, it in enumerate(files):
                            q = urlencode({"filename": it["filename"], "subfolder": it.get("subfolder", ""), "type": it.get("type", "output")})
                            vr = await self.http_get(f"{self.comfy_url}/view?{q}", timeout=180.0)
                            if vr.status_code != 200:
                                return saved, f"/view HTTP {vr.status_code} for {it['filename']}"
                            ext = Path(it["filename"]).suffix or ".png"
                            p = Path(f"{dest_prefix}{'' if i == 0 else '_' + str(i)}{ext}")
                            p.write_bytes(vr.content)
                            saved.append(p)
                        return saved, ""
            except (BudgetStop, LaneFailure):
                raise
            except Exception as exc:
                err = f"{type(exc).__name__}: {str(exc)[:200]}"
                if bad_since is None:
                    bad_since = time.time()
                    self.log(f"job {pid}: ComfyUI did not answer ({err}) - failing if this lasts {UNREACHABLE_FAIL_S} s")
                elif time.time() - bad_since >= UNREACHABLE_FAIL_S:
                    raise LaneFailure(f"ComfyUI unreachable for {int(time.time() - bad_since)} s in a row during job {pid} (last error: {err}) - failing fast")
            await asyncio.sleep(2.0)
        return [], f"STUCK: no result after {int(cap_s)} s (test cap) - last error: {err or 'none, job still queued/running'}"

    async def run_job(self, workflow: dict, dest_prefix: Path, cap_s: float = IMAGE_JOB_CAP_S) -> tuple[bool, float, str, list[Path]]:
        from backend.comfy_client import ComfyClient
        t = time.time()
        cc = ComfyClient(self.comfy_url, headers=dict(self.headers))   # explicit dict: never the app singleton's
        try:
            pid = await cc.submit_workflow(workflow)
            files, err = await self.fetch_outputs(pid, dest_prefix, cap_s)
            ok = bool(files) and not err
            return ok, round(time.time() - t, 1), err, files
        except (BudgetStop, LaneFailure):
            raise
        except Exception as exc:
            return False, round(time.time() - t, 1), f"{type(exc).__name__}: {str(exc)[:400]}", []
        finally:
            try:
                await cc.close()
            except Exception:
                pass
            if self.rm and self.key == "runpod_pod":
                self.rm.touch_activity()

    async def generate_images(self) -> None:
        from backend.recipe_library import build_workflow_from_models, DEFAULT_IMAGE_SETTINGS
        self.phase("generating images")
        for n in range(1, self.args.images + 1):
            self.check_stop()
            wf = build_workflow_from_models(
                models=self.models, prompt=PROMPT, negative_prompt="", steps=STEPS,
                cfg=DEFAULT_IMAGE_SETTINGS["cfg"], sampler=DEFAULT_IMAGE_SETTINGS["sampler"],
                scheduler=DEFAULT_IMAGE_SETTINGS["scheduler"], width=SIZE, height=SIZE, seed=n)
            self.log(f"image {n}/{self.args.images}: submitting (seed {n})")
            ok, secs, err, files = await self.run_job(wf, self.out_dir / f"img_{n}")
            rec = {"n": n, "ok": ok, "seconds": secs, "error": err, "file": str(files[0]) if files else ""}
            self.state["images"].append(rec)
            self.log(f"image {n}: {'OK' if ok else 'FAILED'} in {secs} s {err}")
            if ok and n == 1 or (ok and "first_image_done" not in self.state["timeline"]):
                self.mark("first_image_done")
            self.save()

    async def generate_video(self) -> None:
        from backend.recipe_library import build_workflow_from_models, DEFAULT_IMAGE_SETTINGS
        self.phase("video")
        vid = {"ok": False, "download_seconds": None, "seconds": None, "error": "", "file": ""}
        self.state["video"] = vid
        try:
            vmodels = self.load_video_models()
            t = time.time()
            await self.request_live_downloads(vmodels)
            async def ready() -> bool:
                ok, _m = await self.models_visible(vmodels)
                return ok
            if not await self.wait_until("the video models", ready, 3600, 10.0):
                vid["error"] = "the video models never became visible within 60 min"
                return
            vid["download_seconds"] = round(time.time() - t, 1)
            self.log(f"video models ready after {vid['download_seconds']} s")
            self.save()
            wf = build_workflow_from_models(
                models=vmodels, prompt=VIDEO_PROMPT, negative_prompt="", steps=DEFAULT_IMAGE_SETTINGS["steps"],
                cfg=DEFAULT_IMAGE_SETTINGS["cfg"], width=VIDEO_W, height=VIDEO_H, seed=1, frames=VIDEO_FRAMES)
            ok, secs, err, files = await self.run_job(wf, self.out_dir / "video_1", VIDEO_JOB_CAP_S)
            vid.update({"ok": ok, "seconds": secs, "error": err, "file": str(files[0]) if files else ""})
            self.log(f"video: {'OK' if ok else 'FAILED'} in {secs} s {err}")
        except (BudgetStop, LaneFailure):
            raise
        except Exception as exc:
            vid["error"] = f"{type(exc).__name__}: {str(exc)[:400]}"
            self.log(f"video FAILED: {vid['error']}")
        finally:
            self.save()

    # ---- terminate + verify ----------------------------------------------------------
    async def terminate_and_verify(self) -> None:
        handle = self.state.get("handle") or ""
        if not handle:
            # deploy may be half done: sweep so nothing can bill
            if self.prov is not None:
                try:
                    n = await asyncio.wait_for(self.prov.terminate_all("race: lane ended before acceptance"), timeout=60)
                    self.log(f"no handle recorded - provider sweep stopped {n} item(s)")
                except Exception as exc:
                    self.log(f"provider sweep failed: {exc}")
            self.state["left_running"] = False
            self.state["verify"] = "no machine was ever accepted"
            return
        self.phase("terminating")
        ok = False
        verify = ""
        left = True
        try:
            if self.key == "runpod_pod":
                from backend.runpod_manager import REST_URL
                from backend import config
                await asyncio.wait_for(self.rm.terminate_pod("race finished"), timeout=120)
                ok = True
                auth = {"Authorization": f"Bearer {config.RUNPOD_API_KEY}"}
                for i in range(8):
                    async with httpx.AsyncClient(timeout=30.0) as c:
                        r = await c.get(f"{REST_URL}/pods/{handle}", headers=auth)
                        lr = await c.get(f"{REST_URL}/pods", headers=auth)
                    status = ""
                    if r.status_code == 200:
                        status = str((r.json() or {}).get("status") or (r.json() or {}).get("desiredStatus") or "")
                    in_list = False
                    if lr.status_code == 200:
                        body = lr.json()
                        pods = body if isinstance(body, list) else (body.get("pods") or [])
                        in_list = any(str(p.get("id")) == handle and str(p.get("status") or p.get("desiredStatus") or "") not in ("EXITED", "TERMINATED") for p in pods if isinstance(p, dict))
                    verify = f"GET /pods/{handle} -> HTTP {r.status_code} status={status!r}; still in /pods list as live: {in_list}"
                    if (r.status_code == 404 or status in ("EXITED", "TERMINATED")) and not in_list:
                        left = False
                        break
                    await asyncio.sleep(5)
            else:
                ok = bool(await asyncio.wait_for(self.prov.terminate(handle, "race finished"), timeout=180))
                st = ""
                for i in range(8):
                    st = await asyncio.wait_for(self.prov.status(handle), timeout=60)
                    if st == "gone":
                        left = False
                        break
                    await asyncio.sleep(5)
                verify = f"{self.key}.status({handle}) = {st!r} (expected 'gone')"
        except Exception as exc:
            verify = f"terminate/verify raised {type(exc).__name__}: {exc}"
            # one more attempt through the safest path
            try:
                if self.key != "runpod_pod" and self.prov is not None:
                    await asyncio.wait_for(self.prov.terminate(handle, "race retry"), timeout=120)
            except Exception as exc2:
                verify += f"; retry also failed: {exc2}"
        self.terminated = True
        self.state["terminate_ok"] = ok
        self.state["left_running"] = left
        self.state["verify"] = verify
        bs = self.state.get("billing_start_ts") or 0.0
        if bs:
            self.state["billed_seconds"] = round(time.time() - bs, 1)
            self.state["est_cost"] = round(self.state["cost_per_hr"] * self.state["billed_seconds"] / 3600.0, 4)
        self.log(f"terminate ok={ok}; left_running={left}; {verify}; billed {self.state['billed_seconds']} s ~ ${self.state['est_cost']}")
        self.save()

    # ---- main ------------------------------------------------------------------------
    async def run(self) -> None:
        try:
            self.models = self.load_default_models()
            self.phase("deploying")
            if self.key == "runpod_pod":
                await self.deploy_pod()
                self.boot_via_live = False
            else:
                await self.deploy_provider()
            self.phase("waiting for the helper")
            if not await self.wait_until("the status helper", self.helper_up, 1800, 6.0):
                raise LaneFailure("the status helper (progress.json) never answered within 30 min")
            self.mark("helper_up")
            self.phase("waiting for ComfyUI")
            if not await self.wait_until("ComfyUI", self.comfy_up, 1800, 6.0):
                raise LaneFailure("ComfyUI /system_stats never answered within 30 min")
            self.mark("comfy_up")
            if self.boot_via_live:
                self.log("this provider starts from a pre-built image: requesting the live downloads now")
                await self.request_live_downloads(self.models)
            self.phase("waiting for the models")
            via = {"how": ""}

            async def ready() -> bool:
                ok, missing = await self.models_visible(self.models)
                if ok:
                    via["how"] = "object_info shows all files"
                    return True
                if await self.helper_says_done():
                    ok2, missing2 = await self.models_visible(self.models)
                    if ok2:
                        via["how"] = "helper 'Models downloaded' + object_info"
                        return True
                return False
            if not await self.wait_until("the models", ready, 3600, 8.0):
                ok, missing = await self.models_visible(self.models)
                raise LaneFailure(f"models not all visible after 60 min; missing: {missing}")
            self.state["models_ready_via"] = via["how"]
            self.mark("models_ready")
            await self.generate_images()
            if self.args.video:
                await self.generate_video()
            self.state["status"] = "done"
        except BudgetStop as exc:
            self.state["status"] = "budget stop"
            self.state["error"] = str(exc)
            self.log(f"BUDGET STOP: {exc}")
        except LaneFailure as exc:
            self.state["status"] = "failed"
            self.state["error"] = str(exc)
            self.log(f"LANE FAILED: {exc}")
        except Exception as exc:
            self.state["status"] = "failed"
            self.state["error"] = f"{type(exc).__name__}: {exc}"
            self.log("LANE CRASHED:\n" + traceback.format_exc())
        finally:
            try:
                await self.terminate_and_verify()
            except Exception as exc:
                self.log(f"terminate_and_verify itself failed: {exc}")
                self.state["left_running"] = True
                self.state["verify"] = f"terminate_and_verify crashed: {exc}"
            self.state["phase"] = "finished"
            self.save()


def lane_main(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    for noisy in ("httpx", "httpcore", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    lane = Lane(args.lane, args)
    asyncio.run(lane.run())
    return 0


# =============================================================================
# PARENT
# =============================================================================
class Parent:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.run_dir = RESULTS / f"run-{stamp}"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.out = Path(args.out) if args.out else RESULTS / f"race-{stamp}.json"
        self.logf = open(self.run_dir / "race.log", "a", encoding="utf-8")
        self.t0 = time.time()
        self.budget_hit = False

    def log(self, msg: str) -> None:
        line = f"[{ts()} +{time.time() - self.t0:7.1f}s race] {msg}"
        print(line, flush=True)
        self.logf.write(line + "\n")
        self.logf.flush()

    def pick_providers(self) -> list[str]:
        from backend.providers import registry
        wanted = [p.strip() for p in (self.args.providers or "").split(",") if p.strip()] or list(ALL_PROVIDERS)
        out = []
        for k in wanted:
            if k not in ALL_PROVIDERS:
                self.log(f"unknown provider '{k}' skipped (choose from {ALL_PROVIDERS})")
                continue
            ok, why = registry._configured(k)
            if ok:
                out.append(k)
            else:
                self.log(f"{k}: NOT configured ({why}) - left out of the race")
        return out

    @staticmethod
    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    @staticmethod
    def fsize(p: Path) -> int:
        # open + seek reads the live size through a handle (the directory entry that
        # stat() reads can lag while another process holds the file open on Windows)
        try:
            with open(p, "rb") as fh:
                fh.seek(0, 2)
                return fh.tell()
        except OSError:
            return -1

    def read_state(self, key: str) -> dict:
        try:
            return json.loads((self.run_dir / f"{key}.state.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def spend(self, st: dict, now: float) -> tuple[float, float]:
        """(spent so far, $/hr still burning)."""
        cph = float(st.get("cost_per_hr") or 0.0)
        bs = float(st.get("billing_start_ts") or 0.0)
        if st.get("phase") == "finished":
            return float(st.get("est_cost") or 0.0), 0.0
        if not bs:
            return 0.0, 0.0
        return cph * (now - bs) / 3600.0, cph

    async def emergency_terminate(self, key: str, st: dict) -> None:
        handle = st.get("handle") or ""
        if not handle:
            return
        self.log(f"EMERGENCY terminate of {key} handle {handle}")
        try:
            if key == "runpod_pod":
                from backend.runpod_manager import REST_URL
                from backend import config
                async with httpx.AsyncClient(timeout=30.0) as c:
                    r = await c.delete(f"{REST_URL}/pods/{handle}", headers={"Authorization": f"Bearer {config.RUNPOD_API_KEY}"})
                self.log(f"DELETE pod {handle}: HTTP {r.status_code}")
            else:
                from backend.providers import registry
                prov = registry.get_provider(key)
                if prov is not None:
                    self.log(f"{key} terminate({handle}) -> {await asyncio.wait_for(prov.terminate(handle, 'race emergency'), timeout=120)}")
        except Exception as exc:
            self.log(f"EMERGENCY terminate of {key} FAILED: {exc} - CHECK THE PROVIDER CONSOLE")

    async def run(self) -> int:
        keys = self.pick_providers()
        if not keys:
            self.log("no provider is configured - nothing to race")
            return 2
        self.log(f"RACE START: lanes={keys}, images={self.args.images}, video={self.args.video}, budget=${self.args.budget:.2f}, run folder {self.run_dir}")
        procs: dict[str, asyncio.subprocess.Process] = {}
        logs = {}
        for k in keys:
            cmd = [sys.executable, "-u", str(Path(__file__).resolve()), "--lane", k, "--run-dir", str(self.run_dir),
                   "--state-file", str(self.run_dir / f"{k}.state.json"), "--stop-file", str(self.run_dir / f"{k}.stop"),
                   "--images", str(self.args.images), "--video", str(self.args.video),
                   "--accept-timeout-min", str(self.args.accept_timeout_min), "--lane-max-min", str(self.args.lane_max_min)]
            logs[k] = open(self.run_dir / f"lane-{k}.log", "w", encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            procs[k] = await asyncio.create_subprocess_exec(*cmd, cwd=str(ROOT), env=env, stdout=logs[k], stderr=asyncio.subprocess.STDOUT)
            self.log(f"lane {k} started (pid {procs[k].pid}); its log: lane-{k}.log")
        last_phase: dict[str, str] = {}
        last_progress: dict[str, float] = {k: time.time() for k in keys}
        last_sig: dict[str, tuple] = {}
        killed: set = set()
        hard_end = time.time() + (self.args.lane_max_min + 15) * 60
        try:
            while any(p.returncode is None for p in procs.values()):
                await asyncio.sleep(5)
                now = time.time()
                total = 0.0
                burn = 0.0
                for k in keys:
                    st = self.read_state(k)
                    if not st:
                        continue
                    ph = f"{st.get('phase')} / {st.get('status')}"
                    if last_phase.get(k) != ph:
                        last_phase[k] = ph
                        self.log(f"{k}: {ph}; gpu={st.get('gpu') or '-'}; images done {len([i for i in st.get('images', []) if i.get('ok')])}/{self.args.images}")
                    # log SIZE, not mtime: Windows does not refresh the mtime of a file another
                    # process holds open for writing, so mtime alone looked frozen
                    sig = (self.mtime(self.run_dir / f"{k}.state.json"), self.fsize(self.run_dir / f"lane-{k}.log"))
                    if last_sig.get(k) != sig:
                        last_sig[k] = sig
                        last_progress[k] = now
                    elif k not in killed and procs[k].returncode is None and now - last_progress[k] > SILENT_LANE_KILL_S:
                        killed.add(k)
                        self.log(f"SILENT LANE: {k} wrote nothing for {int(now - last_progress[k])} s (phase {ph}) - killing it and terminating its machine NOW")
                        try:
                            procs[k].kill()
                        except Exception:
                            pass
                        if st.get("handle"):
                            await self.emergency_terminate(k, st)
                    s, b = self.spend(st, now)
                    total += s
                    burn += b
                projected = total + burn * 120.0 / 3600.0
                if not self.budget_hit and projected > self.args.budget:
                    self.budget_hit = True
                    self.log(f"BUDGET STOP: spent ${total:.2f}, burning ${burn:.2f}/hr, projected ${projected:.2f} > budget ${self.args.budget:.2f} - stopping every lane")
                    for k in keys:
                        (self.run_dir / f"{k}.stop").write_text("budget", encoding="utf-8")
                if now > hard_end:
                    self.log("HARD TIME CAP passed - killing the remaining lane processes")
                    for k, p in procs.items():
                        if p.returncode is None:
                            p.kill()
                    break
                # a stopped lane that is slow to finish: allow 5 min for its own terminate, then kill
                if self.budget_hit and now - self.t0 > 0:
                    pass
        finally:
            for k, p in procs.items():
                if p.returncode is None:
                    try:
                        p.kill()
                    except Exception:
                        pass
                await p.wait()
                logs[k].close()
        # safety net: lanes that did not finish cleanly get an emergency terminate
        results = {}
        for k in keys:
            st = self.read_state(k)
            if not st:
                st = {"lane": k, "status": "failed", "error": "the lane process produced no state file", "left_running": None}
            if st.get("phase") != "finished" or st.get("left_running") is not False:
                if st.get("handle"):
                    await self.emergency_terminate(k, st)
                    st["note"] = (st.get("note", "") + " emergency terminate was needed;").strip()
            results[k] = st
        # terminate_all on each non-pod provider that was part of the race
        sweep = {}
        from backend.providers import registry
        for k in keys:
            if k == "runpod_pod":
                continue
            prov = registry.get_provider(k)
            if prov is None:
                continue
            try:
                sweep[k] = await asyncio.wait_for(prov.terminate_all("race final sweep"), timeout=120)
            except Exception as exc:
                sweep[k] = f"error: {exc}"
            self.log(f"final terminate_all on {k}: {sweep[k]}")
        report = self.build_report(keys, results, sweep)
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        self.print_table(report)
        self.log(f"full JSON written to {self.out}")
        any_left = any(r.get("left_running") is not False for r in results.values())
        if any_left:
            self.log("WARNING: at least one lane could not PROVE its machine is gone - check the provider consoles NOW.")
        return 1 if any_left else 0

    def build_report(self, keys: list[str], results: dict, sweep: dict) -> dict:
        rows = []
        for k in keys:
            r = results[k]
            imgs = r.get("images") or []
            oks = [i for i in imgs if i.get("ok")]
            extra = [i["seconds"] for i in oks[1:]]
            tl = r.get("timeline") or {}
            rows.append({
                "provider": k, "status": r.get("status"), "gpu": r.get("gpu"), "usd_per_hr": r.get("cost_per_hr"),
                "accepted_s": tl.get("machine_accepted"), "first_image_s": tl.get("first_image_done"),
                "avg_extra_image_s": round(sum(extra) / len(extra), 1) if extra else None,
                "images_ok": len(oks), "images_failed": len(imgs) - len(oks),
                "est_cost_usd": r.get("est_cost"), "left_running": r.get("left_running"),
            })
        return {"started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)), "args": vars(self.args),
                "budget_hit": self.budget_hit, "summary": rows, "lanes": results, "final_terminate_all": sweep,
                "run_folder": str(self.run_dir), "prompt": PROMPT, "steps": STEPS, "size": SIZE}

    def print_table(self, report: dict) -> None:
        def f(v, suffix="", nd=1):
            return "-" if v in (None, "") else (f"{v:.{nd}f}{suffix}" if isinstance(v, (int, float)) else f"{v}{suffix}")
        hdr = ["provider", "GPU", "$/hr", "time to first image", "avg s per extra image", "failures", "est. cost", "left running"]
        rows = [hdr]
        for r in report["summary"]:
            left = {False: "NO (verified gone)", True: "YES - CHECK CONSOLE", None: "UNKNOWN - CHECK CONSOLE"}[r["left_running"]]
            fails = f"{r['images_failed']}" + (f" ({r['status']})" if r["status"] not in ("done",) else "")
            rows.append([r["provider"], str(r["gpu"] or "-")[:34], f(r["usd_per_hr"], "", 2), f(r["first_image_s"], " s"),
                         f(r["avg_extra_image_s"], " s"), fails, "$" + f(r["est_cost_usd"], "", 3), left])
        widths = [max(len(str(row[i])) for row in rows) for i in range(len(hdr))]
        lines = ["", "RACE RESULT (times are seconds from the start of that lane):"]
        for i, row in enumerate(rows):
            lines.append(" | ".join(str(c).ljust(widths[j]) for j, c in enumerate(row)))
            if i == 0:
                lines.append("-+-".join("-" * w for w in widths))
        for k, r in report["lanes"].items():
            if r.get("error"):
                lines.append(f"  {k}: {r.get('status')} - {r['error']}")
            for ev in r.get("capacity_events") or []:
                lines.append(f"  {k}: capacity rejection at {ev['at_s']} s: {ev['reason'][:200]}")
            v = r.get("video")
            if v:
                lines.append(f"  {k}: video {'OK' if v.get('ok') else 'FAILED'} - model download {v.get('download_seconds')} s, render {v.get('seconds')} s {v.get('error') or ''}")
        for ln in lines:
            self.log(ln) if ln else print("", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Parallel provider race (PAID).")
    ap.add_argument("--providers", default="")
    ap.add_argument("--images", type=int, default=5)
    ap.add_argument("--video", type=int, default=0)
    ap.add_argument("--budget", type=float, default=10.0)
    ap.add_argument("--out", default="")
    ap.add_argument("--accept-timeout-min", type=float, default=20.0)
    ap.add_argument("--lane-max-min", type=float, default=70.0)
    # internal (lane subprocess)
    ap.add_argument("--lane", default="")
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--state-file", default="")
    ap.add_argument("--stop-file", default="")
    args = ap.parse_args()
    if args.lane:
        return lane_main(args)
    return asyncio.run(Parent(args).run())


if __name__ == "__main__":
    sys.exit(main())
