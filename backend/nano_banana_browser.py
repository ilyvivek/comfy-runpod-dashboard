"""Async Python wrapper for the Gemini Web (Nano Banana) visible-Chrome driver."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from backend.config import OUTPUT_DIR
from backend.data_paths import data_dir

logger = logging.getLogger("NanoBanana")

NANO_BANANA_BACKEND = os.environ.get("NANO_BANANA_BACKEND", "antigravity").strip().lower()

_STATUS_CACHE: dict[str, Any] | None = None
_STATUS_CACHE_TS: float = 0.0
_STATUS_CACHE_TTL_S: float = 30.0


def _driver_script() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / "scripts" / "nano_banana_driver.js",
        data_dir().parent / "scripts" / "nano_banana_driver.js",
    ]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "scripts" / "nano_banana_driver.js")
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


def _output_path() -> Path:
    now = datetime.now()
    day_dir = data_dir() / "outputs" / now.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir / f"{now.strftime('%H%M%S')}_nb_1.png"


async def _run_driver(args: list[str], timeout: float = 150.0) -> dict[str, Any]:
    script = _driver_script()
    cmd = ["node", str(script), *args]
    t0 = time.monotonic()
    logger.info("[NanoBanana] Running driver: %s", " ".join(cmd))
    try:
        kwargs: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "cwd": str(script.parent.parent),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = await asyncio.create_subprocess_exec(*cmd, **kwargs)
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.error("[NanoBanana] Driver timed out after %.1fs.", timeout)
        return {"ok": False, "error": f"Driver timed out after {timeout:.0f}s"}
    except Exception as exc:
        logger.error("[NanoBanana] Failed to launch node driver: %s", exc)
        return {"ok": False, "error": str(exc)}

    elapsed_s = time.monotonic() - t0
    logger.info("[NanoBanana] Driver finished: exit=%s elapsed=%.2fs", proc.returncode, elapsed_s)

    stdout = stdout_b.decode("utf-8", errors="replace").strip()
    stderr = stderr_b.decode("utf-8", errors="replace").strip()
    if stderr:
        for line in stderr.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("[NanoBananaDriver]") or s.startswith("[NanoBanana]"):
                logger.info("%s", s)
            else:
                logger.info("[NanoBanana] stderr: %s", s)

    if not stdout:
        return {"ok": False, "error": stderr or "Empty response from Nano Banana driver"}

    last_line = stdout.splitlines()[-1]
    try:
        return json.loads(last_line)
    except json.JSONDecodeError as exc:
        logger.error("[NanoBanana] Invalid JSON from driver: %s (%s)", last_line[:300], exc)
        return {"ok": False, "error": f"Invalid JSON from driver: {last_line[:200]}"}


def get_cached_status() -> dict[str, Any] | None:
    """Return the last cached Nano Banana status if still fresh, without spawning node."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import get_cached_status as _agy_cached_status
        return _agy_cached_status()
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import get_cached_status as _wv_cached_status
        return _wv_cached_status()
    if _STATUS_CACHE is not None and (time.monotonic() - _STATUS_CACHE_TS) < _STATUS_CACHE_TTL_S:
        return _STATUS_CACHE
    return None


async def get_status(force: bool = False) -> dict[str, Any]:
    """Check visible Chrome CDP connection, Gemini sign-in state, and detected model."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import get_status as _agy_status
        return await _agy_status(force=force)
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import get_status as _wv_status
        return await _wv_status(force=force)
    global _STATUS_CACHE, _STATUS_CACHE_TS
    if not force:
        cached = get_cached_status()
        if cached is not None:
            fresh_models = get_cached_models()
            if fresh_models:
                cached = dict(cached)
                cached["available_models"] = fresh_models
            return cached
    res = await _run_driver(["status"], timeout=20.0)
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    return res


def _models_cache_path() -> Path:
    return data_dir() / "nano_banana_models.json"


def get_cached_models() -> list[str]:
    """Return last-scraped Gemini Web models from memory or nano_banana_models.json."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import get_cached_models as _agy_cached_models
        return _agy_cached_models()
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import get_cached_models as _wv_cached_models
        return _wv_cached_models()
    if _STATUS_CACHE and isinstance(_STATUS_CACHE.get("available_models"), list):
        models = [
            m if isinstance(m, dict) else str(m).strip()
            for m in _STATUS_CACHE["available_models"]
            if (isinstance(m, dict) and m.get("label")) or (not isinstance(m, dict) and str(m).strip())
        ]
        if models:
            return models
    p = _models_cache_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [
                    m if isinstance(m, dict) else str(m).strip()
                    for m in data
                    if (isinstance(m, dict) and m.get("label")) or (not isinstance(m, dict) and str(m).strip())
                ]
        except Exception:
            pass
    return []


