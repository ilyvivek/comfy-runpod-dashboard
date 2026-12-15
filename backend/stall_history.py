"""Stall history — the memory of download URLs that are KNOWN-BAD, per model.

REDESIGN (user mandate 2026-09-26): the old module recorded a URL as
"never-again" on ANY stall relay — but a stall is a SPEED event, and download
speed is dominated by the pod's NODE/NETWORK (the GPU), not the URL. That
branded perfectly-good URLs as dead because of a slow node (seen live
2026-09-26: krea2_turbo_fp8_scaled's HuggingFace URL was flagged after a
false-positive stall, and the AI abandoned the user's verified gold-standard
model).

The new model separates the two facts:

  * DEAD URL (definitive, GPU-independent): the server returned HTTP 404/410.
    Recorded directly via record_dead_url().

  * STALL OBSERVATION (GPU-dependent): a download was slow on a specific
    GPU+cloud pair. Recorded via record_observation(). A single stall proves
    nothing about the URL — it is usually the node.

A URL becomes NEVER-AGAIN when EITHER:
  (a) it was verified dead (404/410), OR
  (b) its last TWO consecutive observations were BOTH stalls on TWO DIFFERENT
      TRUSTED (high-performing) GPU+cloud pairs. A successful download between
      two stalls breaks the chain; two stalls on the SAME pair do not count.

"Trusted pair" (user definition 2026-09-26): >= 5 successful boots AND a
success:failure ratio >= 2 (zero failures counts as infinite). Read from
backend/gpu_stats.py.

The stall THRESHOLDS are untouched (AGENTS.md 5a) — this module only decides
what to REMEMBER, never when to flag or kill.

The file lives NEXT TO THE EXE (like recipe_library.json / model_tracking.json)
so it survives restarts and is not wiped by PyInstaller's temp folder. Shape:

    {
      "<model filename>": {
        "urls": ["<404/410 url>"],                 # definitive dead
        "observations": {                           # url -> [ {gpu, cloud, stalled, ts} ]
          "<url>": [{"gpu": "...", "cloud": "...", "stalled": true, "ts": 0.0}]
        },
        "updated_ts": 0.0
      }
    }

All log messages are prefixed [StallHistory] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("StallHistory")

STALL_HISTORY_FILENAME = "stall_history.json"

# Keep at most this many recorded DEAD URLs per model so the file stays small.
MAX_URLS_PER_MODEL = 50
# Keep at most this many OBSERVATIONS per URL (the consecutive rule only ever
# looks at the last two, so a short window is plenty).
MAX_OBSERVATIONS_PER_URL = 10


def _history_path() -> Path:
    """Locate the history file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(STALL_HISTORY_FILENAME)


def load_history() -> dict[str, Any]:
    """Read the stall history file; return an empty dict if missing/corrupt."""
    path = _history_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[StallHistory] Could not read %s (%s) — starting empty.", path, exc)
        return {}


def save_history(data: dict[str, Any]) -> None:
    """Write the stall history to disk (atomic-ish: write temp then rename)."""
    path = _history_path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[StallHistory] Could not write %s: %s", path, exc)


def _pair_key(gpu_id: Any, cloud: Any) -> str:
    """Canonical GPU+cloud pair key (matches backend.gpu_stats._key)."""
    return f"{str(gpu_id or '').strip()}|{str(cloud or '').strip().upper()}"


def _entry(data: dict[str, Any], filename: str) -> dict[str, Any]:
    entry = data.get(filename)
    if not isinstance(entry, dict):
        entry = {"urls": [], "observations": {}, "updated_ts": 0.0}
    if not isinstance(entry.get("urls"), list):
        entry["urls"] = []
    if not isinstance(entry.get("observations"), dict):
        entry["observations"] = {}
    return entry


def record_dead_url(filename: str, url: str) -> int:
    """Record that `url` is VERIFIED DEAD (HTTP 404/410) for model `filename`.

    This is the ONLY definitive, GPU-independent way a URL becomes never-again.
    Returns how many dead URLs are now recorded for the model. Safe to call
    with an empty filename/url (nothing recorded). A duplicate is not recorded
    twice (the list is a set of KNOWN-BAD links, not a timeline).
    """
    filename = str(filename or "").strip()
    url = str(url or "").strip()
    if not filename or not url:
        return 0
    data = load_history()
    entry = _entry(data, filename)
    urls = entry["urls"]
    if url in urls:
        return len(urls)  # already known-bad — nothing new to record
    urls.append(url)
    entry["urls"] = urls[-MAX_URLS_PER_MODEL:]
    entry["updated_ts"] = time.time()
    data[filename] = entry
    save_history(data)
    logger.info(
        "[StallHistory] Recorded VERIFIED-DEAD URL for '%s' (%.120s) — %d dead URL(s) now in the never-again list.",
        filename, url, len(urls),
    )
    return len(urls)


