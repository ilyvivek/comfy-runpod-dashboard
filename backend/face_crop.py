"""Face crop + upscale — give the face swap a BIG, clean source face.

USER REQUEST (2026-11-26): a face reference is often a full-body picture, so the
face the swap reads is small. ReActor detects the source face on a 640-pixel
version of the picture, so a ~136-pixel face in a 2048-pixel shot is detected at
only ~42 px and the identity match is weak. This module crops the face out of the
reference, upscales it, and hands THAT to the swap, so the face is large and the
match is much stronger.

Detection uses OpenCV's YuNet (cv2.FaceDetectorYN) with the small bundled model
`face_detection_yunet_2023mar.onnx`. Every failure is graceful: if OpenCV or the
model is unavailable, or no face is found, the ORIGINAL picture is returned
unchanged and the swap still runs.

All log messages are prefixed [FaceCrop] and written in plain English.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger("FaceCrop")

# The bundled YuNet detector model (232 KB) — shipped next to this file and, in the
# packaged exe, extracted under _MEIPASS/backend/.
YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"

# Where the cropped copies are cached (inside the app's data dir, never the gallery).
CACHE_DIRNAME = "face_crops"


def _model_path() -> Path | None:
    """Locate the bundled YuNet model in source mode or inside the frozen exe."""
    candidates: list[Path] = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / "backend" / YUNET_FILENAME)
    candidates.append(Path(__file__).resolve().parent / YUNET_FILENAME)
    for c in candidates:
        if c.is_file():
            return c
    return None


def _cache_dir() -> Path:
    try:
        from backend.data_paths import data_dir
        d = Path(data_dir()) / CACHE_DIRNAME
    except Exception:
        d = Path(__file__).resolve().parent.parent / CACHE_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def crop_face_for_swap(local_path, *, target: int = 768, pad: float = 0.5) -> Path:
    """Return a face-cropped, upscaled copy of `local_path`, or the original.

    The crop is the LARGEST detected face plus `pad` of context on each side (so the
    swap still has the jaw and hairline to align against), squared and upscaled so
    its longer side is `target` pixels. Never raises — any problem returns the
    original path so the swap keeps working.
    """
    src = Path(local_path)
    try:
        import cv2  # noqa: F401 — optional; absence is handled below
    except Exception as exc:
        logger.info("[FaceCrop] OpenCV is not available (%s) — using the reference picture as-is.", exc)
        return src

    model = _model_path()
    if not model:
        logger.info("[FaceCrop] The face-detection model is missing — using the reference picture as-is.")
        return src

    try:
        import cv2

        img = cv2.imread(str(src))
        if img is None:
            logger.warning("[FaceCrop] Could not read '%s' — using it as-is.", src.name)
            return src
        h, w = img.shape[:2]
        detector = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.6, 0.3, 5000)
        detector.setInputSize((w, h))
        _n, faces = detector.detect(img)
        if faces is None or len(faces) == 0:
            logger.info("[FaceCrop] No face found in '%s' — using it as-is.", src.name)
            return src

        face = max(faces, key=lambda a: float(a[2]) * float(a[3]))
        x, y, bw, bh = (float(face[0]), float(face[1]), float(face[2]), float(face[3]))
        cx, cy = x + bw / 2.0, y + bh / 2.0
        side = max(bw, bh) * (1.0 + 2.0 * pad)
        x0 = int(max(0, cx - side / 2.0))
        y0 = int(max(0, cy - side / 2.0))
        x1 = int(min(w, cx + side / 2.0))
        y1 = int(min(h, cy + side / 2.0))
        if (x1 - x0) < 16 or (y1 - y0) < 16:
            return src

        crop = img[y0:y1, x0:x1]
        ch, cw = crop.shape[:2]
        scale = float(target) / float(max(cw, ch))
        if scale > 1.0:
            crop = cv2.resize(
                crop,
                (int(round(cw * scale)), int(round(ch * scale))),
                interpolation=cv2.INTER_CUBIC,
            )

        out = _cache_dir() / f"{src.stem}_facecrop.png"
        cv2.imwrite(str(out), crop)
        logger.info(
            "[FaceCrop] Cropped the face from '%s' (%.0fx%.0f px box in %dx%d) and upscaled to %dx%d — "
            "the swap now reads a large, clean face.",
            src.name, bw, bh, w, h, crop.shape[1], crop.shape[0],
        )
        return out
    except Exception as exc:
        logger.warning("[FaceCrop] Could not crop the face from '%s' (%s) — using it as-is.", src.name, exc)
        return src
