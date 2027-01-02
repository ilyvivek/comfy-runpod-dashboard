"""Facts about every finished generation (GPU, times, cost) and the Details payload.

A small JSON store (generation_facts.json) keyed by the file's path inside the outputs
folder ("<date folder>/<name>"). Recording is best-effort: every public function catches
its own errors and only logs, so it can never break, delay or fail a generation or a save.
Old files have no entry: their machine/time/cost fields stay null, never guessed.
Money here is display only.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("generation_facts")

FACTS_FILENAME = "generation_facts.json"
_LOCK = threading.RLock()
_CACHE: dict[str, Any] = {"stamp": None, "data": {}}
_PROBES: dict[tuple[str, int, int], dict[str, Any]] = {}

_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".gif"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_PARAM_KEYS = ("prompt", "negative_prompt", "seed", "steps", "cfg", "denoise", "quality", "post_title", "intent", "frames", "fps")
_PROVIDERS = {"runpod_pod": "RunPod", "runpod_serverless": "RunPod Serverless", "modal": "Modal", "vast": "Vast.ai"}
_NOTE_POD = "Render time only (not boot or idle pod time)."
_NOTE_SERVERLESS = "Estimated from the listed serverless rate; render time only (not boot or idle time)."
_NOTE_API = "Made through your Google subscription; no separate charge per picture."


# ------------------------------------------------------------------ the store

def _store_path() -> Path:
    from backend.data_paths import data_file
    return data_file(FACTS_FILENAME)


def key_for(path: Path | str) -> str:
    """The store key of one output: its path inside the outputs folder."""
    from backend.config import OUTPUT_DIR
    p = Path(path)
    try:
        return p.resolve().relative_to(Path(OUTPUT_DIR).resolve()).as_posix()
    except (ValueError, OSError):
        return f"{p.parent.name}/{p.name}"


def _load_unlocked() -> dict[str, Any]:
    f = _store_path()
    try:
        st = f.stat()
    except FileNotFoundError:
        _CACHE.update(stamp=None, data={})
        return _CACHE["data"]
    stamp = (str(f), st.st_mtime_ns, st.st_size)
    if _CACHE["stamp"] == stamp:
        return _CACHE["data"]
    raw = f.read_text(encoding="utf-8")  # a read error must not look like an empty store
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except ValueError as exc:
        keep = f.with_name(f"{f.stem}.corrupt-{int(time.time())}.json")
        shutil.copy2(f, keep)
        logger.warning("[GenFacts] %s is unreadable (%s); kept a copy as %s and starting fresh.", f.name, exc, keep.name)
        data = {}
    _CACHE.update(stamp=stamp, data=data)
    return data


def _save_unlocked(data: dict[str, Any]) -> None:
    f = _store_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    _CACHE["stamp"] = None
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    for attempt in range(5):   # another program (a virus scanner, a backup) can hold the file for a moment
        try:
            os.replace(tmp, f)
            break
        except OSError as exc:
            if attempt == 4:
                raise
            logger.info("[GenFacts] %s is busy (%s); trying again (%d of 5).", f.name, exc, attempt + 2)
            time.sleep(0.05 * (attempt + 1))


def record(path: Path | str, facts: dict[str, Any], replace: bool = False) -> bool:
    """Merge facts (None values are skipped) into the entry of one output."""
    try:
        key = key_for(path)
        clean = {k: v for k, v in (facts or {}).items() if v not in (None, "", {}, [])}
        with _LOCK:
            data = dict(_load_unlocked())
            entry = {} if replace else dict(data.get(key) or {})
            entry.update(clean)
            data[key] = entry
            _save_unlocked(data)
        logger.info("[GenFacts] Recorded %s: %s", key, {k: v for k, v in clean.items() if k not in ("params", "shots")}
                    | ({"shots": len(clean["shots"])} if "shots" in clean else {}))
        return True
    except Exception as exc:
        logger.warning("[GenFacts] Could not record facts for %s: %s", path, exc)
        return False


def get(path: Path | str) -> dict[str, Any] | None:
    try:
        key = key_for(path)
        with _LOCK:
            data = _load_unlocked()
            entry = data.get(key)
            if entry is None and "_ungraded." in key:
                entry = data.get(key.replace("_ungraded.", "."))
        return dict(entry) if isinstance(entry, dict) else None
    except Exception as exc:
        logger.warning("[GenFacts] Could not read facts for %s: %s", path, exc)
        return None


def _timing_only(entry: dict[str, Any]) -> dict[str, Any] | None:
    """The anonymous numbers of a deleted render: no prompt, names, references or file contents."""
    timing = entry.get("timing") or {}
    if not (timing or entry.get("gen_secs") or (entry.get("machine") or {}).get("provider") == "Google"):
        return None
    kept = {k: entry[k] for k in ("requested_at", "started_at", "finished_at", "saved_at", "gen_secs") if k in entry}
    for field, names in (("machine", ("gpu", "provider")), ("params", ("steps", "frames"))):
        values = {k: v for k, v in (entry.get(field) or {}).items() if k in names}
        if values:
            kept[field] = values
    if timing:
        kept["timing"] = dict(timing)
    kept["deleted"] = True
    return kept


def remove(path: Path | str) -> None:
    try:
        key = key_for(path)
        with _LOCK:
            data = dict(_load_unlocked())
            entry = data.pop(key, None)
            if entry is not None:
                kept = _timing_only(entry)
                if kept:  # the time estimates still learn from a deleted render
                    data[f"_deleted/{uuid.uuid4().hex}{Path(key).suffix.lower()}"] = kept
                _save_unlocked(data)
                logger.info("[GenFacts] Removed the entry of %s.", key)
    except Exception as exc:
        logger.warning("[GenFacts] Could not remove facts for %s: %s", path, exc)


def rename(src: Path | str, dst: Path | str) -> None:
    """A file was moved: move its facts and its recipe / title sidecars with it."""
    try:
        src, dst = Path(src), Path(dst)
        for suffix in (".recipe.json", ".json"):
            old, new = src.with_name(src.name + suffix), dst.with_name(dst.name + suffix)
            new.unlink(missing_ok=True)  # never leave another clip's sidecar on the new name
            if old.is_file():
                os.replace(old, new)
        with _LOCK:
            data = dict(_load_unlocked())
            old_key, new_key = key_for(src), key_for(dst)
            stale = data.pop(new_key, None)
            entry = data.pop(old_key, None)
            if entry is not None:
                data[new_key] = entry
            if entry is not None or stale is not None:
                _save_unlocked(data)
                logger.info("[GenFacts] Moved the entry %s -> %s.", old_key, new_key)
    except Exception as exc:
        logger.warning("[GenFacts] Could not move the facts of %s: %s", src, exc)


def delete_output(path: Path | str) -> None:
    """An output file was really deleted: drop its sidecars and facts."""
    p = Path(path)
    for suffix in (".recipe.json", ".json"):
        try:
            p.with_name(p.name + suffix).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("[GenFacts] Could not delete the %s sidecar of %s: %s", suffix, p.name, exc)
    remove(p)


# ------------------------------------------------------------------ recording

def pod_snapshot(state: Any) -> dict[str, Any]:
    """The machine that is running a job right now (call when the job is submitted)."""
    try:
        label = str(state.gpu_label or state.gpu_id or "")
        vram = re.search(r"(\d+)\s*(?:-\s*\d+\s*)?GB", label)
        provider = str(state.provider or "")
        return {
            "gpu": label.split(" · ")[0].strip() or None,
            "vram_gb": int(vram.group(1)) if vram else None,
            "provider": _PROVIDERS.get(provider, provider) or None,
            "provider_key": provider or None,
            "cloud": str(state.cloud_type or "").title() if str(state.cloud_type or "").upper() in ("SECURE", "COMMUNITY") else None,
            "cost_per_hr": float(state.cost_per_hr) if state.cost_per_hr else None,
        }
    except Exception as exc:
        logger.warning("[GenFacts] Could not read the pod's details: %s", exc)
        return {}


def record_render(files: list[Any], prompt_id: str, machine: dict[str, Any], params: dict[str, Any], requested_at: float) -> None:
    """Called once the files of one ComfyUI prompt are saved on this computer."""
    try:
        from backend.comfy_client import get_prompt_times
        t = get_prompt_times(prompt_id)
        files = [Path(f) for f in files or []]
        if not files:
            return
        secs, rate = t.get("exec_secs") or 0.0, (machine or {}).get("cost_per_hr")
        cost = None
        if secs > 0 and rate:
            serverless = machine.get("provider_key") in ("runpod_serverless", "modal")
            note = _NOTE_SERVERLESS if serverless else _NOTE_POD
            if len(files) > 1:
                note += f" The job made {len(files)} files; its cost is split evenly between them."
            cost = {"amount_usd": round(secs / 3600.0 * rate / len(files), 6),
                    "basis": "serverless" if serverless else "gpu_time", "note": note, "partial": False}
        for f in files:
            record(f, {
                "machine": {k: v for k, v in (machine or {}).items() if k != "provider_key" and v is not None},
                "requested_at": requested_at or None,
                "accepted_at": t.get("accepted_at") or None,
                "started_at": t.get("exec_started_at") or None,
                "finished_at": t.get("exec_finished_at") or None,
                "gen_secs": secs or None,
                "saved_at": time.time(),
                "cost": cost,
                "params": {k: params[k] for k in _PARAM_KEYS if (params or {}).get(k) not in (None, "")},
            }, replace=True)
    except Exception as exc:
        logger.warning("[GenFacts] Could not record the render facts: %s", exc)


def record_job(job: Any) -> None:
    """Add what only the queue knows (when the job was asked for) to its files' entries."""
    try:
        for f in list(job.output_files or []):
            record(f, {"requested_at": job.created_at or None})
    except Exception as exc:
        logger.warning("[GenFacts] Could not record the queue facts: %s", exc)


