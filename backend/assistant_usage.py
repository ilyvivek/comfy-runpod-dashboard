"""Request-level usage ledger for the dashboard's built-in AI assistant.

One JSONL row per OpenRouter call, stored in the app's ONE data store
(`dist/` via backend.data_paths), so the model/endpoint selection can learn
from REAL charges instead of rate cards alone. This is deliberately separate
from the coding agent's `scripts/token-usage.jsonl`: mixing the dashboard
assistant's conversations into the coding agent's averages would contaminate
both.

The row is written optimistically from the response's `usage` object, then an
authoritative correction row is appended when OpenRouter's `/generation?id=`
answers (the provider header is not reliable; the generation lookup is). The
summarizer keeps the LATEST row per request_id, so corrections win.

No prompts, responses, or API keys are ever stored here.

All log messages are prefixed [AssistantUsage] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from backend.data_paths import data_dir

logger = logging.getLogger("AssistantUsage")

LEDGER_FILENAME = "assistant-usage.jsonl"
GENERATION_URL = "https://openrouter.ai/api/v1/generation?id={gid}"

_LOCK = threading.Lock()
# One in-flight reconcile per generation id so a turn with several calls does
# not hit the generation endpoint repeatedly.
_RECONCILING: set = set()


def ledger_path() -> Path:
    """The assistant ledger inside the app's ONE data store."""
    return data_dir() / LEDGER_FILENAME