def record_observation(filename: str, url: str, gpu_id: str, cloud: str, stalled: bool) -> None:
    """Record ONE download observation for `url` on a GPU+cloud pair.

    `stalled=True` means the pod's speed watchdog flagged this download as slow;
    `stalled=False` means the download COMPLETED (a success breaks the
    consecutive chain). A URL is promoted to never-again only when its last two
    observations are both stalls on two DIFFERENT trusted pairs (see
    _is_promoted). Never raises.
    """
    filename = str(filename or "").strip()
    url = str(url or "").strip()
    if not filename or not url:
        return
    # WHERE-TO-GENERATE (2026-12-15): non-RunPod providers have no cloud tag —
    # their observations must never feed the RunPod "never again" promotion.
    if not str(cloud or "").strip():
        return
    data = load_history()
    entry = _entry(data, filename)
    obs = entry["observations"]
    lst = obs.get(url)
    if not isinstance(lst, list):
        lst = []
    lst.append({
        "gpu": str(gpu_id or ""),
        "cloud": str(cloud or "").upper(),
        "stalled": bool(stalled),
        "ts": time.time(),
    })
    obs[url] = lst[-MAX_OBSERVATIONS_PER_URL:]
    entry["updated_ts"] = time.time()
    data[filename] = entry
    save_history(data)
    pair = _pair_key(gpu_id, cloud)
    if stalled:
        logger.info(
            "[StallHistory] Stall observed for '%s' on %s — %d observation(s) recorded (a URL is only branded dead after 2 consecutive stalls on 2 DIFFERENT trusted GPUs).",
            filename, pair, len(obs[url]),
        )
        if _is_promoted(obs[url]):
            logger.warning(
                "[StallHistory] '%s' URL PROMOTED to never-again: it stalled on 2 consecutive trusted GPUs (%s).",
                filename, " then ".join(_pair_key(o.get("gpu"), o.get("cloud")) for o in obs[url][-2:]),
            )
    else:
        logger.info(
            "[StallHistory] Successful download observed for '%s' on %s — the consecutive-stall chain is reset.",
            filename, pair,
        )


def _is_promoted(observations: list[dict[str, Any]]) -> bool:
    """True when the last TWO observations are both stalls on two DIFFERENT
    trusted GPU+cloud pairs (the user's consecutive rule, 2026-09-26).

    - A successful download between two stalls breaks the chain (the last two
      are not both stalls).
    - Two stalls on the SAME pair do not count (the node is the likely cause).
    - Both pairs must be TRUSTED (>= 5 successful boots AND success:failure
      ratio >= 2) — a stall on a weak node is never blamed on the URL.
    """
    if len(observations) < 2:
        return False
    last, prev = observations[-1], observations[-2]
    if not (last.get("stalled") and prev.get("stalled")):
        return False
    lk = _pair_key(last.get("gpu"), last.get("cloud"))
    pk = _pair_key(prev.get("gpu"), prev.get("cloud"))
    if lk == pk:
        return False  # same pair twice — not the URL's fault
    try:
        from backend.gpu_stats import is_trusted_pair
        return (
            is_trusted_pair(last.get("gpu"), last.get("cloud"))
            and is_trusted_pair(prev.get("gpu"), prev.get("cloud"))
        )
    except Exception as exc:
        logger.info("[StallHistory] Trusted-pair check unavailable (%s) — not promoting.", exc)
        return False


def get_stalled_urls(filename: str) -> list[str]:
    """Return every URL that is NEVER-AGAIN for `filename` (possibly empty).

    A URL is never-again when it was verified dead (404/410) OR its last two
    observations were consecutive stalls on two different trusted GPU pairs.
    """
    filename = str(filename or "").strip()
    if not filename:
        return []
    entry = load_history().get(filename)
    if not isinstance(entry, dict):
        return []
    out: list[str] = []
    dead = entry.get("urls")
    if isinstance(dead, list):
        out.extend(str(u) for u in dead if u)
    obs = entry.get("observations")
    if isinstance(obs, dict):
        for url, observations in obs.items():
            if url and isinstance(observations, list) and _is_promoted(observations):
                if url not in out:
                    out.append(str(url))
    return out
