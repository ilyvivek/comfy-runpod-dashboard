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

from backend import session_ctx
from backend.ai_engines import limits as limits_mod
from backend.ai_engines import store
from backend.ai_engines import router as eng_router
from backend.ai_engines.base import EngineError, EngineRequest, redact

logger = logging.getLogger("AIEngine")
router = APIRouter(prefix="/api/ai", tags=["ai-config"])

ENGINE_LABELS = {"openrouter": "OpenRouter", "claude_cli": "Claude subscription", "antigravity_cli": "Google plan", "gemini_web": "Gemini Web"}


class ConfigBody(BaseModel):
    id: Optional[str] = None
    name: str = ""
    note: str = ""
    thinking: dict = {}
    looking: dict = {}
    plan_writer: Optional[dict] = None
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
    prev_cfg = eng_router.active_config() or {}
    prev_engine = ((prev_cfg.get("thinking") or {}).get("engine") or "")
    try:
        d = store.set_active(cid)
    except KeyError:
        raise HTTPException(status_code=404, detail="That configuration does not exist.")
    cfg = store.get(cid) or {}
    t = cfg.get("thinking") or {}
    new_engine = (t.get("engine") or "")
    if new_engine == "openrouter" and t.get("model"):
        try:
            from backend.assistant import get_active_model, set_active_selection
            if get_active_model() != t["model"]:
                set_active_selection(t["model"], "auto", None, None, True)
        except Exception as exc:
            logger.warning("[AIEngine] Could not set the OpenRouter model for '%s': %s", cid, exc)
    elif new_engine == "gemini_web":
        try:
            from backend.nano_banana_browser import prepare_session
            mode = t.get("model") or ""
            if mode == "nano-banana":
                mode = ""
            asyncio.create_task(prepare_session(model_mode=mode or None))
        except Exception as exc:
            logger.warning("[AIEngine] Could not schedule Gemini Web prepare: %s", exc)
    if prev_engine == "gemini_web" and new_engine != "gemini_web":
        try:
            from backend.nano_banana_browser import close_browser
            asyncio.create_task(close_browser())
        except Exception as exc:
            logger.warning("[AIEngine] Could not schedule Gemini Web close: %s", exc)
    logger.info("[AIEngine] Switched to configuration '%s' (thinking %s/%s, looking %s/%s).", cfg.get("name"), t.get("engine"), t.get("model"),
                (cfg.get("looking") or {}).get("engine"), (cfg.get("looking") or {}).get("model"))
    try:
        from backend.main import broadcast  # lazy: main imports this module
        await broadcast({"type": "ai_config_changed", "data": {"active": cid}})
    except Exception:
        pass
    return {"ok": True, "active": cid, "config": cfg}


class PlanWriterBody(BaseModel):
    enabled: bool = True
    engine: str = ""
    model: str = ""
    effort: str = ""
    temperature: Optional[float] = None
    max_tokens: int = 0
    cheapest_provider: bool = True


@router.get("/subagents/plan-writer")
async def plan_writer_get() -> dict[str, Any]:
    return {"ok": True, "plan_writer": store.get_plan_writer()}


@router.put("/subagents/plan-writer")
async def plan_writer_save(body: PlanWriterBody) -> dict[str, Any]:
    try:
        saved = store.set_plan_writer(body.model_dump() if hasattr(body, "model_dump") else body.dict())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "plan_writer": saved}


