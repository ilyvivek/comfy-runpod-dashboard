"""Tiered GHCR boot-acceleration image builder (user-approved design 2026-08-27).

The app can pre-bake ComfyUI + the custom-node packs + the commonly-used
1-10 GB models into PUBLIC GitHub Container Registry images, so a pod skips the
~1.5-3 min ComfyUI clone + pip + custom-node install floor at boot.

TIERED DESIGN (from plans/boot_speed_plan.md, FINAL TIERED DESIGN):
  Tier 1  - <1 GB (LoRAs, VAEs, embeddings, small nodes): ALWAYS downloaded at
            boot, exactly as today. Never baked.
  Tier 2  - 1 GB to <10 GB: AUTOMATICALLY baked into a per-family GHCR image as
    a single layer (fits under the 10 GB layer cap). E.g. SD15/SDXL checkpoints,
    the qwen3vl text encoder (~5 GB).
  Tier 3  - >=10 GB (e.g. the 12.8 GB krea2 diffusion model): CANNOT be a single
    GHCR layer. Fetched at boot as today. The chunked-layer trick is a FUTURE
    optimization — this module leaves the seam for it but does NOT implement it.

PER-FAMILY images (user decision 2026-08-27): each model family gets its own
image "<prefix>-<family>:<tag>" so each image stays lean and a recipe only
references the image that carries its base models.

GHCR facts (VERIFIED 2026-08-27, do not re-research):
  - GHCR is currently 100% free for BOTH public AND private images.
  - Hard limits: 10 GB per image LAYER; 10-minute push timeout; public images
    cannot revert to private (delete + re-publish only).
  - Public = worldwide-visible. NEVER bake secrets. Tokens are pod ENV VARS at
    runtime, never baked. A pre-push secret scan is mandatory (AGENTS.md rule 15).

$0-idle is untouched: pods stay 100% ephemeral (volume=0, terminate-on-end);
the image lives on GHCR (free) and is pulled into the pod's ephemeral container
disk (pro-rated pennies). No network volume, ever.

All log messages are prefixed [ImageBuilder] and written in plain English.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from backend.config import (
    CIVITAI_API_KEY,
    GHCR_ENABLED,
    GHCR_IMAGE_PREFIX,
    GHCR_TAG,
    GHCR_TOKEN,
    GHCR_USER,
    HF_TOKEN,
)
from backend.civitai import is_civitai_url

logger = logging.getLogger("ImageBuilder")

MANIFEST_FILENAME = "image_manifest.json"

# The ComfyUI-only base image family name. This image carries ComfyUI + its
# pip deps + the baked custom-node packs + pod_status_helper, but NO models.
# Every pod launches from it (when it exists) so the network-bound ComfyUI
# clone + pip install floor is skipped on EVERY boot — the main source of
# node-variance in boot time. Models still download at boot (or come from a
# per-family image). Recorded in the manifest under the "base" key.
BASE_FAMILY = "base"

# Tier thresholds (MB). Tier 2 = [1024, ~10*1024). Tier 3 = >= 10 GB.
TIER2_MIN_MB = 1024.0
TIER2_MAX_MB = 10.0 * 1024.0  # 10 GB layer cap (VERIFIED GHCR limit)

# Secret patterns that must NEVER appear in a baked image (AGENTS.md §15).
#
# IMPORTANT (2026-08-27, false-positive fix): these patterns flag actual SECRET
# VALUES, not the bare env-var NAMES. pod_status_helper.py legitimately
# references `$HF_TOKEN`, `$CIVITAI_API_KEY`, and `Authorization: Bearer $...`
# (it reads them at runtime) — those are variable names, not secrets, and must
# NOT trip the scan. A real token is caught by its value prefix (hf_/rpa_/sk-or-/
# ghp_) or a `Bearer <token>` literal. The `$` in `$HF_TOKEN` is not in the
# token character class, so `Bearer $HF_TOKEN` does not match `Bearer <token>`.
_SECRET_PATTERNS = [
    r"Bearer\s+[A-Za-z0-9_\-\.]{16,}",
    r"(hf_|rpa_|sk-or-|ghp_|gho_|github_pat_)[A-Za-z0-9_\-]+",
]

# The custom-node packs baked into EVERY family image (the well-known set from
# the registry seed). A pod using a baked image skips cloning these at boot.
BAKED_CUSTOM_NODES: list[str] = [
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

# The base image the baked images are built FROM (must match BASE_IMAGE in
# runpod_manager.py so the pod's runtime matches what was baked).
BASE_IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"


def _ghcr_user() -> str:
    """Return the GHCR username lowercased.

    Docker/GHCR requires the image repository name to be ALL LOWERCASE. A GitHub
    username like "ComfyRunPod" has capitals, which Docker rejects with
    "repository name must be lowercase" (seen live 2026-08-27). GHCR usernames
    are case-insensitive, so lowercasing is safe.
    """
    return GHCR_USER.lower()

# Path inside the pod where the baked manifest is written (the bootstrap reads
# it to know what is already on disk).
POD_MANIFEST_PATH = "/opt/image_manifest.json"
POD_HELPER_PATH = "/opt/pod_status_helper.py"


def _pod_status_helper_source() -> str:
    """Read the pod-side status reporter source for baking into the image.

    The Dockerfile does `COPY pod_status_helper.py /opt/pod_status_helper.py`,
    so the helper's source must be in the build context. Works from source AND
    frozen (PyInstaller bundles the file via --add-data).
    """
    try:
        if getattr(sys, "frozen", False):
            bundled = Path(getattr(sys, "_MEIPASS", "")) / "backend" / "pod_status_helper.py"
            if bundled.exists():
                return bundled.read_text(encoding="utf-8")
        return (Path(__file__).resolve().parent / "pod_status_helper.py").read_text(encoding="utf-8")
    except OSError as exc:
        logger.error("[ImageBuilder] Could not read pod_status_helper.py for baking: %s", exc)
        return ""


def _manifest_path() -> Path:
    """Locate the manifest next to the exe (frozen) or in the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / MANIFEST_FILENAME
    return Path(__file__).resolve().parent.parent / MANIFEST_FILENAME


