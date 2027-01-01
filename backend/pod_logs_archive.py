"""Persistent archive of every pod-side log so a pod failure is diagnosable.

USER MANDATE (2026-09-01): the most recent real run (pod
`abxz5rus111que`, ~5:50 PM CST) failed with "ComfyUI accepted the
workflow but never started executing it" — the user terminated the
pod after 13 minutes of silence, and the pod-side logs (which the
pod reporter on port 8189 DID collect) were LOST because we only
fetched them on demand. RunPod pods are 100% ephemeral (AGENTS.md
§4): once terminated, nothing is reachable.

This module solves that by continuously polling the pod reporter while
the pod is alive and writing every fetch to a local file under
`dist/pod_logs/<pod_id>/<created_at>/`. The folder survives pod
termination, so the next "accept-but-never-execute" failure will
have its bootstrap / ComfyUI / download / GPU / disk-listing logs
on disk for postmortem — even if the pod is gone.

DESIGN (per `plans/pod_log_archive_and_progress_diagnostics.md`):

- One folder per pod session (timestamped, never overwritten).
- One file per log source (bootstrap / comfyui / download / gpu / ls).
- A single `meta.json` carries the pod id, created_at, and any
  prompt_ids the user attempted.
- Append-only writes; no in-memory buffering (a crash mid-session
  still leaves a usable file).
- "Append the diff" — each poll computes a hash of the pod-side
  content; only the new portion is written.
- Redacts tokens before writing (re-uses `runpod_manager._redact`).

LIFECYCLE:

- `start(pod_id)` — called from `RunPodManager.create_pod` once the
  pod is created. Creates the folder, writes `meta.json`, kicks off
  a background task that polls every 10 s and appends.
- `flush_now(pod_id)` — called from `_dump_pod_diagnostics` and from
  `terminate_pod` so the last words of a failed/dying pod are
  captured before the pod disappears.
- `stop(pod_id)` — cancels the background task and writes one final
  snapshot. Idempotent.
- `stop_all()` — called from `main.py` shutdown.

All log messages are prefixed `[PodLogsArchive]` and written in plain
English (AGENTS.md §10b).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

from backend import session_ctx

logger = logging.getLogger("PodLogsArchive")

# The port the pod's status reporter listens on (mirrors runpod_manager.STATUS_PORT
# without creating a circular import — we re-declare the constant intentionally so
# this module stays a leaf and can be imported from anywhere).
STATUS_PORT = 8189

# Log sources the pod's reporter serves (mirrors fetch_pod_logs in runpod_manager).
# The first tuple element is the local file name; the second is the URL path.
LOG_SOURCES: tuple[tuple[str, str], ...] = (
    ("bootstrap", "/bootstraplog"),
    ("comfyui", "/comfylog"),
    ("download", "/dllog"),
    ("gpu", "/gpulog"),
    ("ls", "/ls"),
    ("all", "/alllogs"),
)

# Sources the pod reporter can serve from a byte position (?offset=N), archived in full and in order.
OFFSET_SOURCES = {"bootstrap", "comfyui", "gpu"}

# Poll cadence. The pod reporter returns the WHOLE accumulated log on every
# fetch; we append only the new tail. 10 s is a good balance between
# diagnostic freshness and not flooding the network / disk.
POLL_INTERVAL_SECONDS = 10

# How much of the pod-side log to keep per file. The pod reporter concatenates
# growing files; after an hour the all-logs file is often >5 MB. Capping at
# 10 MB per file (rolling) keeps the archive bounded without losing the
# newest data.
MAX_FILE_BYTES = 10 * 1024 * 1024

# Token / key redaction (copied from runpod_manager._redact so this module
# stays import-leaf). The list MUST match the canonical redaction in
# runpod_manager; if you update one, update the other.
_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}"), "Bearer <REDACTED>"),
    (re.compile(r"\bhf_[A-Za-z0-9]{16,}\b"), "hf_<REDACTED>"),
    (re.compile(r"\brpa_[A-Za-z0-9]{16,}\b"), "rpa_<REDACTED>"),
    (re.compile(r"\bsk-or-[A-Za-z0-9\-]{16,}\b"), "sk-or-<REDACTED>"),
    (re.compile(r"\bghp_[A-Za-z0-9]{16,}\b"), "ghp_<REDACTED>"),
    (re.compile(r"\bgho_[A-Za-z0-9]{16,}\b"), "gho_<REDACTED>"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"), "github_pat_<REDACTED>"),
    (re.compile(r"\bCIVITAI_API_KEY=[^\s&]+"), "CIVITAI_API_KEY=<REDACTED>"),
)


def _redact(text: str) -> str:
    """Strip API keys / tokens from a log line. Mirrors runpod_manager._redact."""
    if not text:
        return text
    out = text
    for pattern, replacement in _REDACT_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


def _archive_root() -> Path:
    """The folder under which every per-pod archive lives.

    Frozen: next to the exe. Source: the project root (where the user
    runs the dev server).
    """
    from backend.data_paths import data_dir
    return data_dir() / "pod_logs"


# ----------------------------------------------------------------- per-pod state


class _PodArchive:
    """Background poller + per-source file writer for a single pod session."""

    def __init__(self, pod_id: str) -> None:
        self.pod_id = pod_id
        self.created_at = time.strftime("%Y%m%d_%H%M%S")
        self.folder = _archive_root() / pod_id / self.created_at
        self._task: Optional[asyncio.Task[None]] = None
        self._stopped = False
        # Per-source "what we already wrote" state. Keyed by source name.
        self._written_hashes: dict[str, str] = {}
        self._written_lengths: dict[str, int] = {}
        # FULL-LOG ARCHIVING (2026-12-18): byte offset already copied, per source, for the
        # sources the pod reporter can serve from a position (None = old reporter, use the tail diff).
        self._offsets: dict[str, Optional[int]] = {}
        self._relay_partial: str = ""
        self._relayed_lines = 0
        self._boot_milestones: list[str] = []
        # Track prompt_ids the user submitted so meta.json can show them.
        self.prompt_ids: list[str] = []

    @property
    def started(self) -> bool:
        return self._task is not None and not self._task.done()

    # --- public API ----------------------------------------------------

    def start(self) -> None:
        """Create the folder, write meta.json, kick off the polling task."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error(
                "[PodLogsArchive] Could not create archive folder %s: %s — archiving disabled for pod %s.",
                self.folder, exc, self.pod_id,
            )
            return
        self._write_meta()
        logger.info(
            "[PodLogsArchive] Started archiving for pod %s -> %s (poll every %d s, redaction ON, per-file cap %.0f MB).",
            self.pod_id, self.folder, POLL_INTERVAL_SECONDS, MAX_FILE_BYTES / (1024 * 1024),
        )
        loop = asyncio.get_event_loop()
        self._task = loop.create_task(self._poll_loop(), name=f"pod-archive-{self.pod_id}")

    def record_prompt_id(self, prompt_id: str) -> None:
        """Called by the generation path so meta.json can list attempted prompts."""
        if not prompt_id or prompt_id in self.prompt_ids:
            return
        self.prompt_ids.append(prompt_id)
        # Rewrite meta.json in place (cheap; only one file).
        self._write_meta()

    async def flush_now(self) -> None:
        """One extra snapshot NOW, on demand. Used by terminate / diag dump."""
        await self._fetch_and_write_all()

    async def stop(self) -> None:
        """Cancel the polling task, do one final snapshot, mark stopped."""
        self._stopped = True
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        # One last fetch so the archive holds the pod's final words.
        try:
            await self._fetch_and_write_all()
        except Exception as exc:
            logger.warning("[PodLogsArchive] Final snapshot failed for pod %s: %s", self.pod_id, exc)
        self._write_meta()
        logger.info("[PodLogsArchive] Stopped archiving for pod %s (final snapshot fetched).", self.pod_id)
        if self._boot_milestones:
            logger.info("[PodBoot] %s BOOT TIMELINE SUMMARY (%d setup-log lines relayed): %s",
                        self.pod_id, self._relayed_lines, " | ".join(self._boot_milestones))
        elif self._offsets.get("bootstrap") is None:
            logger.info("[PodBoot] %s: no boot timeline — this pod's reporter could not serve its setup log from a position.", self.pod_id)

    # --- background loop ------------------------------------------------

    async def _poll_loop(self) -> None:
        """Poll every POLL_INTERVAL_SECONDS while the pod is alive.

        The loop is a daemon-style background task. It logs the FIRST
        successful fetch, then quietly appends new content on every
        poll. Never raises — a fetch failure is logged and the loop
        retries on the next tick.
        """
        try:
            # Initial fetch right away (don't wait POLL_INTERVAL_SECONDS for
            # the first snapshot — the user may terminate within seconds).
            await self._fetch_and_write_all()
            while not self._stopped:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                await self._fetch_and_write_all()
        except asyncio.CancelledError:
            # Normal stop() path; let it propagate.
            raise
        except Exception as exc:
            logger.error(
                "[PodLogsArchive] Poll loop crashed for pod %s: %s — archiving will stop.",
                self.pod_id, exc,
            )

    # --- fetch + write --------------------------------------------------

    async def _fetch_and_write_all(self) -> None:
        """Fetch every log source, redact, append the diff to the per-source file."""
        # Lazy import: httpx is a dep but the archive module itself should
        # still import even if httpx is somehow missing (so the rest of the
        # app keeps working — we just lose archiving).
        try:
            import httpx  # noqa: WPS433
        except ImportError:
            return
        # WHERE-TO-GENERATE (2026-12-15): for a session on another provider the
        # status helper lives at the provider-supplied URL and may need auth headers.
        base = f"https://{self.pod_id}-{STATUS_PORT}.proxy.runpod.net"
        _auth = None
        _is_runpod_pod = True
        try:
            from backend.runpod_manager import pod_managers  # lazy: avoid a cycle
            _rm = pod_managers.by_pod_id(self.pod_id)
            if _rm is not None and str(_rm.state.pod_id or "") == str(self.pod_id):
                base = _rm.status_base()
                _auth = _rm.state.auth_headers or None
                _is_runpod_pod = _rm.state.provider == "runpod_pod"
        except Exception:
            pass
        for source_name, path in LOG_SOURCES:
            if source_name in OFFSET_SOURCES and self._offsets.get(source_name, 0) is not None:
                handled = await self._fetch_from_offset(httpx, base, _auth, source_name, path)
                if handled:
                    continue
            try:
                async with httpx.AsyncClient(timeout=10.0, headers=_auth) as hc:
                    resp = await hc.get(f"{base}{path}")
                if resp.status_code != 200:
                    # Don't log on every poll — only when we transition
                    # from "ok" to "not ok" so the dashboard.log stays
                    # readable.
                    self._written_hashes[source_name] = f"http_{resp.status_code}"
                    continue
                text = _redact(resp.text)
            except Exception as exc:
                # Connection error / DNS / pod-dead are expected on
                # shutdown; log once and move on.
                self._written_hashes[source_name] = f"err_{exc.__class__.__name__}"
                continue
            self._write_diff(source_name, text)

        # CONTAINER LOG (fix 2026-11-29, user report "I thought pod logs are
        # saved"): the in-pod reporter only exists once the bootstrap starts, so
        # a pod stuck in image pull / an early stall left NOTHING on disk (seen
        # live: only meta.json). GET /v2/pods/{id}/logs returns the container's
        # own output from the moment RunPod starts it — it is the only evidence
        # when the pod never reaches the bootstrap.
        if not _is_runpod_pod:
            return  # no RunPod container log for another provider's session
        try:
            from backend.runpod_manager import REST_URL, RUNPOD_API_KEY  # lazy: avoid a cycle
            async with httpx.AsyncClient(timeout=10.0) as hc:
                resp = await hc.get(f"{REST_URL}/pods/{self.pod_id}/logs",
                                    headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"})
            if resp.status_code == 200:
                payload = resp.json()

                def _extract(obj: Any) -> str:
                    if isinstance(obj, str):
                        return obj
                    if isinstance(obj, list):
                        parts = []
                        for item in obj:
                            if isinstance(item, dict):
                                parts.append(str(item.get("line") or item.get("message") or item.get("text") or item))
                            else:
                                parts.append(str(item))
                        return "\n".join(parts)
                    if isinstance(obj, dict):
                        for key in ("logs", "data", "lines", "items", "entries"):
                            if key in obj and obj[key] not in (None, "", [], {}):
                                got = _extract(obj[key])
                                if got:
                                    return got
                        return ""
                    return str(obj)

                text = _extract(payload)
                if text.strip():
                    self._write_diff("container", _redact(text))
                elif not getattr(self, "_container_warned", False):
                    self._container_warned = True
                    logger.warning("[PodLogsArchive] Container log for pod %s returned HTTP 200 but no usable text — the archive will rely on the in-pod reporter.", self.pod_id)
            else:
                self._written_hashes["container"] = f"http_{resp.status_code}"
                if not getattr(self, "_container_warned", False):
                    self._container_warned = True
                    logger.warning("[PodLogsArchive] Container log fetch for pod %s failed (HTTP %d) — the archive will rely on the in-pod reporter.", self.pod_id, resp.status_code)
        except Exception as exc:
            self._written_hashes["container"] = f"err_{exc.__class__.__name__}"
            if not getattr(self, "_container_warned", False):
                self._container_warned = True
                logger.warning("[PodLogsArchive] Container log fetch for pod %s errored (%s) — the archive will rely on the in-pod reporter.", self.pod_id, exc)

    async def _fetch_from_offset(self, httpx: Any, base: str, auth: Any, source_name: str, path: str) -> bool:
        """Copy the source's NEW bytes in order (the pod serves them from our offset).
        Returns False when the reporter is too old to know offsets (the tail diff is used then)."""
        off = int(self._offsets.get(source_name) or 0)
        for _ in range(8):  # up to 8 x 512 KB per poll, so a burst of output is caught up quickly
            try:
                async with httpx.AsyncClient(timeout=15.0, headers=auth) as hc:
                    resp = await hc.get(f"{base}{path}?offset={off}")
            except Exception as exc:
                self._written_hashes[source_name] = f"err_{exc.__class__.__name__}"
                return True
            if resp.status_code != 200:
                self._written_hashes[source_name] = f"http_{resp.status_code}"
                return True
            size_h = resp.headers.get("X-Log-Size")
            if size_h is None:
                self._offsets[source_name] = None
                logger.info("[PodLogsArchive] Pod %s reporter does not serve %s from a position (older reporter) — keeping the last-8000-characters copy for it.", self.pod_id, source_name)
                return False
            served_from = int(resp.headers.get("X-Log-Offset") or 0)
            if served_from < off:
                logger.warning("[PodLogsArchive] Pod %s: %s restarted on the pod (we had %d bytes, it now has %s) — starting a new section in the archive.", self.pod_id, source_name, off, size_h)
                self._append_raw(source_name, f"\n----- {source_name}.log restarted on the pod at {time.strftime('%H:%M:%S')} -----\n")
                off = served_from
            chunk = resp.content or b""
            if not chunk:
                break
            text = _redact(chunk.decode("utf-8", errors="replace"))
            self._append_raw(source_name, text)
            if source_name == "bootstrap":
                self._relay_bootstrap_lines(text)
            off += len(chunk)
            self._offsets[source_name] = off
            if off >= int(size_h or 0):
                break
        self._offsets[source_name] = off
        return True

    def _append_raw(self, source_name: str, text: str) -> None:
        path = self.folder / f"{source_name}.log"
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(text)
            if path.stat().st_size > MAX_FILE_BYTES:
                self._truncate(path)
        except OSError as exc:
            logger.warning("[PodLogsArchive] Could not append to %s: %s", path, exc)

    def _relay_bootstrap_lines(self, text: str) -> None:
        """Mirror every '[bootstrap] ...' line of the pod's setup log into dashboard.log, so the
        whole boot (phase timings, which ComfyUI source won, each download, warnings) is
        readable from ONE log without opening the pod archive."""
        buf = self._relay_partial + text
        lines = buf.split("\n")
        self._relay_partial = lines.pop() if not buf.endswith("\n") else ""
        for ln in lines:
            ln = ln.strip()
            if ln.startswith("[bootstrap]") or ln.startswith("[download]"):
                self._relayed_lines += 1
                logger.info("[PodBoot] %s: %s", self.pod_id, ln[:600])
                if "TIMING:" in ln or "PREFETCH" in ln or "extracted from the" in ln:
                    self._boot_milestones.append(ln.replace("[bootstrap]", "").strip()[:160])

    def _write_diff(self, source_name: str, text: str) -> None:
        """Append only the new tail of the source to the local file.

        The pod's reporter returns the WHOLE accumulated log on every
        call. To avoid duplicating the entire history on every poll, we
        hash what we have locally and only append the new bytes.
        """
        if not text:
            return
        digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
        if self._written_hashes.get(source_name) == digest:
            return  # no change since last poll
        prior_len = self._written_lengths.get(source_name, 0)
        # If the pod truncated (e.g. the file was rotated on the pod),
        # `prior_len` may be larger than the new text. Detect that and
        # rewrite the whole file.
        if prior_len and prior_len > len(text):
            new_tail = text
            action = "rewrote"
        elif prior_len and text.startswith(self._read_tail(source_name, prior_len) or ""):
            new_tail = text[prior_len:]
            action = "appended"
        else:
            # The pod's view of the file diverged from ours (rare; e.g. a
            # pod-side rotation we missed). Be safe: rewrite the whole
            # thing — better to duplicate a few lines than to lose them.
            new_tail = text
            action = "rewrote"
        path = self.folder / f"{source_name}.log"
        try:
            with open(path, "a" if action == "appended" else "w", encoding="utf-8") as fh:
                if action == "appended":
                    # Ensure the file ends with a newline before we append,
                    # so the new tail starts on a fresh line.
                    if prior_len > 0 and not new_tail.startswith("\n"):
                        fh.write("\n")
                fh.write(new_tail)
            # Enforce the per-file cap (rolling) to keep the archive bounded.
            if path.exists() and path.stat().st_size > MAX_FILE_BYTES:
                self._truncate(path)
        except OSError as exc:
            logger.warning("[PodLogsArchive] Could not write %s for pod %s: %s", path, self.pod_id, exc)
            return
        self._written_hashes[source_name] = digest
        self._written_lengths[source_name] = len(text)
        if action == "rewrote" and prior_len:
            logger.info(
                "[PodLogsArchive] Pod-side log %s for pod %s was truncated (or rotated) — rewrote the local copy (was %d bytes, now %d).",
                source_name, self.pod_id, prior_len, len(text),
            )

    def _read_tail(self, source_name: str, n: int) -> Optional[str]:
        """Return the last `n` bytes of the local file, or None if the file is missing."""
        path = self.folder / f"{source_name}.log"
        if not path.exists() or path.stat().st_size < n:
            return None
        try:
            with open(path, "rb") as fh:
                fh.seek(-n, 2)
                return fh.read().decode("utf-8", errors="replace")
        except OSError:
            return None

    def _truncate(self, path: Path) -> None:
        """Keep only the last MAX_FILE_BYTES of a file (rolling)."""
        try:
            size = path.stat().st_size
            if size <= MAX_FILE_BYTES:
                return
            with open(path, "rb") as fh:
                fh.seek(-MAX_FILE_BYTES, 2)
                data = fh.read()
            tmp = path.with_suffix(path.suffix + ".tmp")
            with open(tmp, "wb") as fh:
                fh.write(data)
            tmp.replace(path)
            logger.info(
                "[PodLogsArchive] Truncated %s to the last %.0f MB (was %.1f MB) so the archive stays bounded.",
                path, MAX_FILE_BYTES / (1024 * 1024), size / (1024 * 1024),
            )
        except OSError as exc:
            logger.warning("[PodLogsArchive] Truncation failed for %s: %s", path, exc)

    # --- meta -----------------------------------------------------------

    def _write_meta(self) -> None:
        """Write meta.json (pod_id, created_at, prompt_ids). Cheap; rewrites every time."""
        meta: dict[str, Any] = {
            "pod_id": self.pod_id,
            "created_at": self.created_at,
            "sources": [name for name, _ in LOG_SOURCES],
            "prompt_ids": list(self.prompt_ids),
            "status": "stopped" if self._stopped else "active",
        }
        try:
            with open(self.folder / "meta.json", "w", encoding="utf-8") as fh:
                json.dump(meta, fh, indent=2)
                fh.write("\n")
        except OSError as exc:
            logger.warning("[PodLogsArchive] Could not write meta.json for pod %s: %s", self.pod_id, exc)


# ------------------------------------------------------------- one archive per pod

# Each chat session runs its own pod, so archives are kept by pod id: one pod's
# archive never stops another's.
_archives: dict[str, _PodArchive] = {}
_owners: dict[str, str] = {}  # pod id -> the chat session that started its archive
_stopping: set = set()  # keeps background stop tasks referenced


def _targets(pod_id: str = "") -> list[str]:
    """The archived pod ids meant: the one given, else the current session's pod."""
    if pod_id:
        return [pod_id] if pod_id in _archives else []
    sid = session_ctx.current()
    if not sid:
        if _archives:
            logger.warning("[PodLogsArchive] No pod id and no chat session given — no archive touched (running: %s).",
                           ", ".join(_archives))
        return []
    try:
        from backend.runpod_manager import pod_managers  # lazy: avoid a cycle
        own = str(pod_managers.get(sid).state.pod_id or "")
    except Exception as exc:
        logger.warning("[PodLogsArchive] Could not read session %s's pod: %s", sid, exc)
        own = ""
    if own:
        return [own] if own in _archives else []
    return [pid for pid, owner in _owners.items() if owner == sid]  # the pod id is already cleared


def _retire(pod_id: str) -> None:
    """Stop one archive in the background."""
    old = _archives.pop(pod_id, None)
    _owners.pop(pod_id, None)
    if old is None:
        return
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            task = loop.create_task(old.stop(), name=f"pod-archive-stop-{pod_id}")
            _stopping.add(task)
            task.add_done_callback(_stopping.discard)
        else:
            # No loop running (e.g. unit test): drop the old instance.
            old._stopped = True  # noqa: SLF001
    except RuntimeError:
        old._stopped = True  # noqa: SLF001


def start(pod_id: str) -> None:
    """Begin archiving the named pod. Idempotent on the same pod_id.

    Safe to call from sync code (it schedules the background task on
    the current event loop). Does NOT block on the first fetch.
    """
    current = _archives.get(pod_id)
    if current is not None and current.started:
        logger.info("[PodLogsArchive] Archive already running for pod %s — no-op.", pod_id)
        return
    sid = session_ctx.current()
    if sid:
        # Back-to-back launch in ONE session: its older pod's archive stops.
        for old_id in [p for p, owner in _owners.items() if owner == sid and p != pod_id]:
            _retire(old_id)
    archive = _PodArchive(pod_id)
    _archives[pod_id] = archive
    _owners[pod_id] = sid
    archive.start()


def record_prompt_id(prompt_id: str, pod_id: str = "") -> None:
    """Note that a generation was attempted with this prompt_id."""
    for pid in _targets(pod_id):
        _archives[pid].record_prompt_id(prompt_id)


async def flush_now(pod_id: str = "") -> None:
    """One extra snapshot NOW, on demand. Used by terminate / diag dump."""
    for archive in [_archives[pid] for pid in _targets(pod_id)]:
        await archive.flush_now()


async def _stop_ids(ids: list[str]) -> None:
    found = [_archives.pop(pid) for pid in ids if pid in _archives]
    for pid in ids:
        _owners.pop(pid, None)
    if found:
        await asyncio.gather(*(a.stop() for a in found))


async def stop(pod_id: str = "") -> None:
    """Cancel the polling task, do one final snapshot, mark stopped."""
    await _stop_ids(_targets(pod_id))


async def stop_all() -> None:
    """Called from main.py shutdown: every pod's archive."""
    await _stop_ids(list(_archives))


def active_pod_id() -> Optional[str]:
    """The current session's archived pod id, or the only one there is. For diagnostics only."""
    ids = _targets() if session_ctx.current() else list(_archives)
    return ids[0] if len(ids) == 1 else None