@router.get("/engines")
async def engines_status(force: int = 0) -> dict[str, Any]:
    from backend.ai_engines import discovery
    loop = asyncio.get_running_loop()
    claude = await loop.run_in_executor(None, lambda: discovery.claude_status(bool(force)))
    agy = await loop.run_in_executor(None, lambda: discovery.agy_status(bool(force)))
    from backend.config import openrouter_api_key
    orr = {"engine": "openrouter", "installed": True, "signed_in": bool(openrouter_api_key()), "path": "", "version": "", "account": "key in .env"}
    nb_status: dict[str, Any] = {}
    try:
        from backend.nano_banana_browser import get_cached_status as _nb_get_cached_status
        res = _nb_get_cached_status()
        if isinstance(res, dict):
            nb_status = res
    except Exception:
        nb_status = {}
    nb_models: list[str] = []
    try:
        from backend.nano_banana_browser import get_cached_models as _nb_get_cached_models
        nb_models = _nb_get_cached_models()
    except Exception:
        nb_models = []
    gemini_web = {
        "engine": "gemini_web",
        "installed": True,
        "signed_in": bool(nb_status.get("signed_in") or nb_status.get("logged_in") or nb_status.get("ok") or nb_status.get("ready")),
        "path": "",
        "version": "",
        "account": nb_status.get("detected_model") or nb_status.get("model") or ("Click Open Gemini Browser" if not nb_status else "Gemini Web"),
        "detected_model": nb_status.get("detected_model") or nb_status.get("model") or "",
        "available_models": nb_models,
        "status": nb_status,
    }
    return {"ok": True, "engines": [orr, claude, agy, gemini_web]}


def _price_per_m(p: Any) -> Optional[float]:
    try:
        return round(float(p) * 1_000_000, 4)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ prices and session estimates
# "A session" = one chat (every ledger row with the same conversation_id). The estimate for a
# model is: the user's REAL average tokens per session x that model's prices.

def session_averages(rows: Optional[list] = None, days: int = 60) -> dict[str, Any]:
    """Average input / cached / output tokens per session from the usage ledger."""
    from datetime import datetime, timedelta, timezone
    from backend.assistant_usage import _read_rows, _latest_by_request
    rows = _latest_by_request(_read_rows()) if rows is None else rows
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
    convs: dict[str, dict] = {}
    for r in rows:
        if r.get("status", "success") != "success" or r.get("record_type", "request") not in ("request", "correction"):
            continue
        cid = str(r.get("conversation_id") or "").strip()
        if not cid:
            continue
        try:
            ts = datetime.fromisoformat(str(r.get("ts") or "").replace("Z", "+00:00"))
            if ts.astimezone(timezone.utc) < cutoff:
                continue
        except (ValueError, TypeError):
            pass
        tk = r.get("tokens") or {}
        c = convs.setdefault(cid, {"input": 0, "cached": 0, "output": 0, "calls": 0})
        c["input"] += int(tk.get("prompt_tokens") or 0)
        c["cached"] += int(tk.get("cached_tokens") or 0)
        c["output"] += int(tk.get("completion_tokens") or 0)
        c["calls"] += 1
    n = len(convs)
    if not n:
        return {"sessions": 0, "input": 0, "cached": 0, "output": 0, "calls": 0}
    return {"sessions": n, "input": round(sum(c["input"] for c in convs.values()) / n), "cached": round(sum(c["cached"] for c in convs.values()) / n),
            "output": round(sum(c["output"] for c in convs.values()) / n), "calls": round(sum(c["calls"] for c in convs.values()) / n, 1)}


def session_cost(pricing: dict, avg: dict) -> Optional[float]:
    """USD for one average session at ONE pricing card; None when there is no usage data."""
    if not avg or not avg.get("sessions"):
        return None
    from backend.model_catalog import price_usage
    out = price_usage({"prompt_tokens": avg["input"], "cached_tokens": avg["cached"], "completion_tokens": avg["output"]}, pricing or {})
    return round(out["total"], 6)


