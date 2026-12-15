"""Modal side of the "Where to generate -> Modal" provider (app name: crd-comfy).

Deploy / update:  .\\venv\\Scripts\\python.exe -m modal deploy modal_app/comfy_session.py

What it gives the dashboard (which uses plain HTTPS only, no Modal SDK):
  * a session function that boots ONE ComfyUI machine on a GPU, opens two public
    TLS tunnels (8188 = ComfyUI, 8189 = pod_status_helper) and runs the same
    bootstrap script the RunPod pods run;
  * a persistent Volume "crd-models" mounted at /vol/models (symlinked to /ComfyUI/models), so a model is
    downloaded ONCE ever and every later session already has it;
  * four control endpoints (start / status / stop / stop_all) guarded by the
    shared secret header X-CRD-Secret (Modal Secret "crd-control").

Cost safety: the session ends when ComfyUI/bootstrap exits or when the app calls
stop / stop_all. The 24 h timeout is Modal's own maximum (a last-resort backstop
only); the app's own terminate paths are what normally stop a session.
"""
from __future__ import annotations

import hmac
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import modal

try:  # only the control-endpoint image has fastapi; the GPU image does not need it
    from fastapi import Request
except ImportError:  # pragma: no cover
    Request = object  # type: ignore

APP_NAME = "crd-comfy"
VOLUME_NAME = "crd-models"
DICT_NAME = "crd-sessions"
SECRET_NAME = "crd-control"

# Same generation as the RunPod pods (backend/runpod_manager.py BASE_IMAGE).
BASE_IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"

# Custom-node packs baked into the image (mirror of backend/image_builder.py
# BAKED_CUSTOM_NODES; ComfyUI-VideoHelperSuite is in that list already).
BAKED_CUSTOM_NODES = [
    "https://github.com/rgthree/rgthree-comfy",
    "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite",
    "https://github.com/ltdrdata/ComfyUI-Manager",
    "https://github.com/ltdrdata/ComfyUI-Impact-Pack",
    "https://github.com/Suzie1/ComfyUI_Comfyroll_CustomNodes",
    "https://github.com/WASasquatch/was-node-suite-comfyui",
    "https://github.com/ssitu/ComfyUI_UltimateSDUpscale",
    "https://github.com/cubiq/ComfyUI_essentials",
    "https://github.com/Kosinkadink/ComfyUI-Advanced-ControlNet",
    "https://github.com/Kosinkadink/ComfyUI-AnimateDiff-Evolved",
    "https://github.com/jamesWalker55/comfyui-various",
]

# Modal cannot mount a volume on a non-empty path, so the volume is mounted here and
# /ComfyUI/models is a symlink to it (baked into the image below).
VOLUME_MOUNT = "/vol/models"

GPUS_SMALL = ["L4", "A10", "L40S", "A100-40GB"]      # needs <= 24 GB
GPUS_LARGE = ["L40S", "A100-80GB", "H100"]           # needs more than 24 GB
MAX_TIMEOUT_S = 24 * 60 * 60                          # Modal's maximum function timeout

CPU_CORES = 4.0
MEMORY_MIB = 24576
# Modal verified pricing (2026-12-15): CPU $0.0000131/core-s, RAM $0.00000222/GiB-s
CPU_RAM_OVERHEAD_HR = round(CPU_CORES * 0.0000131 * 3600 + (MEMORY_MIB / 1024.0) * 0.00000222 * 3600, 4)

MODAL_GPU_PRICES_HR = {
    "T4": 0.54,
    "L4": 0.74,
    "A10": 0.99,
    "L40S": 1.99,
    "A100-40GB": 2.19,
    "A100-80GB": 2.69,
    "H100": 4.29,
    "H200": 4.99,
}
BLACKWELL_EXCLUDED = ("B200", "B300", "RTX PRO 6000")

_REPO = Path(__file__).resolve().parent.parent