async def open_browser() -> dict[str, Any]:
    """Ensure visible Chrome is open on gemini.google.com/app and bring it to front."""
    if NANO_BANANA_BACKEND in ("antigravity", "webview2"):
        from backend.nano_banana_webview import open_browser as _wv_open
        return await _wv_open()
    return await _run_driver(["open"], timeout=30.0)


async def prepare_session(
    model_mode: str | None = None,
    new_chat: bool = False,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """Open/reuse Chrome, scrape models, switch mode if needed, and arm Create image."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import prepare_session as _agy_prepare
        return await _agy_prepare(model_mode=model_mode, new_chat=new_chat)
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import prepare_session as _wv_prepare
        return await _wv_prepare(model_mode=model_mode, new_chat=new_chat, thinking_level=thinking_level)
    global _STATUS_CACHE, _STATUS_CACHE_TS
    t0 = time.monotonic()
    args = ["prepare"]
    if model_mode:
        args.extend(["--mode", model_mode])
    if new_chat:
        args.append("--new-chat")
    res = await _run_driver(args, timeout=45.0)
    elapsed_s = time.monotonic() - t0
    logger.info(
        "[NanoBanana] prepare_session done in %.2fs: ok=%s signed_in=%s detected_model=%s available_models=%s create_image_active=%s browser=%s error=%s",
        elapsed_s,
        res.get("ok"),
        res.get("signed_in"),
        res.get("detected_model"),
        res.get("available_models"),
        res.get("create_image_active"),
        res.get("browser"),
        res.get("error"),
    )
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    models = res.get("available_models")
    if isinstance(models, list) and models:
        try:
            _models_cache_path().write_text(json.dumps(models, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("[NanoBanana] Could not persist nano_banana_models.json: %s", exc)
    return res


async def close_browser() -> dict[str, Any]:
    """Close the visible Chrome window and clear the status cache."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import close_browser as _agy_close
        return await _agy_close()
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import close_browser as _wv_close
        return await _wv_close()
    global _STATUS_CACHE, _STATUS_CACHE_TS
    res = await _run_driver(["close"], timeout=15.0)
    logger.info("[NanoBanana] close_browser result: %s", res)
    _STATUS_CACHE = None
    _STATUS_CACHE_TS = 0.0
    return res


async def generate_image(
    prompt: str,
    reference_image: str | None = None,
    model_mode: str | None = None,
    new_chat: bool = True,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """Generate media/text via Gemini Web (Nano Banana) and save to outputs/YYYY-MM-DD/."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import generate_image as _agy_gen
        return await _agy_gen(
            prompt=prompt,
            reference_image=reference_image,
            model_mode=model_mode,
            new_chat=new_chat,
        )
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import generate_image as _wv_gen
        return await _wv_gen(
            prompt=prompt,
            reference_image=reference_image,
            model_mode=model_mode,
            new_chat=new_chat,
            thinking_level=thinking_level,
        )
    now = datetime.now()
    day_dir = OUTPUT_DIR / now.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{now.strftime('%H%M%S')}_nb_1"
    out_path = day_dir / f"{prefix}.png"
    args = [
        "generate",
        "--prompt", prompt,
        "--out", str(out_path),
        "--out-dir", str(day_dir),
        "--prefix", prefix,
    ]
    if reference_image:
        args.extend(["--ref", reference_image])
    if model_mode:
        args.extend(["--mode", model_mode])
    if new_chat:
        args.append("--new-chat")
    t0 = time.monotonic()
    res = await _run_driver(args, timeout=150.0)
    elapsed_s = time.monotonic() - t0
    files = list(res.get("files") or ([res["path"]] if res.get("path") else []))
    text = str(res.get("text") or "")
    logger.info(
        "[NanoBanana] generate_image done in %.2fs: ok=%s detected_model=%s files=%s text_len=%d error=%s",
        elapsed_s,
        bool(res.get("ok")),
        res.get("detected_model"),
        files,
        len(text),
        res.get("error"),
    )
    return {
        "ok": bool(res.get("ok")),
        "text": text,
        "files": files,
        "path": res.get("path") or (files[0] if files else None),
        "detected_model": res.get("detected_model"),
        "error": res.get("error"),
    }


def _embed_nano_banana_metadata(png_path: Path, meta: dict[str, Any]) -> None:
    """Embed nano_banana_meta JSON into a saved PNG while preserving existing chunks."""
    try:
        from PIL import Image, PngImagePlugin

        with Image.open(png_path) as img:
            meta.setdefault("width", img.width)
            meta.setdefault("height", img.height)
            try:
                meta.setdefault("file_size", png_path.stat().st_size)
            except OSError:
                pass
            pnginfo = PngImagePlugin.PngInfo()
            for k, v in (img.info or {}).items():
                if k == "nano_banana_meta":
                    continue
                if isinstance(v, str):
                    pnginfo.add_text(str(k), v)
            pnginfo.add_text("nano_banana_meta", json.dumps(meta, ensure_ascii=False))
            img.save(png_path, format="PNG", pnginfo=pnginfo)
        logger.info("[NanoBanana] Embedded nano_banana_meta into %s", png_path.name)
    except Exception as exc:
        logger.warning("[NanoBanana] Could not embed PNG metadata into %s: %s", png_path, exc)


class NanoBananaSubagent:
    """Persistent single-subagent daemon for real-time Nano Banana queueing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._jobs: dict[str, dict[str, Any]] = {}
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None

    def _ensure_daemon_locked(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        script = _driver_script()
        cmd = ["node", str(script), "daemon", "--parent-pid", str(os.getpid())]
        kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "cwd": str(script.parent.parent),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        logger.info("[NanoBanana] Starting persistent daemon: %s", " ".join(cmd))
        proc = subprocess.Popen(cmd, **kwargs)
        self._proc = proc
        self._reader_thread = threading.Thread(
            target=self._reader_loop, args=(proc,), daemon=True, name="NanoBananaStdout"
        )
        self._stderr_thread = threading.Thread(
            target=self._stderr_loop, args=(proc,), daemon=True, name="NanoBananaStderr"
        )
        self._reader_thread.start()
        self._stderr_thread.start()
        return proc

    def _stderr_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        try:
            for raw in proc.stderr:
                s = raw.strip()
                if not s:
                    continue
                if s.startswith("[NanoBananaDriver]") or s.startswith("[NanoBanana]"):
                    logger.info("%s", s)
                else:
                    logger.info("[NanoBanana] stderr: %s", s)
        except Exception:
            pass

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("[NanoBanana] Non-JSON daemon line: %s", line[:200])
                    continue
                ev_type = msg.get("event") or msg.get("type") or ""
                job_id = str(msg.get("job_id") or "")
                with self._lock:
                    job = self._jobs.get(job_id)
                if ev_type == "image_done":
                    files = list(msg.get("files") or ([msg["path"]] if msg.get("path") else []))
                    first_path = Path(files[0]) if files else None
                    meta = {
                        "source": "nano_banana",
                        "user_request": (job or {}).get("user_request", ""),
                        "prompt": msg.get("prompt") or (job or {}).get("prompt", ""),
                        "filename": first_path.name if first_path else "",
                        "width": msg.get("width"),
                        "height": msg.get("height"),
                        "file_size": msg.get("file_size"),
                        "detected_model": msg.get("detected_model") or (job or {}).get("model") or "Nano Banana",
                        "aspect_ratio": msg.get("aspect_ratio") or (job or {}).get("aspect_ratio", ""),
                        "retry_count": msg.get("retry_count", 0),
                        "duration_s": msg.get("duration_s"),
                        "job_id": job_id,
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    for fpath_str in files:
                        fp = Path(fpath_str)
                        if fp.exists() and fp.suffix.lower() == ".png":
                            _embed_nano_banana_metadata(fp, dict(meta))
                    cb = (job or {}).get("on_image_done")
                    if callable(cb):
                        try:
                            cb({
                                "job_id": job_id,
                                "files": files,
                                "path": str(first_path) if first_path else None,
                                "meta": meta,
                                "detected_model": meta["detected_model"],
                                "text": str(msg.get("text") or ""),
                            })
                        except Exception as exc:
                            logger.error("[NanoBanana] on_image_done callback failed for %s: %s", job_id, exc)
                elif ev_type == "job_failed":
                    err = msg.get("error") or "Unknown error"
                    logger.error("[NanoBanana] Job %s failed: %s", job_id, err)
                    cb = (job or {}).get("on_job_failed")
                    if callable(cb):
                        try:
                            cb({"job_id": job_id, "error": err, **msg})
                        except Exception as exc:
                            logger.error("[NanoBanana] on_job_failed callback failed for %s: %s", job_id, exc)
        except Exception as exc:
            logger.warning("[NanoBanana] Daemon stdout reader stopped: %s", exc)
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
            logger.info("[NanoBanana] Daemon process exited (rc=%s); singleton reset.", proc.poll())

    def enqueue(
        self,
        prompt: str,
        user_request: str = "",
        aspect_ratio: str = "",
        model: str = "",
        reference_image: str | None = None,
        new_chat: bool = True,
        output_dir: Path | None = None,
        plan_index: int | None = None,
        on_image_done: Callable[[dict[str, Any]], None] | None = None,
        on_job_failed: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Enqueue a prompt onto the persistent daemon in real time."""
        now = datetime.now()
        day_dir = Path(output_dir) if output_dir else (data_dir() / "outputs" / now.strftime("%Y-%m-%d"))
        day_dir.mkdir(parents=True, exist_ok=True)
        job_id = f"nb_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        prefix = (
            f"{now.strftime('%H%M%S')}_nb_{plan_index + 1}"
            if plan_index is not None
            else f"{now.strftime('%H%M%S')}_nano_banana"
        )
        payload = {
            "cmd": "enqueue",
            "job_id": job_id,
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "model": model,
            "reference_image": reference_image or "",
            "new_chat": bool(new_chat),
            "out_dir": str(day_dir),
            "prefix": prefix,
        }
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "prompt": prompt,
                "user_request": user_request,
                "aspect_ratio": aspect_ratio,
                "model": model,
                "on_image_done": on_image_done,
                "on_job_failed": on_job_failed,
            }
            proc = self._ensure_daemon_locked()
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        logger.info("[NanoBanana] Enqueued job %s (model=%s, new_chat=%s)", job_id, model or "default", new_chat)
        return job_id

    def shutdown(self, timeout: float = 5.0) -> None:
        """Gracefully shut down the persistent daemon and its Chrome window."""
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is None or proc.poll() is not None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            logger.warning("[NanoBanana] Daemon did not exit within %.1fs; terminating.", timeout)
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


_SUBAGENT_LOCK = threading.Lock()
_SUBAGENT: NanoBananaSubagent | None = None


def get_nano_banana_subagent() -> Any:
    """Return the process-wide NanoBananaSubagent singleton."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import get_nano_banana_subagent as _agy_subagent
        return _agy_subagent()
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import get_nano_banana_subagent as _wv_subagent
        return _wv_subagent()
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        if _SUBAGENT is None:
            _SUBAGENT = NanoBananaSubagent()
        return _SUBAGENT


def show_job_window(job_id: str) -> dict[str, Any]:
    """Show the live WebView2 window for an active Nano Banana job."""
    if NANO_BANANA_BACKEND in ("antigravity", "webview2"):
        from backend.nano_banana_webview import show_job_window as _wv_show
        return _wv_show(job_id)
    return {"ok": False, "error": "show_job_window is only supported with the webview2 backend."}


def close_nano_banana_browser() -> None:
    """Close the persistent Nano Banana Chrome daemon on app exit."""
    if NANO_BANANA_BACKEND == "antigravity":
        from backend.nano_banana_antigravity import close_nano_banana_browser as _agy_close_all
        _agy_close_all()
        return
    if NANO_BANANA_BACKEND == "webview2":
        from backend.nano_banana_webview import close_nano_banana_browser as _wv_close_all
        _wv_close_all()
        return
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        sub = _SUBAGENT
        _SUBAGENT = None
    if sub is not None:
        try:
            sub.shutdown()
        except Exception as exc:
            logger.warning("[NanoBanana] close_nano_banana_browser failed: %s", exc)