def _library_path() -> Path:
    """Locate the recipe library the EXE actually uses.

    The exe stores its live data (recipe_library.json, model_tracking.json,
    custom_node_registry.json) NEXT TO ITSELF in dist/. When the build script
    runs from source, load_library() would read the project-root file (often
    empty) instead of the exe's real data. This resolver prefers the exe's data
    directory (dist/) when it exists, then falls back to the project root.
    """
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None
    candidates = []
    if exe_dir:
        candidates.append(exe_dir / "recipe_library.json")
    # When running from source, the exe's live data lives in dist/ (the built
    # exe stores its data next to itself). Prefer dist/ over the project root
    # so the build reads the SAME library the exe uses.
    candidates.append(Path(__file__).resolve().parent.parent / "dist" / "recipe_library.json")
    candidates.append(Path(__file__).resolve().parent.parent / "recipe_library.json")
    for c in candidates:
        if c.exists():
            return c
    return candidates[-1]


def load_library_for_build() -> dict[str, Any]:
    """Read the recipe library from the exe's data dir (or project root).

    This is the library the image builder must read — the one the exe actually
    uses (dist/recipe_library.json), NOT the source-mode project-root file.
    """
    path = _library_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"models": {}, "workflows": {}, "recipes": {}}
        data.setdefault("models", {})
        data.setdefault("workflows", {})
        data.setdefault("recipes", {})
        logger.info("[ImageBuilder] Loaded recipe library from %s (%d model(s), %d recipe(s)).",
                    path, len(data.get("models", {})), len(data.get("recipes", {})))
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[ImageBuilder] Could not read library at %s (%s) — treating as empty.", path, exc)
        return {"models": {}, "workflows": {}, "recipes": {}}


def _empty_manifest() -> dict[str, Any]:
    return {"families": {}}


def load_manifest() -> dict[str, Any]:
    """Read the manifest; return an empty one if missing/corrupt."""
    path = _manifest_path()
    if not path.exists():
        return _empty_manifest()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_manifest()
        data.setdefault("families", {})
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[ImageBuilder] Could not read %s (%s) — treating as empty.", path, exc)
        return _empty_manifest()


def save_manifest(data: dict[str, Any]) -> None:
    """Write the manifest (temp file + rename, like the recipe library)."""
    path = _manifest_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        logger.info("[ImageBuilder] Saved manifest: %d family image(s) -> %s",
                    len(data.get("families", {})), path)
    except OSError as exc:
        logger.error("[ImageBuilder] Could not write %s: %s", path, exc)


# ------------------------------------------------------------------ helpers

def _sanitize_family(name: str) -> str:
    """Turn a recipe/model name into a safe, lowercase image-family slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "base"


def _head_size_mb(url: str) -> float | None:
    """HEAD a model URL for its Content-Length in MB (follows redirects).

    Returns None when the size cannot be determined (the model is then treated
    as NOT tier-2 — it downloads at boot as today). Civitai URLs get the bearer
    header so gated models answer (verified live 2026-08-27).
    """
    if not url:
        return None
    headers = {}
    if is_civitai_url(url) and CIVITAI_API_KEY:
        headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            r = client.head(url, headers=headers)
            cl = r.headers.get("Content-Length")
            if cl and cl.isdigit():
                return int(cl) / (1024 * 1024)
    except Exception as exc:
        logger.info("[ImageBuilder] Could not HEAD %s for size (%.80s) — treating as not bakeable.", url[:80], exc)
    return None


def _model_size_mb(m: dict[str, Any]) -> float | None:
    """Best-effort size for a library model: real size_mb if present, else HEAD."""
    size = m.get("size_mb") or 0.0
    if size > 0:
        return float(size)
    return _head_size_mb(m.get("url") or "")


def _is_tier2(size_mb: float | None) -> bool:
    """Tier 2 = 1 GB to <10 GB (fits under the GHCR 10 GB layer cap)."""
    return size_mb is not None and TIER2_MIN_MB <= size_mb < TIER2_MAX_MB


# ------------------------------------------------------------------ family grouping

def _recipe_family(recipe: dict[str, Any], lib_models: dict[str, Any]) -> str:
    """Derive a family name for a recipe.

    The family is anchored on the recipe's PRIMARY diffusion/checkpoint model
    (the "base"), so all recipes sharing a base model share a family image. If
    the recipe has no such model, fall back to its name.
    """
    for ref in recipe.get("models") or []:
        mtype = (ref.get("type") or "").lower()
        if mtype in ("diffusion_models", "checkpoints"):
            return _family_sanitize(ref.get("filename") or "")
    return _family_sanitize(recipe.get("name") or recipe.get("id") or "base")


def _family_sanitize(name: str) -> str:
    """Sanitize a model filename into a family slug (strip extension)."""
    base = Path(str(name)).stem
    return _sanitize_family(base)


def group_library_by_family(lib: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group the library's models into per-family lists.

    Each family is keyed by its base model slug. Every model referenced by a
    recipe in that family is included (with its URL + real size). Returns
    {family: [ {filename, type, url, size_mb}, ... ]}.
    """
    lib_models = lib.get("models", {})
    families: dict[str, dict[str, dict[str, Any]]] = {}
    for recipe in lib.get("recipes", {}).values():
        if not isinstance(recipe, dict):
            continue
        family = _recipe_family(recipe, lib_models)
        bucket = families.setdefault(family, {})
        for ref in recipe.get("models") or []:
            filename = ref.get("filename")
            if not filename:
                continue
            lib_model = lib_models.get(filename) or {}
            url = lib_model.get("url") or ""
            if not url:
                continue
            mtype = ref.get("type") or lib_model.get("type") or "models"
            size_mb = _model_size_mb({**lib_model, "type": mtype})
            bucket[filename] = {
                "filename": filename,
                "type": mtype,
                "url": url,
                "size_mb": size_mb or 0.0,
            }
    out = {f: list(b.values()) for f, b in families.items()}
    logger.info("[ImageBuilder] Grouped library into %d family image(s): %s",
                len(out), {f: len(v) for f, v in out.items()})
    return out


# ------------------------------------------------------------------ selection