_node_cmds = []
for _url in BAKED_CUSTOM_NODES:
    _name = _url.rstrip("/").rsplit("/", 1)[-1]
    _node_cmds.append(
        f"git clone --depth 1 {_url} /ComfyUI/custom_nodes/{_name} && "
        f"(if [ -f /ComfyUI/custom_nodes/{_name}/requirements.txt ]; then "
        f"pip install -q -r /ComfyUI/custom_nodes/{_name}/requirements.txt; fi || true)"
    )

comfy_image = (
    modal.Image.from_registry(BASE_IMAGE)
    .entrypoint([])
    .apt_install("aria2", "git", "curl", "ca-certificates", "unzip")
    .run_commands(
        "git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /ComfyUI",
        "pip install -q -r /ComfyUI/requirements.txt",
        # Markers the bootstrap checks so it skips the ComfyUI fetch + pip floor.
        "touch /ComfyUI/requirements.txt.installed",
        "mkdir -p /workspace /vol/models && ln -sfn /ComfyUI /workspace/ComfyUI",
        "rm -rf /ComfyUI/models && ln -sfn /vol/models /ComfyUI/models",
    )
    .run_commands(*_node_cmds)
    .add_local_file(str(_REPO / "backend" / "pod_status_helper.py"), "/opt/pod_status_helper.py")
)

control_image = modal.Image.debian_slim().pip_install("fastapi[standard]")

app = modal.App(APP_NAME)
models_volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
sessions = modal.Dict.from_name(DICT_NAME, create_if_missing=True)
control_secret = modal.Secret.from_name(SECRET_NAME)


def _gpu_info() -> dict:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip().splitlines()[0]
        name, mem = [x.strip() for x in out.split(",")]
        return {"gpu_name": name, "vram_mb": int(float(mem))}
    except Exception as exc:  # pragma: no cover
        return {"gpu_name": f"unknown ({exc})", "vram_mb": 0}


def _volume_snapshot_sig(root: Path) -> tuple[int, int]:
    """Quick (file_count, total_bytes) signature of /vol/models so we commit only when models change."""
    count = 0
    total = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if fname.endswith((".aria2", ".part", ".tmp")):
                    continue
                fp = Path(dirpath) / fname
                try:
                    st = fp.stat()
                    count += 1
                    total += st.st_size
                except OSError:
                    pass
    except OSError:
        pass
    return count, total


def _comfy_ready_ping() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _session_body(req: dict) -> str:
    sid = req["session_id"]
    d = modal.Dict.from_name(DICT_NAME)
    t0 = time.time()
    proc = None
    stop_watcher = threading.Event()

    def _commit_watcher() -> None:
        """Commit crd-models immediately after ComfyUI finishes booting and whenever new model files settle."""
        committed_ready = False
        last_sig = _volume_snapshot_sig(Path(VOLUME_MOUNT))
        while not stop_watcher.wait(10.0):
            cur_sig = _volume_snapshot_sig(Path(VOLUME_MOUNT))
            ready_now = committed_ready or _comfy_ready_ping()
            should_commit = False
            reason = ""
            if ready_now and not committed_ready:
                committed_ready = True
                if cur_sig != last_sig or cur_sig[0] > 0:
                    should_commit = True
                    reason = "ComfyUI ready"
            elif cur_sig != last_sig:
                should_commit = True
                reason = f"models updated ({cur_sig[0]} files)"
            if should_commit:
                try:
                    models_volume.commit()
                    last_sig = cur_sig
                    print(f"[crd] session {sid}: committed volume ({reason}, {cur_sig[0]} file(s), {cur_sig[1] / (1024**3):.2f} GiB)")
                except Exception as exc:
                    print(f"[crd] session {sid}: immediate volume commit failed: {exc}")

    watcher = threading.Thread(target=_commit_watcher, daemon=True)
    watcher.start()
    try:
        with modal.forward(8188) as t1, modal.forward(8189) as t2:
            info = _gpu_info()
            rec = dict(d.get(sid, {}))
            rec.update({
                "state": "booting",
                "comfy_url": t1.url.rstrip("/"),
                "status_url": t2.url.rstrip("/"),
                "tunnels_at": time.time(),
                **info,
            })
            d[sid] = rec
            print(f"[crd] session {sid}: tunnels up after {time.time() - t0:.1f}s on {info}")
            Path("/tmp/boot.sh").write_text(req["bootstrap"], encoding="utf-8")
            env = dict(os.environ)
            env.update({str(k): str(v) for k, v in (req.get("env") or {}).items()})
            proc = subprocess.Popen(["bash", "/tmp/boot.sh"], env=env)
            code = proc.wait()
            print(f"[crd] session {sid}: bootstrap/ComfyUI exited with code {code}")
        return f"exited {code}"
    finally:
        stop_watcher.set()
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
        except Exception:
            pass
        try:
            models_volume.commit()
        except Exception as exc:
            print(f"[crd] volume commit on shutdown failed: {exc}")
        try:
            rec = dict(d.get(sid, {}))
            rec["state"] = "ended"
            rec["ended_at"] = time.time()
            d[sid] = rec
        except Exception:
            pass


