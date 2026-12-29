"""Antigravity (agy) local Connect ConversationService bridge for Nano Banana."""
from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import uuid

from backend.audio_mute import acquire_agy_mute, force_unmute_agy, release_agy_mute
from backend.data_paths import data_dir
from backend.nano_banana_settings import (
    get_agy_cooldown,
    is_agy_quota_error,
    load_nano_banana_settings,
    set_agy_cooldown,
)

logger = logging.getLogger("NanoBananaAntigravity")

_MODEL_NAME = "Nano Banana 3 (Antigravity)"
_STATUS_CACHE: dict[str, Any] | None = None
_STATUS_CACHE_TS: float = 0.0
_STATUS_CACHE_TTL_S = 30.0
_SUBAGENT_LOCK = threading.Lock()
_SUBAGENT: NanoBananaAntigravitySubagent | None = None


def _load_bridge_config() -> dict[str, str]:
    """Load Antigravity bridge credentials from dist/agy_bridge.json or env vars."""
    bridge_path = data_dir() / "agy_bridge.json"
    ls_address = ""
    csrf_token = ""
    project_id = ""
    if bridge_path.exists():
        try:
            raw = json.loads(bridge_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                ls_address = str(raw.get("ls_address") or "").strip()
                csrf_token = str(raw.get("csrf_token") or "").strip()
                project_id = str(raw.get("project_id") or "").strip()
        except Exception as exc:
            logger.warning("[NanoBananaAntigravity] Could not read %s: %s", bridge_path, exc)

    if not ls_address:
        ls_address = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    if not csrf_token:
        csrf_token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not project_id:
        project_id = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()

    return {
        "ls_address": ls_address,
        "csrf_token": csrf_token,
        "project_id": project_id,
    }


def _call_service(
    method: str,
    payload: dict[str, Any],
    timeout: float = 15.0,
) -> tuple[bool, dict[str, Any], str]:
    """Call Antigravity's local Connect HTTP+JSON ConversationService."""
    cfg = _load_bridge_config()
    ls_address = cfg["ls_address"]
    csrf_token = cfg["csrf_token"]
    if not ls_address or not csrf_token:
        return (
            False,
            {},
            "Antigravity bridge is not configured yet. Open Antigravity in this workspace so agy_bridge.json is created.",
        )

    url = f"http://{ls_address}/product.v1.ConversationService/{method}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf_token,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip() else {}
            return True, data if isinstance(data, dict) else {}, ""
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        return False, {}, f"Antigravity service returned HTTP {exc.code}: {err_body or exc.reason}"
    except Exception as exc:
        return False, {}, f"Could not reach Antigravity service at {ls_address}: {exc}"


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
                if k in ("nano_banana_meta", "post_title"):
                    continue
                if isinstance(v, str):
                    pnginfo.add_text(str(k), v)
            pnginfo.add_text("nano_banana_meta", json.dumps(meta, ensure_ascii=False))
            if meta.get("post_title"):
                pnginfo.add_text("post_title", str(meta["post_title"]))
            img.save(png_path, format="PNG", pnginfo=pnginfo)
        logger.info("[NanoBananaAntigravity] Embedded nano_banana_meta into %s", png_path.name)
    except Exception as exc:
        logger.warning("[NanoBananaAntigravity] Could not embed PNG metadata into %s: %s", png_path, exc)


def get_cached_status() -> dict[str, Any] | None:
    """Return the most recent cached Antigravity bridge status, if still fresh."""
    if _STATUS_CACHE is not None and (time.monotonic() - _STATUS_CACHE_TS) < _STATUS_CACHE_TTL_S:
        return _STATUS_CACHE
    return None


def get_cached_models() -> list[str]:
    """Return cached Nano Banana model names (shared with webview catalog)."""
    try:
        from backend.nano_banana_webview import get_cached_models as _wv_cached_models
        models = _wv_cached_models()
        if models:
            return models
    except Exception:
        pass
    return [_MODEL_NAME]


async def open_browser() -> dict[str, Any]:
    """No-op for Antigravity bridge (uses local Antigravity service)."""
    return await get_status(force=True)


async def close_browser() -> dict[str, Any]:
    """Clear cached Antigravity bridge status."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    _STATUS_CACHE = None
    _STATUS_CACHE_TS = 0.0
    return {"ok": True}


async def get_status(force: bool = False) -> dict[str, Any]:
    """Check Antigravity ConversationService reachability."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    if not force:
        cached = get_cached_status()
        if cached is not None:
            return cached

    ok, _data, err = await asyncio.to_thread(_call_service, "ListConversations", {"pageSize": 1}, 5.0)
    models = get_cached_models()
    if ok:
        res: dict[str, Any] = {
            "ok": True,
            "signed_in": True,
            "backend": "antigravity",
            "available_models": models,
            "current_model": _MODEL_NAME,
            "detected_model": _MODEL_NAME,
        }
    else:
        res = {
            "ok": False,
            "signed_in": False,
            "backend": "antigravity",
            "available_models": models,
            "current_model": _MODEL_NAME,
            "error": err,
        }
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    return res


async def prepare_session(
    model_mode: str | None = None,
    new_chat: bool = False,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """Verify Antigravity bridge connectivity."""
    return await get_status(force=True)


def _read_transcript_progress(conv_id: str, child_ids: list[str]) -> dict[str, Any]:
    """Tail Antigravity transcript.jsonl files for live stage and refusal reasons."""
    stage = ""
    message = ""
    refusal_reason = ""
    refusal_markers = (
        "refused",
        "cannot generate",
        "unable to generate",
        "safety",
        "policy",
        "violates",
    )
    brain_root = Path.home() / ".gemini" / "antigravity" / "brain"
    for cid in [conv_id, *child_ids]:
        if not cid:
            continue
        tpath = brain_root / cid / ".system_generated" / "logs" / "transcript.jsonl"
        if not tpath.exists():
            continue
        try:
            lines = tpath.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
        except Exception:
            continue
        for raw in lines:
            low = raw.lower()
            if "image-generator" in low and not stage:
                stage = "generating"
                message = "Generating image..."
            if ("shutil" in low or "copy" in low or "nano_banana_tmp" in low) and stage == "generating":
                stage = "saving"
                message = "Saving image..."
            if any(m in low for m in refusal_markers):
                text_val = ""
                try:
                    obj = json.loads(raw)
                    if isinstance(obj, dict):
                        text_val = str(obj.get("text") or obj.get("content") or obj.get("message") or "").strip()
                except Exception:
                    text_val = raw.strip()
                if text_val:
                    sentences = [s.strip() for s in text_val.replace("\n", " ").split(".") if s.strip()]
                    snippet = ". ".join(sentences[:2])
                    if snippet and not snippet.endswith("."):
                        snippet += "."
                    refusal_reason = snippet[:240]
    return {"stage": stage, "message": message, "refusal_reason": refusal_reason}


def _find_newest_brain_image(conv_id: str) -> Path | None:
    """Search ~/.gemini/antigravity/brain/<conv_id> recursively for the newest image."""
    if not conv_id:
        return None
    brain_dir = Path.home() / ".gemini" / "antigravity" / "brain" / conv_id
    if not brain_dir.exists():
        return None
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    candidates = [
        p for p in brain_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def _archive_conversation(conv_id: str) -> None:
    """Archive a temporary Nano Banana Antigravity conversation."""
    if not conv_id:
        return
    ok, _data, err = _call_service(
        "UpdateConversation",
        {"conversationId": conv_id, "annotations": {"archived": True}},
        timeout=10.0,
    )
    if not ok:
        logger.debug("[NanoBananaAntigravity] Could not archive %s: %s", conv_id, err)


class NanoBananaAntigravitySubagent:
    """Manages Nano Banana image generation jobs via Antigravity ConversationService."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._pending_batches: dict[str, list[dict[str, Any]]] = {}
        self._stop_event = threading.Event()

    def show_job_window(self, job_id: str) -> dict[str, Any]:
        """Not applicable for Antigravity bridge."""
        return {"ok": False, "error": "show_job_window is only supported with the webview2 backend."}

    def shutdown(self, timeout: float = 5.0) -> None:
        """Signal any active polling threads to stop."""
        self._stop_event.set()

    def enqueue(
        self,
        prompt: str,
        user_request: str = "",
        aspect_ratio: str = "",
        resolution: str = "",
        model: str = "",
        reference_image: str | None = None,
        new_chat: bool = True,
        plan_index: int | None = None,
        batch_id: str = "",
        previous_conversation_id: str = "",
        retry_count: int = 0,
        post_title: str = "",
        job_name: str = "",
        model_mode: str = "",
        thinking_level: str = "",
        output_dir: str | Path | None = None,
        batch_size: int = 1,
        on_image_done: Callable[[dict[str, Any]], None] | None = None,
        on_job_failed: Callable[[dict[str, Any]], None] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Enqueue a Nano Banana generation via Antigravity ConversationService."""
        defaults = load_nano_banana_settings()
        aspect_ratio = str(aspect_ratio or defaults.get("aspect_ratio") or "1:1").strip()
        resolution = str(resolution or defaults.get("resolution") or "2K").strip()

        now = datetime.now()
        day_dir = Path(output_dir) if output_dir else (data_dir() / "outputs" / now.strftime("%Y-%m-%d"))
        day_dir.mkdir(parents=True, exist_ok=True)
        job_id = f"nb_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        if plan_index is not None:
            idx = int(plan_index) + 1
            target_path = day_dir / f"{now.strftime('%H%M%S')}_{idx:02d}_nano_banana_{uuid.uuid4().hex[:8]}.png"
        else:
            target_path = day_dir / f"{now.strftime('%H%M%S')}_nano_banana_{uuid.uuid4().hex[:8]}.png"

        cd = get_agy_cooldown()
        if cd.get("active"):
            self._emit_status(
                on_status,
                job_id,
                "starting",
                f"Antigravity on cooldown (resets in {cd['remaining_human']}) — trying WebView2...",
                batch_id=batch_id,
                plan_index=plan_index,
                retry_count=int(retry_count or 0),
                prompt=prompt,
                user_request=user_request,
                aspect_ratio=aspect_ratio,
                resolution=resolution,
                model=model or _MODEL_NAME,
                backend="webview2",
            )
            return self._fallback_to_webview2(
                job_id=job_id,
                prompt=prompt,
                user_request=user_request,
                aspect_ratio=aspect_ratio,
                resolution=resolution,
                model=model or _MODEL_NAME,
                reference_image=reference_image,
                plan_index=plan_index,
                batch_id=batch_id,
                retry_count=int(retry_count or 0),
                model_mode=str(model_mode or defaults.get("model_mode") or "").strip(),
                thinking_level=str(thinking_level or defaults.get("thinking_level") or "").strip(),
                output_dir=output_dir,
                on_image_done=on_image_done,
                on_job_failed=on_job_failed,
                on_status=on_status,
            )

        stage_dir = data_dir() / "nano_banana_tmp"
        stage_dir.mkdir(parents=True, exist_ok=True)
        stage_path = stage_dir / f"{job_id}.png"

        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "prompt": prompt,
                "model": model or _MODEL_NAME,
                "finished": False,
            }

        job_kwargs = {
            "job_id": job_id,
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "model": model or _MODEL_NAME,
            "model_mode": model_mode or model or "",
            "reference_image": reference_image or "",
            "plan_index": plan_index,
            "batch_id": batch_id,
            "previous_conversation_id": previous_conversation_id,
            "retry_count": int(retry_count or 0),
            "post_title": post_title,
            "job_name": job_name,
            "output_dir": output_dir,
            "stage_path": stage_path,
            "target_path": target_path,
            "thinking_level": thinking_level,
            "on_image_done": on_image_done,
            "on_job_failed": on_job_failed,
            "on_status": on_status,
        }
        if int(batch_size or 1) > 1 and batch_id:
            ready_batch: list[dict[str, Any]] | None = None
            with self._lock:
                bucket = self._pending_batches.setdefault(batch_id, [])
                bucket.append(job_kwargs)
                if len(bucket) >= int(batch_size):
                    ready_batch = self._pending_batches.pop(batch_id)
            if ready_batch is not None:
                t = threading.Thread(
                    target=self._run_batch_thread,
                    args=(ready_batch,),
                    daemon=True,
                    name=f"NanoBananaAgyBatch-{batch_id[-6:]}",
                )
                t.start()
            return job_id

        t = threading.Thread(
            target=self._run_job_thread,
            kwargs=job_kwargs,
            daemon=True,
            name=f"NanoBananaAgy-{job_id[-6:]}",
        )
        t.start()
        return job_id

    @staticmethod
    def _is_complete_image(path: Path) -> bool:
        try:
            if not path.exists() or path.stat().st_size < 30000:
                return False
            suf = path.suffix.lower()
            with path.open("rb") as fh:
                fh.seek(-16, 2)
                tail = fh.read(16)
            if suf == ".png":
                return b"IEND" in tail
            if suf in (".jpg", ".jpeg"):
                return b"\xff\xd9" in tail
            return True
        except Exception:
            return False

    def _fallback_to_webview2(
        self,
        *,
        job_id: str,
        prompt: str,
        user_request: str,
        aspect_ratio: str,
        resolution: str,
        model: str,
        reference_image: str | None,
        plan_index: int | None,
        batch_id: str,
        retry_count: int,
        output_dir: str | Path | None,
        on_image_done: Callable[[dict[str, Any]], None] | None,
        on_job_failed: Callable[[dict[str, Any]], None] | None,
        on_status: Callable[[dict[str, Any]], None] | None,
        model_mode: str = "",
        thinking_level: str = "",
    ) -> str:
        from backend.nano_banana_webview import get_nano_banana_subagent as _get_wv_subagent

        base_ctx = {
            "job_id": job_id,
            "batch_id": batch_id,
            "plan_index": plan_index,
            "retry_count": retry_count,
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "model": model,
            "backend": "webview2",
        }

        def _wv_status(ev: dict[str, Any]) -> None:
            if callable(on_status):
                try:
                    merged = {**base_ctx, **(ev or {}), "backend": "webview2", "resolution": resolution}
                    on_status(merged)
                except Exception:
                    pass

        def _wv_done(ev: dict[str, Any]) -> None:
            if callable(on_image_done):
                try:
                    merged = {**base_ctx, **(ev or {}), "backend": "webview2", "resolution": resolution}
                    on_image_done(merged)
                except Exception:
                    pass

        def _wv_fail(ev: dict[str, Any]) -> None:
            if callable(on_job_failed):
                try:
                    merged = {**base_ctx, **(ev or {}), "backend": "webview2", "resolution": resolution}
                    on_job_failed(merged)
                except Exception:
                    pass

        return _get_wv_subagent().enqueue(
            prompt=prompt,
            user_request=user_request,
            aspect_ratio=aspect_ratio,
            reference_image=reference_image,
            plan_index=plan_index,
            model=model_mode or model,
            thinking_level=thinking_level,
            output_dir=output_dir,
            on_image_done=_wv_done,
            on_job_failed=_wv_fail,
            on_status=_wv_status,
        )

    def _emit_status(
        self,
        on_status: Callable[[dict[str, Any]], None] | None,
        job_id: str,
        stage: str,
        message: str,
        *,
        conversation_id: str = "",
        batch_id: str = "",
        plan_index: int | None = None,
        retry_count: int = 0,
        prompt: str = "",
        user_request: str = "",
        aspect_ratio: str = "",
        resolution: str = "",
        model: str = "",
        backend: str = "antigravity",
        refused: bool = False,
    ) -> None:
        if callable(on_status):
            try:
                on_status({
                    "job_id": job_id,
                    "stage": stage,
                    "message": message,
                    "conversation_id": conversation_id,
                    "batch_id": batch_id,
                    "plan_index": plan_index,
                    "retry_count": retry_count,
                    "prompt": prompt,
                    "user_request": user_request,
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "model": model,
                    "backend": backend,
                    "refused": refused,
                })
            except Exception:
                pass

    def _run_batch_thread(self, jobs: list[dict[str, Any]]) -> None:
        """Run a parallel batch of Nano Banana jobs inside ONE Antigravity conversation."""
        t0 = time.monotonic()
        batch_id = str(jobs[0].get("batch_id") or uuid.uuid4().hex[:8])
        batch_mute_id = f"batch_{batch_id}"
        conv_id = ""
        done_indices: set[int] = set()
        child_to_idx: dict[str, int] = {}
        child_ids: list[str] = []
        acquire_agy_mute(batch_mute_id)

        def _fb_single(j: dict[str, Any], reason: str) -> None:
            on_status = j.get("on_status")
            self._emit_status(
                on_status,
                j["job_id"],
                "starting",
                reason,
                conversation_id=conv_id,
                batch_id=j["batch_id"],
                plan_index=j["plan_index"],
                retry_count=j["retry_count"],
                prompt=j["prompt"],
                user_request=j["user_request"],
                aspect_ratio=j["aspect_ratio"],
                resolution=j["resolution"],
                model=j["model"],
                backend="webview2",
            )
            try:
                self._fallback_to_webview2(
                    job_id=j["job_id"],
                    prompt=j["prompt"],
                    user_request=j["user_request"],
                    aspect_ratio=j["aspect_ratio"],
                    resolution=j["resolution"],
                    model=j["model"],
                    reference_image=j["reference_image"] or None,
                    plan_index=j["plan_index"],
                    batch_id=j["batch_id"],
                    retry_count=j["retry_count"],
                    model_mode=str(j["model_mode"] or load_nano_banana_settings().get("model_mode") or "").strip(),
                    thinking_level=str(j["thinking_level"] or load_nano_banana_settings().get("thinking_level") or "").strip(),
                    output_dir=j["output_dir"],
                    on_image_done=j["on_image_done"],
                    on_job_failed=j["on_job_failed"],
                    on_status=on_status,
                )
            except Exception as fb_exc:
                logger.exception("[NanoBananaAntigravity] Batch fallback failed for %s: %s", j["job_id"], fb_exc)
                if callable(j.get("on_job_failed")):
                    try:
                        j["on_job_failed"]({
                            "job_id": j["job_id"],
                            "error": f"WebView2 fallback failed: {fb_exc}",
                            "backend": "webview2",
                        })
                    except Exception:
                        pass

        try:
            for j in jobs:
                self._emit_status(
                    j.get("on_status"),
                    j["job_id"],
                    "starting",
                    "Starting Antigravity batch image generation...",
                    batch_id=j["batch_id"],
                    plan_index=j["plan_index"],
                    retry_count=j["retry_count"],
                    prompt=j["prompt"],
                    user_request=j["user_request"],
                    aspect_ratio=j["aspect_ratio"],
                    resolution=j["resolution"],
                    model=j["model"],
                    backend="antigravity",
                )

            cfg = _load_bridge_config()
            items_lines: list[str] = []
            for idx, j in enumerate(jobs, start=1):
                parts = [f"### Item #{idx} (Role: 'Image {idx}')"]
                if j["aspect_ratio"]:
                    parts.append(f"Aspect ratio: {j['aspect_ratio']}")
                if j["resolution"]:
                    parts.append(f"Target resolution/quality: {j['resolution']}")
                if j["reference_image"]:
                    parts.append(f"Reference image file: {j['reference_image']}")
                parts.append(f"Output filename prefix: nb_item_{idx}")
                parts.append(f"Prompt: {j['prompt']}")
                items_lines.append("\n".join(parts))

            instruction = (
                "You MUST ONLY use the image-generator subagent to create each image. "
                "NEVER write, draw, or synthesize a placeholder, blank, or solid-color image using Python, Pillow, or any other tool. "
                "If image-generator refuses or fails an item, do NOT create any file for it.\n\n"
                "Call image-generator in PARALLEL in a SINGLE turn — one "
                "invoke_subagent(TypeName='image-generator', Role='Image N', ...) call per item below. "
                "Pass `nb_item_N` (matching each item's Output filename prefix) as the requested output filename/image name to each `image-generator` subagent. "
                "Do NOT run them one by one. Reply DONE once all return.\n\n"
                + "\n\n".join(items_lines)
                + "\n\nDo not ask questions."
            )
            create_payload: dict[str, Any] = {
                "title": f"Nano Banana Batch ({len(jobs)} images)",
                "model": "flash_lite",
                "tags": ["nano-banana-auto"],
                "prompt": [{"text": instruction}],
            }
            if cfg["project_id"]:
                create_payload["projectId"] = cfg["project_id"]

            ok, data, err = _call_service("CreateConversation", create_payload, timeout=20.0)
            if not ok:
                raise RuntimeError(err or "Failed to create Antigravity batch conversation.")

            conv_id = str(
                (data.get("conversation") or {}).get("id")
                or data.get("id")
                or data.get("conversationId")
                or (data.get("conversation") or {}).get("conversationId")
                or ""
            ).strip()
            if not conv_id:
                raise RuntimeError("Antigravity CreateConversation did not return a conversationId.")

            for j in jobs:
                self._emit_status(
                    j.get("on_status"),
                    j["job_id"],
                    "generating",
                    "Generating image via Antigravity...",
                    conversation_id=conv_id,
                    batch_id=j["batch_id"],
                    plan_index=j["plan_index"],
                    retry_count=j["retry_count"],
                    prompt=j["prompt"],
                    user_request=j["user_request"],
                    aspect_ratio=j["aspect_ratio"],
                    resolution=j["resolution"],
                    model=j["model"],
                    backend="antigravity",
                )

            claimed_paths: set[str] = set()

            def _complete_job(idx: int, found: Path, child_cid: str = "") -> None:
                j = jobs[idx]
                stage_path: Path = j["stage_path"]
                target_path: Path = j["target_path"]
                stage_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(found, stage_path)
                try:
                    rel = str(target_path.relative_to(data_dir() / "outputs")).replace("\\", "/")
                except Exception:
                    rel = target_path.name
                duration_s = round(time.monotonic() - t0, 2)
                meta = {
                    "source": "nano_banana",
                    "backend": "antigravity",
                    "user_request": j["user_request"],
                    "prompt": j["prompt"],
                    "filename": target_path.name,
                    "relative_path": rel,
                    "detected_model": j["model"] or _MODEL_NAME,
                    "model_mode": j["model_mode"],
                    "antigravity_model": "flash_lite",
                    "subagent": "image-generator",
                    "aspect_ratio": j["aspect_ratio"],
                    "resolution": j["resolution"],
                    "reference_image": j["reference_image"],
                    "plan_index": j["plan_index"],
                    "batch_id": j["batch_id"],
                    "post_title": j["post_title"],
                    "job_name": j["job_name"],
                    "retry_count": j["retry_count"],
                    "duration_s": duration_s,
                    "job_id": j["job_id"],
                    "conversation_id": conv_id,
                    "child_conversation_ids": [child_cid] if child_cid else [],
                    "previous_conversation_id": j["previous_conversation_id"],
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                }
                if stage_path.suffix.lower() == ".png":
                    _embed_nano_banana_metadata(stage_path, dict(meta))
                target_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_target = target_path.with_suffix(".tmp")
                shutil.move(str(stage_path), str(tmp_target))
                os.replace(tmp_target, target_path)
                self._emit_status(
                    j.get("on_status"),
                    j["job_id"],
                    "done",
                    "Image generated.",
                    conversation_id=conv_id,
                    batch_id=j["batch_id"],
                    plan_index=j["plan_index"],
                    retry_count=j["retry_count"],
                    prompt=j["prompt"],
                    user_request=j["user_request"],
                    aspect_ratio=j["aspect_ratio"],
                    resolution=j["resolution"],
                    model=j["model"],
                    backend="antigravity",
                )
                if callable(j.get("on_image_done")):
                    j["on_image_done"]({
                        "job_id": j["job_id"],
                        "conversation_id": conv_id,
                        "batch_id": j["batch_id"],
                        "plan_index": j["plan_index"],
                        "retry_count": j["retry_count"],
                        "prompt": j["prompt"],
                        "user_request": j["user_request"],
                        "aspect_ratio": j["aspect_ratio"],
                        "resolution": j["resolution"],
                        "model": j["model"],
                        "backend": "antigravity",
                        "refused": False,
                        "files": [str(target_path)],
                        "path": str(target_path),
                        "filename": target_path.name,
                        "relative_path": rel,
                        "meta": meta,
                        "nano_banana_meta": meta,
                        "detected_model": meta["detected_model"],
                        "text": "",
                    })
                done_indices.add(idx)

            deadline = time.monotonic() + 900.0
            batch_start = time.monotonic()
            idle_since: float | None = None
            last_api_poll: float = 0.0
            last_quota_check: float = 0.0
            quota_hit: bool = False
            while time.monotonic() < deadline and not self._stop_event.is_set():
                time.sleep(0.5)

                # 1. Scan parent brain folder for images tagged with nb_item_N
                parent_brain = Path.home() / ".gemini" / "antigravity" / "brain" / conv_id
                if parent_brain.exists():
                    exts = {".png", ".jpg", ".jpeg", ".webp"}
                    parent_imgs = [
                        p for p in parent_brain.rglob("*")
                        if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0
                    ]
                    parent_imgs.sort(key=lambda p: p.stat().st_mtime)
                    for p in parent_imgs:
                        if str(p) in claimed_paths or not self._is_complete_image(p):
                            continue
                        m = re.search(r"nb_item_(\d+)", p.name, re.IGNORECASE)
                        if m:
                            cand = int(m.group(1)) - 1
                            if 0 <= cand < len(jobs) and cand not in done_indices:
                                claimed_paths.add(str(p))
                                _complete_job(cand, p)

                # 2. Check each mapped child's brain folder for a completed image
                for cid, idx in list(child_to_idx.items()):
                    if idx in done_indices:
                        continue
                    found = _find_newest_brain_image(cid)
                    if found is not None and str(found) not in claimed_paths and self._is_complete_image(found):
                        claimed_paths.add(str(found))
                        _complete_job(idx, found, cid)

                if len(done_indices) >= len(jobs):
                    break

                now_mono = time.monotonic()
                if (len(done_indices) > 0 or (now_mono - batch_start) >= 15.0) and (now_mono - last_quota_check) >= 3.5:
                    last_quota_check = now_mono
                    for t_cid in [conv_id] + list(child_ids):
                        t_path = Path.home() / ".gemini" / "antigravity" / "brain" / t_cid / ".system_generated" / "logs" / "transcript.jsonl"
                        if not t_path.exists():
                            continue
                        try:
                            t_text = t_path.read_text(encoding="utf-8", errors="replace")
                        except Exception:
                            continue
                        if is_agy_quota_error(t_text):
                            set_agy_cooldown("batch transcript quota limit")
                            logger.warning(
                                "[NanoBananaAntigravity] Batch %s hit AGY quota limit mid-batch — starting 4h cooldown and switching remaining jobs to WebView2.",
                                batch_id,
                            )
                            quota_hit = True
                            break
                    if quota_hit:
                        break

                if time.monotonic() - last_api_poll < 2.0:
                    continue
                last_api_poll = time.monotonic()

                g_ok, g_data, _ = _call_service("GetConversation", {"conversationId": conv_id}, timeout=10.0)
                if not g_ok:
                    continue
                conv = g_data.get("conversation") or g_data
                run_state = str((conv.get("state") or {}).get("runState") or "")

                children_active = False
                c_ok, c_data, _ = _call_service(
                    "ListConversations",
                    {"parentConversationId": conv_id, "includeArchived": True},
                    timeout=10.0,
                )
                if c_ok and isinstance(c_data, dict):
                    for child in c_data.get("conversations") or []:
                        if not isinstance(child, dict):
                            continue
                        cid = str(child.get("id") or child.get("conversationId") or "").strip()
                        if not cid:
                            continue
                        if cid not in child_ids:
                            child_ids.append(cid)
                        if cid not in child_to_idx:
                            label = str(child.get("title") or child.get("role") or "")
                            matched_idx: int | None = None
                            m = re.search(r"(?:Image\s*|#)(\d+)", label, re.IGNORECASE)
                            if m:
                                cand = int(m.group(1)) - 1
                                if 0 <= cand < len(jobs) and cand not in child_to_idx.values():
                                    matched_idx = cand
                            if matched_idx is None:
                                for cand in range(len(jobs)):
                                    if cand not in child_to_idx.values():
                                        matched_idx = cand
                                        break
                            if matched_idx is not None:
                                child_to_idx[cid] = matched_idx
                        c_run_state = str((child.get("state") or {}).get("runState") or "")
                        if c_run_state != "RUN_STATE_IDLE":
                            children_active = True

                if run_state == "RUN_STATE_IDLE" and not children_active:
                    now = time.monotonic()
                    if idle_since is None:
                        idle_since = now
                    elif now - idle_since >= 3.0:
                        break
                else:
                    idle_since = None

            if len(done_indices) < len(jobs) and not self._stop_event.is_set():
                parent_brain = Path.home() / ".gemini" / "antigravity" / "brain" / conv_id
                if parent_brain.exists():
                    exts = {".png", ".jpg", ".jpeg", ".webp"}
                    unclaimed = [
                        p for p in parent_brain.rglob("*")
                        if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0
                        and str(p) not in claimed_paths and self._is_complete_image(p)
                    ]
                    unclaimed.sort(key=lambda p: p.stat().st_mtime)
                    remaining_idxs = [i for i in range(len(jobs)) if i not in done_indices]
                    for p, idx in zip(unclaimed, remaining_idxs):
                        claimed_paths.add(str(p))
                        _complete_job(idx, p)

            if len(done_indices) < len(jobs) and not self._stop_event.is_set():
                transcript_cids = [conv_id] + list(child_ids)
                for t_cid in transcript_cids:
                    t_path = Path.home() / ".gemini" / "antigravity" / "brain" / t_cid / ".system_generated" / "logs" / "transcript.jsonl"
                    if not t_path.exists():
                        continue
                    try:
                        t_text = t_path.read_text(encoding="utf-8", errors="replace")
                    except Exception:
                        continue
                    if is_agy_quota_error(t_text):
                        set_agy_cooldown("batch transcript quota limit")
                        logger.warning(
                            "[NanoBananaAntigravity] Batch %s hit AGY quota limit — starting 4h cooldown.",
                            batch_id,
                        )
                        break

        except Exception as exc:
            err_msg = str(exc)
            logger.warning("[NanoBananaAntigravity] Batch %s failed (%s); falling back remaining jobs to WebView2.", batch_id, err_msg)
            if is_agy_quota_error(err_msg):
                set_agy_cooldown(err_msg)
        finally:
            release_agy_mute(batch_mute_id)
            if conv_id:
                _archive_conversation(conv_id)

        for idx, j in enumerate(jobs):
            if idx in done_indices:
                continue
            if self._stop_event.is_set():
                if callable(j.get("on_job_failed")):
                    try:
                        j["on_job_failed"]({
                            "job_id": j["job_id"],
                            "conversation_id": conv_id,
                            "batch_id": j["batch_id"],
                            "plan_index": j["plan_index"],
                            "error": "Antigravity image generation was cancelled.",
                            "backend": "antigravity",
                        })
                    except Exception:
                        pass
            else:
                logger.warning("[NanoBananaAntigravity] Batch job %s (#%d) did not complete in AGY; falling back to WebView2.", j["job_id"], idx + 1)
                _fb_single(
                    j,
                    "Antigravity limit reached — switching to Gemini Web..." if quota_hit else "Antigravity unavailable/refused — trying WebView2...",
                )

    def _run_job_thread(
        self,
        job_id: str,
        prompt: str,
        user_request: str,
        aspect_ratio: str,
        resolution: str,
        model: str,
        model_mode: str,
        reference_image: str,
        plan_index: int | None,
        batch_id: str,
        previous_conversation_id: str,
        retry_count: int,
        post_title: str,
        job_name: str,
        output_dir: str | Path | None,
        stage_path: Path,
        target_path: Path,
        on_image_done: Callable[[dict[str, Any]], None] | None,
        on_job_failed: Callable[[dict[str, Any]], None] | None,
        on_status: Callable[[dict[str, Any]], None] | None,
        thinking_level: str = "",
    ) -> None:
        t0 = time.monotonic()
        conv_id = ""
        child_ids: list[str] = []
        last_refusal = ""
        status_ctx = {
            "batch_id": batch_id,
            "plan_index": plan_index,
            "retry_count": retry_count,
            "prompt": prompt,
            "user_request": user_request,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "model": model,
            "backend": "antigravity",
        }
        acquire_agy_mute(job_id)
        try:
            self._emit_status(on_status, job_id, "starting", "Starting Antigravity image generation...", **status_ctx)
            cfg = _load_bridge_config()
            extra_parts: list[str] = []
            if aspect_ratio:
                extra_parts.append(f"Aspect ratio: {aspect_ratio}.")
            if resolution:
                extra_parts.append(f"Target resolution/quality: {resolution}.")
            if reference_image:
                extra_parts.append(f"Reference image file: {reference_image}.")
            extra_block = ("\n" + "\n".join(extra_parts) + "\n") if extra_parts else "\n"
            instruction = (
                f"You MUST ONLY use the image-generator subagent to create the image. "
                f"NEVER write, draw, or synthesize a placeholder, blank, or solid-color image using Python, Pillow, or any other tool. "
                f"If image-generator refuses or fails, do NOT create any file — simply reply with REFUSED and the reason.\n\n"
                f"Call image-generator immediately with this prompt and reply DONE once it returns — do NOT waste a turn copying or moving the file.\n"
                f"{extra_block}\n"
                f"Prompt:\n{prompt}\n\n"
                f"Do not ask questions."
            )
            create_payload: dict[str, Any] = {
                "title": "Nano Banana Image",
                "model": "flash_lite",
                "tags": ["nano-banana-auto"],
                "prompt": [{"text": instruction}],
            }
            if cfg["project_id"]:
                create_payload["projectId"] = cfg["project_id"]

            ok, data, err = _call_service("CreateConversation", create_payload, timeout=20.0)
            if not ok:
                raise RuntimeError(err or "Failed to create Antigravity conversation.")

            conv_id = str(
                (data.get("conversation") or {}).get("id")
                or data.get("id")
                or data.get("conversationId")
                or (data.get("conversation") or {}).get("conversationId")
                or ""
            ).strip()
            if not conv_id:
                raise RuntimeError("Antigravity CreateConversation did not return a conversationId.")

            self._emit_status(
                on_status, job_id, "generating", "Generating image via Antigravity...",
                conversation_id=conv_id, **status_ctx,
            )
            last_stage = "generating"
            last_msg = "Generating image via Antigravity..."
            deadline = time.monotonic() + 900.0
            batch_start = time.monotonic()
            idle_since: float | None = None
            last_api_poll: float = 0.0
            last_quota_check: float = 0.0
            quota_hit: bool = False
            while time.monotonic() < deadline and not self._stop_event.is_set():
                time.sleep(0.5)
                if self._is_complete_image(stage_path):
                    break
                brain_found = False
                for scan_id in [conv_id, *child_ids]:
                    found = _find_newest_brain_image(scan_id)
                    if found is not None and self._is_complete_image(found):
                        stage_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(found, stage_path)
                        brain_found = True
                        break
                if brain_found:
                    break

                prog = _read_transcript_progress(conv_id, child_ids)
                if prog["refusal_reason"]:
                    last_refusal = prog["refusal_reason"]
                if prog["stage"] and (prog["stage"] != last_stage or prog["message"] != last_msg):
                    last_stage = prog["stage"]
                    last_msg = prog["message"]
                    self._emit_status(
                        on_status, job_id, last_stage, last_msg,
                        conversation_id=conv_id, **status_ctx,
                    )

                if time.monotonic() - last_api_poll < 2.0:
                    continue
                last_api_poll = time.monotonic()

                g_ok, g_data, g_err = _call_service(
                    "GetConversation",
                    {"conversationId": conv_id},
                    timeout=10.0,
                )
                if not g_ok:
                    logger.debug("[NanoBananaAntigravity] GetConversation poll error: %s", g_err)
                    continue
                conv = g_data.get("conversation") or g_data
                state = conv.get("state") or {}
                run_state = str(state.get("runState") or "")

                children_active = False
                c_ok, c_data, c_err = _call_service(
                    "ListConversations",
                    {"parentConversationId": conv_id, "includeArchived": True},
                    timeout=10.0,
                )
                if c_ok and isinstance(c_data, dict):
                    for child in c_data.get("conversations") or []:
                        if not isinstance(child, dict):
                            continue
                        cid = str(child.get("id") or child.get("conversationId") or "").strip()
                        if cid and cid not in child_ids:
                            child_ids.append(cid)
                        c_state = child.get("state") or {}
                        c_run_state = str(c_state.get("runState") or "")
                        if c_run_state != "RUN_STATE_IDLE":
                            children_active = True
                elif not c_ok:
                    logger.debug("[NanoBananaAntigravity] ListConversations poll error: %s", c_err)

                if run_state == "RUN_STATE_IDLE" and not children_active:
                    now = time.monotonic()
                    if idle_since is None:
                        idle_since = now
                    elif now - idle_since >= 3.0:
                        break
                else:
                    idle_since = None

            if len(done_indices) < len(jobs) and not self._stop_event.is_set():
                parent_brain = Path.home() / ".gemini" / "antigravity" / "brain" / conv_id
                if parent_brain.exists():
                    exts = {".png", ".jpg", ".jpeg", ".webp"}
                    unclaimed = [
                        p for p in parent_brain.rglob("*")
                        if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0
                        and str(p) not in claimed_paths and self._is_complete_image(p)
                    ]
                    unclaimed.sort(key=lambda p: p.stat().st_mtime)
                    remaining_idxs = [i for i in range(len(jobs)) if i not in done_indices]
                    for p, idx in zip(unclaimed, remaining_idxs):
                        claimed_paths.add(str(p))
                        _complete_job(idx, p)
            else:
                if self._stop_event.is_set():
                    raise RuntimeError("Antigravity image generation was cancelled.")
                raise RuntimeError("Antigravity image generation timed out after 900s.")

            self._emit_status(
                on_status, job_id, "saving", "Saving generated image...",
                conversation_id=conv_id, **status_ctx,
            )
            if not stage_path.exists() or stage_path.stat().st_size == 0:
                candidates = []
                for scan_id in [conv_id, *child_ids]:
                    found = _find_newest_brain_image(scan_id)
                    if found is not None:
                        candidates.append(found)
                if not candidates:
                    prog = _read_transcript_progress(conv_id, child_ids)
                    if prog["refusal_reason"]:
                        last_refusal = prog["refusal_reason"]
                    raise RuntimeError(last_refusal or f"No generated image found at {stage_path} or in Antigravity brain/{conv_id}.")
                newest = max(candidates, key=lambda p: p.stat().st_mtime)
                stage_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(newest, stage_path)

            if stage_path.stat().st_size < 30000:
                prog = _read_transcript_progress(conv_id, child_ids)
                if prog["refusal_reason"]:
                    last_refusal = prog["refusal_reason"]
                raise RuntimeError(last_refusal or "Antigravity image-generator refused or returned a blank placeholder image.")

            try:
                rel = str(target_path.relative_to(data_dir() / "outputs")).replace("\\", "/")
            except Exception:
                rel = target_path.name

            duration_s = round(time.monotonic() - t0, 2)
            meta = {
                "source": "nano_banana",
                "backend": "antigravity",
                "user_request": user_request,
                "prompt": prompt,
                "filename": target_path.name,
                "relative_path": rel,
                "detected_model": model or _MODEL_NAME,
                "model_mode": model_mode,
                "antigravity_model": "flash_lite",
                "subagent": "image-generator",
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
                "reference_image": reference_image,
                "plan_index": plan_index,
                "batch_id": batch_id,
                "post_title": post_title,
                "job_name": job_name,
                "retry_count": retry_count,
                "duration_s": duration_s,
                "job_id": job_id,
                "conversation_id": conv_id,
                "child_conversation_ids": child_ids,
                "previous_conversation_id": previous_conversation_id,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            if stage_path.suffix.lower() == ".png":
                _embed_nano_banana_metadata(stage_path, dict(meta))

            target_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_target = target_path.with_suffix(".tmp")
            shutil.move(str(stage_path), str(tmp_target))
            os.replace(tmp_target, target_path)

            self._emit_status(
                on_status, job_id, "done", "Image generated.",
                conversation_id=conv_id, **status_ctx,
            )
            if callable(on_image_done):
                on_image_done({
                    "job_id": job_id,
                    "conversation_id": conv_id,
                    "batch_id": batch_id,
                    "plan_index": plan_index,
                    "retry_count": retry_count,
                    "prompt": prompt,
                    "user_request": user_request,
                    "aspect_ratio": aspect_ratio,
                    "resolution": resolution,
                    "model": model,
                    "backend": "antigravity",
                    "refused": False,
                    "files": [str(target_path)],
                    "path": str(target_path),
                    "filename": target_path.name,
                    "relative_path": rel,
                    "meta": meta,
                    "nano_banana_meta": meta,
                    "detected_model": meta["detected_model"],
                    "text": "",
                })
        except Exception as exc:
            err_msg = str(exc)
            is_cancelled = self._stop_event.is_set() or ("cancelled" in err_msg.lower())
            if not is_cancelled:
                if is_agy_quota_error(err_msg):
                    _rem_s, human = set_agy_cooldown(err_msg)
                    logger.warning(
                        "[NanoBananaAntigravity] Job %s hit quota limit (%s); falling back to WebView2.",
                        job_id,
                        human,
                    )
                    fb_msg = f"Antigravity limit reached (resets in {human}) — trying WebView2..."
                else:
                    logger.warning(
                        "[NanoBananaAntigravity] Job %s failed/refused (%s); falling back to WebView2.",
                        job_id,
                        err_msg,
                    )
                    fb_msg = "Antigravity unavailable/refused — trying WebView2..."
                self._emit_status(
                    on_status,
                    job_id,
                    "starting",
                    fb_msg,
                    conversation_id=conv_id,
                    batch_id=batch_id,
                    plan_index=plan_index,
                    retry_count=retry_count,
                    prompt=prompt,
                    user_request=user_request,
                    aspect_ratio=aspect_ratio,
                    resolution=resolution,
                    model=model,
                    backend="webview2",
                )
                release_agy_mute(job_id)
                try:
                    self._fallback_to_webview2(
                        job_id=job_id,
                        prompt=prompt,
                        user_request=user_request,
                        aspect_ratio=aspect_ratio,
                        resolution=resolution,
                        model=model,
                        reference_image=reference_image or None,
                        plan_index=plan_index,
                        batch_id=batch_id,
                        retry_count=retry_count,
                        model_mode=str(model_mode or load_nano_banana_settings().get("model_mode") or "").strip(),
                        thinking_level=str(thinking_level or load_nano_banana_settings().get("thinking_level") or "").strip(),
                        output_dir=output_dir,
                        on_image_done=on_image_done,
                        on_job_failed=on_job_failed,
                        on_status=on_status,
                    )
                except Exception as fb_exc:
                    logger.exception("[NanoBananaAntigravity] Fallback to WebView2 failed for %s: %s", job_id, fb_exc)
                    if callable(on_job_failed):
                        try:
                            on_job_failed({
                                "job_id": job_id,
                                "error": f"WebView2 fallback failed: {fb_exc}",
                                "backend": "webview2",
                            })
                        except Exception:
                            pass
                return

            is_refused = bool(last_refusal) or any(
                m in err_msg.lower() for m in ("refused", "cannot generate", "unable to generate", "safety", "policy", "violates")
            )
            logger.error("[NanoBananaAntigravity] Job %s failed: %s", job_id, err_msg)
            self._emit_status(
                on_status, job_id, "error", err_msg,
                conversation_id=conv_id, refused=is_refused, **status_ctx,
            )
            if callable(on_job_failed):
                try:
                    on_job_failed({
                        "job_id": job_id,
                        "conversation_id": conv_id,
                        "batch_id": batch_id,
                        "plan_index": plan_index,
                        "retry_count": retry_count,
                        "prompt": prompt,
                        "user_request": user_request,
                        "aspect_ratio": aspect_ratio,
                        "resolution": resolution,
                        "model": model,
                        "backend": "antigravity",
                        "refused": is_refused,
                        "error": err_msg,
                    })
                except Exception:
                    pass
        finally:
            release_agy_mute(job_id)
            try:
                stage_path.unlink(missing_ok=True)
            except Exception:
                pass
            if conv_id:
                _archive_conversation(conv_id)
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id]["finished"] = True


def get_nano_banana_subagent() -> NanoBananaAntigravitySubagent:
    """Return the process-wide NanoBananaAntigravitySubagent singleton."""
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        if _SUBAGENT is None:
            _SUBAGENT = NanoBananaAntigravitySubagent()
        return _SUBAGENT


def show_job_window(job_id: str) -> dict[str, Any]:
    """Not applicable for Antigravity bridge."""
    return get_nano_banana_subagent().show_job_window(job_id)


def close_nano_banana_browser() -> None:
    """Shut down the Antigravity Nano Banana subagent."""
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        sub = _SUBAGENT
        _SUBAGENT = None
    if sub is not None:
        sub.shutdown()
    force_unmute_agy()


async def generate_image(
    prompt: str,
    reference_image: str | None = None,
    model_mode: str | None = None,
    aspect_ratio: str = "",
    resolution: str = "",
    thinking_level: str | None = None,
    new_chat: bool = True,
    status_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Single-shot image generation via Antigravity ConversationService."""
    loop = asyncio.get_running_loop()
    done_ev = asyncio.Event()
    result: dict[str, Any] = {
        "ok": False,
        "text": "",
        "files": [],
        "path": None,
        "filename": None,
        "relative_path": None,
        "nano_banana_meta": None,
        "detected_model": _MODEL_NAME,
        "error": None,
    }

    def _on_done(ev: dict[str, Any]) -> None:
        result["ok"] = True
        result["files"] = list(ev.get("files") or [])
        result["path"] = ev.get("path")
        result["filename"] = ev.get("filename")
        result["relative_path"] = ev.get("relative_path")
        result["nano_banana_meta"] = ev.get("nano_banana_meta")
        result["detected_model"] = ev.get("detected_model") or _MODEL_NAME
        loop.call_soon_threadsafe(done_ev.set)

    def _on_fail(ev: dict[str, Any]) -> None:
        result["ok"] = False
        result["error"] = ev.get("error") or "Generation failed"
        loop.call_soon_threadsafe(done_ev.set)

    get_nano_banana_subagent().enqueue(
        prompt=prompt,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
        reference_image=reference_image,
        model=model_mode or _MODEL_NAME,
        thinking_level=str(thinking_level or ""),
        new_chat=new_chat,
        on_image_done=_on_done,
        on_job_failed=_on_fail,
        on_status=status_cb,
    )
    await done_ev.wait()
    return result
