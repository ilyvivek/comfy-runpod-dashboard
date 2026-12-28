"""Thread-safe reference-counted Windows Volume Mixer muter for Antigravity."""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger("AudioMute")

_LOCK = threading.Lock()
_ACTIVE_JOBS: set[str] = set()
_WE_MUTED: bool = False


def _is_agy_session(session: object) -> bool:
    """Return True if the audio session belongs to Antigravity (agy.exe)."""
    proc = getattr(session, "Process", None)
    if proc is None:
        return False
    try:
        name = str(proc.name() or "").lower()
    except Exception:
        return False
    return "agy" in name or "antigravity" in name


def _set_agy_mute(mute: bool) -> bool:
    """Mute or unmute all Antigravity audio sessions. Returns True if any session was changed."""
    changed = False
    com_inited = False
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        try:
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass

        sessions = AudioUtilities.GetAllSessions()
        for session in sessions:
            if not _is_agy_session(session):
                continue
            vol = getattr(session, "SimpleAudioVolume", None)
            if vol is None:
                continue
            try:
                if mute:
                    if not vol.GetMute():
                        vol.SetMute(1, None)
                        changed = True
                else:
                    vol.SetMute(0, None)
                    changed = True
            except Exception as exc:
                logger.warning("[AudioMute] Failed to %s Antigravity session: %s", "mute" if mute else "unmute", exc)
    except Exception as exc:
        logger.warning("[AudioMute] Audio mixer %s failed: %s", "mute" if mute else "unmute", exc)
    finally:
        if com_inited:
            try:
                import comtypes

                comtypes.CoUninitialize()
            except Exception:
                pass
    return changed


def acquire_agy_mute(job_id: str) -> None:
    """Mute Antigravity audio while at least one Nano Banana job is active."""
    global _WE_MUTED
    with _LOCK:
        was_empty = len(_ACTIVE_JOBS) == 0
        _ACTIVE_JOBS.add(job_id)
        if was_empty:
            _WE_MUTED = _set_agy_mute(True)


def release_agy_mute(job_id: str) -> None:
    """Unmute Antigravity audio when the last active Nano Banana job finishes."""
    global _WE_MUTED
    with _LOCK:
        _ACTIVE_JOBS.discard(job_id)
        if not _ACTIVE_JOBS and _WE_MUTED:
            _set_agy_mute(False)
            _WE_MUTED = False


def force_unmute_agy() -> None:
    """Force-unmute Antigravity audio on app shutdown if we muted it."""
    global _WE_MUTED
    with _LOCK:
        _ACTIVE_JOBS.clear()
        if _WE_MUTED:
            _set_agy_mute(False)
            _WE_MUTED = False
