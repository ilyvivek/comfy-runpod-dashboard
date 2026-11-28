"""Long-video segmentation for MiniMax H3 (2026-11-24, user mandate).

THE PROBLEM: a video's sampler working set grows with the FRAME COUNT
(see runpod_manager._vram_floor_for_set), so a long H3 clip is forced onto a
big, expensive card (an 80 GB H100 at ~$4/hr) even though a cheap card would
suffice for a SHORT clip. The user's request was to keep long clips on a
cheaper card by generating them as several short SEGMENTS and joining them.

THE RULE (user-approved): target the CHEAPEST card that can hold the H3 model
weights, then use the LONGEST H3-grid length whose working set STILL FITS that
card with headroom. Because the generation queue runs ONE job at a time,
more/shorter segments give no speed benefit — so the longest fitting segment is
best for BOTH speed and cost. The segments are chained and stitched inside the
pod's single ComfyUI job (recipe_library.build_workflow_from_models), so the
user only ever sees one job and one mp4.

WHY THE "FITS" TEST USES WEIGHTS + WORKING SET + HEADROOM, NOT THE OLD FLOOR
(2026-11-24, seen live): the first version compared the whole clip against
runpod_manager's floor, whose video branch counts only checkpoint + video working
set and OMITS the text encoder. On a 48 GB A40 the H3 stack loads ~35 GB of
weights (14.9 GB text encoder + 20 GB diffusion) and then a 15-second clip's
sampler working set piled on top, thrashing the card; the app's no-progress
watchdog cancelled a job that was merely slow to initialise. The correct test
is: does the card hold the RESIDENT weights AND the segment's video working set,
with headroom left over?

SCOPE: H3 ONLY for now (the app's only image-to-video family, which is what
chaining by "last frame -> first frame" needs).

WHERE THE NUMBER IS COMPUTED: at enqueue time (generation_queue.add_job for the
manual queue; the AI's launch scan for a plan) to size the LAUNCH VRAM floor,
then AGAIN at run time from the card that is actually running before the graph
is built. The SECOND value wins and is stored on the job params as
"_video_segment_frames"; the graph builder reads that ONE stored value, so the
anchor the user asked for — "pieces as long as the actual card allows" — holds
even when they picked a bigger card by hand.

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
# longest clip whose working set still fits that size with headroom.
VIDEO_VRAM_TIERS_GB = (16.0, 24.0, 32.0, 48.0, 80.0, 96.0, 141.0, 192.0)

# A card's NOMINAL size is a little larger than the VRAM ComfyUI can actually
# use (an "A40 48 GB" reports 45,490 MB total = 44.4 GB). Treat only this
# fraction of the nominal size as usable so the floor never sits exactly on the
# edge, which is what thrashed the card on 2026-11-24.
USABLE_VRAM_FRACTION = 0.92

# Free VRAM left unused on purpose (activations, ComfyUI, the VAE decode). The
# observed stall needed ~11 GB more than the card had; 2 GB of slack plus the
# usable fraction above keeps a segmented job comfortably inside the card.
VIDEO_HEADROOM_GB = 2.0

# MiniMax H3 samples on a 17k+5 frame grid (verified against the official
# template: length = n + ((5 - n) % 17), minimum 5). Kept here so the planner
# snaps segment lengths EXACTLY the way the graph builder snaps clip lengths.
H3_FRAME_BLOCK = 17
H3_FRAME_OFFSET = 5
H3_FRAME_MIN = 5


def _floor_gb(models: list[dict[str, Any]], width: int, height: int, frames: int | None) -> float:
    """The app's ONE VRAM-floor formula (runpod_manager._vram_floor_for_set).
    With frames=None this is the RESIDENT weight load (diffusion + text encoder
    + vae), which is what has to stay in VRAM while sampling. Imported lazily so
    this light module never drags runpod_manager in at load."""
    from backend.runpod_manager import _vram_floor_for_set
    res = (int(width), int(height)) if int(width or 0) > 0 and int(height or 0) > 0 else None
    return float(_vram_floor_for_set(models, res, frames=frames)[0])


def _video_extra_gb(width: int, height: int, frames: int) -> float:
    """The DiT sampler's working set (GB) for `frames` at this canvas — the SAME
    formula runpod_manager uses: frames × (W/16) × (H/16) tokens at ~15 KB/token,
    floored at 4 GB."""
    from backend.runpod_manager import _VIDEO_BYTES_PER_TOKEN, _VIDEO_EXTRA_FLOOR_GB
    w = int(width or 0)
    h = int(height or 0)
    if w <= 0 or h <= 0 or int(frames or 0) <= 0:
        return 0.0
    tokens = int(frames) * (w // 16) * (h // 16)
    return max(tokens * _VIDEO_BYTES_PER_TOKEN / (1024 ** 3), _VIDEO_EXTRA_FLOOR_GB)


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
    """The nominal VRAM (GB) of the CHEAPEST card that can hold this model set's
    RESIDENT load (weights only). 0 when unknown."""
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
    card_vram_gb: float = 0.0,
) -> int:
    """Return the per-segment frame count to use for a video job.

    `card_vram_gb` (2026-11-24): the nominal VRAM of the card the job will
    ACTUALLY run on. 0 means "not known yet" — the cheapest card that holds the
    weights is used (the launch-time estimate). Passing the real card is what
    makes pieces as long as that card allows, so a bigger card buys fewer joins.

    - 0  when this is not a video (total_frames <= 0).
    - The grid-snapped TOTAL when the whole clip already fits the card's free
      room, or when the free room is too small to hold a useful segment (the GPU
      floor then picks a card big enough — no segmentation).
    - Otherwise the LONGEST H3-grid length whose video working set still fits
      the card's free room with headroom.

    The caller stores this on the job params; the graph builder splits the clip
    into ceil(total / result) equal segments.
    """
    total = int(total_frames or 0)
    if total <= 0:
        return 0
    snapped_total = grid_snap_up(total)
    # TEXT-ENCODER OFFLOAD (user mandate 2026-11-28): the pod launches ComfyUI
    # with --disable-smart-memory, so the (large) text encoder is freed from VRAM
    # after the prompt is encoded and is NOT resident while the sampler runs. Size
    # the segment budget from the resident set WITHOUT the text encoder, so the
    # freed ~15 GB buys much longer segments (fewer joins) on the same card. The
    # cheapest-card choice (target_card_vram_gb) still counts the FULL set, since
    # the text encoder must still LOAD at boot.
    _resident_models = [m for m in models
                        if (m.get("type") or "").lower() != "text_encoders"]
    resident = _floor_gb(_resident_models if _resident_models else models, width, height, None)
    if resident <= 0:
        return snapped_total
    _asked = float(card_vram_gb or 0.0)
    target = _asked if _asked > 0 else target_card_vram_gb(models, width, height)
    if target <= 0:
        return snapped_total
    basis = "the RUNNING" if _asked > 0 else "the cheapest"
    usable = target * USABLE_VRAM_FRACTION
    budget = usable - resident - VIDEO_HEADROOM_GB
    if budget <= 0:
        logger.info(
            "[VideoSeg] The model weights (%.0f GB) leave no free room on %s %.0f GB card "
            "— keeping one shot; the GPU floor sizes the card for the whole clip.",
            resident, basis, target,
        )
        return snapped_total
    _full = _video_extra_gb(width, height, snapped_total)
    if _full <= budget:
        logger.info(
            "[VideoSeg] %d-frame clip (%.1f GB working set) fits %s %.0f GB card's %.1f GB free room "
            "— no segmentation needed.",
            snapped_total, _full, basis, target, budget,
        )
        return snapped_total
    # Walk DOWN the grid from the full length to the longest one that fits.
    length = snapped_total
    best = H3_FRAME_MIN
    while length >= H3_FRAME_MIN:
        if _video_extra_gb(width, height, length) <= budget:
            best = length
            break
        length -= H3_FRAME_BLOCK
    seg = max(best, H3_FRAME_MIN)
    n = max(1, int(math.ceil(snapped_total / seg)))
    logger.info(
        "[VideoSeg] Long video: targeting the %s %.0f GB card (%.0f GB weights + %.1f GB free room); split %d frame(s) "
        "into %d segment(s) of %d frame(s) each (delivered %d frames, %d join(s)) so each sampler working set fits the card.",
        basis, target, resident, budget, snapped_total, n, seg, n * seg, max(0, n - 1),
    )
    return seg


def plan_segment_frames_for_card(
    models: list[dict[str, Any]],
    width: int,
    height: int,
    total_frames: int,
    card_vram_gb: float,
) -> int:
    """The pieces for the card that is actually running (see plan_segment_frames)."""
    return plan_segment_frames(models, width, height, total_frames, card_vram_gb=float(card_vram_gb or 0.0))