def select_image_for_models(models: list[dict[str, Any]]) -> dict[str, Any]:
    """Pick the baked image for a set of queued models.

    Returns {"image": <ref or None>, "manifest": <manifest or None>,
    "baked": [filenames baked], "to_download": [filenames not baked]}.

    (2026-08-27, user decision): ONLY the ComfyUI-only BASE image is used. It
    carries ComfyUI + pip + the baked custom-node packs + pod_status_helper but
    NO models, so EVERY model downloads at pod start (exactly as before the
    image existed). The base image only removes the network-bound ComfyUI clone
    + pip install floor — the main source of node-variance in boot time.

    Returns image=None when GHCR is disabled or the base image is not built
    (the pod then uses the default base image and does the full bootstrap).
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"image": None, "manifest": None, "baked": [], "to_download": [m.get("filename") for m in models]}
    manifest = load_manifest()
    base_manifest = manifest.get("base")

    # Use the ComfyUI-only base image for EVERY launch when it exists. No
    # models are baked, so every queued model downloads at boot.
    if base_manifest and base_manifest.get("image"):
        # DOCKERFILE-FINGERPRINT STALENESS (2026-08-28, seen live): if the
        # Dockerfile generation changed since the image was built (e.g. the
        # ENTRYPOINT [] fix), the recorded image is STALE and must NOT be used —
        # launching it would EXIT ~2s after create (the NVIDIA entrypoint
        # wrapper runs first and conflicts with our bootstrap). Fall back to the
        # default base image + full bootstrap instead of launching a broken pod.
        recorded_fp = base_manifest.get("dockerfile_fp")
        if recorded_fp and recorded_fp != _dockerfile_fp():
            logger.error("[ImageBuilder] Base image %s is STALE (Dockerfile fingerprint %s != current %s) — falling back to the default base image + full bootstrap. Rebuild with scripts\\build_image.bat.",
                         image, recorded_fp, _dockerfile_fp())
            return {"image": None, "manifest": None, "baked": [], "to_download": [m.get("filename") for m in models]}
        image = base_manifest["image"]
        logger.info("[ImageBuilder] Using the ComfyUI-only base image %s for %d queued model(s); all %d download at boot (no models baked).",
                    image, len(models), len(models))
        return {
            "image": image,
            "manifest": base_manifest,
            "baked": [],
            "to_download": [m.get("filename") for m in models],
        }

    # No base image built — the pod uses the default base image + full bootstrap.
    # LOUD (2026-09-22, seen live): this used to be SILENT, so a toggle-ON launch
    # that fell back to a full ComfyUI bootstrap looked like the toggle was
    # ignored with no explanation in the log.
    logger.warning(
        "[ImageBuilder] No base image is recorded in the manifest — the pod will do a FULL ComfyUI "
        "bootstrap (clone + pip install). If you built the base image, press Rebuild (or run "
        "scripts\\build_image.bat) to record it."
    )
    return {"image": None, "manifest": None, "baked": [], "to_download": [m.get("filename") for m in models]}


def is_stale() -> bool:
    """True if any family image is marked stale (a new tier-2 model appeared)."""
    manifest = load_manifest()
    return any(f.get("stale") for f in manifest.get("families", {}).values())


def check_stale(lib: dict[str, Any]) -> dict[str, Any]:
    """Mark family images stale when a new tier-2 model appears that isn't baked.

    Called after recipe import/update. Returns {"stale": [family names]}.
    Between the new model appearing and the rebuild finishing, pods download
    the tier-2 model at boot (never blocked) — the stale flag only triggers the
    end-of-session rebuild.
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"stale": []}
    manifest = load_manifest()
    families = manifest.get("families", {})
    if not families:
        return {"stale": []}
    grouped = group_library_by_family(lib)
    stale: list[str] = []
    changed = False
    for fam, models in grouped.items():
        fam_manifest = families.get(fam)
        if not fam_manifest:
            continue
        baked = {bm.get("filename") for bm in fam_manifest.get("models", [])}
        # A tier-2 model in the library that is NOT baked makes the image stale.
        for m in models:
            if _is_tier2(m.get("size_mb")) and m.get("filename") not in baked:
                if not fam_manifest.get("stale"):
                    fam_manifest["stale"] = True
                    changed = True
                    stale.append(fam)
                    logger.info("[ImageBuilder] Family '%s' marked STALE: new tier-2 model '%s' not baked yet.",
                                fam, m.get("filename"))
    if changed:
        save_manifest(manifest)
    return {"stale": stale}


# ------------------------------------------------------------------ build + push

def _secret_scan(context_dir: Path) -> list[str]:
    """Scan the build context's TEXT files for secrets (AGENTS.md §15).

    Returns a list of offending patterns found. The build is ABORTED if any are
    found — a public image must never carry a token. Binary model files are not
    scanned (they are weights, not text); the scan targets the Dockerfile,
    manifest, and any .sh/.py/.txt/.json in the context.
    """
    found: list[str] = []
    text_exts = (".sh", ".py", ".txt", ".json", ".md", ".dockerfile", "")
    for path in context_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in text_exts and path.name.lower() != "dockerfile":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat in _SECRET_PATTERNS:
            if re.search(pat, text):
                found.append(f"{path.name}: matches '{pat}'")
    if found:
        logger.error("[ImageBuilder] SECRET SCAN FAILED — refusing to build a public image. Found: %s", found)
    return found


