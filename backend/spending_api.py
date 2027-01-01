"""Read-only spending summary API (Phase 5 — After Hours).

Aggregates local GPU session estimates (from archived pod logs, GPU stats,
active/recent training runs, and any active pod) plus the built-in AI assistant
usage ledger (`dist/assistant-usage.jsonl` via `backend.assistant_usage`).

CRITICAL PRODUCT RULE: Money is 100% READ-ONLY. This module never modifies
billing, funds, or payment methods; it only reads local usage records and
returns external billing portal links for the user to open in a browser.

All log messages are prefixed [Spending] and written in plain English.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter

logger = logging.getLogger("Spending")
router = APIRouter(prefix="/api/spending", tags=["spending"])

# Read-only external billing portal URLs (user opens manually in browser).
BILLING_LINKS: list[dict[str, str]] = [
    {
        "id": "runpod",
        "name": "RunPod",
        "label": "RunPod billing page",
        "url": "https://www.runpod.io/console/user/billing",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "label": "OpenRouter credits & usage",
        "url": "https://openrouter.ai/settings/credits",
    },
    {
        "id": "vast",
        "name": "Vast.ai",
        "label": "Vast.ai billing",
        "url": "https://cloud.vast.ai/billing/",
    },
    {
        "id": "modal",
        "name": "Modal",
        "label": "Modal billing",
        "url": "https://modal.com/settings/billing",
    },
]

_DEFAULT_RATE_BY_VRAM_GB: list[tuple[float, float, str]] = [
    (26.0, 0.59, "24 GB GPU"),
    (52.0, 1.19, "48 GB GPU"),
    (120.0, 2.99, "80 GB GPU"),
]
_GPU_LOG_VRAM_RE = re.compile(r",\s*(\d{4,6})\s*$")


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _parse_iso_local(raw: Any) -> Optional[datetime]:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_local_tz())
        return dt.astimezone(_local_tz())
    except (TypeError, ValueError):
        return None


def _parse_pod_stamp_local(raw: Any) -> Optional[datetime]:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.strptime(text, "%Y%m%d_%H%M%S")
        return dt.replace(tzinfo=_local_tz())
    except ValueError:
        return None


def _fmt_usd(amount: float) -> str:
    val = max(0.0, float(amount or 0.0))
    return f"${val:.2f}"


def _fmt_duration(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s}s"
    m, rem = divmod(s, 60)
    if m < 60:
        return f"{m}m" if rem < 15 else f"{m}m {rem}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


def _fmt_date_short(dt: Optional[datetime], now_local: datetime) -> str:
    if dt is None:
        return ""
    if dt.date() == now_local.date():
        return dt.strftime("Today %I:%M %p").lstrip("0").replace("Today 0", "Today ")
    if dt.date() == (now_local.date() - timedelta(days=1)):
        return dt.strftime("Yesterday %I:%M %p").replace("Yesterday 0", "Yesterday ")
    return dt.strftime("%b %d · %I:%M %p").replace(" 0", " ")


def _load_gpu_catalog_rates() -> dict[str, float]:
    """Best-effort map of GPU id -> typical $/hr from the fallback catalog."""
    rates: dict[str, float] = {}
    try:
        from backend.runpod_manager import FALLBACK_GPU_CATALOG
        for g in FALLBACK_GPU_CATALOG:
            gid = str(g.get("id") or "").strip()
            price = float(g.get("community_price") or g.get("cost_per_hr") or 0.0)
            if gid and price > 0:
                rates[gid.lower()] = price
                short = gid.replace("NVIDIA GeForce ", "").replace("NVIDIA ", "").lower()
                rates[short] = price
    except Exception:
        pass
    # Common GPU fallbacks seen in gpu_stats.json
    rates.setdefault("a10", 0.59)
    rates.setdefault("l4", 0.44)
    rates.setdefault("l40s", 1.19)
    rates.setdefault("rtx 3090", 0.44)
    rates.setdefault("rtx 4090", 0.69)
    rates.setdefault("rtx a5000", 0.39)
    rates.setdefault("rtx a6000", 1.69)
    return rates


def _load_gpu_stats_pairs() -> list[dict[str, Any]]:
    try:
        from backend.data_paths import data_file
        p = data_file("gpu_stats.json")
        if not p.exists():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        pairs = raw.get("pairs") if isinstance(raw, dict) else {}
        if not isinstance(pairs, dict):
            return []
        out = []
        for entry in pairs.values():
            if isinstance(entry, dict) and entry.get("last_used_ts"):
                out.append(entry)
        return out
    except Exception as exc:
        logger.debug("[Spending] Could not read gpu_stats.json: %s", exc)
        return []


def _guess_rate_from_gpu_log(folder: Path) -> tuple[float, str]:
    gpu_log = folder / "gpu.log"
    if not gpu_log.exists():
        return 0.69, "GPU pod"
    try:
        with gpu_log.open("r", encoding="utf-8", errors="replace") as fh:
            first_line = fh.readline(200).strip()
        m = _GPU_LOG_VRAM_RE.search(first_line)
        if m:
            vram_gb = int(m.group(1)) / 1024.0
            for max_gb, rate, label in _DEFAULT_RATE_BY_VRAM_GB:
                if vram_gb <= max_gb:
                    return rate, label
            return 2.99, "80+ GB GPU"
    except OSError:
        pass
    return 0.69, "GPU pod"


def _provider_name(pod_id: str, matched_cloud: str = "") -> str:
    cloud = (matched_cloud or "").upper()
    if cloud in ("MODAL",):
        return "Modal"
    if cloud in ("VAST",):
        return "Vast.ai"
    if cloud in ("SERVERLESS",):
        return "RunPod Serverless"
    if cloud in ("SECURE", "COMMUNITY"):
        return "RunPod"
    if pod_id.startswith("crd-"):
        return "Cloud GPU"
    return "RunPod"


def _collect_ai_usage(now_local: datetime, month_start: datetime) -> dict[str, Any]:
    """Read AI assistant ledger and bucket costs into windows + conversations."""
    from backend.assistant_usage import _latest_by_request, _num, _read_rows

    rows = _latest_by_request(_read_rows())
    today_date = now_local.date()
    week_start = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    lookback_start = min(week_start, month_start) - timedelta(days=7)

    today_usd = 0.0
    week_usd = 0.0
    month_usd = 0.0
    has_sub_hint = False
    convs: dict[str, dict[str, Any]] = {}

    for row in rows:
        dt = _parse_iso_local(row.get("ts"))
        if dt is None or dt < lookback_start:
            continue
        cost = _num(row.get("cost_actual"))
        if cost is None:
            cost = _num(row.get("cost_modelled")) or 0.0
        cost = max(0.0, float(cost))

        if dt.date() == today_date:
            today_usd += cost
        if dt >= week_start:
            week_usd += cost
        if dt >= month_start:
            month_usd += cost

        cid = str(row.get("conversation_id") or "").strip() or f"chat-{dt.strftime('%Y%m%d-%H%M')}"
        c = convs.setdefault(
            cid,
            {
                "conversation_id": cid,
                "ai_usd": 0.0,
                "start_dt": dt,
                "end_dt": dt,
                "models": set(),
                "requests": 0,
            },
        )
        c["ai_usd"] += cost
        c["requests"] += 1
        if dt < c["start_dt"]:
            c["start_dt"] = dt
        if dt > c["end_dt"]:
            c["end_dt"] = dt
        model_name = str(row.get("model_resolved") or row.get("model_requested") or "").strip()
        if model_name:
            c["models"].add(model_name.split("/")[-1])

    # Check if subscription engines are configured in ai_configurations.json
    try:
        from backend.data_paths import data_file
        cfg_path = data_file("ai_configurations.json")
        if cfg_path.exists():
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            active_id = cfg_data.get("active")
            for c in cfg_data.get("configs") or []:
                eng = ((c.get("thinking") or {}).get("engine") or "").lower()
                if c.get("id") == active_id and eng in ("claude_cli", "antigravity_cli"):
                    has_sub_hint = True
    except Exception:
        pass

    return {
        "today_usd": today_usd,
        "week_usd": week_usd,
        "month_usd": month_usd,
        "has_sub_hint": has_sub_hint,
        "conversations": list(convs.values()),
    }


def _collect_pod_sessions(now_local: datetime, month_start: datetime) -> dict[str, Any]:
    """Scan local pod_logs archives + live pod/training runs for GPU estimates."""
    from backend.data_paths import data_dir

    today_date = now_local.date()
    week_start = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    lookback_start = min(week_start, month_start) - timedelta(days=7)

    catalog_rates = _load_gpu_catalog_rates()
    stat_pairs = _load_gpu_stats_pairs()

    live = {p["pod_id"]: p for p in _live_pods()}

    today_usd = 0.0
    week_usd = 0.0
    month_usd = 0.0
    sessions: list[dict[str, Any]] = []

    pod_logs_dir = data_dir() / "pod_logs"
    if pod_logs_dir.is_dir():
        candidates: list[tuple[datetime, str, Path]] = []
        try:
            for pod_entry in os.scandir(pod_logs_dir):
                if not pod_entry.is_dir():
                    continue
                pod_id = pod_entry.name
                for sess_entry in os.scandir(pod_entry.path):
                    if not sess_entry.is_dir():
                        continue
                    dt = _parse_pod_stamp_local(sess_entry.name)
                    if dt is None or dt < lookback_start:
                        continue
                    candidates.append((dt, pod_id, Path(sess_entry.path)))
        except OSError as exc:
            logger.debug("[Spending] Could not scan pod_logs: %s", exc)

        candidates.sort(key=lambda item: item[0], reverse=True)

        for start_dt, pod_id, folder in candidates:
            need_detail = len(sessions) < 40
            prompt_ids: list[str] = []
            if need_detail:
                meta_path = folder / "meta.json"
                if meta_path.exists():
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if isinstance(meta.get("prompt_ids"), list):
                            prompt_ids = [str(p) for p in meta["prompt_ids"] if p]
                    except (OSError, json.JSONDecodeError):
                        pass

            # Determine session end from newest log/meta file mtime
            start_ts = start_dt.timestamp()
            end_ts = start_ts
            has_logs = False
            try:
                for f in os.scandir(folder):
                    if f.name.endswith(".tmp"):
                        continue
                    if f.name in ("gpu.log", "bootstrap.log", "all.log"):
                        has_logs = True
                    mt = f.stat().st_mtime
                    if mt > end_ts:
                        end_ts = mt
            except OSError:
                pass
            if pod_id in live:
                end_ts = max(end_ts, now_local.timestamp())

            duration_s = max(0.0, min(end_ts - start_ts, 24 * 3600.0))

            # Match GPU rate
            rate_hr = 0.0
            gpu_label = ""
            cloud = ""
            if pod_id in live and live[pod_id]["cost_per_hr"] > 0:
                rate_hr = live[pod_id]["cost_per_hr"]
                gpu_label = live[pod_id]["gpu"]
            else:
                best_pair = None
                best_diff = 900.0
                for pair in stat_pairs:
                    diff = abs(float(pair.get("last_used_ts") or 0.0) - end_ts)
                    if diff < best_diff:
                        best_diff = diff
                        best_pair = pair
                if best_pair is not None:
                    gid = str(best_pair.get("gpu_id") or "")
                    cloud = str(best_pair.get("cloud") or "")
                    gpu_label = str(best_pair.get("label") or gid).split("·")[0].strip()
                    rate_hr = catalog_rates.get(gid.lower(), 0.0)

            if rate_hr <= 0.0:
                guessed_rate, guessed_label = _guess_rate_from_gpu_log(folder)
                rate_hr = guessed_rate
                if not gpu_label:
                    gpu_label = guessed_label

            # If no log files were written beyond meta.json, pod never booted to billable work
            if not has_logs and duration_s < 15.0:
                gpu_usd = 0.0
            else:
                gpu_usd = round((duration_s / 3600.0) * rate_hr, 4)

            if start_dt.date() == today_date:
                today_usd += gpu_usd
            if start_dt >= week_start:
                week_usd += gpu_usd
            if start_dt >= month_start:
                month_usd += gpu_usd

            if need_detail:
                img_count = len(prompt_ids)
                if img_count > 0:
                    desc = f"{img_count} generation{'s' if img_count != 1 else ''}"
                elif duration_s < 120:
                    desc = "short / failed boot"
                else:
                    desc = "idle / setup"
                prov = _provider_name(pod_id, cloud)
                short_gpu = gpu_label or "GPU"
                sessions.append(
                    {
                        "name": f"{short_gpu} ({_fmt_duration(duration_s)})",
                        "via": f"{prov} · {desc}",
                        "gpu_usd": round(gpu_usd, 2),
                        "ai_usd": 0.0,
                        "total_usd": round(gpu_usd, 2),
                        "date": _fmt_date_short(start_dt, now_local),
                        "_start_ts": start_ts,
                        "_end_ts": end_ts,
                        "_raw_gpu": gpu_usd,
                        "_raw_ai": 0.0,
                    }
                )

    # Also include active/recent in-memory LoRA training runs if not already archived
    try:
        from backend.lora_training import get_runs
        seen_pods = {str(s.get("name") or "") for s in sessions}
        for run in get_runs():
            started = float(run.get("started_ts") or 0.0)
            if not started:
                continue
            dt = datetime.fromtimestamp(started, tz=_local_tz())
            if dt < lookback_start:
                continue
            finished = float(run.get("finished_ts") or now_local.timestamp())
            dur = max(0.0, min(finished - started, 24 * 3600.0))
            rate = float(run.get("cost_per_hr") or 0.69)
            cost = round((dur / 3600.0) * rate, 4)
            run_name = f"Training: {run.get('name') or 'LoRA'}"
            if run_name not in seen_pods and not any(abs(s["_start_ts"] - started) < 20 for s in sessions):
                if dt.date() == today_date:
                    today_usd += cost
                if dt >= week_start:
                    week_usd += cost
                if dt >= month_start:
                    month_usd += cost
                sessions.append(
                    {
                        "name": run_name,
                        "via": f"LoRA training · {_fmt_duration(dur)}",
                        "gpu_usd": round(cost, 2),
                        "ai_usd": 0.0,
                        "total_usd": round(cost, 2),
                        "date": _fmt_date_short(dt, now_local),
                        "_start_ts": started,
                        "_end_ts": finished,
                        "_raw_gpu": cost,
                        "_raw_ai": 0.0,
                    }
                )
    except Exception:
        pass

    return {
        "today_usd": today_usd,
        "week_usd": week_usd,
        "month_usd": month_usd,
        "sessions": sessions,
    }


def _live_pods() -> list[dict[str, Any]]:
    """Every chat session's pod that is starting or running now; `cost` is its spend so far."""
    out: list[dict[str, Any]] = []
    try:
        from backend.runpod_manager import pod_managers
        for mgr in pod_managers.all():
            try:
                st = mgr.state
                if not st.pod_id or st.status not in ("creating", "starting", "running"):
                    continue
                out.append({
                    "session_id": mgr.session_id,
                    "pod_id": str(st.pod_id),
                    "gpu": str(st.gpu_label or st.gpu_id or ""),
                    "cost": round(float(st.to_dict().get("estimated_cost") or 0.0), 4),
                    "cost_per_hr": float(st.cost_per_hr or 0.0),
                })
            except Exception as exc:
                logger.warning("[Spending] Could not read the pod of session %s: %s", mgr.session_id, exc)
    except Exception as exc:
        logger.warning("[Spending] Could not list the running pods: %s", exc)
    return out