def record_api_image(files: list[Any], requested_at: float = 0.0, started_at: float = 0.0) -> None:
    """A Nano Banana (Google) picture: no GPU, no per-picture charge."""
    try:
        now = time.time()
        for f in files or []:
            record(f, {"machine": {"provider": "Google"}, "requested_at": requested_at or None,
                       "started_at": started_at or None, "finished_at": now if started_at else None, "saved_at": now,
                       "cost": {"amount_usd": None, "basis": "included", "note": _NOTE_API, "partial": False}})
    except Exception as exc:
        logger.warning("[GenFacts] Could not record the Nano Banana facts: %s", exc)


def _film_shot_snapshot(shot: dict[str, Any]) -> dict[str, Any]:
    """One film shot: its clip's facts and recipe, as they are on disk now."""
    from backend.film_store import to_abs
    out: dict[str, Any] = {"shot": shot.get("shot")}
    for rel in (shot.get("clip_file"), shot.get("orig_clip")):
        p = to_abs(rel or "")
        if not p:
            continue
        if "facts" not in out and get(p):
            out["facts"] = get(p)
        if "summary" not in out:
            summary, graph = _sidecar(p)
            if summary or graph:
                out["summary"] = summary
                out["models"] = _graph_models(graph) or _summary_models(summary)
                out["loras"] = _loras(summary, graph)
    return out