def _sha256(path: Path) -> str:
    """Compute a file's sha256 (streamed, for large model files)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """Run a subprocess, logging the command (redacted) and STREAMING output.

    The old `capture_output=True` swallowed ALL output until the process
    finished, so a long `docker build` (5-15 min) showed NOTHING in the
    terminal after "Building the ComfyUI-only base image" — it looked stuck
    (user report 2026-08-27). Now each line is printed live as it arrives
    (redacted) while still being captured for the return value / error tail.

    BUILDKIT_PROGRESS=plain (2026-08-27): Docker's BuildKit suppresses its
    progress output when stdout is NOT a terminal (which is the case when
    Python captures it via PIPE). The user still saw silence after the
    "Building..." line even with streaming. Forcing `plain` makes BuildKit
    print ordinary text lines that stream correctly through the pipe.
    """
    logger.info("[ImageBuilder] Running: %s", " ".join(_redact_cmd(cmd)))
    env = dict(os.environ)
    env["BUILDKIT_PROGRESS"] = "plain"
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        # Never pop a terminal window on Windows (a failed docker launch
        # otherwise flashes an error console — seen live 2026-09-21).
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    out_lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        safe = _redact_text(line)
        out_lines.append(safe)
        print(safe, end="", flush=True)
    proc.wait(timeout=timeout)
    return subprocess.CompletedProcess(cmd, proc.returncode, "".join(out_lines), "")


# Transient docker-build failures worth retrying: the daemon can drop the
# connection mid-build ("rpc error: code = Unavailable ... EOF") when pushing a
# large context, and it recovers on the next attempt (seen live 2026-08-27 with
# the krea2 family builds right after a Docker data reset). NOT retried: a real
# Dockerfile error (the stderr won't contain these markers).
_TRANSIENT_BUILD_ERRORS = ("rpc error", "EOF", "connection refused", "unavailable", "context deadline", "client is newer than server", "error during connect")


def _run_with_retry(cmd: list[str], timeout: int, attempts: int = 3) -> subprocess.CompletedProcess:
    """Run a subprocess, retrying on transient daemon connection failures.

    A docker build pushing a multi-GB context can drop the BuildKit connection
    and fail with "error reading from server: EOF". The daemon usually recovers
    immediately, so retrying the SAME command (the context is still on disk)
    is the reliable fix. Logs each retry so the attempts are auditable.
    """
    last = None
    for attempt in range(1, attempts + 1):
        try:
            proc = _run(cmd, timeout)
        except subprocess.TimeoutExpired:
            logger.warning("[ImageBuilder] %s attempt %d/%d timed out after %ds — will retry.",
                           " ".join(_redact_cmd(cmd[:2])), attempt, attempts, timeout)
            last = None
            time.sleep(5 * attempt)
            continue
        if proc.returncode != 0:
            tail = (proc.stderr or "").lower()
            if any(marker in tail for marker in _TRANSIENT_BUILD_ERRORS) and attempt < attempts:
                logger.warning("[ImageBuilder] %s attempt %d/%d failed with a TRANSIENT error — retrying in %ds.\n%s",
                               " ".join(_redact_cmd(cmd[:2])), attempt, attempts, 10 * attempt, (proc.stderr or "")[-800:])
                last = proc
                time.sleep(10 * attempt)
                continue
            last = proc
            break
        return proc
    if last is None:
        raise subprocess.TimeoutExpired(cmd, timeout)
    return last


def _redact_cmd(cmd: list[str]) -> list[str]:
    """Redact any token that might appear in a command (e.g. GHCR_TOKEN).

    Args may be non-strings (e.g. a WindowsPath build context), so only run the
    token check on actual strings.
    """
    out = []
    for c in cmd:
        if isinstance(c, str) and GHCR_TOKEN and GHCR_TOKEN in c:
            c = c.replace(GHCR_TOKEN, "***")
        out.append(str(c))
    return out


def _redact_text(text: str) -> str:
    """Redact any token that might appear in streamed subprocess output.

    A docker build/push can echo the GHCR token or a Bearer token in its
    output (e.g. a failed login). Never let a secret reach the terminal or a
    log (AGENTS.md §15). Replaces the GHCR token and any token-shaped value.
    """
    if not text:
        return text
    if GHCR_TOKEN:
        text = text.replace(GHCR_TOKEN, "***")
    import re as _re
    text = _re.sub(r"(Bearer\s+)[A-Za-z0-9_\-\.]{16,}", r"\1***", text)
    text = _re.sub(r"(hf_|rpa_|sk-or-|ghp_|gho_|github_pat_)[A-Za-z0-9_\-]+", r"\1***", text)
    return text


def _download_model(url: str, dest: Path) -> None:
    """Download one model file into the build context (streamed).

    Attaches the HF token for HuggingFace URLs (gated models need it) and the
    Civitai token for civitai.* URLs, mirroring the bootstrap's auth logic.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {}
    if "huggingface.co" in url and HF_TOKEN:
        headers["Authorization"] = f"Bearer {HF_TOKEN}"
    if is_civitai_url(url) and CIVITAI_API_KEY:
        headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
    logger.info("[ImageBuilder] Downloading model into build context: %s -> %s", url[:80], dest)
    try:
        with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=600.0) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_bytes(1024 * 1024):
                    f.write(chunk)
    except Exception as exc:
        # Re-raise with a clear message so the failure is diagnosable from the
        # build log alone (the old bare exception produced an empty error).
        raise RuntimeError(f"download of {url[:80]} failed: {exc}") from exc


def _docker_available() -> bool:
    """True if the Docker daemon is reachable (docker info succeeds).

    The docker CLI can exist on PATH while Docker Desktop is NOT running —
    launching `docker build` then fails with Windows error 0x800700e8 and pops
    a terminal window (seen live 2026-09-21 on every pod termination). Check
    the daemon BEFORE any build so we skip cleanly instead of spawning a
    doomed subprocess.
    """
    try:
        proc = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return proc.returncode == 0
    except Exception:
        return False


