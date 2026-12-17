"""Endpoints for AI configurations, engines, the model catalog, testing and the
live usage pill. One router, included from main.py. [AIEngine] log lines."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.ai_engines import limits as limits_mod
from backend.ai_engines import store
from backend.ai_engines.base import EngineError, EngineRequest, redact

logger = logging.getLogger("AIEngine")
router = APIRouter(prefix="/api/ai", tags=["ai-config"])

ENGINE_LABELS = {"openrouter": "OpenRouter", "claude_cli": "Claude subscription", "antigravity_cli": "Google plan"}


class ConfigBody(BaseModel):
    id: Optional[str] = None
    name: str = ""
    note: str = ""
    thinking: dict = {}
    looking: dict = {}
    fallback: dict = {}


class TestBody(BaseModel):
    config: Optional[dict] = None
    config_id: Optional[str] = None


def _sync_openrouter_model(d: dict) -> dict:
    """Keep the active OpenRouter configuration's model equal to the model the
    old selector set (the selector stays the source of truth for OpenRouter)."""
    try:
        from backend.assistant import get_active_model
        cur = get_active_model()
        for c in d["configs"]:
            if c["id"] == d.get("active") and (c.get("thinking") or {}).get("engine") == "openrouter" and cur and c["thinking"].get("model") != cur:
                c["thinking"]["model"] = cur
                if (c.get("looking") or {}).get("engine") == "openrouter" and c["looking"].get("model") == "":
                    c["looking"]["model"] = cur
                store.upsert(c)
    except Exception as exc:
        logger.debug("[AIEngine] OpenRouter model sync skipped: %s", exc)
    return d


@router.get("/configs")
async def configs_list() -> dict[str, Any]:
    d = _sync_openrouter_model(store.load())
    return {"ok": True, "active": d.get("active"), "configs": d["configs"]}


@router.post("/configs")
async def configs_save(body: ConfigBody) -> dict[str, Any]:
    c = store.upsert(body.model_dump() if hasattr(body, "model_dump") else body.dict())
    return {"ok": True, "config": c, "active": store.load().get("active")}


@router.delete("/configs/{cid}")
async def configs_delete(cid: str) -> dict[str, Any]:
    try:
        store.delete(cid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "active": store.load().get("active")}


@router.post("/configs/{cid}/activate")
async def configs_activate(cid: str) -> dict[str, Any]:
    try:
        d = store.set_active(cid)
    except KeyError:
        raise HTTPException(status_code=404, detail="That configuration does not exist.")
    cfg = store.get(cid) or {}
    t = cfg.get("thinking") or {}
    if t.get("engine") == "openrouter" and t.get("model"):
        try:
            from backend.assistant import get_active_model, set_active_selection
            if get_active_model() != t["model"]:
                set_active_selection(t["model"], "auto", None, None, True)
        except Exception as exc:
            logger.warning("[AIEngine] Could not set the OpenRouter model for '%s': %s", cid, exc)
    logger.info("[AIEngine] Switched to configuration '%s' (thinking %s/%s, looking %s/%s).", cfg.get("name"), t.get("engine"), t.get("model"),
                (cfg.get("looking") or {}).get("engine"), (cfg.get("looking") or {}).get("model"))
    try:
        from backend.main import broadcast  # lazy: main imports this module
        await broadcast({"type": "ai_config_changed", "data": {"active": cid}})
    except Exception:
        pass
    return {"ok": True, "active": cid, "config": cfg}


@router.get("/engines")
async def engines_status(force: int = 0) -> dict[str, Any]:
    from backend.ai_engines import discovery
    loop = asyncio.get_running_loop()
    claude = await loop.run_in_executor(None, lambda: discovery.claude_status(bool(force)))
    agy = await loop.run_in_executor(None, lambda: discovery.agy_status(bool(force)))
    from backend.config import openrouter_api_key
    orr = {"engine": "openrouter", "installed": True, "signed_in": bool(openrouter_api_key()), "path": "", "version": "", "account": "key in .env"}
    return {"ok": True, "engines": [orr, claude, agy]}


def _price_per_m(p: Any) -> Optional[float]:
    try:
        return round(float(p) * 1_000_000, 4)
    except (TypeError, ValueError):
        return None


@router.get("/catalog")
async def catalog(force: int = 0) -> dict[str, Any]:
    from backend.ai_engines import antigravity_cli, claude_cli
    from backend.config import openrouter_api_key
    rows: list = []
    note = ""
    key = openrouter_api_key()
    if key:
        try:
            from backend.model_catalog import get_catalog
            res = await get_catalog().fetch_models(key, force=bool(force))
            for m in res.get("models") or []:
                pr = m.get("pricing") or {}
                rows.append({"key": "openrouter|" + m["id"], "engine": "openrouter", "group": "OpenRouter", "id": m["id"], "name": m.get("name") or m["id"],
                             "context": m.get("context_length"), "price_in": _price_per_m(pr.get("prompt")), "price_out": _price_per_m(pr.get("completion")),
                             "vision": bool(m.get("vision")), "thinking": None, "efforts": ["low", "medium", "high"], "subscription": False})
            if res.get("note"):
                note = res["note"]
        except Exception as exc:
            note = f"Could not load the OpenRouter list ({exc})."
    else:
        note = "OpenRouter has no key yet, so its models are not listed."
    for alias, (mid, label, blurb) in claude_cli.CLAUDE_MODELS.items():
        rows.append({"key": "claude_cli|" + alias, "engine": "claude_cli", "group": "Claude subscription", "id": alias, "name": label, "blurb": blurb,
                     "context": limits_mod.known_context_window(mid) or limits_mod.known_context_window(alias), "price_in": 0, "price_out": 0,
                     "vision": True, "thinking": True, "efforts": claude_cli.EFFORTS, "subscription": True})
    fams: dict = {}
    for r in await antigravity_cli.list_models():
        f = fams.setdefault(r["family_id"], {"name": r["name"].split(" (")[0], "vendor": r["vendor"], "efforts": []})
        if r["effort"]:
            f["efforts"].append(r["effort"])
    order = ["low", "medium", "high", "xhigh"]
    for fid, f in fams.items():
        effs = sorted(set(f["efforts"]), key=lambda e: order.index(e) if e in order else 9)
        rows.append({"key": "antigravity_cli|" + fid, "engine": "antigravity_cli", "group": "Claude via Google plan" if f["vendor"] == "claude" else "Google plan",
                     "id": fid, "name": f["name"], "context": limits_mod.known_context_window(fid), "price_in": 0, "price_out": 0,
                     "vision": True, "thinking": True, "efforts": effs, "subscription": True, "effort_in_id": bool(effs)})
    counts: dict = {}
    for r in rows:
        counts[r["group"]] = counts.get(r["group"], 0) + 1
    return {"ok": True, "models": rows, "counts": counts, "total": len(rows), "note": note}


async def _test_role(role: dict, name: str) -> dict:
    from backend.ai_engines.router import run_engine
    t0 = time.monotonic()
    model = role.get("model") or ""
    req = EngineRequest(system="You are a connection test. Reply with the single word OK.", messages=[{"role": "user", "content": "Reply with the single word OK."}],
                        model=model, effort=role.get("effort") or "", max_tokens=int(role.get("max_tokens") or 0), role=name, timeout=120, purpose="test")
    try:
        res = await run_engine(role.get("engine") or "openrouter", req, False)
        return {"role": name, "ok": True, "seconds": round(time.monotonic() - t0, 1), "reply": res.text.strip()[:80], "engine": role.get("engine"), "model": model,
                "limits": res.usage.get("limits") or {}}
    except EngineError as exc:
        return {"role": name, "ok": False, "seconds": round(time.monotonic() - t0, 1), "error": exc.message, "kind": exc.kind, "engine": role.get("engine"), "model": model}
    except Exception as exc:
        return {"role": name, "ok": False, "seconds": round(time.monotonic() - t0, 1), "error": redact(exc), "engine": role.get("engine"), "model": model}


@router.post("/test")
async def test_config(body: TestBody) -> dict[str, Any]:
    cfg = body.config or (store.get(body.config_id or "") or None)
    if not cfg:
        raise HTTPException(status_code=400, detail="Nothing to test.")
    cfg = store.normalize_config(dict(cfg), set())
    roles = [("thinking", cfg["thinking"])]
    if cfg["looking"] != cfg["thinking"]:
        roles.append(("looking", cfg["looking"]))
    results = [await _test_role(r, n) for n, r in roles]
    logger.info("[AIEngine] Test of '%s': %s", cfg["name"], "; ".join(f"{r['role']}={'OK' if r['ok'] else 'FAILED'} ({r['seconds']}s)" for r in results))
    return {"ok": all(r["ok"] for r in results), "results": results}


def _ledger_tail(n: int = 4000) -> list:
    from backend.assistant_usage import _read_rows, _latest_by_request
    return _latest_by_request(_read_rows()[-n:])


@router.get("/live")
async def live(conversation: str = "") -> dict[str, Any]:
    """Everything the usage pill and its details panel show."""
    from backend.ai_engines import router as eng_router
    cfg = eng_router.active_config()
    t = cfg.get("thinking") or {}
    engine = t.get("engine") or "openrouter"
    rows = [r for r in _ledger_tail() if r.get("status", "success") == "success" and r.get("record_type", "request") == "request"]
    try:
        import backend.assistant as _a
        conv = conversation or getattr(_a, "_active_conversation_id", "") or ""
    except Exception:
        conv = conversation
    last = rows[-1] if rows else None
    chat_cost = sum(float(r.get("cost_actual") or 0) for r in rows if conv and r.get("conversation_id") == conv)
    out: dict[str, Any] = {"ok": True, "active": {"id": cfg.get("id"), "name": cfg.get("name"), "engine": engine, "engine_label": ENGINE_LABELS.get(engine, engine),
                                                  "model": t.get("model"), "effort": t.get("effort"), "looking_model": (cfg.get("looking") or {}).get("model")},
                           "chat_cost_usd": round(chat_cost, 6), "last_error": eng_router.LIVE.get("last_error")}
    window = None
    last_engine = (last or {}).get("engine") or "openrouter"
    if last:
        tk = last.get("tokens") or {}
        out["last"] = {"engine": last_engine, "served_by": last.get("served_by") or last.get("provider") or ENGINE_LABELS.get(last_engine, last_engine),
                       "model": last.get("model_resolved") or last.get("model_requested"), "role": last.get("role") or "thinking",
                       "input_tokens": tk.get("prompt_tokens") or 0, "output_tokens": tk.get("completion_tokens") or 0, "cached_tokens": tk.get("cached_tokens") or 0,
                       "thinking_tokens": tk.get("reasoning_tokens") or 0, "seconds": round((last.get("latency_ms") or 0) / 1000, 1),
                       "cost_usd": last.get("cost_actual") or 0.0, "list_price_usd": last.get("list_price_usd"), "at": last.get("ts"),
                       "fallback_from": last.get("fallback_from")}
        window = last.get("context_window")
        if not window and last_engine == "openrouter":
            try:
                from backend.model_catalog import get_catalog
                m = get_catalog()._cached_model(last.get("model_requested") or "")
                window = (m or {}).get("context_length")
            except Exception:
                pass
        if not window:
            window = limits_mod.known_context_window(out["last"]["model"] or "")
    if not window:
        if engine == "openrouter" and t.get("model"):
            try:
                from backend.model_catalog import get_catalog
                m = get_catalog()._cached_model(t.get("model") or "")
                window = (m or {}).get("context_length")
            except Exception:
                pass
        if not window:
            window = limits_mod.known_context_window(t.get("model") or "")
    ctx_used = ((out.get("last") or {}).get("input_tokens") or 0) if (out.get("last") and last_engine == engine) else 0
    out["context"] = {"used": ctx_used, "window": window}
    # Limits for the ACTIVE engine (fresh where the engine can tell us).
    limits: dict = {}
    if engine == "antigravity_cli":
        limits = await limits_mod.agy_limits(t.get("model") or "")
        if not limits:
            limits = limits_mod.last_limits("antigravity_cli:" + limits_mod.agy_family(t.get("model") or ""))
    elif engine == "claude_cli":
        limits = limits_mod.last_limits("claude_cli")
    out["limits"] = {k: v for k, v in limits.items() if isinstance(v, dict)}
    out["subscription"] = engine != "openrouter"
    return out