def record_film(rec: dict[str, Any], final: Path | str) -> None:
    """A long video was joined (or re-joined): keep its shots' facts, so they survive deleting the clips."""
    try:
        record(final, {"shots": [_film_shot_snapshot(s) for s in rec.get("shots") or []], "saved_at": time.time()}, replace=True)
    except Exception as exc:
        logger.warning("[GenFacts] Could not record the joined film's facts: %s", exc)


# ------------------------------------------------------------------ reading what is on disk

def _text(v: Any) -> str | None:
    return v.strip() or None if isinstance(v, str) else None


def _num(v: Any) -> float | int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _sidecar(p: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        from backend.image_metadata import read_output_recipe_sidecar
        side = read_output_recipe_sidecar(p) or {}
        return dict(side.get("summary") or {}), dict(side.get("graph") or {})
    except Exception:
        return {}, {}


def _base_name(v: Any) -> str:
    return str(v).replace("\\", "/").rsplit("/", 1)[-1]


def _graph_models(graph: dict[str, Any] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in (graph or {}).values():
        if not isinstance(node, dict):
            continue
        ctype = str(node.get("class_type") or "")
        for key, value in (node.get("inputs") or {}).items():
            if not isinstance(value, str) or not value or value == "None":
                continue
            if key in ("ckpt_name", "unet_name"):
                role = "Main model"
            elif re.fullmatch(r"clip_name\d?", key):
                role = "Image encoder" if "Vision" in ctype else "Text encoder"
            elif key == "vae_name":
                role = "VAE"
            elif key == "control_net_name":
                role = "ControlNet"
            elif key == "model_name" and "Upscale" in ctype:
                role = "Upscaler"
            elif key in ("model_name", "ckpt_name") and ("VFI" in ctype or "Interpolat" in ctype):
                role = "Frame interpolation"
            else:
                continue
            name = _base_name(value)
            if name not in seen:
                seen.add(name)
                out.append({"name": name, "role": role})
    return out


def _summary_models(summary: dict[str, Any]) -> list[dict[str, str]]:
    roles = {"checkpoint": "Main model", "diffusion model": "Main model", "text encoder": "Text encoder", "vae": "VAE"}
    return [{"name": str(m.get("name")), "role": roles.get(str(m.get("type")), str(m.get("type") or "Model").capitalize())}
            for m in summary.get("models") or [] if isinstance(m, dict) and m.get("name")]


def _loras(summary: dict[str, Any], graph: dict[str, Any] | None) -> list[dict[str, Any]]:
    clip: dict[str, Any] = {}
    for node in (graph or {}).values():
        inputs = node.get("inputs") or {} if isinstance(node, dict) else {}
        if isinstance(inputs.get("lora_name"), str):
            clip[_base_name(inputs["lora_name"])] = _num(inputs.get("strength_clip"))
    return [{"name": str(x.get("name")), "strength": _num(x.get("strength")), "strength_clip": clip.get(str(x.get("name")))}
            for x in summary.get("loras") or [] if isinstance(x, dict) and x.get("name")]


def _graph_value(graph: dict[str, Any] | None, *keys: str) -> Any:
    for node in (graph or {}).values():
        inputs = node.get("inputs") or {} if isinstance(node, dict) else {}
        for k in keys:
            if isinstance(inputs.get(k), (int, float, str)):
                return inputs[k]
    return None


def _probe(p: Path, size: int, mtime_ns: int) -> dict[str, Any]:
    """Size / length / sound of a picture or video, cached in memory per file version."""
    key = (str(p), size, mtime_ns)
    if key in _PROBES:
        return _PROBES[key]
    out: dict[str, Any] = {}
    try:
        if p.suffix.lower() in _IMAGE_EXTS or p.suffix.lower() == ".gif":
            from PIL import Image
            with Image.open(p) as img:
                out["width"], out["height"] = img.size
        else:
            from backend.video_stitch import _probe_size, _probe_video, ffmpeg_exe
            exe = ffmpeg_exe()
            if exe:
                w, h = _probe_size(exe, p)
                fps, frames, audio = _probe_video(exe, p)
                out = {"width": w or None, "height": h or None, "fps": fps or None, "frames": frames or None,
                       "has_audio": audio if (w or fps) else None,
                       "seconds": round(frames / fps, 3) if fps and frames else None}
    except Exception as exc:
        logger.info("[GenFacts] Could not read the size of %s: %s", p.name, exc)
    if len(_PROBES) > 500:
        _PROBES.clear()
    _PROBES[key] = out
    return out


def _film_of(p: Path) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    """(film record, "film" | "clip", shot) for a file that belongs to a long video."""
    from backend.film_store import find_group_by_file, load_film
    rel = key_for(p)
    group = find_group_by_file(rel)
    rec = load_film(group) if group else None
    if not rec:
        return None, "", None
    for s in rec.get("shots") or []:
        if rel in (s.get("clip_file"), s.get("final_clip_file")):
            # A one-shot film's final file IS its only clip: it is a plain video.
            return rec, "clip", s
    if rel in (rec.get("final_file"), rec.get("ungraded_file"), rec.get("draft_file")):
        return rec, "film", None
    return None, "", None


def _nano_meta(p: Path) -> dict[str, Any]:
    """The nano_banana_meta chunk of a Google picture ({} for every other file)."""
    if p.suffix.lower() != ".png":
        return {}
    try:
        from backend.image_metadata import _read_png_text_chunks
        meta = json.loads(_read_png_text_chunks(p).get("nano_banana_meta") or "{}")
        return meta if isinstance(meta, dict) else {}
    except Exception as exc:
        logger.info("[GenFacts] Nano Banana details of %s unavailable: %s", p.name, exc)
        return {}


def _experiment(summary: dict[str, Any], name: str) -> dict[str, Any] | None:
    link = summary.get("experiment")
    if not isinstance(link, dict):
        return None
    group_id = str(link.get("group") or link.get("group_id") or "")
    title = value = None
    try:
        from backend import experiments
        for g in experiments.load_history().get("groups") or []:
            if str(g.get("group_id")) == group_id:
                title = _text(g.get("title"))
                value = next((i.get("value") for i in g.get("images") or [] if i.get("filename") == name), None)
    except Exception as exc:
        logger.info("[GenFacts] Experiment history unavailable: %s", exc)
    return {"group_id": group_id or None, "title": title, "variable": link.get("variable") or None,
            "role": link.get("role") or None, "value": value}


def _feedback(p: Path) -> dict[str, Any] | None:
    try:
        if p.suffix.lower() == ".png":
            from backend.image_metadata import cached_gallery_info
            return (cached_gallery_info(p) or {}).get("feedback") or None
        from backend.model_tracking import _tracking_path
        data = json.loads(_tracking_path().read_text(encoding="utf-8"))
        for g in reversed(data.get("generations") or []):
            if _base_name(g.get("output")) == p.name and g.get("feedback"):
                return g["feedback"]
    except FileNotFoundError:
        pass
    except Exception as exc:
        logger.info("[GenFacts] Feedback for %s unavailable: %s", p.name, exc)
    return None


def _published(name: str) -> dict[str, Any] | None:
    try:
        from backend.civitai_published import load_published
        entry = load_published().get(name)
        if entry:
            return {"post_url": entry.get("post_url") or None, "published_at": entry.get("published_at") or None}
    except Exception as exc:
        logger.info("[GenFacts] Published state unavailable: %s", exc)
    return None


def _diff(a: Any, b: Any) -> float | None:
    a, b = _num(a), _num(b)
    return round(b - a, 2) if a and b and b >= a else None


def _times(f: dict[str, Any]) -> dict[str, Any]:
    out = {k: f.get(k) for k in ("requested_at", "started_at", "finished_at", "gen_secs")}
    out["queue_secs"] = _diff(f.get("requested_at"), f.get("accepted_at"))
    out["prep_secs"] = _diff(f.get("accepted_at"), f.get("started_at"))
    out["save_secs"] = _diff(f.get("finished_at"), f.get("saved_at"))
    out["total_secs"] = _diff(f.get("requested_at"), f.get("saved_at"))
    return out


def _combine(values: list[Any]) -> Any:
    # a wired workflow input arrives as a list: it is not a value to show
    found = list(dict.fromkeys(v for v in values if v is not None and not isinstance(v, (list, dict))))
    if not found:
        return None
    return found[0] if len(found) == 1 else ", ".join(str(v) for v in found)


def _long_video(rec: dict[str, Any] | None, stored: dict[str, Any], d: dict[str, Any]) -> None:
    """Fill a joined film's payload from film.json, its shots' recipes and the facts store."""
    saved = {s.get("shot"): s for s in stored.get("shots") or []}
    film_shots = (rec or {}).get("shots") or []
    if not film_shots:
        film_shots = [{"shot": s.get("shot")} for s in stored.get("shots") or []]
    shots, snaps = [], []
    for s in film_shots:
        old = saved.get(s.get("shot")) or {}
        snap = {**old, **_film_shot_snapshot(s)} if rec else old
        snaps.append(snap)
        facts, summary = snap.get("facts") or {}, snap.get("summary") or {}
        cost = (facts.get("cost") or {}).get("amount_usd")
        shots.append({
            "index": s.get("shot"), "seconds": _num(s.get("seconds")), "model": _text(s.get("model")),
            "seed": _num(s.get("seed") if s.get("seed") not in (None, "") else summary.get("seed")),
            "prompt": _text(s.get("prompt")) or _text(summary.get("positive")),
            "gen_secs": facts.get("gen_secs"), "gpu": (facts.get("machine") or {}).get("gpu"), "cost_usd": cost,
        })
    n = len(shots)
    models = {(m["name"], m["role"]): m for s in snaps for m in s.get("models") or []}
    loras = {(x["name"], x["strength"], x["strength_clip"]): x for s in snaps for x in s.get("loras") or []}
    d["models"], d["loras"] = list(models.values()), list(loras.values())
    machines = [(s.get("facts") or {}).get("machine") or {} for s in snaps]
    for k in d["machine"]:
        value = _combine([m.get(k) for m in machines])
        d["machine"][k] = None if isinstance(value, str) and k in ("vram_gb", "cost_per_hr") else value
    facts = [s.get("facts") or {} for s in snaps]
    for key, pick in (("requested_at", min), ("started_at", min), ("finished_at", max), ("gen_secs", sum)):
        values = [f.get(key) for f in facts]
        d["times"][key] = pick(values) if values and all(values) else None
    known = [x["cost_usd"] for x in shots if x["cost_usd"] is not None]
    if known:
        bases = [(s.get("facts") or {}).get("cost", {}).get("basis") for s in snaps]
        note = "Sum of the clips' render time (not boot or idle time)."
        if len(known) < n:
            note = f"{len(known)} of {n} clips recorded. " + note
        d["cost"] = {"amount_usd": round(sum(known), 6), "basis": "serverless" if "serverless" in bases else "gpu_time",
                     "note": note, "partial": len(known) < n}
    d["video"]["shots"] = shots
    d["prompts"]["positive"] = _text((rec or {}).get("script")) or "\n\n".join(x["prompt"] for x in shots if x["prompt"]) or None
    d["prompts"]["negative"] = _combine([_text((s.get("summary") or {}).get("negative")) for s in snaps])
    for key in ("seed", "steps", "cfg", "sampler", "scheduler"):
        value = _combine([(s.get("summary") or {}).get(key) for s in snaps])
        d["settings"][key] = None if isinstance(value, str) and key in ("seed", "steps", "cfg") else value
    d["settings"]["quality"] = _combine([_text(s.get("quality")) for s in film_shots])


def build_details(path: Path | str, row: dict[str, Any]) -> dict[str, Any]:
    """The `details` object of one output, from its details row and everything recorded about it."""
    p = Path(path)
    st = p.stat()
    ext = p.suffix.lower()
    summary = row.get("summary") or {}
    graph = row.get("graph") or {}
    facts = get(p) or {}
    d: dict[str, Any] = {
        "kind": "video" if ext in _VIDEO_EXTS else "image" if ext in _IMAGE_EXTS else "other",
        "kind_label": "", "title": None, "intent": None,
        "file": {"name": p.name, "folder": p.parent.name, "format": ext.lstrip("."), "size_bytes": st.st_size,
                 "width": None, "height": None, "saved_at": facts.get("saved_at") or st.st_mtime},
        "machine": dict.fromkeys(("gpu", "vram_gb", "provider", "cloud", "cost_per_hr")),
        "times": dict.fromkeys(("requested_at", "started_at", "finished_at", "queue_secs", "prep_secs", "gen_secs",
                                "save_secs", "total_secs", "gen_cost_est")),
        "settings": dict.fromkeys(("seed", "steps", "cfg", "sampler", "scheduler", "denoise", "quality",
                                   "render_width", "render_height")),
        "models": [], "loras": [], "prompts": {"positive": None, "negative": None},
        "video": None, "experiment": None, "feedback": None, "published": None,
        "cost": {"amount_usd": None, "basis": None, "note": None, "partial": False},
        "facts_recorded": bool(facts),
    }
    probe = _probe(p, st.st_size, st.st_mtime_ns)
    d["file"]["width"], d["file"]["height"] = probe.get("width"), probe.get("height")
    if d["kind"] == "video":
        d["video"] = {"seconds": probe.get("seconds"), "frames": probe.get("frames") or _num(summary.get("frames")),
                      "fps": probe.get("fps") or _num(summary.get("fps")), "has_audio": probe.get("has_audio"), "shots": []}

    rec = shot = None
    role = ""
    try:
        if d["kind"] == "video":
            rec, role, shot = _film_of(p)
    except Exception as exc:
        logger.warning("[GenFacts] Could not look up the film of %s: %s", p.name, exc)
    if role == "clip" and not graph:
        # Films joined before 2026-12-30 left each clip's recipe beside its old name.
        try:
            from backend.film_store import to_abs
            orig = to_abs(shot.get("orig_clip") or "")
            if orig:
                old_summary, graph = _sidecar(orig)
                summary = {**old_summary, **summary}
        except Exception as exc:
            logger.info("[GenFacts] No earlier recipe for %s: %s", p.name, exc)

    # A generated (non-Google) picture always carries a graph, so only graph-less pictures are re-read.
    nano = _nano_meta(p) if ext in _IMAGE_EXTS and not graph else {}
    api_image = bool(nano)
    long_video = d["kind"] == "video" and (role == "film" or bool(facts.get("shots")) or "_scenes" in p.stem)

    d["machine"].update({k: v for k, v in (facts.get("machine") or {}).items() if k in d["machine"]})
    d["times"].update(_times(facts))
    if facts.get("cost"):
        d["cost"] = dict(facts["cost"])
    params = facts.get("params") or {}
    s = d["settings"]
    for key in ("seed", "steps", "cfg", "denoise"):
        value = summary.get(key)
        if value is None or isinstance(value, list):
            value = _graph_value(graph, *((key, "noise_seed") if key == "seed" else (key,)))
        s[key] = _num(value if value is not None else params.get(key))
    for key in ("sampler", "scheduler"):
        s[key] = _text(summary.get(key)) or _text(_graph_value(graph, "sampler_name" if key == "sampler" else key))
    s["quality"] = _text(params.get("quality")) or (_text(shot.get("quality")) if shot else None)
    size = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", str(summary.get("resolution") or ""))
    if size and probe.get("width") and probe.get("height"):
        w, h = int(size.group(1)), int(size.group(2))
        if probe["width"] * probe["height"] > w * h:
            s["render_width"], s["render_height"] = w, h
    d["models"] = _graph_models(graph) or _summary_models(summary)
    d["loras"] = _loras(summary, graph)
    d["prompts"]["positive"] = _text(summary.get("positive")) or _text(summary.get("prompt")) or _text(params.get("prompt")) \
        or (_text(shot.get("prompt")) if shot else None)
    d["prompts"]["negative"] = _text(summary.get("negative")) or _text(params.get("negative_prompt"))
    if shot and s["seed"] is None:
        s["seed"] = _num(shot.get("seed"))

    title = _text(summary.get("post_title"))
    if ext == ".png":
        try:
            from backend.image_metadata import cached_gallery_info
            title = title or _text((cached_gallery_info(p) or {}).get("post_title"))
        except Exception:
            pass
    elif ext in _VIDEO_EXTS:
        try:
            title = title or _text(json.loads(p.with_name(p.name + ".json").read_text(encoding="utf-8")).get("post_title"))
        except (OSError, ValueError, AttributeError):
            pass
    d["title"] = title or _text(params.get("post_title")) or (_text((rec or {}).get("title")) if role == "film" else None)
    d["intent"] = _text(summary.get("intent")) or _text(params.get("intent"))

    if api_image:
        d["kind"] = "api_image"
        d["machine"]["provider"] = d["machine"]["provider"] or "Google"
        model = nano.get("detected_model") or nano.get("model") or "Nano Banana"
        d["models"] = [{"name": str(model), "role": "Main model"}]
        d["prompts"]["positive"] = _text(nano.get("prompt")) or d["prompts"]["positive"]
        d["times"]["gen_secs"] = _num(nano.get("duration_s")) or _diff(facts.get("started_at"), facts.get("finished_at"))
        d["cost"] = {"amount_usd": None, "basis": "included", "note": _NOTE_API, "partial": False}
        for key in ("aspect_ratio", "resolution"):
            if nano.get(key):
                s[key] = str(nano[key])
    elif long_video:
        d["kind"] = "long_video"
        _long_video(rec if role == "film" else None, facts, d)

    n = len(d["video"]["shots"]) if d["video"] else 0
    d["kind_label"] = {"image": "Image", "video": "Video", "api_image": "Nano Banana image", "other": "Other file",
                       "long_video": f"Long video ({n} clips)" if n else "Long video"}[d["kind"]]
    d["times"]["gen_cost_est"] = d["cost"].get("amount_usd")
    d["experiment"] = _experiment(summary, p.name)
    d["feedback"] = _feedback(p)
    d["published"] = _published(p.name)
    return d


__all__ = ["record", "get", "remove", "rename", "delete_output", "pod_snapshot", "record_render", "record_job",
           "record_api_image", "record_film", "build_details", "key_for"]