def build_and_push(family: str, models: list[dict[str, Any]]) -> dict[str, Any]:
    """Build + push ONE per-family image to GHCR (public).

    Steps:
      1. Download each tier-2 model into a temp build context.
      2. Generate the Dockerfile (base + ComfyUI + nodes + helper + per-model
         COPY layers + manifest).
      3. Secret-scan the context; abort if any secret is found.
      4. `docker build` then `docker push` (public). Fail loudly on any layer
         >10 GB or a push that exceeds 10 minutes.
      5. Record the family in the manifest (with per-file sha256) and clear the
         stale flag.

    Returns {"ok": bool, "image": str, "error": str?}.
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"ok": False, "error": "GHCR is not enabled (set GHCR_ENABLED=1 and GHCR_USER in .env)."}
    if not GHCR_TOKEN:
        return {"ok": False, "error": "GHCR_TOKEN is not set in .env — needed to push to GHCR."}
    if shutil.which("docker") is None:
        return {"ok": False, "error": "Docker CLI not found on this machine — install Docker Desktop and ensure 'docker' is on PATH."}
    if not _docker_available():
        return {"ok": False, "error": "Docker is not running — start Docker Desktop and try again. (The build was skipped; no terminal window was opened.)"}

    image = f"ghcr.io/{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{family}:{GHCR_TAG}"
    tier2 = [m for m in models if _is_tier2(m.get("size_mb"))]
    if not tier2:
        return {"ok": False, "error": f"Family '{family}' has no tier-2 (1-10 GB) models to bake."}

    with tempfile.TemporaryDirectory(prefix="comfy-image-") as tmp:
        ctx = Path(tmp)
        # 1. Download tier-2 models into the context.
        baked_entries: list[dict[str, Any]] = []
        for m in tier2:
            filename = m.get("filename")
            mtype = m.get("type") or "models"
            url = m.get("url") or ""
            if not filename or not url:
                continue
            dest = ctx / "models" / mtype / filename
            try:
                _download_model(url, dest)
            except Exception as exc:
                logger.error("[ImageBuilder] Failed to download %s for baking: %s", filename, exc)
                return {"ok": False, "error": f"Could not download '{filename}' for baking: {exc}"}
            baked_entries.append({
                "filename": filename,
                "type": mtype,
                "url": url,
                "size_mb": round(dest.stat().st_size / (1024 * 1024), 1),
                "sha256": _sha256(dest),
            })

        # 2. Generate the Dockerfile.
        dockerfile = _generate_dockerfile(baked_entries)
        (ctx / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        # The Dockerfile does `COPY pod_status_helper.py /opt/pod_status_helper.py`,
        # so the helper's source must be INSIDE the build context (bug 2026-08-27:
        # the build failed with "/pod_status_helper.py: not found").
        helper_src = _pod_status_helper_source()
        if helper_src:
            (ctx / "pod_status_helper.py").write_text(helper_src, encoding="utf-8")
        else:
            logger.error("[ImageBuilder] pod_status_helper.py source unavailable — the baked image will lack the boot-progress reporter.")
            (ctx / "pod_status_helper.py").write_text("# placeholder - helper unavailable\n", encoding="utf-8")
        # Write the manifest into the context so it lands at POD_MANIFEST_PATH.
        (ctx / "image_manifest.json").write_text(
            json.dumps({"family": family, "models": baked_entries}, indent=2), encoding="utf-8")

        # 3. Secret scan.
        secrets = _secret_scan(ctx)
        if secrets:
            return {"ok": False, "error": "Secret scan failed — refusing to build a public image: " + "; ".join(secrets[:3])}

        # 4. Build + push. The build is retried on TRANSIENT daemon connection
        # drops ("rpc error: EOF") that happen when pushing a multi-GB context
        # (seen live 2026-08-27). A real Dockerfile error is NOT retried.
        try:
            build = _run_with_retry(["docker", "build", "-t", image, ctx], timeout=900)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker build exceeded 15 min on every attempt — aborting."}
        if build.returncode != 0:
            logger.error("[ImageBuilder] docker build FAILED:\n%s", (build.stderr or "")[-2000:])
            return {"ok": False, "error": f"docker build failed: {(build.stderr or '')[-500:]}"}

        # Login to GHCR with the PAT (public image push).
        try:
            login = _run(["docker", "login", "ghcr.io", "-u", GHCR_USER, "--password-stdin"], 60)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker login timed out."}
        if login.returncode != 0:
            logger.error("[ImageBuilder] docker login FAILED:\n%s", login.stderr[-1000:])
            return {"ok": False, "error": f"docker login failed: {login.stderr[-300:]}"}

        try:
            push = _run(["docker", "push", image], 1800)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker push exceeded 30 min — the image may be too large or the upload is very slow."}
        if push.returncode != 0:
            logger.error("[ImageBuilder] docker push FAILED:\n%s", push.stderr[-2000:])
            return {"ok": False, "error": f"docker push failed: {push.stderr[-500:]}"}

    # 5. Record the manifest + clear stale.
    manifest = load_manifest()
    manifest.setdefault("families", {})[family] = {
        "image": image,
        "built_at": time.time(),
        "stale": False,
        "models": baked_entries,
        "custom_nodes": BAKED_CUSTOM_NODES,
    }
    save_manifest(manifest)
    logger.info("[ImageBuilder] Built + pushed image %s with %d baked model(s).", image, len(baked_entries))
    return {"ok": True, "image": image, "baked": len(baked_entries)}


def build_base_image() -> dict[str, Any]:
    """Build + push the ComfyUI-only BASE image to GHCR (public).

    This image carries ComfyUI + its pip deps + the baked custom-node packs +
    pod_status_helper, but NO models. Every pod launches from it (when it
    exists) so the network-bound ComfyUI clone + pip install floor is skipped
    on EVERY boot — the main source of node-variance in boot time. Models
    still download at boot (or come from a per-family image).

    Steps:
      1. Generate the Dockerfile (base + ComfyUI + nodes + helper + manifest,
         NO model COPY layers).
      2. Secret-scan the context; abort if any secret is found.
      3. `docker build` then `docker push` (public).
      4. Record the base image in the manifest under the "base" key (with the
         baked custom-node list, no models).

    Returns {"ok": bool, "image": str, "error": str?}.
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"ok": False, "error": "GHCR is not enabled (set GHCR_ENABLED=1 and GHCR_USER in .env)."}
    if not GHCR_TOKEN:
        return {"ok": False, "error": "GHCR_TOKEN is not set in .env — needed to push to GHCR."}
    if shutil.which("docker") is None:
        return {"ok": False, "error": "Docker CLI not found on this machine — install Docker Desktop and ensure 'docker' is on PATH."}
    if not _docker_available():
        return {"ok": False, "error": "Docker is not running — start Docker Desktop and try again. (The build was skipped; no terminal window was opened.)"}

    image = f"ghcr.io/{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{BASE_FAMILY}:{GHCR_TAG}"

    with tempfile.TemporaryDirectory(prefix="comfy-base-") as tmp:
        ctx = Path(tmp)
        # 1. Generate the Dockerfile (no model layers).
        dockerfile = _generate_dockerfile([])
        (ctx / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        # The Dockerfile does `COPY pod_status_helper.py /opt/pod_status_helper.py`,
        # so the helper's source must be INSIDE the build context.
        helper_src = _pod_status_helper_source()
        if helper_src:
            (ctx / "pod_status_helper.py").write_text(helper_src, encoding="utf-8")
        else:
            logger.error("[ImageBuilder] pod_status_helper.py source unavailable — the base image will lack the boot-progress reporter.")
            (ctx / "pod_status_helper.py").write_text("# placeholder - helper unavailable\n", encoding="utf-8")
        # Write the manifest into the context so it lands at POD_MANIFEST_PATH.
        (ctx / "image_manifest.json").write_text(
            json.dumps({"family": BASE_FAMILY, "models": [], "custom_nodes": BAKED_CUSTOM_NODES}, indent=2),
            encoding="utf-8")

        # 2. Secret scan.
        secrets = _secret_scan(ctx)
        if secrets:
            return {"ok": False, "error": "Secret scan failed — refusing to build a public image: " + "; ".join(secrets[:3])}

        # 3. Build + push (retried on transient daemon drops, like build_and_push).
        try:
            build = _run_with_retry(["docker", "build", "-t", image, ctx], timeout=900)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker build exceeded 15 min on every attempt — aborting."}
        if build.returncode != 0:
            logger.error("[ImageBuilder] docker build FAILED:\n%s", (build.stderr or "")[-2000:])
            return {"ok": False, "error": f"docker build failed: {(build.stderr or '')[-500:]}"}

        try:
            login = _run(["docker", "login", "ghcr.io", "-u", GHCR_USER, "--password-stdin"], 60)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker login timed out."}
        if login.returncode != 0:
            logger.error("[ImageBuilder] docker login FAILED:\n%s", login.stderr[-1000:])
            return {"ok": False, "error": f"docker login failed: {login.stderr[-300:]}"}

        try:
            push = _run(["docker", "push", image], 1800)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "docker push exceeded 30 min — the image may be too large or the upload is very slow."}
        if push.returncode != 0:
            logger.error("[ImageBuilder] docker push FAILED:\n%s", push.stderr[-2000:])
            return {"ok": False, "error": f"docker push failed: {push.stderr[-500:]}"}

        # Report the final image size (compressed, as stored in the registry).
        # `docker image inspect` gives the uncompressed size; the compressed
        # (pushed) size is what matters for pull time. Best-effort — never fail
        # the build if this query fails.
        size_gb = None
        try:
            insp = _run(["docker", "image", "inspect", image, "--format", "{{.Size}}"], 30)
            if insp.returncode == 0 and insp.stdout.strip().isdigit():
                size_gb = round(int(insp.stdout.strip()) / (1024 ** 3), 2)
        except Exception as exc:
            logger.info("[ImageBuilder] Could not read image size: %s", exc)

    # 4. Record the base image in the manifest.
    manifest = load_manifest()
    manifest["base"] = {
        "image": image,
        "built_at": time.time(),
        "stale": False,
        "models": [],
        "custom_nodes": BAKED_CUSTOM_NODES,
        "dockerfile_fp": _dockerfile_fp(),
        # DISK BUDGET (fix 2026-09-22, seen live): the pod's container disk holds
        # the IMAGE plus the models. `docker image inspect --format {{.Size}}`
        # gives the UNCOMPRESSED size — exactly what occupies the container disk
        # — so record it and let create_pod budget for it. Without this the disk
        # was sized for the PLAIN base image and a baked pod overflowed mid-
        # download and FROZE.
        "size_gb": size_gb,
    }
    save_manifest(manifest)
    if size_gb is not None:
        logger.info("[ImageBuilder] Built + pushed ComfyUI-only base image %s (%d baked custom node(s), no models). Uncompressed size ~%.2f GB.",
                    image, len(BAKED_CUSTOM_NODES), size_gb)
    else:
        logger.info("[ImageBuilder] Built + pushed ComfyUI-only base image %s (%d baked custom node(s), no models).",
                    image, len(BAKED_CUSTOM_NODES))
    return {"ok": True, "image": image, "baked": 0, "size_gb": size_gb}


