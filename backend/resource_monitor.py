"""Lightweight background system resource monitor.

Logs [ResourceMonitor] lines to dashboard.log on CPU/RAM spikes and as a
5-minute heartbeat with current app activity. Uses psutil (<0.1% overhead)
and optional nvidia-smi (disabled automatically if unavailable).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import time
from typing import Callable, Optional

import psutil

logger = logging.getLogger(__name__)

_POLL_INTERVAL_S = 20.0
_HEARTBEAT_INTERVAL_S = 300.0
_SPIKE_COOLDOWN_S = 60.0
_CPU_SPIKE_PCT = 50.0
_RAM_SPIKE_MB = 1500.0

_monitor_task: Optional[asyncio.Task] = None
_gpu_available: Optional[bool] = None


def _read_gpu_stats() -> Optional[str]:
    global _gpu_available
    if _gpu_available is False:
        return None
    if _gpu_available is None:
        if not shutil.which("nvidia-smi"):
            _gpu_available = False
            return None
        _gpu_available = True
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=1.5,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if not out:
            return None
        parts = [p.strip() for p in out.splitlines()[0].split(",")]
        if len(parts) == 3:
            return f"GPU {parts[0]}% VRAM {parts[1]}/{parts[2]}MB"
    except Exception:
        _gpu_available = False
    return None


def _collect_snapshot(proc: psutil.Process, children_cache: dict[int, psutil.Process]) -> dict:
    sys_cpu = psutil.cpu_percent(interval=None)
    proc_cpu = proc.cpu_percent(interval=None)
    mem_info = proc.memory_info()
    py_ram_mb = mem_info.rss / (1024 * 1024)
    sys_ram_pct = psutil.virtual_memory().percent

    ui_cpu = 0.0
    ui_ram_mb = 0.0
    try:
        live_children = proc.children(recursive=True)
        live_pids = {c.pid for c in live_children}
        for dead_pid in [pid for pid in children_cache if pid not in live_pids]:
            children_cache.pop(dead_pid, None)
        for c in live_children:
            if c.pid not in children_cache:
                children_cache[c.pid] = c
                try:
                    c.cpu_percent(interval=None)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                try:
                    ui_ram_mb += c.memory_info().rss / (1024 * 1024)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                continue
            cached = children_cache[c.pid]
            try:
                ui_cpu += cached.cpu_percent(interval=None)
                ui_ram_mb += cached.memory_info().rss / (1024 * 1024)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                children_cache.pop(c.pid, None)
    except Exception:
        pass

    app_cpu = proc_cpu + ui_cpu
    ram_mb = py_ram_mb + ui_ram_mb

    batt_str = ""
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
            plug = "AC" if batt.power_plugged else "BAT"
            batt_str = f" | Batt {batt.percent:.0f}% ({plug})"
    except Exception:
        pass

    gpu_str = _read_gpu_stats()
    gpu_part = f" | {gpu_str}" if gpu_str else ""

    return {
        "sys_cpu": sys_cpu,
        "proc_cpu": proc_cpu,
        "ui_cpu": ui_cpu,
        "app_cpu": app_cpu,
        "py_ram_mb": py_ram_mb,
        "ui_ram_mb": ui_ram_mb,
        "ram_mb": ram_mb,
        "sys_ram_pct": sys_ram_pct,
        "batt_str": batt_str,
        "gpu_part": gpu_part,
    }


async def _monitor_loop(get_activity_fn: Optional[Callable[[], str]] = None) -> None:
    proc = psutil.Process()
    children_cache: dict[int, psutil.Process] = {}
    # Prime cpu_percent counters so the first real reading is accurate.
    psutil.cpu_percent(interval=None)
    proc.cpu_percent(interval=None)

    last_heartbeat = time.monotonic()
    last_spike = 0.0

    while True:
        try:
            await asyncio.sleep(_POLL_INTERVAL_S)
            snap = _collect_snapshot(proc, children_cache)
            now = time.monotonic()

            is_spike = (
                snap["sys_cpu"] >= _CPU_SPIKE_PCT
                or snap["app_cpu"] >= _CPU_SPIKE_PCT
                or snap["ram_mb"] >= _RAM_SPIKE_MB
            )
            due_heartbeat = (now - last_heartbeat) >= _HEARTBEAT_INTERVAL_S

            if (is_spike and (now - last_spike) >= _SPIKE_COOLDOWN_S) or due_heartbeat:
                activity = ""
                if get_activity_fn is not None:
                    try:
                        activity = get_activity_fn() or ""
                    except Exception:
                        activity = ""
                act_part = f" | Activity: {activity}" if activity else ""
                tag = "SPIKE" if is_spike else "HEARTBEAT"
                logger.info(
                    "[ResourceMonitor] %s CPU %.1f%% (app %.1f%%: py %.1f%% + ui %.1f%%) | RAM %.0fMB (py %.0fMB + ui %.0fMB, sys %.0f%%)%s%s%s",
                    tag,
                    snap["sys_cpu"],
                    snap["app_cpu"],
                    snap["proc_cpu"],
                    snap["ui_cpu"],
                    snap["ram_mb"],
                    snap["py_ram_mb"],
                    snap["ui_ram_mb"],
                    snap["sys_ram_pct"],
                    snap["gpu_part"],
                    snap["batt_str"],
                    act_part,
                )
                if is_spike:
                    last_spike = now
                if due_heartbeat:
                    last_heartbeat = now
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("[ResourceMonitor] Sample error: %s", exc)


def start_resource_monitor(get_activity_fn: Optional[Callable[[], str]] = None) -> None:
    global _monitor_task
    if _monitor_task is not None and not _monitor_task.done():
        return
    try:
        _monitor_task = asyncio.create_task(_monitor_loop(get_activity_fn))
        logger.info("[ResourceMonitor] Started (poll=%.0fs, heartbeat=%.0fs).", _POLL_INTERVAL_S, _HEARTBEAT_INTERVAL_S)
    except Exception as exc:
        logger.warning("[ResourceMonitor] Could not start: %s", exc)


def stop_resource_monitor() -> None:
    global _monitor_task
    if _monitor_task is not None and not _monitor_task.done():
        _monitor_task.cancel()
        _monitor_task = None
        logger.info("[ResourceMonitor] Stopped.")