def cheapest_endpoint(endpoints: list, avg: dict) -> Optional[dict]:
    """The provider with the lowest per-session cost (lowest list price when there is no usage data)."""
    best, best_key = None, None
    for e in endpoints or []:
        pr = e.get("pricing") or {}
        if (e.get("status") not in (None, 0, "0") and str(e.get("status")).lower() in ("down", "unavailable")):
            continue
        cost = session_cost(pr, avg)
        try:
            key = cost if cost is not None else float(pr.get("prompt") or 0) + float(pr.get("completion") or 0)
        except (TypeError, ValueError):
            continue
        if best_key is None or key < best_key:
            best, best_key = e, key
    if best is None:
        return None
    pr = best.get("pricing") or {}
    rates = best.get("rates") or {}
    return {"provider": best.get("provider_name") or best.get("provider_slug") or "?", "tag": best.get("tag") or best.get("slug"),
            "price_in": rates.get("prompt_per_1m"), "price_out": rates.get("completion_per_1m"),
            "price_cache_read": rates.get("cache_read_per_1m"), "price_cache_write": rates.get("cache_write_per_1m"),
            "per_session": session_cost(pr, avg), "providers": len(endpoints or [])}


class PricesBody(BaseModel):
    ids: list[str] = []


@router.post("/model-prices")
async def model_prices(body: PricesBody) -> dict[str, Any]:
    """Cheapest-provider prices (from OpenRouter's per-model endpoints) and the per-session
    estimate for up to 40 models. Endpoints are cached per model by the catalog, so repeated
    calls are instant; fetches run 6 at a time."""
    from backend.config import openrouter_api_key
    from backend.model_catalog import get_catalog
    key = openrouter_api_key()
    avg = await asyncio.to_thread(session_averages)
    ids = [i for i in dict.fromkeys(body.ids or []) if isinstance(i, str) and i][:40]
    if not key:
        return {"ok": True, "prices": {}, "session": avg, "note": "OpenRouter has no key yet."}
    sem = asyncio.Semaphore(6)
    out: dict[str, Any] = {}

    async def one(mid: str) -> None:
        async with sem:
            try:
                res = await get_catalog().fetch_endpoints(mid, key)
                ch = cheapest_endpoint(res.get("endpoints") or [], avg)
                if ch:
                    out[mid] = ch
            except Exception as exc:
                logger.warning("[AIConfig] Could not price %s from its providers: %s", mid, exc)

    await asyncio.gather(*(one(m) for m in ids))
    logger.info("[AIConfig] Cheapest-provider prices for %d of %d model(s) (average session: %s in / %s cached / %s out tokens over %s session(s)).",
                len(out), len(ids), avg.get("input"), avg.get("cached"), avg.get("output"), avg.get("sessions"))
    return {"ok": True, "prices": out, "session": avg}


