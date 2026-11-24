"""Long-video segmentation for MiniMax H3 (2026-11-24, user mandate).

THE PROBLEM: a video's sampler working set grows with the FRAME COUNT
(see runpod_manager._vram_floor_for_set), so a long H3 clip is forced onto a
big, expensive card (an 80 GB H100 at ~$4/hr) even though a cheap card would
suffice for a SHORT clip. The user's request was to keep long clips on a
cheaper card by generating them as several short SEGMENTS and joining them.

THE RULE (user-approved): target the CHEAPEST card that can hold the H3 model
weights, then use the LONGEST H3-grid length whose working set STILL FITS that
card. Because the generation queue runs ONE job at a time, more/shorter
segments give no speed benefit — so the longest fitting segment is best for
BOTH speed and cost. The segments are chained and stitched inside the pod's
single ComfyUI job (recipe_library.build_workflow_from_models), so the user
only ever sees one job and one mp4.

SCOPE: H3 ONLY for now (the app's only image-to-video family, which is what
chaining by "last frame -> first frame" needs).

WHERE THE NUMBER IS COMPUTED: ONCE, at enqueue time (generation_queue.add_job
for the manual queue; the AI's launch scan for a plan), and stored on the job
params as "_video_segment_frames". The launch VRAM floor and the graph builder
both read that ONE stored value, so they can never disagree.

This module is PURE and SYNCHRONOUS: it only reads sizes already present on the
model dicts (callers resolve the real sizes first with
runpod_manager._resolve_floor_sizes). It never calls the network.

All log messages are prefixed [VideoSeg].
"""
import logging
import math
from typing import Any

logger = logging.getLogger("video_segments")

# Common RunPod on-demand card sizes in GB, ascending. The "target" card is the
# SMALLEST of these that can hold the model weights; the segment length is the
# longest clip whose working set still fits that size.
VIDEO_VRAM_TIERS_GB = (16.0, 24.0, 32.0, 48.0, 80.0, 96.0, 141.0, 192.0)

# MiniMax H3 samples on a 17k+5 frame grid (verified against the official
# template: length = n + ((5 - n) % 17), minimum 5). Kept here so the planner
# snaps segment lengths EXACTLY the way the graph builder snaps clip lengths.
H3_FRAME_BLOCK = 17
H3_FRAME_OFFSET = 5
H3_FRAME_MIN = 5


def _floor_gb(models: list[dict[str, Any]], width: int, height: int, frames: int | None) -> float:
    """The app's ONE VRAM-floor formula (runpod_manager._vram_floor_for_set).
    Imported lazily so this light module never drags runpod_manager in at load."""
    from backend.runpod_manager import _vram_floor_for_set
    res = (int(width), int(height)) if int(width or 0) > 0 and int(height or 0) > 0 else None
    return float(_vram_floor_for_set(models, res, frames=frames)[0])


def grid_snap_up(
    n: int,
    block: int = H3_FRAME_BLOCK,
    offset: int = H3_FRAME_OFFSET,
    minimum: int = H3_FRAME_MIN,
) -> int:
    """Snap a frame count UP to the H3 17k+5 grid (the same math the graph
    builder uses), never below the family minimum."""
    n = max(int(n), int(minimum))
    return n + ((int(offset) - n) % int(block))


def target_card_vram_gb(models: list[dict[str, Any]], width: int, height: int) -> float:
    """The VRAM (GB) of the CHEAPEST card that can hold this model set's
    concurrent load (weights only, no video working set). 0 when unknown."""
    base = _floor_gb(models, width, height, None)
    if base <= 0:
        return 0.0
    for tier in VIDEO_VRAM_TIERS_GB:
        if tier >= base:
            return tier
    return VIDEO_VRAM_TIERS_GB[-1]


def plan_segment_frames(
    models: list[dict[str, Any]],
    width: int,
    height: int,
    total_frames: int,
) -> int:
    """Return the per-segment frame count to use for a video job.

    - 0  when this is not a video (total_frames <= 0).
    - The grid-snapped TOTAL when the whole clip already fits the cheap target
      card (no segmentation needed).
    - Otherwise the LONGEST H3-grid length whose VRAM floor still fits the
      target card (>= the H3 minimum).

    The caller stores this on the job params; the graph builder splits the clip
    into ceil(total / result) equal segments.
    """
    total = int(total_frames or 0)
    if total <= 0:
        return 0
    snapped_total = grid_snap_up(total)
    target = target_card_vram_gb(models, width, height)
    if target <= 0:
        # No size information — do not guess; generate in one shot.
        return snapped_total
    if _floor_gb(models, width, height, snapped_total) <= target:
        logger.info(
            "[VideoSeg] %d-frame clip fits the target %.0f GB card — no segmentation needed.",
            snapped_total, target,
        )
        return snapped_total
    # Walk DOWN the grid from the full length to the longest one that fits.
    length = snapped_total
    best = H3_FRAME_MIN
    while length >= H3_FRAME_MIN:
        if _floor_gb(models, width, height, length) <= target:
            best = length
            break
        length -= H3_FRAME_BLOCK
    seg = max(best, H3_FRAME_MIN)
    n = max(1, int(math.ceil(snapped_total / seg)))
    logger.info(
        "[VideoSeg] Long video: targeting the %.0f GB card; split %d frame(s) into %d segment(s) "
        "of %d frame(s) each (delivered %d frames) so each sampler working set fits the cheap card.",
        target, snapped_total, n, seg, n * seg,
    )
    return seg
