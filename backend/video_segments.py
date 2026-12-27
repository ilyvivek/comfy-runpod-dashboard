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


def _video_extra_gb(width: int, height: int, frames: int, models: Any = None) -> float:
    """The DiT sampler's working set (GB) for `frames` at this canvas — the SAME
    formula runpod_manager uses: frames × (W/16) × (H/16) tokens at ~15 KB/token,
    floored at 4 GB."""
    from backend.runpod_manager import _effective_video_bytes_per_token, _VIDEO_EXTRA_FLOOR_GB
    w = int(width or 0)
    h = int(height or 0)
    if w <= 0 or h <= 0 or int(frames or 0) <= 0:
        return 0.0
    tokens = int(frames) * (w // 16) * (h // 16)
    return max(tokens * _effective_video_bytes_per_token(models) / (1024 ** 3), _VIDEO_EXTRA_FLOOR_GB)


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
    # frames=1 uses the peak-stage weight floor instead of summing sequential Wan+H3 stages together, so WanH3 targets 48 GB instead of 80 GB.
    base = _floor_gb(models, width, height, 1)
    if base <= 0:
        return 0.0
    for tier in VIDEO_VRAM_TIERS_GB:
        if tier >= base:
            return tier
    return VIDEO_VRAM_TIERS_GB[-1]


WAN_FRAME_BLOCK = 4
WAN_FRAME_OFFSET = 1
WAN_PIECE_CAP = 81        # Wan 2.2 A14B native length: 81 frames = 5 s at 16 fps
WAN_PIECE_MIN = 25


def wan_snap_up(n: int) -> int:
    """Snap a frame count UP to the Wan 4k+1 grid (min 5) - the same math the graph builder uses."""
    n = max(int(n), 5)
    return n + ((WAN_FRAME_OFFSET - n) % WAN_FRAME_BLOCK)


def _plan_wan_segment_frames(models: list[dict[str, Any]], width: int, height: int, total: int, card_vram_gb: float = 0.0) -> int:
    """Per-piece frame count for a Wan 2.2 video, on the 4k+1 grid.

    A clip that fits ONE piece (<= 81 frames) is returned unchanged (snapped to the grid), so short videos stay a single pass.
    A longer clip is cut into 81-frame pieces, or shorter ones only when the card's free room cannot hold 81 frames."""
    snapped_total = wan_snap_up(total)
    if snapped_total <= WAN_PIECE_CAP:
        logger.info("[VideoSeg] Wan clip of %d frame(s) fits one %d-frame piece - no segmentation.", snapped_total, WAN_PIECE_CAP)
        return snapped_total
    seg = WAN_PIECE_CAP
    note = "native piece length"
    try:
        _resident_models = [m for m in models if (m.get("type") or "").lower() != "text_encoders" and not m.get("svi_extra")]
        resident = _floor_gb(_resident_models, width, height, None) if _resident_models else 0.0
        _asked = float(card_vram_gb or 0.0)
        target = _asked if _asked > 0 else target_card_vram_gb([m for m in models if not m.get("svi_extra")], width, height)
        if resident > 0 and target > 0:
            budget = target * USABLE_VRAM_FRACTION - resident - VIDEO_HEADROOM_GB
            if budget > 0:
                while seg > WAN_PIECE_MIN and _video_extra_gb(width, height, seg) > budget:
                    seg -= WAN_FRAME_BLOCK
                if seg < WAN_PIECE_CAP:
                    note = "shortened to fit the %.0f GB card's %.1f GB free room" % (target, budget)
            else:
                note = "no free room figure (weights %.0f GB on %.0f GB) - native piece length kept" % (resident, target)
    except Exception as exc:
        logger.info("[VideoSeg] Wan piece sizing from the card skipped (%s) - native %d-frame pieces.", exc, WAN_PIECE_CAP)
    logger.info("[VideoSeg] Wan long video: %d frame(s) requested (grid-snapped %d) -> %d-frame pieces (%s).", total, snapped_total, seg, note)
    return seg


def add_svi_models_for_job(models: list[dict[str, Any]], total_frames: int, seg: int, where: str = "job") -> list[dict[str, Any]]:
    """Wan 2.2 A14B jobs that need MORE THAN ONE piece also need the Stable Video Infinity LoRAs (and the I2V high/low pair when the
    job's own pair is not I2V) on the pod. Append them to `models` IN PLACE (flagged svi_extra) and return what was added.
    Anything else (short clips, other families, the 5B) adds nothing."""
    try:
        total, seg = int(total_frames or 0), int(seg or 0)
        if total <= 0 or seg <= 0:
            return []
        from backend.recipe_library import _detect_video_family, wan_a14b_is_14b, svi_extra_models, models_have_wanh3_still
        core = [str(m.get("filename") or "") for m in models
                if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")]
        _fam = _detect_video_family(core, wanh3_still=models_have_wanh3_still(models)) if core else ""
        if _fam == "wani2vh3":
            # PSEUDO-HYBRID (Long-form 15): pieces are H3-grid sized; more than one piece needs the SVI LoRAs for the Wan stage.
            if seg >= grid_snap_up(total):
                return []
        elif _fam == "wanh3":
            # WANH3 HYBRID (2026-12-22): pieces 2+ are pseudo-hybrid (Wan I2V from the previous last frame, then the H3 refine), so a film of
            # more than one piece needs the Wan I2V pair + a frame-interpolation model on the pod. A single piece pulls nothing.
            _eff = min(seg, 107)
            if seg >= grid_snap_up(total) or _eff >= grid_snap_up(total):
                return []
            from backend.recipe_library import wanh3_pseudo_extra_models
            _wh_added = wanh3_pseudo_extra_models(models)
            for m in _wh_added:
                models.append(m)
            logger.info(
                "[VideoSeg] WanH3 Hybrid %s needs more than one piece (%d requested frame(s), %d-frame pieces): added %d file(s) to the downloads for the "
                "pseudo-hybrid pieces 2+: %s.", where, total, seg, len(_wh_added), [m["filename"] for m in _wh_added] or "none (already queued)",
            )
            return _wh_added
        elif not core or _fam != "wan22" or not wan_a14b_is_14b(core):
            return []
        elif seg >= wan_snap_up(total):
            return []
        added = svi_extra_models(models)
        for m in added:
            models.append(m)
        if added:
            logger.info(
                "[VideoSeg] Wan 2.2 A14B %s needs %d piece(s) of %d frame(s) for %d requested frame(s): added %d file(s) to the pod's downloads "
                "for the Stable Video Infinity continuation: %s.",
                where, 1 + -(-(wan_snap_up(total) - seg) // max(1, seg - 9)), seg, total, len(added), [m["filename"] for m in added],
            )
        return added
    except Exception as exc:
        logger.warning("[VideoSeg] Could not add the Stable Video Infinity files for this Wan job (%s) - the clip may fall back to a plain last-frame chain.", exc)
        return []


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
    # NO-SIZE FIX (2026-12-23): the AI correctly omits width/height, so they arrive as 0 and the working set was
    # sized at 0 GB ("no segmentation needed") while the launch VRAM floor used the family's video render canvas.
    # Use that SAME canvas table here (backend.recipe_library._VIDEO_FAMILY_DEFAULTS), so the two always agree.
    try:
        if int(width or 0) <= 0 or int(height or 0) <= 0:
            from backend.recipe_library import _detect_video_family as _dvf_s, _VIDEO_FAMILY_DEFAULTS as _vfd_s, models_have_wanh3_still as _mhs_s
            _fam_s = _dvf_s([str(m.get("filename") or "") for m in models
                             if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")],
                            wanh3_still=_mhs_s(models))
            _fd_s = _vfd_s.get(_fam_s) or {}
            _fw_s, _fh_s = int(_fd_s.get("width") or 0), int(_fd_s.get("height") or 0)
            if _fw_s > 0 and _fh_s > 0:
                logger.info("[GenQueue] Segment planning canvas: job has no width/height -> using the %s video render canvas %dx%d (same as the VRAM floor)", _fam_s, _fw_s, _fh_s)
                width, height = _fw_s, _fh_s
    except Exception as _cv_exc:
        logger.info("[GenQueue] Segment planning canvas lookup skipped (%s) - keeping the given size %sx%s.", _cv_exc, width, height)
    # WAN 2.2 (Long-form 14): a different frame grid (4k+1) and a native piece of 81 frames (5 s), see _plan_wan_segment_frames.
    try:
        from backend.recipe_library import _detect_video_family, models_have_wanh3_still
        _core_names = [str(m.get("filename") or "") for m in models
                       if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")]
        _wh_s = models_have_wanh3_still(models)
        if _core_names and _detect_video_family(_core_names, wanh3_still=_wh_s) == "wan22":
            return _plan_wan_segment_frames(models, width, height, total, card_vram_gb)
        if _core_names and _detect_video_family(_core_names, wanh3_still=_wh_s) == "wani2vh3":
            # PSEUDO-HYBRID (Long-form 15): one piece = one 81-frame Wan clip converted to 24 fps = at most 107 H3 frames.
            from backend.recipe_library import _PSEUDO_PIECE_CAP
            _snapped = grid_snap_up(total)
            _p15 = min(_snapped, _PSEUDO_PIECE_CAP)
            logger.info("[VideoSeg] Pseudo-hybrid: %d frame(s) requested (grid-snapped %d) -> %d-frame pieces (an 81-frame Wan clip converts to at most %d).",
                        total, _snapped, _p15, _PSEUDO_PIECE_CAP)
            return _p15
    except Exception as _fam_exc:
        logger.info("[VideoSeg] Video family check skipped (%s) - using the H3 grid.", _fam_exc)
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
    # SAME ESTIMATE AS THE LAUNCH FLOOR (2026-12-23): a length fits when the launch floor for that many frames
    # (runpod_manager._vram_floor_for_set, with every queued model incl. LoRAs and its own 2 GB headroom) is at most the
    # card's size - exactly the test the launch uses to accept a card. The old budget (92% of the card minus weights minus a
    # second 2 GB headroom, no LoRAs) split a 124-frame H3 clip the floor said fits a 48 GB card (45.8 GB).
    def _fits(n_frames: int) -> bool:
        return _floor_gb(models, width, height, int(n_frames)) <= target
    _full_floor = _floor_gb(models, width, height, snapped_total)
    if _full_floor <= target:
        logger.info(
            "[VideoSeg] %d-frame clip (launch floor %.1f GB) fits %s %.0f GB card (%.0f GB weights) "
            "- no segmentation needed.",
            snapped_total, _full_floor, basis, target, resident,
        )
        return snapped_total
    if not _fits(H3_FRAME_MIN):
        logger.info(
            "[VideoSeg] Even the shortest piece (launch floor %.1f GB) does not fit %s %.0f GB card (%.0f GB weights) "
            "- keeping one shot; the GPU floor sizes the card for the whole clip.",
            _floor_gb(models, width, height, H3_FRAME_MIN), basis, target, resident,
        )
        return snapped_total
    # Walk DOWN the grid from the full length to the longest one whose launch floor fits.
    length = snapped_total
    best = H3_FRAME_MIN
    while length >= H3_FRAME_MIN:
        if _fits(length):
            best = length
            break
        length -= H3_FRAME_BLOCK
    seg = max(best, H3_FRAME_MIN)
    # NO OVERSHOOT: keep the piece count the longest fitting length needs, but use the SHORTEST grid length that still
    # needs no more pieces (equal pieces), so a split delivers about the requested frames, not n x the longest piece.
    try:
        from backend.recipe_library import _chain_carry, _chain_piece_count
        n = _chain_piece_count(snapped_total, seg, _chain_carry(seg))
        s2 = seg - H3_FRAME_BLOCK
        while s2 >= H3_FRAME_MIN and _chain_piece_count(snapped_total, s2, _chain_carry(s2)) <= n:
            seg = s2
            s2 -= H3_FRAME_BLOCK
        delivered = seg + (n - 1) * (seg - _chain_carry(seg))
    except Exception as _ov_exc:
        logger.info("[VideoSeg] Equal-piece sizing skipped (%s) - keeping the longest fitting length.", _ov_exc)
        n = max(1, int(math.ceil(snapped_total / seg)))
        delivered = n * seg
    logger.info(
        "[VideoSeg] Long video: targeting the %s %.0f GB card (%.0f GB weights; launch floor %.1f GB for the whole clip); split %d frame(s) "
        "into %d piece(s) of %d frame(s) each (delivered %d frames, %d join(s)) so each piece's launch floor (%.1f GB) fits the card.",
        basis, target, resident, _full_floor, snapped_total, n, seg, delivered, max(0, n - 1), _floor_gb(models, width, height, seg),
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


def max_uncut_clip_seconds(
    models: list[dict[str, Any]],
    card_vram_gb: float,
    width: int = 0,
    height: int = 0,
    lora_headroom_gb: float = 2.0,
) -> tuple[int, int]:
    """Return (max_seconds, max_frames) on the H3 17k+5 grid (24 fps) that fits
    on `card_vram_gb` without segmentation, reserving `lora_headroom_gb` for
    LoRAs, using the exact same _floor_gb formula as plan_segment_frames.
    Minimum 5s if card_vram_gb <= 0."""
    _vram = float(card_vram_gb or 0.0)
    if _vram <= 0:
        _min_f = grid_snap_up(5 * 24)
        return 5, _min_f
    _headroom = max(0.0, float(lora_headroom_gb or 0.0))
    _eff_vram = _vram - _headroom
    _w, _h = int(width or 0), int(height or 0)
    if _w <= 0 or _h <= 0:
        try:
            from backend.recipe_library import _detect_video_family, _VIDEO_FAMILY_DEFAULTS, models_have_wanh3_still
            _fam = _detect_video_family(
                [str(m.get("filename") or "") for m in models
                 if (m.get("type") or "").lower() in ("diffusion_models", "checkpoints", "models") and not m.get("svi_extra")],
                wanh3_still=models_have_wanh3_still(models),
            )
            _fd = _VIDEO_FAMILY_DEFAULTS.get(_fam) or {}
            _w = int(_fd.get("width") or 2048)
            _h = int(_fd.get("height") or 1152)
        except Exception:
            _w, _h = 2048, 1152
    best_frames = H3_FRAME_MIN
    if _floor_gb(models, _w, _h, best_frames) > _eff_vram:
        _min_f = grid_snap_up(5 * 24)
        logger.info("[VideoSeg] max_uncut_clip_seconds: %.0f GB card @ %dx%d (lora_headroom=%.1f GB) -> fallback 5s (%d frames).", _vram, _w, _h, _headroom, _min_f)
        return 5, _min_f
    while best_frames + H3_FRAME_BLOCK <= 2400:
        nxt = best_frames + H3_FRAME_BLOCK
        if _floor_gb(models, _w, _h, nxt) <= _eff_vram:
            best_frames = nxt
        else:
            break
    max_seconds = max(5, int(best_frames // 24))
    logger.info(
        "[VideoSeg] max_uncut_clip_seconds: %.0f GB card @ %dx%d (lora_headroom=%.1f GB) -> %ds (%d frames, floor %.1f GB).",
        _vram, _w, _h, _headroom, max_seconds, best_frames, _floor_gb(models, _w, _h, best_frames),
    )
    return max_seconds, best_frames