@app.cls(
    image=comfy_image,
    cpu=CPU_CORES,
    memory=MEMORY_MIB,
    volumes={VOLUME_MOUNT: models_volume},
    timeout=MAX_TIMEOUT_S,
    max_containers=3,
    enable_memory_snapshot=True,
)
class ComfySession:
    """Ephemeral ComfyUI runner with CPU memory snapshot for fast Python/PyTorch cold boots."""

    @modal.enter(snap=True)
    def warm_snapshot(self) -> None:
        # Pre-import CPU-side heavy libraries BEFORE snapshot freeze (no CUDA init or sockets here).
        t0 = time.time()
        try:
            import torch  # noqa: F401
            import numpy  # noqa: F401
            import PIL  # noqa: F401
            import safetensors  # noqa: F401
            import aiohttp  # noqa: F401
            print(f"[Modal] CPU memory snapshot pre-imports complete in {time.time() - t0:.2f}s.")
        except Exception as exc:  # pragma: no cover
            print(f"[Modal] Snapshot pre-import warning: {exc}")

    @modal.method()
    def run(self, req: dict) -> str:
        return _session_body(req)


@app.function(
    image=comfy_image, gpu=GPUS_SMALL, timeout=MAX_TIMEOUT_S,
    volumes={VOLUME_MOUNT: models_volume}, max_containers=3,
)
def session_small(req: dict) -> str:
    return _session_body(req)


@app.function(
    image=comfy_image, gpu=GPUS_LARGE, timeout=MAX_TIMEOUT_S,
    volumes={VOLUME_MOUNT: models_volume}, max_containers=3,
)
def session_large(req: dict) -> str:
    return _session_body(req)


# --------------------------------------------------------------------------
# Control endpoints (plain HTTPS; header X-CRD-Secret must match the secret)
# --------------------------------------------------------------------------
def _check(request) -> None:
    from fastapi import HTTPException
    want = os.environ.get("CRD_CONTROL_SECRET", "")
    got = request.headers.get("x-crd-secret", "")
    if not want or not hmac.compare_digest(got.encode(), want.encode()):
        raise HTTPException(status_code=401, detail="bad secret")


def _call_state(call_id: str) -> str:
    """'running' while the session function is alive, else 'finished'."""
    try:
        modal.FunctionCall.from_id(call_id).get(timeout=0)
        return "finished"
    except Exception as exc:
        if isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError":
            return "running"
        return "finished"