@router.get("/catalog")
async def catalog(force: int = 0) -> dict[str, Any]:
    from backend.ai_engines import antigravity_cli, claude_cli
    from backend.config import openrouter_api_key
    rows: list = []
    note = ""
    avg = await asyncio.to_thread(session_averages)
    key = openrouter_api_key()
    if key:
        try:
            from backend.model_catalog import get_catalog
            res = await get_catalog().fetch_models(key, force=bool(force))
            for m in res.get("models") or []:
                pr = m.get("pricing") or {}
                rows.append({"key": "openrouter|" + m["id"], "engine": "openrouter", "group": "OpenRouter", "id": m["id"], "name": m.get("name") or m["id"],
                             "context": m.get("context_length"), "price_in": _price_per_m(pr.get("prompt")), "price_out": _price_per_m(pr.get("completion")),
                             "price_cache_read": _price_per_m(pr.get("input_cache_read")), "price_cache_write": _price_per_m(pr.get("input_cache_write")),
                             "per_session": session_cost(pr, avg), "price_source": "list price",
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
    nb_model = ""
    try:
        from backend.nano_banana_browser import get_cached_status as _nb_get_cached_status
        nb_res = _nb_get_cached_status()
        if isinstance(nb_res, dict):
            nb_model = str(nb_res.get("detected_model") or nb_res.get("model") or "").strip()
    except Exception:
        nb_model = ""
    nb_blurb = f"Detected Gemini web model: {nb_model}" if nb_model else "Gemini Web browser image generation (Nano Banana)"
    rows.append({"key": "gemini_web|nano-banana", "engine": "gemini_web", "group": "Gemini Web",
                 "id": "nano-banana", "name": "Nano Banana (Gemini Web)", "blurb": nb_blurb,
                 "context": None, "price_in": 0, "price_out": 0,
                 "vision": True, "thinking": False, "efforts": [], "subscription": True,
                 "detected_model": nb_model})
    counts: dict = {}
    for r in rows:
        counts[r["group"]] = counts.get(r["group"], 0) + 1
    return {"ok": True, "models": rows, "counts": counts, "total": len(rows), "note": note, "session": avg}


async def _test_role(role: dict, name: str) -> dict:
    from backend.ai_engines.router import run_engine
    t0 = time.monotonic()
    model = role.get("model") or ""
    if (role.get("engine") or "") == "gemini_web":
        try:
            import inspect
            from backend.nano_banana_browser import get_status as _nb_get_status
            res = _nb_get_status()
            if inspect.isawaitable(res):
                res = await res
            ok = bool(isinstance(res, dict) and (res.get("ok") or res.get("ready") or res.get("signed_in") or res.get("logged_in")))
            det = (res.get("detected_model") or res.get("model") or "") if isinstance(res, dict) else ""
            reply = f"Gemini Web ready{f' ({det})' if det else ''}" if ok else str((res or {}).get("error") or "Gemini Web browser not ready")
            return {"role": name, "ok": ok, "seconds": round(time.monotonic() - t0, 1), "reply": reply,
                    "error": "" if ok else reply, "engine": "gemini_web", "model": model, "limits": {}}
        except Exception as exc:
            return {"role": name, "ok": False, "seconds": round(time.monotonic() - t0, 1), "error": redact(exc), "engine": "gemini_web", "model": model}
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
async def live(conversation: str = "", session_id: str = "") -> dict[str, Any]:
    """Everything the usage pill and its details panel show, for one chat session
    (the saved active one when none is named)."""
    from backend.ai_engines import router as eng_router
    # Polled every few seconds: an empty id is resolved silently, a wrong one is a 404.
    sid = str(session_id or "").strip()
    try:
        if sid:
            from backend.main import _session_for_request
            sid = _session_for_request(sid, "GET /api/ai-config/live")
        else:
            from backend.sessions_api import known_session_ids
            sid = known_session_ids()[1]
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("[AIConfig] Live usage: could not read the saved sessions (%s).", exc)
    if sid:
        with session_ctx.use(sid):
            cfg = eng_router.active_config()
    else:
        cfg = eng_router.active_config()
    t = cfg.get("thinking") or {}
    engine = t.get("engine") or "openrouter"
    # COST FIX (report "Cost tracking", 2026-12-19): _ledger_tail keeps the NEWEST row per request,
    # so a reply OpenRouter confirmed later is represented by its "correction" row. Filtering on
    # record_type == "request" dropped every confirmed reply from the chat total (undercount).
    rows = [r for r in await asyncio.to_thread(_ledger_tail) if r.get("status", "success") == "success" and r.get("record_type", "request") in ("request", "correction")]
    try:
        import backend.assistant as _a
        conv = conversation
        if not conv and sid:
            conv = _a.A.peek(sid, "active_conversation_id") or ""
    except Exception:
        conv = conversation
    # ONLY numbers that belong to the ACTIVE engine and THIS chat. Without this, a subscription
    # configuration showed "Served by Relace" and 73,451 tokens left over from an earlier
    # OpenRouter reply (bug 2026-12-17).
    def _eng(r: dict) -> str:
        if r.get("engine"):
            return r["engine"]
        prov = str(r.get("served_by") or r.get("provider") or "")
        return "claude_cli" if prov == "Claude subscription" else "antigravity_cli" if prov == "Google plan" else "openrouter"
    mine = [r for r in rows if conv and r.get("conversation_id") == conv and _eng(r) == engine]
    last = mine[-1] if mine else None
    logger.debug("[AIConfig] Live usage: chat %s, engine %s: %d matching row(s) of %d.", conv or "(none)", engine, len(mine), len(rows))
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
