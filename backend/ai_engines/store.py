"""The shortlist of AI configurations (ai_configurations.json in the app's data
folder). Created on first run with four starter configurations; never
overwritten afterwards. [AIEngine] log lines."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from typing import Any, Optional

from fastapi import HTTPException

from backend.data_paths import data_file

logger = logging.getLogger("AIEngine")

FILE = "ai_configurations.json"
_LOCK = threading.RLock()
ENGINES = ("openrouter", "claude_cli", "antigravity_cli", "gemini_web")


class SettingsUnreadable(HTTPException):
    """Saving was refused; the API answers with this plain-English message."""

    def __init__(self) -> None:
        super().__init__(status_code=409, detail=(
            f"Not saved: your AI settings file ({FILE}) exists but cannot be read, and saving would "
            "overwrite it. The file was left untouched. Repair or rename it, then try again."))


def default_role(engine: str, model: str, effort: str = "", temperature: Optional[float] = None, max_tokens: int = 0, cheapest: bool = True) -> dict:
    return {"engine": engine, "model": model, "effort": effort, "temperature": temperature, "max_tokens": int(max_tokens or 0), "cheapest_provider": bool(cheapest)}


def _current_openrouter_model() -> str:
    try:
        from backend.assistant import get_active_model
        m = get_active_model()
        if m:
            return m
    except Exception:
        pass
    try:
        from backend.config import openrouter_model_default
        return openrouter_model_default()
    except Exception:
        return "deepseek/deepseek-v4-flash-0731"


def _default_gemini_model() -> str:
    """A sensible Gemini 4 model from the LIVE list (medium Neon preferred)."""
    try:
        from backend.ai_engines.discovery import find_agy, _run
        from backend.ai_engines.antigravity_cli import parse_models
        exe = find_agy()
        if exe:
            rc, so, _ = _run([exe, "models"], 40)
            ids = [r["id"] for r in parse_models(so)] if rc == 0 else []
            for want in ("gemini-4-neon-medium", "gemini-4-neon-high", "gemini-4-neon-low"):
                if want in ids:
                    return want
            g = [i for i in ids if i.startswith("gemini-4")]
            if g:
                return g[0]
    except Exception as exc:
        logger.warning("[AIEngine] Could not read the Antigravity model list for the Gemini seed: %s", exc)
    return "gemini-4-neon-medium"


def _seed() -> dict:
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    orm = _current_openrouter_model()
    gem = _default_gemini_model()
    fb_everyday = {"mode": "stop", "config_id": ""}
    fb_sub = {"mode": "config", "config_id": "everyday"}
    cfgs = [
        {"id": "everyday", "name": "Everyday", "note": "The assistant as it has always run: OpenRouter, cheapest provider.",
         "thinking": default_role("openrouter", orm, "low", 1.1, 0, True), "looking": default_role("openrouter", orm, "low", 1.1, 0, True),
         "fallback": fb_everyday, "created": now},
        {"id": "claude-sonnet", "name": "Claude Sonnet", "note": "Your Claude subscription, Sonnet for everything.",
         "thinking": default_role("claude_cli", "sonnet", "medium"), "looking": default_role("claude_cli", "sonnet", "low"),
         "fallback": fb_sub, "created": now},
        {"id": "deep-thinker", "name": "Deep thinker", "note": "Claude Opus thinking hard for plans and prompts, Sonnet for reading pictures.",
         "thinking": default_role("claude_cli", "opus", "high"), "looking": default_role("claude_cli", "sonnet", "low"),
         "fallback": fb_sub, "created": now},
        {"id": "gemini", "name": "Gemini", "note": "Your Google plan (Antigravity), Gemini 4 Neon.",
         "thinking": default_role("antigravity_cli", gem), "looking": default_role("antigravity_cli", gem),
         "fallback": fb_sub, "created": now},
    ]
    return {"version": 1, "active": "everyday", "configs": cfgs}


def _normalize_role(r: Any, fallback_engine: str = "openrouter") -> dict:
    r = r if isinstance(r, dict) else {}
    engine = str(r.get("engine") or fallback_engine)
    if engine not in ENGINES:
        engine = fallback_engine
    temp = r.get("temperature")
    try:
        temp = None if temp in (None, "") else float(temp)
    except (TypeError, ValueError):
        temp = None
    try:
        mt = int(r.get("max_tokens") or 0)
    except (TypeError, ValueError):
        mt = 0
    return {"engine": engine, "model": str(r.get("model") or "").strip(), "effort": str(r.get("effort") or "").strip().lower(),
            "temperature": temp, "max_tokens": max(0, mt), "cheapest_provider": bool(r.get("cheapest_provider", True))}


def normalize_config(c: dict, existing_ids: Optional[set] = None) -> dict:
    name = str(c.get("name") or "").strip()[:60] or "My configuration"
    cid = str(c.get("id") or "").strip()
    if not cid:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "config"
        cid = base
        if existing_ids and cid in existing_ids:
            cid = f"{base}-{uuid.uuid4().hex[:4]}"
    fb = c.get("fallback") if isinstance(c.get("fallback"), dict) else {}
    mode = str(fb.get("mode") or "stop")
    if mode not in ("stop", "ask", "config"):
        mode = "stop"
    thinking = _normalize_role(c.get("thinking"))
    looking = _normalize_role(c.get("looking") or c.get("thinking"), thinking["engine"])
    pw_raw = c.get("plan_writer")
    plan_writer = (
        _normalize_role(pw_raw, thinking["engine"])
        if isinstance(pw_raw, dict) and str(pw_raw.get("engine") or "").strip() and str(pw_raw.get("model") or "").strip()
        else None
    )
    return {"id": cid, "name": name, "note": str(c.get("note") or "")[:200], "thinking": thinking, "looking": looking,
            "plan_writer": plan_writer,
            "fallback": {"mode": mode, "config_id": str(fb.get("config_id") or "")}, "created": c.get("created") or time.strftime("%Y-%m-%dT%H:%M:%S%z")}


# ---------------- subagents: ONE Plan Writer setting for every configuration ----------------
# Stored next to the configurations as the top-level "plan_writer" key:
# {enabled, explicit, engine, model, effort, temperature, max_tokens, cheapest_provider}.
# "explicit" = a Plan Writer somebody actually chose (not the built-in default); the assistant
# hands over to it more readily then. The old per-configuration "plan_writer" fields stay in
# the file untouched but are no longer read after this one-time migration.

def _has_model(r: Any) -> bool:
    return isinstance(r, dict) and bool(r.get("engine")) and bool(r.get("model"))


def _initial_plan_writer(d: dict) -> dict:
    """The single setting equivalent to what the old per-configuration lookup resolved to."""
    configs = [c for c in (d.get("configs") or []) if isinstance(c, dict)]
    act = next((c for c in configs if c.get("id") == d.get("active")), configs[0] if configs else {})
    role, explicit, source = None, False, "none"
    if _has_model(act.get("plan_writer")):
        role, explicit, source = act["plan_writer"], True, f"the configuration in use ('{act.get('id')}')"
    if role is None:
        for c in configs:
            if _has_model(c.get("plan_writer")):
                role, source = c["plan_writer"], f"configuration '{c.get('id')}'"
                break
    if role is None:
        for c in configs:
            if c.get("id") == "everyday" and _has_model(c.get("thinking")):
                role, source = c["thinking"], "the thinking model of 'everyday'"
                break
    if role is None:
        for c in configs:
            if _has_model(c.get("thinking")) and c["thinking"].get("engine") == "openrouter":
                role, source = c["thinking"], f"the OpenRouter thinking model of '{c.get('id')}'"
                break
    out = {"enabled": role is not None, "explicit": explicit, **_normalize_role(role)}
    logger.info("[AIEngine] Plan Writer is now one setting for all configurations; started from %s: enabled=%s %s/%s.",
                source, out["enabled"], out["engine"], out["model"])
    return out


def get_plan_writer() -> dict:
    d = load()
    pw = d.get("plan_writer")
    if not isinstance(pw, dict):
        return _initial_plan_writer(d)
    return {"enabled": bool(pw.get("enabled")), "explicit": bool(pw.get("explicit")), **_normalize_role(pw)}


def set_plan_writer(body: dict) -> dict:
    """Save the single Plan Writer setting (chosen by the user, so explicit)."""
    body = body if isinstance(body, dict) else {}
    engine = str(body.get("engine") or "").strip()
    enabled = bool(body.get("enabled"))
    if engine not in ENGINES:
        raise ValueError("Pick a model for the Plan Writer first.")
    role = _normalize_role(body)
    if enabled and not role["model"]:
        raise ValueError("Pick a model for the Plan Writer first.")
    with _LOCK:
        d = _load_for_save()
        d["plan_writer"] = {"enabled": enabled, "explicit": True, **role}
        _write(d)
        logger.info("[AIEngine] Saved the Plan Writer setting: enabled=%s %s/%s (effort '%s').",
                    enabled, role["engine"], role["model"], role["effort"])
        return d["plan_writer"]


def _read_file(path) -> dict:
    """The saved file; raises when it cannot be read or is not in the expected shape."""
    d = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(d, dict) and isinstance(d.get("configs"), list) and d["configs"]:
        return d
    raise ValueError("it is empty or not in the expected shape")


def _load_for_save() -> dict:
    """load() for callers about to write: refuses instead of saving the starter set over the user's file."""
    with _LOCK:
        path = data_file(FILE)
        if path.exists():
            try:
                _read_file(path)
            except Exception as exc:
                logger.warning("[AIEngine] Refused to save: could not read %s (%s); the file is left untouched.", FILE, exc)
                raise SettingsUnreadable() from exc
        return load()