def _build_summary() -> dict[str, Any]:
    now_local = datetime.now().astimezone()
    month_start = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    ai = _collect_ai_usage(now_local, month_start)
    gpu = _collect_pod_sessions(now_local, month_start)

    def _tile(label: str, gpu_v: float, ai_v: float, include_sub: bool = False) -> dict[str, Any]:
        g = round(max(0.0, gpu_v), 2)
        a = round(max(0.0, ai_v), 2)
        tot = round(g + a, 2)
        split = f"GPU {_fmt_usd(g)} · AI {_fmt_usd(a)}"
        if include_sub and ai["has_sub_hint"]:
            split += " · subscription $0"
        return {
            "label": label,
            "total_usd": tot,
            "gpu_usd": g,
            "ai_usd": a,
            "total_text": _fmt_usd(tot),
            "split_text": split,
        }

    tiles = {
        "today": _tile("Today", gpu["today_usd"], ai["today_usd"]),
        "week": _tile("This week", gpu["week_usd"], ai["week_usd"]),
        "month": _tile("This month", gpu["month_usd"], ai["month_usd"], include_sub=True),
    }

    # Combine GPU pod sessions and AI chat conversations cleanly (no double counting).
    pod_sessions = gpu["sessions"]
    combined: list[dict[str, Any]] = [dict(s) for s in pod_sessions]

    for conv in ai["conversations"]:
        c_start = conv["start_dt"].timestamp()
        c_end = conv["end_dt"].timestamp()
        c_ai = float(conv["ai_usd"] or 0.0)
        if c_ai <= 0.0 and conv["requests"] <= 0:
            continue
        # Attach to an overlapping pod session if the chat ran during that pod
        matched = None
        for s in combined:
            if s["_start_ts"] - 300 <= c_end and c_start <= s["_end_ts"] + 300:
                matched = s
                break
        if matched is not None:
            matched["_raw_ai"] += c_ai
            matched["ai_usd"] = round(matched["_raw_ai"], 2)
            matched["total_usd"] = round(matched["_raw_gpu"] + matched["_raw_ai"], 2)
        else:
            models = sorted(conv["models"])
            model_hint = models[0] if models else "OpenRouter"
            combined.append(
                {
                    "name": f"AI chat ({conv['requests']} turn{'s' if conv['requests'] != 1 else ''})",
                    "via": f"in the app · {model_hint}",
                    "gpu_usd": 0.0,
                    "ai_usd": round(c_ai, 2),
                    "total_usd": round(c_ai, 2),
                    "date": _fmt_date_short(conv["end_dt"], now_local),
                    "_start_ts": c_end,
                    "_end_ts": c_end,
                    "_raw_gpu": 0.0,
                    "_raw_ai": c_ai,
                }
            )

    combined.sort(key=lambda s: s.get("_start_ts", 0.0), reverse=True)
    sessions_out: list[dict[str, Any]] = []
    for s in combined[:16]:
        sessions_out.append(
            {
                "name": s["name"],
                "via": s["via"],
                "gpu_usd": round(float(s["gpu_usd"]), 2),
                "ai_usd": round(float(s["ai_usd"]), 2),
                "total_usd": round(float(s["total_usd"]), 2),
                "date": s["date"],
            }
        )

    return {
        "ok": True,
        "tiles": tiles,
        "live_pods": _live_pods(),
        "sessions": sessions_out,
        "billing_links": BILLING_LINKS,
        "note": (
            "Read-only summary. AI totals come from your local OpenRouter usage ledger; "
            "GPU totals are estimated from archived pod session durations and GPU rates. "
            "Check your provider's billing page for exact invoices."
        ),
    }


@router.get("/summary")
async def spending_summary() -> dict[str, Any]:
    """Read-only spending summary across GPU sessions and AI assistant usage."""
    try:
        return await asyncio.to_thread(_build_summary)
    except Exception as exc:
        logger.warning("[Spending] Could not build spending summary: %s", exc)
        return {
            "ok": True,
            "tiles": {
                "today": {"label": "Today", "total_usd": 0.0, "gpu_usd": 0.0, "ai_usd": 0.0, "total_text": "$0.00", "split_text": "GPU $0.00 · AI $0.00"},
                "week": {"label": "This week", "total_usd": 0.0, "gpu_usd": 0.0, "ai_usd": 0.0, "total_text": "$0.00", "split_text": "GPU $0.00 · AI $0.00"},
                "month": {"label": "This month", "total_usd": 0.0, "gpu_usd": 0.0, "ai_usd": 0.0, "total_text": "$0.00", "split_text": "GPU $0.00 · AI $0.00"},
            },
            "sessions": [],
            "live_pods": [],
            "billing_links": BILLING_LINKS,
            "note": "No spending history recorded yet.",
        }