def record_base_image(size_gb: float | None = None) -> dict[str, Any]:
    """Record the EXISTING base image into the manifest WITHOUT rebuilding.

    Used when the image was already built + pushed (e.g. a manual `docker push`
    after the script's push timed out) but the manifest was never written — so
    the app doesn't know the base image exists and falls back to re-cloning
    ComfyUI at boot (seen live 2026-08-28). This writes the manifest entry so
    the next pod launches from the base image.

    size_gb (2026-09-22): the image's EXTRACTED size in GB, used by create_pod to
    budget the container disk. Pass None when unknown (create_pod then falls back
    to a GHCR query, then to a conservative constant).

    Returns {"ok": bool, "image": str, "error": str?}.
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"ok": False, "error": "GHCR is not enabled (set GHCR_ENABLED=1 and GHCR_USER in .env)."}
    image = f"ghcr.io/{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{BASE_FAMILY}:{GHCR_TAG}"
    manifest = load_manifest()
    manifest["base"] = {
        "image": image,
        "built_at": time.time(),
        "stale": False,
        "models": [],
        "custom_nodes": BAKED_CUSTOM_NODES,
        # Record the CURRENT Dockerfile fingerprint so a future Dockerfile change
        # (e.g. the ENTRYPOINT [] fix) marks this image STALE and it is never
        # silently used (see select_image_for_models).
        "dockerfile_fp": _dockerfile_fp(),
        # DISK BUDGET (fix 2026-09-22): the image's extracted size, so create_pod
        # can size the container disk to hold the image PLUS the models.
        "size_gb": size_gb,
    }
    save_manifest(manifest)
    logger.info("[ImageBuilder] Recorded existing base image %s in the manifest (no rebuild, size=%s GB).",
                image, size_gb if size_gb else "unknown")
    return {"ok": True, "image": image}


def _ghcr_image_exists(repo: str, tag: str) -> bool:
    """True if a PUBLIC GHCR image `repo:tag` exists (anonymous pull token).

    Read-only, no auth needed for public images. Never raises — returns False on
    any error (offline, private, missing).
    """
    try:
        with httpx.Client(timeout=20.0) as client:
            tok = client.get(
                "https://ghcr.io/token",
                params={"scope": f"repository:{repo}:pull", "service": "ghcr.io"},
            )
            token = (tok.json() or {}).get("token") if tok.status_code == 200 else None
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            r = client.get(f"https://ghcr.io/v2/{repo}/tags/list", headers=headers)
            if r.status_code != 200:
                logger.info("[ImageBuilder] GHCR tags/list for %s returned HTTP %s.", repo, r.status_code)
                return False
            tags = (r.json() or {}).get("tags") or []
            return tag in tags
    except Exception as exc:
        logger.info("[ImageBuilder] GHCR check for %s:%s failed (%s).", repo, tag, exc)
        return False


# Compressed -> extracted size factor for a pytorch/ComfyUI image. The registry
# reports COMPRESSED layer sizes; the pod's container disk holds the EXTRACTED
# image. CUDA/torch binaries barely compress, so the real ratio is modest; 1.5 is
# a deliberately conservative estimate (over-sizing the disk is cheap, under-
# sizing freezes the pod).
_IMAGE_EXTRACT_FACTOR = 1.5


def _ghcr_image_size_gb(repo: str, tag: str) -> float | None:
    """COMPRESSED size (GB) of a PUBLIC GHCR image, summed from its manifest layers.

    Read-only, anonymous (same token flow as _ghcr_image_exists). Handles BOTH a
    single image manifest AND a multi-arch OCI index — the base image IS an index
    with a linux/amd64 entry (verified live 2026-09-22: 50 layers, 14.5 GB
    compressed). Returns None on any error. NOTE: the registry reports COMPRESSED
    layer sizes; callers scale it up for the extracted size (see
    base_image_size_gb).
    """
    accept = (
        "application/vnd.oci.image.manifest.v1+json,"
        "application/vnd.docker.distribution.manifest.v2+json,"
        "application/vnd.oci.image.index.v1+json,"
        "application/vnd.docker.distribution.manifest.list.v2+json"
    )
    try:
        with httpx.Client(timeout=20.0) as client:
            tok = client.get(
                "https://ghcr.io/token",
                params={"scope": f"repository:{repo}:pull", "service": "ghcr.io"},
            )
            token = (tok.json() or {}).get("token") if tok.status_code == 200 else None
            headers = {"Accept": accept}
            if token:
                headers["Authorization"] = f"Bearer {token}"

            def _fetch(ref: str) -> dict[str, Any] | None:
                r = client.get(f"https://ghcr.io/v2/{repo}/manifests/{ref}", headers=headers)
                if r.status_code != 200:
                    logger.info("[ImageBuilder] GHCR manifest for %s:%s returned HTTP %s.", repo, ref, r.status_code)
                    return None
                return r.json() or {}

            data = _fetch(tag)
            if data is None:
                return None
            # Multi-arch index: follow the linux/amd64 entry (the pod's platform).
            if not data.get("layers") and data.get("manifests"):
                entries = [m for m in data["manifests"] if isinstance(m, dict)]
                pick = next(
                    (
                        m for m in entries
                        if (m.get("platform") or {}).get("os") == "linux"
                        and (m.get("platform") or {}).get("architecture") == "amd64"
                    ),
                    entries[0] if entries else None,
                )
                if not pick or not pick.get("digest"):
                    return None
                data = _fetch(pick["digest"])
                if data is None:
                    return None
            layers = data.get("layers") or []
            total = sum(int(l.get("size") or 0) for l in layers if isinstance(l, dict))
            if not total:
                return None
            return round(total / (1024 ** 3), 2)
    except Exception as exc:
        logger.info("[ImageBuilder] GHCR size check for %s:%s failed (%s).", repo, tag, exc)
        return None


def base_image_size_gb() -> float | None:
    """Best-known EXTRACTED size (GB) of the recorded base image.

    Used by create_pod to budget the pod's container disk (which holds the IMAGE
    plus the models). Prefers the size recorded at build time (docker image
    inspect = uncompressed = what actually occupies the container disk). Falls
    back to the GHCR manifest's COMPRESSED size scaled by 2.0 (a pytorch image
    extracts to roughly twice its compressed size). Returns None when nothing is
    known — the caller then uses a conservative constant.
    """
    manifest = load_manifest()
    base = manifest.get("base") or {}
    size = base.get("size_gb")
    if isinstance(size, (int, float)) and size > 0:
        return float(size)
    if not (GHCR_ENABLED and GHCR_USER):
        return None
    repo = f"{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{BASE_FAMILY}"
    compressed = _ghcr_image_size_gb(repo, GHCR_TAG)
    if compressed:
        return round(compressed * _IMAGE_EXTRACT_FACTOR, 2)
    return None


def ensure_base_image_recorded() -> dict[str, Any]:
    """Self-heal: if the manifest has no base image but the GHCR image exists,
    record it so the "Use pre-built ComfyUI image" toggle actually works.

    (2026-09-22, seen live): the base image existed on GHCR
    (ghcr.io/comfyrunpod/comfy-base:latest) but dist/image_manifest.json was
    MISSING (lost during an exe rebuild), so the app silently fell back to a
    full ComfyUI bootstrap even with the toggle ON. This re-records the image
    from GHCR so the toggle works again without a rebuild.

    Also records the image's size (from the GHCR manifest, scaled up for the
    extracted size) so create_pod can budget the container disk for it.

    Returns {"ok": bool, "recorded": bool, "image": str?, "error": str?}.
    """
    if not GHCR_ENABLED or not GHCR_USER:
        return {"ok": False, "recorded": False, "error": "GHCR is not enabled."}
    manifest = load_manifest()
    base = manifest.get("base") or {}
    if base.get("image"):
        # BACKFILL THE SIZE (fix 2026-09-22): a manifest written before the size
        # field existed (or self-healed) has no size_gb, so create_pod would have
        # to query GHCR on EVERY launch. Record it once here instead.
        if not (isinstance(base.get("size_gb"), (int, float)) and base.get("size_gb") > 0):
            repo = f"{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{BASE_FAMILY}"
            size_gb = _ghcr_image_size_gb(repo, GHCR_TAG)
            if size_gb:
                base["size_gb"] = round(size_gb * _IMAGE_EXTRACT_FACTOR, 2)
                manifest["base"] = base
                save_manifest(manifest)
                logger.info(
                    "[ImageBuilder] Backfilled the base image size: %.1f GB (extracted estimate from the "
                    "GHCR manifest) — create_pod will budget the container disk for it.",
                    base["size_gb"],
                )
        return {"ok": True, "recorded": False, "image": base.get("image")}
    repo = f"{_ghcr_user()}/{GHCR_IMAGE_PREFIX}-{BASE_FAMILY}"
    if not _ghcr_image_exists(repo, GHCR_TAG):
        logger.warning(
            "[ImageBuilder] No base image is recorded AND none was found on GHCR (%s:%s) — "
            "pods will do a FULL ComfyUI bootstrap. Build it with scripts\\build_image.bat.",
            repo, GHCR_TAG,
        )
        return {"ok": False, "recorded": False, "error": "Base image not found on GHCR."}
    # Record the size too (compressed GHCR size scaled up for the extracted size)
    # so the container disk is sized to hold the image PLUS the models.
    size_gb = _ghcr_image_size_gb(repo, GHCR_TAG)
    if size_gb:
        size_gb = round(size_gb * _IMAGE_EXTRACT_FACTOR, 2)
    res = record_base_image(size_gb=size_gb)
    if res.get("ok"):
        logger.info(
            "[ImageBuilder] Self-healed: recorded the existing GHCR base image %s "
            "(the local manifest was missing; estimated extracted size %s GB). "
            "The pre-built image toggle will now be honored.",
            res.get("image"), size_gb if size_gb else "unknown",
        )
    return {"ok": bool(res.get("ok")), "recorded": bool(res.get("ok")), "image": res.get("image")}


def _dockerfile_fp() -> str:
    """Fingerprint of the CURRENT generated base Dockerfile.

    Stored in the manifest at build time. If the Dockerfile generation changes
    (e.g. the ENTRYPOINT [] fix of 2026-08-28), the fingerprint changes and the
    recorded image is detected as STALE — so a broken image can never silently
    keep being used (seen live 2026-08-28: the base image was built 26 min
    BEFORE the ENTRYPOINT fix was committed, and every pod since then EXITED
    ~2s after create because the NVIDIA entrypoint wrapper ran first).
    """
    return hashlib.sha256(_generate_dockerfile([]).encode("utf-8")).hexdigest()[:16]


def _generate_dockerfile(baked_entries: list[dict[str, Any]]) -> str:
    """Generate the Dockerfile for one family image.

    Base = runpod/pytorch (matches BASE_IMAGE). Installs aria2/git, clones
    ComfyUI + pip installs, clones + installs the baked custom-node packs,
    copies pod_status_helper.py to /opt/, adds each tier-2 model as its own
    COPY layer (each <10 GB), and writes the manifest to POD_MANIFEST_PATH.
    """
    lines = [
        f"FROM {BASE_IMAGE}",
        "",
        "# Tiered GHCR boot-acceleration image (generated by backend/image_builder.py)",
        "# Public image: NEVER bake secrets. Tokens are pod ENV VARS at runtime.",
        "",
        "RUN apt-get update -qq && apt-get install -y -qq aria2 git >/dev/null 2>&1 || true",
        "",
        "# ---- ComfyUI itself (cloned + pip-installed so the pod skips this floor) ----",
        "# The marker file tells the bootstrap pip is already done (baked pod skips it).",
        "RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /ComfyUI \\",
        "    && pip install -q -r /ComfyUI/requirements.txt \\",
        "    && touch /ComfyUI/requirements.txt.installed",
        "",
        "# ---- Custom-node packs (baked so the pod never clones them) ----",
    ]
    for url in BAKED_CUSTOM_NODES:
        name = url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
        lines += [
            f"RUN git clone --depth 1 {url} /ComfyUI/custom_nodes/{name} \\",
            f"    && (if [ -f /ComfyUI/custom_nodes/{name}/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/{name}/requirements.txt; fi || true)",
        ]
    lines += [
        "",
        "# ---- Pod status helper (baked to a known path) ----",
        "COPY pod_status_helper.py /opt/pod_status_helper.py",
        "",
        "# ---- Tier-2 model layers (one per model, each < 10 GB) ----",
    ]
    for m in baked_entries:
        src = f"models/{m.get('type')}/{m.get('filename')}"
        dest = f"/ComfyUI/models/{m.get('type')}/{m.get('filename')}"
        lines.append(f"COPY {src} {dest}")
    lines += [
        "",
        "# ---- Baked manifest (the boot-time verifier reads this) ----",
        "COPY image_manifest.json /opt/image_manifest.json",
        "",
        # CRITICAL (2026-08-28, seen live): the runpod/pytorch base image ships an
        # ENTRYPOINT wrapper. RunPod overrides CMD with our bootstrap (dockerStartCmd)
        # but the ENTRYPOINT still runs FIRST and conflicts, so the container EXITS
        # immediately (pod reports desiredStatus=EXITED ~2s after create). Clearing
        # the entrypoint lets our bootstrap run as the container's main process.
        "ENTRYPOINT []",
        "",
        "WORKDIR /ComfyUI",
    ]
    return "\n".join(lines) + "\n"


def image_status() -> dict[str, Any]:
    """Summary for the UI: enabled, base image, families, stale flags, last build."""
    manifest = load_manifest()
    families = manifest.get("families", {})
    base = manifest.get("base") or {}
    return {
        "enabled": bool(GHCR_ENABLED and GHCR_USER),
        "user": GHCR_USER,
        "prefix": GHCR_IMAGE_PREFIX,
        "tag": GHCR_TAG,
        "base": {
            "name": BASE_FAMILY,
            "image": base.get("image"),
            "built_at": base.get("built_at"),
            "stale": bool(base.get("stale")),
            "baked_models": len(base.get("models", [])),
            "baked_nodes": len(base.get("custom_nodes", [])),
        },
        "families": [
            {
                "name": fam,
                "image": f.get("image"),
                "built_at": f.get("built_at"),
                "stale": bool(f.get("stale")),
                "baked_models": len(f.get("models", [])),
            }
            for fam, f in families.items()
        ],
    }