def _pick_gpu(body: dict) -> str:
    from fastapi import HTTPException
    raw_gpu = str(body.get("gpu") or "").strip()
    if raw_gpu:
        upper = raw_gpu.upper()
        for bad in BLACKWELL_EXCLUDED:
            if bad in upper:
                raise HTTPException(status_code=422, detail=f"Blackwell GPU '{raw_gpu}' is excluded until CUDA 13 image support.")
        if raw_gpu in MODAL_GPU_PRICES_HR:
            return raw_gpu
        raise HTTPException(status_code=422, detail=f"Unknown Modal GPU '{raw_gpu}'. Allowed: {', '.join(MODAL_GPU_PRICES_HR)}")
    min_vram = float(body.get("min_vram_gb") or 0)
    return "L4" if min_vram <= 24.0 else "L40S"


@app.function(image=control_image, secrets=[control_secret])
@modal.fastapi_endpoint(method="POST")
def start(request: Request, body: dict):  # noqa: F821
    _check(request)
    sid = str(body.get("session_id") or ("crd-" + uuid.uuid4().hex[:10]))
    chosen_gpu = _pick_gpu(body)
    gpu_price = MODAL_GPU_PRICES_HR[chosen_gpu]
    all_in_price = round(gpu_price + CPU_RAM_OVERHEAD_HR, 4)
    payload = {
        "session_id": sid,
        "bootstrap": body.get("bootstrap") or "",
        "env": body.get("env") or {},
    }
    if not payload["bootstrap"]:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="bootstrap is empty")
    tier = "small" if chosen_gpu in ("T4", "L4", "A10") else "large"
    sessions[sid] = {
        "state": "spawned",
        "created_at": time.time(),
        "tier": tier,
        "gpu": chosen_gpu,
        "cost_per_hr": all_in_price,
    }
    cls_with_gpu = ComfySession.with_options(gpu=chosen_gpu)
    call = cls_with_gpu().run.spawn(payload)
    sessions[sid] = {**sessions[sid], "call_id": call.object_id}
    return {
        "ok": True,
        "session_id": sid,
        "call_id": call.object_id,
        "tier": tier,
        "gpu": chosen_gpu,
        "gpu_price_hr": gpu_price,
        "overhead_hr": CPU_RAM_OVERHEAD_HR,
        "cost_per_hr": all_in_price,
    }


@app.function(image=control_image, secrets=[control_secret])
@modal.fastapi_endpoint(method="GET")
def status(request: Request, session_id: str = ""):  # noqa: F821
    _check(request)
    rec = sessions.get(session_id) if session_id else None
    if not rec:
        return {"ok": True, "state": "gone", "session_id": session_id}
    out = dict(rec)
    out["ok"] = True
    out["session_id"] = session_id
    call_id = rec.get("call_id")
    if call_id:
        out["call_state"] = _call_state(call_id)
        if out["call_state"] == "finished":
            out["state"] = "gone"
    return out


def _stop_one(sid: str, rec: dict) -> bool:
    call_id = (rec or {}).get("call_id")
    done = False
    if call_id:
        try:
            modal.FunctionCall.from_id(call_id).cancel(terminate_containers=True)
            done = True
        except Exception as exc:
            print(f"[crd] cancel of {call_id} failed: {exc}")
    try:
        sessions.pop(sid)
    except Exception:
        pass
    return done


@app.function(image=control_image, secrets=[control_secret])
@modal.fastapi_endpoint(method="POST")
def stop(request: Request, body: dict):  # noqa: F821
    _check(request)
    sid = str(body.get("session_id") or "")
    rec = sessions.get(sid) if sid else None
    if not rec and body.get("call_id"):
        rec = {"call_id": body["call_id"]}
    if not rec:
        return {"ok": True, "stopped": False, "note": "unknown or already gone"}
    return {"ok": True, "stopped": _stop_one(sid, rec)}


@app.function(image=control_image, secrets=[control_secret])
@modal.fastapi_endpoint(method="POST")
def stop_all(request: Request):  # noqa: F821
    _check(request)
    n = 0
    for sid, rec in list(sessions.items()):
        if _stop_one(sid, rec):
            n += 1
    return {"ok": True, "stopped": n}