def load() -> dict:
    """The whole file (creating the starter set on first run)."""
    with _LOCK:
        path = data_file(FILE)
        if path.exists():
            try:
                d = _read_file(path)
                if not isinstance(d.get("plan_writer"), dict):
                    d["plan_writer"] = _initial_plan_writer(d)
                    try:
                        _write(d)
                    except Exception as exc:
                        logger.warning("[AIEngine] Could not save the Plan Writer setting to %s: %s", FILE, exc)
                return d
            except Exception as exc:
                logger.warning("[AIEngine] Could not read %s (%s); using the starter set in memory only (file kept as is).", FILE, exc)
                return _seed()
        d = _seed()
        d["plan_writer"] = _initial_plan_writer(d)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(d, indent=2), encoding="utf-8")
            logger.info("[AIEngine] Created %s with %d starter configurations (active: %s).", FILE, len(d["configs"]), d["active"])
        except Exception as exc:
            logger.warning("[AIEngine] Could not write %s: %s", FILE, exc)
        return d


def _write(d: dict) -> None:
    with _LOCK:
        path = data_file(FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
        tmp.replace(path)


def get(cid: str) -> Optional[dict]:
    for c in load()["configs"]:
        if c.get("id") == cid:
            return c
    return None


def active() -> dict:
    d = load()
    for c in d["configs"]:
        if c.get("id") == d.get("active"):
            return c
    return d["configs"][0]


def set_active(cid: str) -> dict:
    with _LOCK:
        d = _load_for_save()
        if not any(c.get("id") == cid for c in d["configs"]):
            raise KeyError(cid)
        d["active"] = cid
        _write(d)
        logger.info("[AIEngine] Active AI configuration is now '%s'.", cid)
        return d


def upsert(c: dict) -> dict:
    with _LOCK:
        d = _load_for_save()
        ids = {x["id"] for x in d["configs"]}
        norm = normalize_config(c, ids - {str(c.get("id") or "")})
        for i, x in enumerate(d["configs"]):
            if x["id"] == norm["id"]:
                norm["created"] = x.get("created") or norm["created"]
                if norm.get("plan_writer") is None:
                    norm["plan_writer"] = x.get("plan_writer")  # unused legacy value: keep, never drop
                d["configs"][i] = norm
                break
        else:
            d["configs"].append(norm)
        _write(d)
        logger.info("[AIEngine] Saved AI configuration '%s' (%s): thinking=%s/%s, looking=%s/%s.", norm["name"], norm["id"],
                    norm["thinking"]["engine"], norm["thinking"]["model"], norm["looking"]["engine"], norm["looking"]["model"])
        return norm


def delete(cid: str) -> None:
    with _LOCK:
        d = _load_for_save()
        if len(d["configs"]) <= 1:
            raise ValueError("Keep at least one configuration.")
        d["configs"] = [c for c in d["configs"] if c["id"] != cid]
        if d.get("active") == cid:
            d["active"] = d["configs"][0]["id"]
        for c in d["configs"]:
            if (c.get("fallback") or {}).get("config_id") == cid:
                c["fallback"] = {"mode": "stop", "config_id": ""}
        _write(d)
        logger.info("[AIEngine] Deleted AI configuration '%s'.", cid)