def _now_local_iso() -> str:
    """Timezone-explicit timestamp, matching the app's log convention."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _num(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def record_usage(row: dict[str, Any]) -> None:
    """Append one ledger row. Never raises into the chat path."""
    try:
        path = ledger_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(row)
        row.setdefault("ts", _now_local_iso())
        line = json.dumps(row, ensure_ascii=False, default=str)
        with _LOCK:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception as exc:  # pragma: no cover - usage must never break chat
        logger.warning("[AssistantUsage] Could not write usage row: %s", exc)


async def reconcile_generation(generation_id: str, api_key: str) -> None:
    """Fetch OpenRouter's authoritative generation record and append a
    correction row (provider + real cost) for the same request_id."""
    if not generation_id or not api_key:
        return
    if generation_id in _RECONCILING:
        return
    _RECONCILING.add(generation_id)
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                GENERATION_URL.format(gid=generation_id),
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if resp.status_code != 200:
                logger.debug("[AssistantUsage] Generation lookup HTTP %d for %s", resp.status_code, generation_id)
                return
            payload = resp.json() or {}
    except Exception as exc:
        logger.debug("[AssistantUsage] Generation lookup failed for %s: %s", generation_id, exc)
        return
    finally:
        _RECONCILING.discard(generation_id)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    correction = {
        "ts": _now_local_iso(),
        "source": "dashboard-assistant",
        "record_type": "correction",
        "supersedes": generation_id,
        "request_id": generation_id,
        "model_resolved": data.get("model"),
        "provider": data.get("provider_name") or data.get("provider"),
        "provider_source": "generation",
        "cost_actual": _num(data.get("total_cost") if data.get("total_cost") is not None else usage.get("cost")),
        "tokens": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        },
        "cost_details": usage.get("cost_details") or {},
    }
    record_usage(correction)


# The ledger only ever grows and the usage display asks for it every few seconds, so the rows
# already read are kept and only the new end of the file is read.
_TAIL_CHECK = 256
_rows_cache: dict[str, Any] = {"path": "", "offset": 0, "tail": b"", "rows": []}


def _read_rows() -> list:
    """Every ledger row, oldest first. The rows are shared: callers must not change them."""
    path = ledger_path()
    if not path.exists():
        return []
    try:
        with _LOCK:
            c = _rows_cache
            with path.open("rb") as fh:
                size = fh.seek(0, 2)
                known = c["path"] == str(path) and size >= c["offset"]
                if known:
                    fh.seek(c["offset"] - len(c["tail"]))
                    known = fh.read(len(c["tail"])) == c["tail"]
                if not known:   # first read, or the file was replaced: start over
                    c.update(path=str(path), offset=0, tail=b"", rows=[])
                fh.seek(c["offset"])
                data = fh.read()
            data = data[:data.rfind(b"\n") + 1]   # a half-written last line waits for the next read
            for line in data.split(b"\n"):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    c["rows"].append(obj)
            c["offset"] += len(data)
            c["tail"] = (c["tail"] + data[-_TAIL_CHECK:])[-_TAIL_CHECK:]
            return list(c["rows"])
    except Exception as exc:
        logger.warning("[AssistantUsage] Could not read usage ledger: %s", exc)
        return []


def _latest_by_request(rows: list) -> list:
    """Keep the newest row per request_id (a correction supersedes its original)."""
    latest: dict = {}
    order: list = []
    for row in rows:
        rid = str(row.get("request_id") or row.get("supersedes") or "")
        if not rid:
            continue
        if rid not in latest:
            order.append(rid)
            latest[rid] = row
        else:
            # MERGE, don't replace (report "Cost tracking", 2026-12-19): a correction row carries
            # only the confirmed cost/tokens — replacing the original lost its conversation_id,
            # status and engine, so confirmed replies vanished from the chat's cost total.
            merged = dict(latest[rid])
            merged.update({k: v for k, v in row.items() if v not in (None, "", {}, [])})
            latest[rid] = merged
    return [latest[rid] for rid in order]


def summarize_usage(days: int = 7, limit: int = 50) -> dict[str, Any]:
    """Aggregate the ledger for the cost dashboard.

    Returns totals plus per-model / per-provider groups and the most recent
    requests. Corrections are merged by request_id (latest wins).
    """
    rows = _latest_by_request(_read_rows())
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
    recent = []
    for row in rows:
        ts = str(row.get("ts") or "")
        try:
            ts_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            ts_dt = None
        if ts_dt is not None and ts_dt.astimezone(timezone.utc) < cutoff:
            continue
        recent.append(row)

    def _group(key: str) -> list:
        groups: dict = {}
        for row in recent:
            name = str(row.get(key) or "unknown")
            g = groups.setdefault(name, {"count": 0, "cost": 0.0, "tokens": 0})
            g["count"] += 1
            g["cost"] += _num(row.get("cost_actual")) or _num(row.get("cost_modelled")) or 0.0
            g["tokens"] += int(_num((row.get("tokens") or {}).get("total_tokens")) or 0)
        return sorted(groups.items(), key=lambda kv: kv[1]["cost"], reverse=True)

    total_cost = sum((_num(r.get("cost_actual")) or _num(r.get("cost_modelled")) or 0.0) for r in recent)
    total_tokens = sum(int(_num((r.get("tokens") or {}).get("total_tokens")) or 0) for r in recent)
    recent_sorted = sorted(
        recent,
        key=lambda r: str(r.get("ts") or ""),
        reverse=True,
    )[: max(1, int(limit))]

    return {
        "count": len(recent),
        "days": max(1, int(days)),
        "total": {"cost": round(total_cost, 6), "tokens": total_tokens},
        "by_model": [{"model": k, **v} for k, v in _group("model_resolved")],
        "by_provider": [{"provider": k, **v} for k, v in _group("provider")],
        "recent": recent_sorted,
        "ledger": str(ledger_path()),
    }


def conversation_averages(days: int = 30) -> dict[str, Any]:
    """Average TOTAL cost of a whole conversation, per model and per endpoint.

    A "conversation" is one chat: every ledger row sharing a `conversation_id`
    (user report 2026-11-28, "Cost tracking"). Rows written before conversation
    ids existed are ignored. Returns the average whole-conversation cost in USD
    per model and per provider slug, so the endpoint picker can show what a NEW
    chat with that model/endpoint typically costs.
    """
    rows = _latest_by_request(_read_rows())
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))

    convs: dict[str, dict[str, Any]] = {}
    for row in rows:
        cid = str(row.get("conversation_id") or "").strip()
        if not cid:
            continue
        try:
            ts_dt = datetime.fromisoformat(str(row.get("ts") or "").replace("Z", "+00:00"))
        except (ValueError, TypeError):
            ts_dt = None
        if ts_dt is not None and ts_dt.astimezone(timezone.utc) < cutoff:
            continue
        cost = _num(row.get("cost_actual"))
        if cost is None:
            cost = _num(row.get("cost_modelled")) or 0.0
        c = convs.setdefault(cid, {"cost": 0.0, "models": {}, "providers": {}})
        c["cost"] += cost
        m = str(row.get("model_resolved") or "unknown")
        c["models"][m] = c["models"].get(m, 0.0) + cost
        p = str(row.get("provider_slug") or row.get("provider") or "unknown")
        c["providers"][p] = c["providers"].get(p, 0.0) + cost

    by_model: dict[str, dict[str, Any]] = {}
    by_provider: dict[str, dict[str, Any]] = {}
    for c in convs.values():
        for m, cost in c["models"].items():
            g = by_model.setdefault(m, {"conversations": 0, "total": 0.0})
            g["conversations"] += 1
            g["total"] += cost
        for p, cost in c["providers"].items():
            g = by_provider.setdefault(p, {"conversations": 0, "total": 0.0})
            g["conversations"] += 1
            g["total"] += cost

    def _avg(groups: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {
            k: {
                "conversations": v["conversations"],
                "avg_cost": round(v["total"] / v["conversations"], 6) if v["conversations"] else None,
            }
            for k, v in groups.items()
        }

    return {
        "days": max(1, int(days)),
        "conversations": len(convs),
        "by_model": _avg(by_model),
        "by_provider": _avg(by_provider),
    }
