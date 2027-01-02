"""Context-fetch layer — the local data catalog the assistant fetches on demand.

CONTEXT-FETCH REDESIGN (user-approved plan 2026-09-25,
plans/context_fetch_redesign.md): the assistant no longer receives the app's
data pre-loaded. Instead it emits a ```context-fetch block naming the fetchers
it needs; the app executes them LOCALLY (pure Python, no AI, no cost) and
appends the results as a user message, then re-calls the model. This module is
the catalog: one async function per fetcher, each reading its OWN file/module
directly (single source of truth — no hardcoded copies of the data).

DESIGN RULES (from the plan):
- Every fetcher returns COMPLETE data for its scope (no truncation caps).
- Every fetcher reports an HONEST EMPTY result ("0 of N") — never a silent blank.
- Every fetch is logged as a receipt: [ContextFetch] <name> query="..." -> N results, C chars.
- Fetchers never raise: a failure returns a plain-English error string.
- Imports are LAZY (inside functions) so this module can be imported by
  backend.assistant without a circular-import at load time.

DEDUPE (user mandate 2026-09-26): a repeated fetch must NEVER re-send an item
already sent this turn. Every fetcher returns, alongside its text, the list of
ITEM KEYS it rendered (model filenames, section titles, recipe ids, ...). The
fetch loop accumulates those keys per fetcher name and passes the already-sent
set back in; a fetcher skips any item whose key is already in that set and
reports "N new of M". An exact repeat therefore returns "0 new" — honest and
cheap, and NEVER blocked (the model decides what to do with it). This applies to
EVERY fetcher type, not just model fetches.

The web tools (web_search / web_fetch / web_node_pack / web_model_info) are NOT
duplicated here — they keep their existing ```web-tool block machinery.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import re
from pathlib import Path
from typing import Any, Callable, Awaitable

logger = logging.getLogger("ContextFetch")

# A fetcher returns (rendered_text, new_result_count, item_keys).
# `item_keys` are the identifiers of the items rendered (model filenames,
# section titles, recipe ids, ...). The fetch loop accumulates them per fetcher
# so a repeated fetch never re-sends an item already sent this turn (dedupe).
FetcherResult = tuple[str, int, list[str]]

# SIZE SAFEGUARD (all models and providers). Measured real results: everything
# except the two full-library lists stays under 48k characters, and 99 turns in
# 100 stay under 280k in total, so normal lookups are never touched.
RESULT_CHAR_LIMIT = 60_000
TURN_CHAR_LIMIT = 320_000
_MIN_RESULT_CHARS = 4_000
_REPEAT_NOTE = "(already answered this turn - the full result is above in this conversation; it is not sent again)"
# Must-have knowledge and live state: never refused by the per-turn total.
_ALWAYS_SENT = {"pod_state", "queue_state", "guidelines_essential", "prompt_blueprint", "prompt_template", "system_rules"}
# Log-like results: the newest lines are at the end, so a cut keeps the end.
_KEEP_END = {"logs_tail", "pod_logs", "thinking_history"}
_BUDGET: contextvars.ContextVar[int] = contextvars.ContextVar("fetch_budget", default=RESULT_CHAR_LIMIT)
_TURN_KEY = "\0turn"
# Data that can change while a turn is running. Everything else is read-only
# within a turn, so a repeat of it is answered with a short note.
_LIVE = {"pod_state", "queue_state", "logs_tail", "pod_logs", "training_pods", "images_recent", "stall_history", "env_status"}
Fetcher = Callable[[str, set[str]], Awaitable[FetcherResult]]

# The PROMPT SKELETON categories (user mandate 2026-09-25) — the coverage
# checklist EVERY prompt must address. Kept here so the prompt_blueprint
# fetcher can render them alongside the grading criteria (user decision
# 2026-09-27: both are ALWAYS used to design a prompt, delivered together).
# The PROMPT SKELETON & CRITERIA (in prompt_template.md, sent in Tier-0)
# sets the compact cinematic floor and short body/breast/beauty anchors. These
# categories govern coverage so every prompt stays tight, visual, and complete.
PROMPT_SKELETON_CATEGORIES: list[tuple[str, str]] = [
    ("Photo kind", "the kind of photograph this is — the treatment chosen in the concept pass (photographic genre, film or print character, era, lighting philosophy); always a real photograph, never a render or illustration; name the lens when it fits; never write a phrase that denies glow, sheen or airbrushing"),
    ("Environment", "where and when it happens, the space around the subject"),
    ("Lighting", "its character, direction, and shadow depth — concrete physical light sources, never flat even brightness unless the concept demands it"),
    ("Subject", "the person described concisely and vividly — age, race/ethnicity, hair colour, length, texture, style and how it interacts with the scene; genuine natural girl-next-door beauty with freshly varied bone structure, face shape, expression, and gaze tailored to the scene (never a canned catchlights block; when the head turns away, describe hair and head direction without forcing eyes/catchlights); in multi-person scenes distinguish each person cleanly"),
    ("Pose and action", "what the subject is doing, body positioning, and what each hand and the feet are doing"),
    ("Anatomy", "place the full verbatim body sentence early (right after 1 to 2 short sentences of photo, setting, and lighting, before pose, action, or any male partner): 'a curvy muscular {ETHNICITY} gym woman with a soft hourglass figure, wide hips, slim waist, large natural supple breasts with small pale areolae, thick muscular glutes thighs and calves with toned fullness not vascularity, natural pore-textured skin' — PLUS a second crisp clause alongside the pose for 'her large, heavy, full supple pendulous breasts hanging heavily with a soft jiggly gravity drape, pierced nipples with prominent thick-gauge barbell or hoop ring'; in multi-woman scenes give each woman her own verbatim body sentence and second breast/piercing clause individually"),
    ("Explicit detail", "visible genital detail when the scene is explicit"),
    ("Camera and composition", "shot distance, angle, framing, headroom, depth of field"),
    ("Skin, texture and surface realism", "pores, subsurface scattering, droplets, natural surface texture, plus whatever micro-detail the scene physically allows"),
    ("Color grade and mood", "the palette and the feeling of the image (the subject's own emotion belongs in Subject)"),
    ("Jewelry and accessories", "every worn item, or plainly unadorned"),
    ("Distinguishing features", "lasting marks that make the person specific, or none"),
]


# --------------------------------------------------------------------------
# Dedupe renderer (shared by every list-rendering fetcher)
# --------------------------------------------------------------------------

def _render_items(
    header: str,
    items: list[tuple[str, list[str]]],
    seen: set[str],
) -> FetcherResult:
    """Render (key, lines) items, skipping any key already in `seen`.

    Returns (text, new_count, new_keys). When items were skipped the header
    gains a note so the model knows the fetch was DEDUPED (not empty) and can
    decide whether a different query is worth trying.
    """
    new = [(k, ls) for (k, ls) in items if k not in seen]
    skipped = len(items) - len(new)
    if skipped:
        header = (
            f"{header} ({skipped} already sent earlier in this turn — the full content is ABOVE "
            f"in this conversation; read it there and do NOT re-request it)"
        )
    if skipped and not new:
        # FULLY DEDUPED: the model asked again for data it ALREADY has this turn. Say so plainly
        # so it does not loop (seen live 2026-09-26: a model re-requested the same model_get across
        # four rounds, reading the terse "omitted" note as "the app is withholding it").
        header = (
            f"{header}\n(0 new — you already received all {skipped} item(s) earlier in this "
            f"turn; their full content is ABOVE — read it there and continue. Do NOT request "
            f"them again.)"
        )
    # Cut at item boundaries when the result would be too large.
    budget = _BUDGET.get()
    lines = [header]
    used = len(header)
    shown: list[str] = []
    omitted: list[str] = []
    for key, ls in new:
        size = sum(len(x) + 1 for x in ls)
        if used + size > budget:
            if shown:
                omitted.append(key)
                continue
            ls = _cut_lines("\n".join(ls), budget - used).split("\n")
            ls.append("  (this item is too large to send whole; the rest was left out)")
            size = sum(len(x) + 1 for x in ls)
        lines.extend(ls)
        used += size
        shown.append(key)
    if omitted:
        names = ", ".join(omitted)
        # Every left-out name is always listed, so no model or item becomes invisible to the AI.
        lines.append(
            f"\nLEFT OUT because of the size limit: {len(omitted)} of {len(new)} item(s): {names}\n"
            "Ask for the ones you need by name (a narrower query, or the matching search or "
            "single-item lookup in the FETCHER CATALOG)."
        )
        logger.warning("[ContextFetch] size limit: sent %d item(s), left out %d (limit %d characters).", len(shown), len(omitted), budget)
    return "\n".join(lines), len(shown), shown


def _cut_lines(text: str, limit: int, keep_end: bool = False) -> str:
    """Cut text to about `limit` characters at a line boundary."""
    if len(text) <= limit:
        return text
    if keep_end:
        part = text[-limit:]
        return part[part.find("\n") + 1:]
    part = text[:limit]
    return part[:part.rfind("\n")] if "\n" in part else part


# --------------------------------------------------------------------------
# Markdown section indexer (guidelines + knowledge manual)
# --------------------------------------------------------------------------

# mtime-keyed cache: path -> (mtime, sections). Rebuilt only when the file changes.
_SECTION_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _split_sections(text: str) -> list[dict[str, Any]]:
    """Split markdown into sections keyed by heading lines (#, ##, ###)."""
    sections: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for ln in text.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)$", ln)
        if m:
            if cur is not None:
                sections.append(cur)
            cur = {"level": len(m.group(1)), "title": m.group(2).strip(), "lines": []}
        else:
            if cur is None:
                cur = {"level": 0, "title": "(preamble)", "lines": []}
            cur["lines"].append(ln)
    if cur is not None:
        sections.append(cur)
    return sections


def _index_file(path: Path) -> list[dict[str, Any]]:
    """Return the cached section index for a markdown file (mtime-refreshed)."""
    key = str(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    cached = _SECTION_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        text = path.read_text(encoding="utf-8")
    except Exception as exc:
        logger.warning("[ContextFetch] Could not read %s for indexing: %s", path, exc)
        return []
    sections = _split_sections(text)
    _SECTION_CACHE[key] = (mtime, sections)
    return sections


def _section_text(sec: dict[str, Any]) -> str:
    head = ("#" * sec["level"] + " " + sec["title"]).strip() if sec["level"] else sec["title"]
    body = "\n".join(sec["lines"]).strip("\n")
    return (head + "\n" + body).strip()


def _find_section(sections: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    """Find a section by case-insensitive substring of its title (or number)."""
    q = (name or "").strip().lower()
    if not q:
        return None
    # Exact title match first, then substring, then number-prefix.
    for sec in sections:
        if sec["title"].strip().lower() == q:
            return sec
    for sec in sections:
        if q in sec["title"].strip().lower():
            return sec
    m = re.match(r"^(\d+(?:\.\d+)?)", q)
    if m:
        num = m.group(1)
        for sec in sections:
            if re.match(rf"^{re.escape(num)}(?:\.|\s|$)", sec["title"].strip()):
                return sec
    return None


def _guidelines_path() -> Path:
    from backend.assistant import _guidelines_path as _gp
    return _gp()


def _knowledge_path() -> Path:
    from backend.assistant import _knowledge_path as _kp
    return _kp()


# --------------------------------------------------------------------------
# Model rendering helpers (shared by models_library / models_search / model_get)
# --------------------------------------------------------------------------

def _dead_flag(url: Any, filename: Any = None) -> str:
    """Warning flag for a KNOWN-BAD URL (verified dead OR in the persisted
    never-again stall-history store). The MODEL stays fully visible — only the
    URL is flagged (user mandate: a dead URL must never hide a model)."""
    u = str(url or "")
    if not u:
        return ""
    try:
        from backend.agent_loop import _KNOWN_DEAD_URLS
        if u in _KNOWN_DEAD_URLS:
            return " | ⚠ URL VERIFIED DEAD (HTTP 404) in a previous run — DO NOT use this URL; pick a DIFFERENT model with a working link"
    except Exception:
        pass
    # PERSISTED never-again store (user mandate 2026-09-25): survives app
    # restarts, so a URL the app already verified dead (or that stalled) is
    # flagged in EVERY session, not just the one that verified it.
    try:
        if filename:
            from backend.stall_history import get_stalled_urls
            if u in get_stalled_urls(str(filename)):
                return " | ⚠ URL in the NEVER-AGAIN list (verified dead, or stalled on 2 different trusted GPUs) — DO NOT use this URL; pick a DIFFERENT model with a working link"
    except Exception:
        pass
    return ""


def _max_res(m: dict[str, Any]) -> str:
    mr = m.get("max_resolution")
    if isinstance(mr, (list, tuple)) and len(mr) == 2:
        return f"{mr[0]}x{mr[1]} (16:9 max)"
    return "2048x1152 (16:9 max)"


def _knowledge_lines(m: dict[str, Any]) -> list[str]:
    from backend.memory_edit import render_model_knowledge_line
    return render_model_knowledge_line(m).split("\n")


def _render_model(kind: str, m: dict[str, Any]) -> list[str]:
    """Render one building-block model with its loader hint + knowledge lines."""
    fn = m.get("filename")
    url = m.get("url") or "MISSING"
    _flag = _dead_flag(m.get("url"), fn)
    # MINIMAX H3 PRUNED CHECKPOINT (fix 2026-11-23, seen live): a minimax-named
    # checkpoint carries NO clip/vae inside despite its checkpoint type — the
    # general "checkpoint supplies MODEL+CLIP+VAE itself" line is FALSE for it,
    # and the agent queued only checkpoint + LoRA and the job failed at build.
    # Render the loud companion requirement wherever the record surfaces
    # (models_search, models_library, model_get), mirroring the Krea-2 flags.
    _mm_pruned = (
        (kind == "checkpoint" or kind == "checkpoints")
        and fn and "minimax" in str(fn).lower()
    )
    if kind == "checkpoint":
        if _mm_pruned:
            head = (f"checkpoint: {fn} | url: {url}{_flag} | max_resolution: {_max_res(m)} | "
                    "PRUNED MINIMAX H3 CHECKPOINT — carries NO clip/vae inside, so it CANNOT "
                    "generate alone (ComfyUI crashes with 'NoneType' object has no attribute "
                    "'tokenize'). MUST queue a MiniMax H3 text encoder, the VIDEO VAE "
                    "minimax_h3_video_vae_fp16.safetensors, AND the AUDIO VAE "
                    "minimax_h3_audio_vae_fp32.safetensors alongside it (H3 makes video+audio "
                    "together). Prefer the smaller, faster-boot encoder "
                    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors (NVFP4 AWQ, no Blackwell needed); "
                    "the larger qwen3vl_32b_minimax_h3_int8_convrot.safetensors is the "
                    "higher-quality alternative. models_search 'minimax h3' finds them.")
        else:
            head = f"checkpoint: {fn} | url: {url}{_flag} | max_resolution: {_max_res(m)} | loader: CheckpointLoaderSimple (supplies MODEL+CLIP+VAE itself)"
    elif kind == "diffusion model":
        head = f"diffusion model: {fn} | url: {url}{_flag} | max_resolution: {_max_res(m)} | loader: UNETLoader (MODEL only — REQUIRES a text_encoder + vae queued too)"
    elif kind == "text encoder":
        head = f"text encoder: {fn} | url: {url}{_flag} | loader: CLIPLoader (CLIP only)"
    elif kind == "lora":
        head = f"lora: {fn} | url: {url}{_flag} | strength: {m.get('strength') or 'default'} | loader: LoraLoader (applies to MODEL+CLIP)"
    elif kind == "vae":
        if fn == "Qwen_Image-VAE.safetensors":
            _flag += " | VIDEO-FORMAT VAE (5-D conv weights) - DO NOT USE for a Krea-2 image generation (ComfyUI's image decoder crashes with a size mismatch); use the image VAE qwen_image_vae.safetensors instead"
        head = f"vae: {fn} | url: {url}{_flag} | loader: VAELoader (VAE only)"
    else:
        if _mm_pruned:
            head = (f"{kind}: {fn} | url: {url}{_flag} | PRUNED MINIMAX H3 CHECKPOINT — carries "
                    "NO clip/vae inside; MUST queue a MiniMax H3 text encoder, the VIDEO VAE "
                    "minimax_h3_video_vae_fp16.safetensors, AND the AUDIO VAE "
                    "minimax_h3_audio_vae_fp32.safetensors alongside it (H3 makes video+audio "
                    "together). Prefer the smaller, faster-boot encoder "
                    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors (NVFP4 AWQ, no Blackwell needed); "
                    "the larger qwen3vl_32b_minimax_h3_int8_convrot.safetensors is the "
                    "higher-quality alternative. models_search 'minimax h3' finds them.")
        else:
            head = f"{kind}: {fn} | url: {url}{_dead_flag(m.get('url'), fn)}"
    return [head, *_knowledge_lines(m)]


def _iter_models(bb: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for kind, key in (("checkpoint", "checkpoints"), ("diffusion model", "diffusion_models"),
                      ("text encoder", "text_encoders"), ("lora", "loras"), ("vae", "vaes")):
        for m in bb.get(key) or []:
            if isinstance(m, dict):
                out.append((kind, m))
    return out


def _model_search_blob(kind: str, m: dict[str, Any]) -> str:
    parts = [kind, str(m.get("filename") or "")]
    try:
        parts.append("\n".join(_knowledge_lines(m)))
    except Exception:
        pass
    return " ".join(parts).lower()


# --------------------------------------------------------------------------
# Fetchers
# --------------------------------------------------------------------------

async def _f_pod_state(query: str, seen: set[str]) -> FetcherResult:
    from backend.assistant import build_debug_state, get_last_generation_error
    snap = build_debug_state(None)
    pod = snap["pod"]
    lines = [
        f"- Pod status: {pod['status']} (ComfyUI ready: {'yes' if snap['comfy_ready'] else 'not yet'})",
        f"- Pod GPU (launched): {pod['gpu_label'] or 'no pod launched yet'}",
        f"- Current cost rate: ${pod['cost_per_hr']}/hr; estimated session spend: ${pod['estimated_cost']}",
        f"- Pod runtime: {pod['runtime_minutes']} min; idle for: {pod['idle_minutes']} min",
        f"- ComfyUI URL: {pod['comfy_url'] or 'not available yet'}",
    ]
    if pod.get("error"):
        lines.append(f"- Last error: {pod['error']}")
    gen_err = get_last_generation_error()
    if gen_err:
        lines.append(f"- LAST GENERATION ERROR (diagnose this): {gen_err}")
    return "\n".join(lines), len(lines), []


async def _f_gpu_catalog(query: str, seen: set[str]) -> FetcherResult:
    from backend.runpod_manager import runpod_manager
    gpus = await runpod_manager.list_gpu_types()
    q = (query or "").strip().lower()
    if q:
        gpus = [g for g in gpus if q in str(g.get("label") or "").lower()]
    if not gpus:
        return f"(no GPUs matched '{query}' — 0 of 0)", 0, []
    gpus = sorted(gpus, key=lambda x: x.get("cost_per_hr") or 0)
    items = [(str(g.get("label") or ""), [f"    {g.get('label')} — ${g.get('cost_per_hr')}/hr"]) for g in gpus]
    return _render_items(
        f"{len(gpus)} GPU type(s) (informational only — you have NO GPU control; never emit set_gpu):",
        items, seen)


async def _f_gpu_preferences(query: str, seen: set[str]) -> FetcherResult:
    from backend.gpu_preferences import blacklisted_pairs
    blacks = sorted(blacklisted_pairs())
    lines = [
        f"- Blacklisted GPU+cloud pairs (USER-OWNED, context only): {blacks or 'none'}",
        "- The app's auto-pick ranks GPUs by their measured boot reliability (proven first, untested cheapest-first, poor last) and never attempts blacklisted pairs. You have NO control over the blacklist and no action can change it.",
    ]
    return "\n".join(lines), len(blacks), []


async def _f_models_library(query: str, seen: set[str]) -> FetcherResult:
    import random
    from backend.recipe_library import catalog_for_assistant
    cat = catalog_for_assistant()
    bb = cat.get("building_blocks") or {}
    models = [(k, m) for (k, m) in _iter_models(bb)]
    random.shuffle(models)
    items = [(str(m.get("filename") or ""), _render_model(kind, m)) for kind, m in models]
    text, count, keys = _render_items(
        f"FULL MODEL LIBRARY — {len(models)} model(s), order is RANDOM (anti-bias). "
        "MANDATORY READING RULE: read EVERY entry before selecting; position means nothing.\n"
        "ONLY the models listed here have usable URLs — never invent a URL or filename.",
        items, seen)
    settings = bb.get("settings") or {}
    extra = [f"    setting {key}: {v.get('value')}" for key, vals in settings.items() for v in vals]
    if extra:
        text = text + "\n" + "\n".join(extra)
    return text, count, keys


async def _f_models_search(query: str, seen: set[str]) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant
    q = (query or "").strip().lower()
    cat = catalog_for_assistant()
    bb = cat.get("building_blocks") or {}
    models = [(k, m) for (k, m) in _iter_models(bb)]
    total = len(models)
    if not q:
        return (f"(models_search needs a query — {total} model(s) exist; use models_library for the full list)", 0, [])
    terms = [t for t in re.split(r"[^a-z0-9]+", q) if len(t) >= 3]
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for kind, m in models:
        blob = _model_search_blob(kind, m)
        score = sum(blob.count(t) for t in terms)
        if score > 0:
            scored.append((score, kind, m))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:25]
    if not top:
        return (f"(no models matched '{query}' — 0 of {total} total models. Try different words, or fetch models_library for the full list.)", 0, [])
    items = [(str(m.get("filename") or ""), _render_model(kind, m)) for _s, kind, m in top]
    text, count, keys = _render_items(
        f"models_search '{query}': {len(top)} of {total} total model(s) matched "
        "(ranked by relevance — read every entry).\n"
        "ONLY the models listed here have usable URLs — never invent a URL or filename.",
        items, seen)
    if len(scored) > len(top):
        text += f"\n    ({len(scored) - len(top)} more weaker match(es) not shown — refine the query or fetch models_library for the full list.)"
    return text, count, keys


async def _f_model_get(query: str, seen: set[str]) -> FetcherResult:
    from backend.recipe_library import get_model_entry
    fn = (query or "").strip()
    if not fn:
        return "(model_get needs a filename)", 0, []
    entry = get_model_entry(fn)
    if not entry:
        return (f"(no model named '{fn}' in the library — 0 of 1. Check the filename, or fetch models_search / models_library.)", 0, [])
    kind = str(entry.get("type") or "model")
    return _render_items(f"model {fn}:", [(fn, _render_model(kind, entry))], seen)


async def _f_settings_library(query: str, seen: set[str]) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant
    bb = (catalog_for_assistant().get("building_blocks") or {})
    settings = bb.get("settings") or {}
    q = (query or "").strip().lower()
    items: list[tuple[str, list[str]]] = []
    for key, vals in settings.items():
        if q and q not in key.lower():
            continue
        for v in vals:
            val = str(v.get("value"))
            items.append((f"{key}={val}", [f"    setting {key}: {val}"]))
    if not items:
        return (f"(no settings matched '{query}' — 0 of {sum(len(v) for v in settings.values())} total)", 0, [])
    return _render_items("SETTINGS building blocks:", items, seen)


def _is_nonempty_guideline_section(sec: dict) -> bool:
    if sec.get("level", 0) <= 0:
        return False
    body_lines = [
        line.strip()
        for line in _section_text(sec).splitlines()
        if not line.lstrip().startswith("#") and line.strip()
    ]
    return bool(body_lines) and body_lines != ["(none learned yet)"]


async def _f_guidelines_toc(query: str, seen: set[str]) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    if not secs:
        return "(guidelines file not found or empty)", 0, []
    items = [
        (s["title"], [f"  {'  ' * (s['level'] - 1)}{s['title']}"])
        for s in secs
        if _is_nonempty_guideline_section(s)
    ]
    return _render_items("GUIDELINES — table of contents (fetch a section with guidelines_section):", items, seen)


async def _f_guidelines_section(query: str, seen: set[str]) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    sec = _find_section(secs, query)
    if not sec:
        titles = "; ".join(s["title"] for s in secs if _is_nonempty_guideline_section(s))
        return (f"(no guidelines section matched '{query}' — 0 of {len(secs)}. Available: {titles})", 0, [])
    return _render_items(f"guidelines section '{sec['title']}':", [(sec["title"], [_section_text(sec)])], seen)


async def _f_nano_banana_guidelines(query: str, seen: set[str]) -> FetcherResult:
    from backend.assistant import _nano_banana_guidelines_path
    path = _nano_banana_guidelines_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = "(nano_banana_guidelines.md not found)"
    return _render_items("NANO BANANA GUIDELINES (full file):", [("nano_banana_guidelines.md", [text])], seen)


async def _f_prompt_template(query: str, seen: set[str]) -> FetcherResult:
    """The image prompt template — its OWN live file (read-before-edit).

    The template is ALWAYS sent to the model in the system prompt (the RIGID
    PROMPT SKELETON block), so this fetch exists so the model can read the EXACT
    current text before proposing an approval-gated edit (target prompt_template).
    """
    from backend.prompt_template import load_text as _load_prompt_template

    text = _load_prompt_template().strip()
    if not text:
        return ("(the prompt-template file is empty or missing — 0)", 0, [])
    return _render_items(
        "prompt_template — the image prompt template (its own live file; the app always sends it in the system prompt):",
        [("prompt_template", [text])],
        seen,
    )


async def _f_guidelines_essential(query: str, seen: set[str]) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    items: list[tuple[str, list[str]]] = []
    for s in secs:
        hits = [ln for ln in s["lines"] if "[ESSENTIAL]" in ln]
        if hits:
            items.append((f"essential::{s['title']}", [f"  ## {s['title']}"] + [f"  {h.strip()}" for h in hits]))
    if not items:
        return ("(no [ESSENTIAL] lines found in the guidelines file — 0)", 0, [])
    return _render_items("[ESSENTIAL] guidelines (apply to EVERY image):", items, seen)


async def _f_guidelines_occasional(query: str, seen: set[str]) -> FetcherResult:
    """EVERY [OCCASIONAL] preference in the guidelines file, grouped by section.

    A user preference can live in ANY section — the jewelry line sits in
    "Subject & anatomy priorities", which the seasoning round never re-read, so
    it stayed invisible at seasoning time. Returning them ALL in one fetch means
    no preference is missed, whichever section holds it.
    """
    secs = _index_file(_guidelines_path())
    items: list[tuple[str, list[str]]] = []
    for s in secs:
        hits = [ln for ln in s["lines"] if "[OCCASIONAL]" in ln]
        if hits:
            items.append((f"occasional::{s['title']}", [f"  ## {s['title']}"] + [f"  {h.strip()}" for h in hits]))
    if not items:
        return ("(no [OCCASIONAL] lines found in the guidelines file — 0)", 0, [])
    return _render_items("[OCCASIONAL] preferences (draw the ones that fit the image; skip the rest):", items, seen)


async def _f_open_questions(query: str, seen: set[str]) -> FetcherResult:
    """The experiment queue in ONE fetch (user decision 2026-10-01).

    Open questions now live in their OWN file (open_questions.json), NOT inside
    the guidelines. This fetcher reads that file. It is fetched ONLY when
    designing an experiment — a normal generation never sees the unconfirmed
    hypotheses (they are not in any guidelines section).
    """
    from backend.open_questions import load as _load_open_questions

    data = _load_open_questions()
    sections = data.get("sections") or {}
    items: list[tuple[str, list[str]]] = []
    for title, qs in sections.items():
        if not isinstance(qs, list) or not qs:
            continue
        lines = [f"  ## {title}"]
        for q in qs:
            if not isinstance(q, dict):
                continue
            kind = str(q.get("kind") or "").strip()
            text = str(q.get("text") or "").strip()
            if not text:
                continue
            tag = f"[{kind}] " if kind else ""
            lines.append(f"  - {tag}{text}")
        items.append((f"openq::{title}", lines))
    if not items:
        return ("(no open questions recorded — 0)", 0, [])
    return _render_items(
        "OPEN QUESTIONS — the experiment queue (unconfirmed hypotheses; fetch this ONLY to design an experiment). "
        "REMINDER: follow RECORDING RESULTS in your rules. Unfinished experiments keep their progress here. "
        "When an experiment closes, remove (op \"remove\") each question it answered and replace (op \"replace\") "
        "any whose premise it changed. Copy each question's `text` from THIS fetch, never from an earlier turn's "
        "copy; a stale `text` fails with 'that open question was not found':",
        items, seen,
    )


async def _f_knowledge_toc(query: str, seen: set[str]) -> FetcherResult:
    secs = _index_file(_knowledge_path())
    if not secs:
        return "(knowledge manual not found or empty)", 0, []
    items = [(s["title"], [f"  {'  ' * (s['level'] - 1)}{s['title']}"]) for s in secs if s["level"] > 0]
    return _render_items("REFERENCE MANUAL — table of contents (fetch a section with knowledge_section):", items, seen)


async def _f_knowledge_section(query: str, seen: set[str]) -> FetcherResult:
    secs = _index_file(_knowledge_path())
    sec = _find_section(secs, query)
    if not sec:
        titles = "; ".join(s["title"] for s in secs if s["level"] > 0)
        return (f"(no manual section matched '{query}' — 0 of {len(secs)}. Available: {titles})", 0, [])
    return _render_items(f"manual section '{sec['title']}':", [(sec["title"], [_section_text(sec)])], seen)


async def _f_default_models(query: str, seen: set[str]) -> FetcherResult:
    from backend.default_models import text as _default_text
    return _default_text(), 1, []


async def _f_system_rules(query: str, seen: set[str]) -> FetcherResult:
    """The AI's own rules — two live files (read-before-edit, target system_rules).

    The files are large. With a phrase query this returns the matching paragraph(s)
    with the lines around them; with no query it lists every heading with its file.
    """
    from backend import tier0_rules

    q = (query or "").strip()
    if not q:
        rows = tier0_rules.headings()
        if not rows:
            return ("(the rules files could not be read — 0)", 0, [])
        items = [(f"{fn}:{h}", [f"  [{fn}] {h}"]) for fn, h in rows]
        return _render_items(
            "system_rules — the headings of your own rules (two live files). Fetch system_rules again with a phrase to read the exact text around it:",
            items, seen,
        )
    hits = tier0_rules.find_phrase(q)
    if not hits:
        return (f"(no passage in your rules files contains \"{q}\" — 0. Try a shorter or different phrase, or fetch system_rules with no query for the headings.)", 0, [])
    items = [(f"{fn}:{line}", [f"[{fn}, from line {line}]", text]) for fn, line, text in hits]
    return _render_items(
        f"system_rules — {len(hits)} passage(s) of your own rules containing \"{q}\" (copy `find` VERBATIM from this text):",
        items, seen,
    )


async def _f_start_pod(query: str, seen: set[str]) -> FetcherResult:
    """SIDE-EFFECTING fetcher (user request 2026-12-13): start the GPU pod now.

    The AI includes this in its FIRST fetch round of a normal image request when
    no pod is running or starting, so the pod boots while the AI designs. It
    launches the race with the user's default model stack through the same launch
    path as the agent's launch_pod step. The app never calls this on its own.
    """
    from backend.agent_loop import start_pod_early
    result = await start_pod_early(video=False)
    logger.info("[ContextFetch] start_pod (requested by the AI) -> %s", result[:160])
    return result, 1, []


async def _f_start_pod_video(query: str, seen: set[str]) -> FetcherResult:
    """SIDE-EFFECTING fetcher (user decision 2026-12-20, extended 2026-12-22): start the GPU pod now for a VIDEO request.

    The query is "<model_choice> [draft] [<seconds>s]" (any order): the model choice is one of minimax, wan22,
    wan22_i2v, wanh3 (the WanH3 Hybrid), wani2vh3 (the separate Pseudo-hybrid, a different model) (unknown or missing = the default video model); "draft" selects the draft canvas
    (MiniMax H3 only); "still" (WanH3 only) says the film opens from a still, so the pod boots the Wan I2V pair; a number followed by s (or "seconds") is the clip length, used to size the GPU (none = 5 s).
    The pod boots with the default image stack (for the opening still) PLUS that model choice's saved video set.
    Background start, same launch path as start_pod."""
    import re as _re
    from backend.agent_loop import start_pod_early
    q = (query or "").strip().lower()
    draft = bool(_re.search(r"\bdraft\b", q))
    seconds = 0.0
    _m = _re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)\b", q)
    if _m:
        try:
            seconds = float(_m.group(1))
        except ValueError:
            seconds = 0.0
    from_still = bool(_re.search(r"\bstill\b", q))
    rest = _re.sub(r"\bdraft\b", " ", q)
    rest = _re.sub(r"\bstill\b", " ", rest)
    rest = _re.sub(r"\d+(?:\.\d+)?\s*(?:s|sec|secs|second|seconds)\b", " ", rest).strip()
    choice = ""
    for tok in [rest] + rest.split():
        if tok:
            from backend.video_default_models import normalise_choice
            choice = normalise_choice(tok)
            if choice:
                break
    result = await start_pod_early(video=True, draft=draft, model_choice=choice, seconds=seconds, from_still=from_still)
    logger.info("[ContextFetch] start_pod_video (query '%s': model choice '%s', draft %s, %s s) (requested by the AI) -> %s",
                q, choice or "(default)", draft, seconds or "default", result[:160])
    return result, 1, []


async def _f_taste_profile(query: str, seen: set[str]) -> FetcherResult:
    from backend.visual_taste import render_profile_for_snapshot
    txt = render_profile_for_snapshot()
    if not txt:
        # NOT-LEARNED-YET (user decision 2026-11-30): this is EXPECTED, not an
        # error. It counts as ONE result so an empty taste profile can no longer
        # trigger the no-progress guard (which used to block the mandatory
        # pod_state/queue_state fetch and make a plan impossible to complete).
        key = "taste_profile:not-learned"
        if key in seen:
            return ("(no visual taste profile learned yet — already stated this turn; the user's taste lives in the guidelines [OCCASIONAL] lines)", 0, [])
        return ("(no visual taste profile learned yet — this is EXPECTED and is NOT an error. The user's taste lives in the guidelines [OCCASIONAL] lines; fetch guidelines_occasional. Continue normally.)", 1, [key])
    return txt, 1, []


async def _f_taste_calibration_log(query: str, seen: set[str]) -> FetcherResult:
    # CONSENT-GATED (unchanged semantics): the full calibration log is never fed
    # automatically. The AI must emit a request_visual_log action and the user
    # approves it. This fetcher only states the gate.
    return ("(the full calibration log is CONSENT-GATED — emit a request_visual_log action and the user will approve it; it is never fetched automatically)", 0, [])


async def _f_feedback_criteria(query: str, seen: set[str]) -> FetcherResult:
    from backend.model_tracking import get_feedback_criteria
    crit = get_feedback_criteria()
    items = [(
        str(c.get("key")),
        [f"  {c.get('key')}: {c.get('label')} — {c.get('description')}"
         + (" [VIDEO ONLY — a motion criterion; it does not apply to a still image]" if c.get("media") == "video" else "")],
    ) for c in crit]
    return _render_items("FEEDBACK CRITERIA (the per-criterion list the visual analysis predicts against):", items, seen)


async def _f_prompt_blueprint(query: str, seen: set[str]) -> FetcherResult:
    """The combined design blueprint: the PROMPT SKELETON categories AND the
    GRADING CRITERIA the user's feedback window uses.

    USER DECISION 2026-09-27: both are ALWAYS used to design a prompt, so they
    are delivered TOGETHER in ONE fetch, in two clearly separated sections
    (SKELETON section + GRADING CRITERIA section). The AI designs every prompt
    so the image can score well on the criteria that matter for the concept.
    """
    from backend.model_tracking import get_feedback_criteria
    lines = [
        "PROMPT SKELETON — the categories EVERY prompt must address (one full clause each):",
    ]
    for i, (name, desc) in enumerate(PROMPT_SKELETON_CATEGORIES, 1):
        lines.append(f"  {i}. {name} — {desc}")
    lines.append("")
    lines.append("GRADING CRITERIA — the per-criterion list the user's feedback window grades against:")
    try:
        crit = get_feedback_criteria()
    except Exception as exc:
        crit = []
        lines.append(f"  (criteria list unavailable: {exc})")
    for c in crit:
        _media = " [VIDEO ONLY — a motion criterion; it does not apply to a still image]" if c.get("media") == "video" else ""
        lines.append(f"  - \"{c.get('key')}\" ({c.get('label')}): {c.get('description')}{_media}")
    text = "\n".join(lines)
    return text, 2, []


async def _f_recipes_list(query: str, seen: set[str]) -> FetcherResult:
    """List the recipes with a MEANINGFUL one-line summary each (2026-09-30).

    The old version rendered only "id — name", and the auto-generated temp
    names carry no meaning — a model asked to summarize them degenerated into a
    repetition loop (seen live 2026-09-30 08:52). Each line now carries the
    model count, the first model's filename, and a snippet of the user's own
    note, so the model has real content to work with. Prompts/seeds are still
    never shown (a recipe is knowledge, never a template).
    """
    from backend.recipe_library import load_library
    recipes = load_library().get("recipes") or {}
    if not recipes:
        return ("(no recipes in the library — 0)", 0, [])
    items: list[tuple[str, list[str]]] = []
    for rid, rec in recipes.items():
        models = rec.get("models") or []
        first = ""
        for m in models:
            if isinstance(m, dict) and m.get("filename"):
                first = str(m.get("filename"))
                break
        note = str(rec.get("personal_notes") or "").strip().replace("\n", " ")
        line = f"  {rid} — {rec.get('name')} · {len(models)} model(s)"
        if first:
            line += f" · first: {first}"
        if note:
            line += f" · note: {note[:120]}{'…' if len(note) > 120 else ''}"
        items.append((str(rid), [line]))
    return _render_items(
        f"{len(recipes)} recipe(s) (summary — fetch recipe_get for one recipe's tool knowledge):",
        items, seen,
    )


def _recipe_knowledge_lines(rec: dict[str, Any]) -> list[str]:
    """Render a recipe as TOOL KNOWLEDGE ONLY (user mandate 2026-09-30).

    A recipe is a KNOWLEDGE SOURCE, never a template: the model stack with its
    strengths, the settings, and the user's own notes are shown; the prompt,
    negative prompt, seed and source image are WITHHELD so the AI can never
    copy a stored design — every design must be built fresh from the request.
    """
    lines: list[str] = [
        "  (prompt / negative prompt / seed are WITHHELD — a recipe is knowledge, never a template; build the design fresh)",
    ]
    for m in rec.get("models") or []:
        strength = m.get("strength")
        s = f" strength={strength}" if strength is not None else ""
        lines.append(f"  model: {m.get('filename')} ({m.get('type')}){s}")
    for k, v in (rec.get("settings") or {}).items():
        if k == "seed":
            continue
        lines.append(f"  setting {k}: {v}")
    if rec.get("notes"):
        lines.append(f"  notes: {rec.get('notes')}")
    return lines


async def _f_recipe_get(query: str, seen: set[str]) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant, get_recipe_full
    q = (query or "").strip()
    if not q:
        return "(recipe_get needs a recipe id or name)", 0, []
    rec = get_recipe_full(q)
    if not rec:
        for r in catalog_for_assistant().get("recipes") or []:
            if q.lower() in str(r.get("name") or "").lower():
                rec = get_recipe_full(str(r.get("id")))
                break
    if not rec:
        return (f"(no recipe matched '{query}' — 0. Fetch recipes_list to see the ids/names.)", 0, [])
    lines = _recipe_knowledge_lines(rec)
    return _render_items(f"recipe {rec.get('id')} — {rec.get('name')}:", [(str(rec.get("id")), lines)], seen)


async def _f_recipes_search(query: str, seen: set[str]) -> FetcherResult:
    """Fuzzy search of recipe NAMES, rendered as tool knowledge only.

    Used for physique / body-type design work: the AI learns which model stacks
    and strengths the user's saved recipes use, WITHOUT ever seeing a stored
    prompt or seed (knowledge, never a template — user mandate 2026-09-30).
    """
    from backend.recipe_library import load_library, get_recipe_full
    q = (query or "").strip().lower()
    if not q:
        return ("(recipes_search needs a query — a recipe name fragment, or a physique or body-type word)", 0, [])
    # Match the query against the recipe NAME, its ID, and its personal_notes
    # (the user's own stated model purposes live there — e.g. a physique word).
    matches: list[str] = []
    for rid, rec in (load_library().get("recipes") or {}).items():
        hay = " ".join([
            str(rec.get("name") or ""), str(rid), str(rec.get("personal_notes") or ""),
        ]).lower()
        if q in hay:
            matches.append(str(rid))
    if not matches:
        return (f"(no recipe matched '{query}' — 0. Fetch recipes_list to see the names.)", 0, [])
    items: list[tuple[str, list[str]]] = []
    for rid in matches[:12]:
        rec = get_recipe_full(rid)
        if not rec:
            continue
        items.append((str(rec.get("id")), _recipe_knowledge_lines(rec)))
    return _render_items(f"{len(items)} recipe(s) matching '{query}' (tool knowledge only):", items, seen)


_STYLE_CLAUSE_RE = re.compile(
    r"\b(?:lens|mm|camera|photograph|photo|lighting|lit|light|shadow|window|flash|"
    r"softbox|overcast|grain|film|pores?|skin|subsurface|matte|texture|realism|"
    r"depth of field|exposure|highlights?)\b",
    re.IGNORECASE,
)
_SUBJECT_CLAUSE_RE = re.compile(
    r"\b(?:hair|woman|man|body|nude|naked|thigh|thighs|hip|hips|breast|breasts|"
    r"areola|areolas|pose|posing|standing|sitting|lying|kneeling|bedroom|room|"
    r"street|beach|background|wearing|dress|scene)\b",
    re.IGNORECASE,
)


def _style_clauses_from_prompt(prompt: str) -> list[str]:
    """Return ONLY the lighting / camera / surface-realism clauses of a prompt.

    A favorite's DESIGN (subject, scene, pose) must never reach the AI, but its
    STYLE wording is craft knowledge: how the light, lens and skin are described.
    Split the positive prompt into clauses and keep the ones that name a style
    element and name no subject or scene element.
    """
    clauses: list[str] = []
    for raw in re.split(r"[,;]\s*", prompt or ""):
        clause = " ".join(raw.split()).strip()
        if not clause or len(clause) < 6 or len(clause) > 240:
            continue
        if not _STYLE_CLAUSE_RE.search(clause):
            continue
        if _SUBJECT_CLAUSE_RE.search(clause):
            continue
        if clause not in clauses:
            clauses.append(clause)
    return clauses[:8]


async def _f_favorites_recipes(query: str, seen: set[str]) -> FetcherResult:
    """The user's FAVORITED images as TOOL KNOWLEDGE ONLY (user mandate 2026-09-30).

    With no query: a compact summary of what recurs. With a query (a number of
    newest favorites, or part of a file name, date or model name): the details of
    just those.

    Reads gallery_favorites.json, locates each favorited PNG under the outputs
    folder, and renders the embedded generation metadata as a model / strength /
    settings view. Prompts and negative prompts are WITHHELD — the favorites'
    DESIGNS must never reach the AI (that is the anti-bias guarantee); only the
    STYLE wording (lighting, camera/lens, surface realism) and the tool knowledge
    (which models, what strengths, what settings recur) are shown, so the AI can
    distill a craft floor without copying any design.
    """
    from backend.config import OUTPUT_DIR
    from backend.data_paths import data_dir
    from backend.gallery_favorites import load as load_favorites
    from backend.image_metadata import extract_generation_info, summarize_graph
    names = load_favorites()
    if not names:
        return ("(no favorited images yet — 0. The user stars images in the gallery.)", 0, [])
    # Search BOTH the configured outputs dir and the ONE data store's outputs
    # (source mode: OUTPUT_DIR is the project root while the exe's images live
    # under dist/outputs — searching both keeps the fetcher correct in either).
    roots = [OUTPUT_DIR, data_dir() / "outputs"]
    items: list[tuple[str, list[str]]] = []
    missing: list[str] = []
    lora_counts: dict[str, int] = {}
    strength_samples: dict[str, list[float]] = {}
    base_counts: dict[str, int] = {}
    other_counts: dict[str, int] = {}
    settings_counts: dict[str, int] = {}
    style_counts: dict[str, int] = {}
    for name in names:
        matches: list[Path] = []
        for root in roots:
            try:
                matches = [f for f in root.rglob(name) if f.is_file()]
            except Exception:
                matches = []
            if matches:
                break
        if not matches:
            missing.append(name)
            continue
        f = matches[0]
        info = extract_generation_info(f)
        summary = summarize_graph(info["graph"]) if info else {}
        lines = [f"  date: {f.parent.name}"]
        if summary.get("checkpoint"):
            base = str(summary.get("checkpoint"))
            base_counts[base] = base_counts.get(base, 0) + 1
            lines.append(f"  base: {summary.get('checkpoint')}")
        for m in summary.get("models") or []:
            if m.get("type") in ("text encoder", "vae"):
                lines.append(f"  {m.get('type')}: {m.get('name')}")
                other = f"{m.get('type')}: {m.get('name')}"
                other_counts[other] = other_counts.get(other, 0) + 1
        for l in summary.get("loras") or []:
            st = l.get("strength")
            lines.append(f"  lora: {l.get('name')} strength={st}")
            nm = str(l.get("name"))
            lora_counts[nm] = lora_counts.get(nm, 0) + 1
            try:
                strength_samples.setdefault(nm, []).append(float(st))
            except (TypeError, ValueError):
                pass
        settings = (
            f"steps={summary.get('steps')} cfg={summary.get('cfg')} "
            f"sampler={summary.get('sampler')} scheduler={summary.get('scheduler')} "
            f"resolution={summary.get('resolution')}"
        )
        settings_counts[settings] = settings_counts.get(settings, 0) + 1
        lines.append(f"  settings: {settings}")
        style = _style_clauses_from_prompt(str(summary.get("positive") or ""))
        if style:
            lines.append("  style wording from this favorite (lighting / camera / surface realism only):")
            for clause in style:
                style_counts[clause] = style_counts.get(clause, 0) + 1
                lines.append(f"    {clause}")
        lines.append("  (subject, scene and seed WITHHELD — only the style wording above is shared; the design is never copied)")
        items.append((name, lines))
    def _top(counts: dict[str, int], limit: int) -> list[str]:
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        out = [f"  {key}: in {c} favorite(s)" for key, c in ranked[:limit]]
        if len(ranked) > limit:
            out.append(f"  ({len(ranked) - limit} rarer one(s) left out)")
        return out

    # Newest first (the day folder is part of each item's first line).
    items.sort(key=lambda it: it[1][0], reverse=True)
    wanted = query.strip().lower()
    if wanted:
        if wanted.isdigit():
            picked = items[:int(wanted)]
        else:
            picked = [(n, ls) for n, ls in items if wanted in n.lower() or wanted in "\n".join(ls).lower()]
        header = f"{len(picked)} of {len(items)} favorited image(s) matching '{query}' - TOOL KNOWLEDGE ONLY (designs withheld):"
        return _render_items(header, picked, seen)
    out = [f"{len(items)} favorited image(s) - SUMMARY, TOOL KNOWLEDGE ONLY (designs withheld)."]
    for title, counts, limit in (
        ("BASE MODELS", base_counts, 15),
        ("TEXT ENCODERS AND VAE", other_counts, 10),
    ):
        if counts:
            out += ["", f"{title}:"] + _top(counts, limit)
    if lora_counts:
        out += ["", "LORAS (tool knowledge - which models the user's liked images share):"]
        ranked = sorted(lora_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        for nm, c in ranked[:40]:
            vals = strength_samples.get(nm) or []
            rng = f" strengths seen: {min(vals):g} to {max(vals):g}" if vals else ""
            out.append(f"  {nm}: in {c} favorite(s){rng}")
        if len(ranked) > 40:
            out.append(f"  ({len(ranked) - 40} rarer one(s) left out)")
    if settings_counts:
        out += ["", "SETTINGS:"] + _top(settings_counts, 12)
    if style_counts:
        out += ["", "STYLE WORDING (lighting / camera / surface realism only):"] + _top(style_counts, 30)
    out += ["", "NEWEST FAVORITES: " + ", ".join(n for n, _ in items[:15])]
    out.append(
        "For the details of chosen favorites, fetch favorites_recipes again with a query: a number "
        "(that many newest ones), or part of a file name, date or model name."
    )
    if missing:
        out.append(f"({len(missing)} favorited file(s) not found on disk)")
    text = "\n".join(out)
    return text, len(items), []


async def _f_queue_state(query: str, seen: set[str]) -> FetcherResult:
    from backend.generation_queue import generation_queue
    jobs = generation_queue.list_jobs()
    waiting = [j for j in jobs if j.get("status") in ("pending", "preparing", "generating")]
    lines = [f"GENERATION QUEUE: {len(jobs)} job(s) total, {len(waiting)} waiting/running."]
    for j in jobs[-8:]:
        jp = str((j.get("params") or {}).get("prompt") or "").strip().replace("\n", " ")
        lines.append(
            f"    job {j.get('job_id')} [{j.get('status')}] source={j.get('source')} "
            f"models={len(j.get('models') or [])} prompt={jp[:120]}{'…' if len(jp) > 120 else ''}"
        )
    return "\n".join(lines), len(jobs), []


async def _f_training_pods(query: str, seen: set[str]) -> FetcherResult:
    """READ-ONLY view: the LoRA training pods (running + recently finished).

    The AI can SEE every training run and report its state, GPU, cost, progress
    and last log line, and it can START one with the train_lora action (the
    LoRA-creation conversation IS the consent). It can never CANCEL or otherwise
    control a running training — only the user can. The pod id and any secret
    are NEVER included.
    """
    import time as _time
    from backend.lora_training import get_runs
    runs = get_runs()
    if not runs:
        return "TRAINING PODS: none — no LoRA training has been started this session.", 0, []
    lines = [f"TRAINING PODS: {len(runs)} run(s). You can SEE these and report on them; you can START a training with the train_lora action (the LoRA-creation conversation is the consent), but you can NEVER cancel or control a running training — only the user can."]
    for r in runs[:12]:
        started = r.get("started_ts") or 0.0
        ended = r.get("finished_ts") or (_time.time() if started else 0.0)
        elapsed = ""
        if started:
            mins = max(0, int((ended - started) / 60))
            elapsed = f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins}m"
        cost = ""
        price = float(r.get("cost_per_hr") or 0.0)
        if started and price > 0:
            cost = f"≈ ${((ended - started) / 3600.0) * price:.2f} spent"
        bits = [
            f"state={r.get('status')}",
            f"name='{r.get('name')}'",
            f"gpu={r.get('gpu_label') or 'picking…'}",
        ]
        if elapsed:
            bits.append(f"elapsed={elapsed}")
        if cost:
            bits.append(cost)
        if r.get("progress"):
            bits.append(f"progress={r.get('progress')}")
        bits.append(f"steps={r.get('steps')}")
        bits.append(f"photos={r.get('photo_count')}")
        lines.append(f"    run {r.get('run_id')}: " + " · ".join(bits))
        last = str(r.get("last_progress_line") or "").strip()
        if last:
            lines.append(f"      last log line: {last[:160]}")
        if r.get("status") == "failed" and r.get("error"):
            lines.append(f"      FAILED: {str(r['error'])[:200]}")
        if r.get("status") == "done" and r.get("lora_filename"):
            lines.append(f"      finished LoRA: {r['lora_filename']}")
    return "\n".join(lines), len(runs), []


async def _f_logs_tail(query: str, seen: set[str]) -> FetcherResult:
    from backend.assistant import get_recent_logs, _filter_ai_behavior_logs
    try:
        n = int(str(query).strip()) if str(query).strip() else 50
    except ValueError:
        n = 50
    n = max(1, min(n, 200))
    recent = _filter_ai_behavior_logs(get_recent_logs(n))
    if not recent:
        return ("(no recent app log lines — 0)", 0, [])
    lines = [f"Recent app activity log ({len(recent)} lines, oldest first):"]
    lines.extend(f"    {ln}" for ln in recent)
    return "\n".join(lines), len(recent), []


async def _f_thinking_history(query: str, seen: set[str]) -> FetcherResult:
    """The AI's OWN reasoning blocks for the ACTIVE session (opt-in).

    User mandate 2026-10-02 (Mods_to_make.md line 25): the AI may fetch these
    when it decides it needs to recall how it reasoned earlier in THIS
    conversation. They are NEVER fed back automatically (that caused a
    self-reinforcing refusal loop); the fetch is strictly opt-in. The query is
    an optional count of the most recent blocks (0/empty = all).
    """
    from backend.assistant import get_thinking_history
    try:
        n = int(str(query).strip()) if str(query).strip() else 0
    except ValueError:
        n = 0
    blocks = get_thinking_history(n)
    if not blocks:
        return ("(no thinking blocks recorded yet this session — 0)", 0, [])
    lines = [f"Your own thinking blocks this session ({len(blocks)} block(s), oldest first):"]
    for b in blocks:
        lines.append(f"  --- turn {b.get('turn')} ({b.get('ts')}) ---")
        lines.append(f"  {b.get('reasoning')}")
        if b.get("reply_excerpt"):
            lines.append(f"  [reply excerpt] {b.get('reply_excerpt')}")
    return "\n".join(lines), len(blocks), []


async def _f_pod_logs(query: str, seen: set[str]) -> FetcherResult:
    from backend.pod_logs_archive import _archive_root
    root = _archive_root()
    if not root.exists():
        return ("(no pod logs archived yet — 0)", 0, [])
    pods = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
    q = (query or "").strip()
    if q:
        pods = [d for d in pods if q in d.name]
    if not pods:
        return (f"(no archived pod matched '{query}' — 0. Available: {', '.join(d.name for d in sorted(root.iterdir()) if d.is_dir()) or 'none'})", 0, [])
    pod = pods[0]
    sessions = sorted([d for d in pod.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
    if not sessions:
        return (f"(pod {pod.name} has no archived sessions — 0)", 0, [])
    sess = sessions[0]
    lines = [f"Pod {pod.name} — newest session {sess.name}:"]
    count = 0
    for f in sorted(sess.glob("*.log")):
        try:
            tail = f.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
        except Exception as exc:
            lines.append(f"  ({f.name} unreadable: {exc})")
            continue
        lines.append(f"  --- {f.name} (last {len(tail)} lines) ---")
        lines.extend(f"    {ln}" for ln in tail)
        count += 1
    if count == 0:
        return (f"(pod {pod.name} session {sess.name} has no .log files — 0)", 0, [])
    return _render_items(f"Pod {pod.name} — newest session {sess.name}:", [(pod.name, lines)], seen)


async def _f_image_metadata(query: str, seen: set[str]) -> FetcherResult:
    from backend.config import OUTPUT_DIR
    from backend.image_metadata import (
        extract_generation_info, summarize_graph, read_intent_metadata, read_experiment_metadata,
    )
    fn = (query or "").strip()
    if not fn:
        return "(image_metadata needs a filename)", 0, []
    # IMAGE-ID RESOLUTION (2026-09-27): the AI often passes a 4-char experiment
    # IMAGE ID (e.g. JYBE) instead of the filename, which returned 0 results
    # (seen live in the exp-skislope-1 analysis turn). Resolve an ID to its
    # filename so the fetch works whether the AI passes an ID or a filename.
    if len(fn) == 4 and fn.isalnum():
        try:
            from backend.experiments import find_image
            hit = find_image(fn)
            if hit and hit.get("image"):
                resolved = str(hit["image"].get("filename") or "")
                if resolved:
                    logger.info("[ContextFetch] image_metadata: resolved image ID '%s' -> '%s'.", fn, resolved)
                    fn = resolved
        except Exception:
            pass
    try:
        matches = [f for f in OUTPUT_DIR.rglob(fn) if f.is_file()]
    except Exception as exc:
        return (f"(could not scan outputs: {exc})", 0, [])
    if matches:
        f = matches[0]
    else:
        # REFERENCE STORES (user decision 2026-11-26): a picture the user attaches
        # in chat is saved as a REFERENCE (dist/reference_images or
        # dist/saved_references), NOT an output. The save copies the RAW BYTES, so
        # a picture that came from a previous generation KEEPS its embedded
        # generation metadata — we only have to look in the right folder. Without
        # this, image_metadata answered "(no output image named …)" for every
        # attached picture, even a gallery image (seen live 2026-11-26).
        try:
            from backend.reference_images import resolve_reference_path
            f = resolve_reference_path(fn)
        except Exception:
            f = None
        if not f:
            return (f"(no output or reference image named '{fn}' — 0)", 0, [])
    info = extract_generation_info(f)
    summary = summarize_graph(info["graph"]) if info else {}
    intent = read_intent_metadata(f)
    if intent:
        summary["intent"] = intent
    exp = read_experiment_metadata(f)
    if exp:
        exp.pop("blinded", None)
        summary["experiment"] = exp
    lines = [f"image {f.name} (in {f.parent.name}):"]
    for k, v in summary.items():
        lines.append(f"  {k}: {v}")
    if not summary:
        lines.append("  (no embedded generation metadata)")
    return _render_items(f"image {f.name} (in {f.parent.name}):", [(f.name, lines)], seen)


async def _f_images_recent(query: str, seen: set[str]) -> FetcherResult:
    from backend.image_metadata import recent_generations
    try:
        n = int(str(query).strip()) if str(query).strip() else 10
    except ValueError:
        n = 10
    n = max(1, min(n, 25))
    gens = recent_generations(limit=n)
    if not gens:
        return ("(no recent outputs — 0)", 0, [])
    items = [(str(g.get("name")), [f"  {g.get('name')} ({g.get('date')})"]) for g in gens]
    return _render_items(f"{len(gens)} recent output(s) (newest first):", items, seen)


async def _f_video_settings(query: str, seen: set[str]) -> FetcherResult:
    """The per-family VIDEO defaults, plus a pointer to the saved preferences.

    Video memory lives apart from images: the user's SAVED video preferences
    (length, fps, resolution) are in the guidelines "Video parameters" section,
    and video taste (motion, realism bar, preferred checkpoints/LoRAs) is in
    "Video generation" (2026-11-27).
    """
    from backend.recipe_library import _VIDEO_FAMILY_DEFAULTS
    q = (query or "").strip().lower()
    items: list[tuple[str, list[str]]] = []
    for fam, defaults in _VIDEO_FAMILY_DEFAULTS.items():
        if q and q not in fam.lower():
            continue
        items.append((fam, [
            f"  {fam}: canvas {defaults.get('width')}x{defaults.get('height')} @ {defaults.get('fps')} fps, "
            f"text-encoder type '{defaults.get('clip_type') or '(model default)'}'"
            + (f", default sampler {defaults.get('sampler')}/{defaults.get('scheduler')}" if defaults.get("sampler") else "")
        ]))
    if not items:
        return (f"(no video family matched '{query}' — 0)", 0, [])
    header = (
        "VIDEO SETTINGS — per-family canvas, fps, encoder type and default sampler (the STEP COUNT is "
        "NOT here: it comes from the family's own generation knowledge and your judgement — never assume a "
        "number from this list). The user's SAVED video preferences live in the guidelines 'Video parameters' "
        "section (fetch guidelines_section 'Video parameters'); video taste is in 'Video generation'."
    )
    return _render_items(header, items, seen)


async def _f_video_loras(query: str, seen: set[str]) -> FetcherResult:
    """Video LoRAs from the model library, searched by words (ranked, top 25).

    Same method as models_search (split the query into words, score by how often
    they occur in the LoRA's text, rank) with two differences: short words are
    kept, and a word naming a base-model family in the library filters on the
    base model. A query with no match returns a short message, never the list.
    """
    from backend.recipe_library import load_library
    data = load_library()
    models = data.get("models") or {}
    loras = [(str(fn), rec) for fn, rec in models.items()
             if isinstance(rec, dict) and str(rec.get("type") or "").lower() == "loras"]
    q = (query or "").strip().lower()
    if not q:
        return ("(video_loras needs a few search words - no LoRA matched, nothing listed)", 0, [])
    terms = [t for t in re.split(r"[^a-z0-9]+", q) if len(t) >= 2]
    if not terms:
        return (f"(no LoRA matched those words '{query}'; try different words)", 0, [])
    generic = {"video", "image", "none", "i2v", "t2v"}
    family: set[str] = set()
    for _fn, rec in loras:
        for w in re.split(r"[^a-z0-9]+", str(rec.get("base_model") or "").lower()):
            if len(w) >= 2 and not w.isdigit() and w not in generic:
                family.add(w)
    fam_terms = [t for t in terms if t in family]
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for fn, rec in loras:
        base = str(rec.get("base_model") or "").lower()
        if fam_terms and not any(t in base for t in fam_terms):
            continue
        parts = [fn, base, str(rec.get("civitai_summary") or ""), str(rec.get("civitai_description") or ""),
                 str(rec.get("notes") or ""), str(rec.get("trigger_words") or ""), str(rec.get("tags") or "")]
        blob = " ".join(parts).lower()
        score = sum(blob.count(t) for t in terms)
        if score > 0:
            scored.append((score, fn, rec))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:25]
    if not top:
        return (f"(no LoRA matched those words '{query}' - 0 of {len(loras)} LoRAs; try different words)", 0, [])
    items: list[tuple[str, list[str]]] = []
    for _s, fn, rec in top:
        base = str(rec.get("base_model") or "")
        purpose = " ".join(str(rec.get("civitai_summary") or rec.get("notes") or "").split())[:150]
        items.append((fn, [
            f"  {fn} - base model: {base or '(unknown)'}; url: {rec.get('url') or '(none)'}"
            + (f"; {purpose}" if purpose else "")
        ]))
    text, count, keys = _render_items(
        f"video_loras '{query}': {len(top)} of {len(loras)} LoRA(s) matched (ranked by relevance; base model + URL + purpose):",
        items, seen)
    if len(scored) > len(top):
        text += f"\n    ({len(scored) - len(top)} more weaker matches not shown - use different or more specific words.)"
    return text, count, keys


async def _f_video_workflows(query: str, seen: set[str]) -> FetcherResult:
    """Stored VIDEO graphs in the library — REUSE one instead of authoring one.

    Lists every recipe whose stored workflow graph contains video nodes, with
    its node classes and LoRAs, so the agent can pick a proven graph (for example
    the reference-to-video / MiniMaxH3Director showcase recipes) and run it with
    use_recipe or an enqueue step's "workflow" id.
    """
    from backend.recipe_library import load_library
    data = load_library()
    workflows = data.get("workflows") or {}
    recipes = data.get("recipes") or {}
    video_nodes = {
        "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageConditioning",
        "MiniMaxH3Director", "WanImageToVideo", "Wan22ImageToVideoLatent", "WanVaceToVideo",
        "WanAnimateToVideo", "WanAnimate2ToVideo", "WanFirstLastFrameToVideo", "WanImageToVideoSVIPro", "VHS_VideoCombine",
    }
    q = (query or "").strip().lower()
    items: list[tuple[str, list[str]]] = []
    for recipe_id, recipe in recipes.items():
        if not isinstance(recipe, dict):
            continue
        workflow_id = str(recipe.get("workflow_id") or "")
        workflow = workflows.get(workflow_id) or {}
        graph = workflow.get("graph") or {}
        classes = {str(n.get("class_type") or "") for n in graph.values() if isinstance(n, dict)}
        if not (classes & video_nodes):
            continue
        loras = sorted({
            str((n.get("inputs") or {}).get("lora_name") or "")
            for n in graph.values()
            if isinstance(n, dict) and str(n.get("class_type")) == "LoraLoader"
        } - {""})
        # QUERY MATCHES THE GRAPH CONTENT TOO (fix 2026-11-27, seen live 16:04):
        # a name-only match returned 0 for the query "minimax h3" although the
        # stored video graphs ARE H3 graphs — their recipe names are opaque. Match
        # the query against the recipe id/name, the workflow name, the recipe's
        # model list, the graph's node classes, and the model/LoRA filenames
        # inside the graph, so a family name finds its graphs.
        try:
            from backend.graph_validate import graph_model_files as _graph_model_files
            _model_files = [f for files in _graph_model_files(graph).values() for f in files]
        except Exception:
            _model_files = []
        _haystack = " ".join([
            str(recipe_id),
            str(recipe.get("name") or ""),
            str(workflow.get("name") or ""),
            " ".join(str(m.get("filename") or "") for m in (recipe.get("models") or []) if isinstance(m, dict)),
            " ".join(sorted(classes)),
            " ".join(loras),
            " ".join(_model_files),
        ]).lower()
        if q and q not in _haystack:
            continue
        items.append((workflow_id or str(recipe_id), [
            f"  WORKFLOW ID {workflow_id or '(none)'} — pass THIS id in a job's \"workflow\" field (recipe {recipe_id} '{str(recipe.get('name') or recipe_id)}', {len(graph)} node(s)); "
            f"nodes: {', '.join(sorted(classes))[:220]}; LoRAs: {', '.join(loras)[:200] or '(none)'}"
        ]))
    if not items:
        return (f"(no stored video workflow matched '{query}' — 0)", 0, [])
    return _render_items(
        f"{len(items)} stored VIDEO workflow(s) — run one by passing its WORKFLOW ID (wf_...) in a job's \"workflow\" field; the rc_ id is only the recipe label:",
        items, seen,
    )


async def _f_experiments_history(query: str, seen: set[str]) -> FetcherResult:
    from backend.experiments import list_groups
    groups = list_groups()
    if not groups:
        return ("(no experiments recorded — 0)", 0, [])
    # DATA-SHAPE FIX (2026-09-27): a group stores its images in a FLAT
    # "images" list (backend/experiments.py record_experiment_image), NOT a
    # nested "runs" list. The old code read g.get("runs") and always reported
    # "0 run(s)" — the AI could never see how many images a past experiment
    # held. Read the real key.
    items = [
        (str(g.get("group_id")),
         [f"  {g.get('group_id')} — {g.get('variable') or g.get('name') or '(untitled)'} ({len(g.get('images') or [])} image(s))"])
        for g in groups
    ]
    return _render_items(f"{len(groups)} experiment group(s) (newest first — fetch experiment_get for one):", items, seen)


async def _f_experiment_get(query: str, seen: set[str]) -> FetcherResult:
    from backend.experiments import get_group
    gid = (query or "").strip()
    if not gid:
        return "(experiment_get needs a group id)", 0, []
    g = get_group(gid)
    if not g:
        return (f"(no experiment group '{gid}' — 0. Fetch experiments_history for the ids.)", 0, [])
    # DATA-SHAPE FIX (2026-09-27): the group's images live in a FLAT "images"
    # list, each entry carrying image_id / role / filename / intent / run_id.
    # The old code walked a non-existent "runs" list, so experiment_get returned
    # ONLY the variable line (no images, roles, or intents) — the AI could not
    # learn how past experiments were structured. Render the real entries.
    lines = [f"experiment {g.get('group_id')} — variable: {g.get('variable') or '(none)'}"]
    logger.info("[ContextFetch] experiment_get '%s': %d image(s) in the flat list.", gid, len(g.get("images") or []))
    for img in g.get("images") or []:
        if not isinstance(img, dict):
            continue
        _iid = str(img.get("image_id") or "?")
        _role = str(img.get("role") or "?")
        _fn = str(img.get("filename") or img.get("name") or "?")
        _line = f"  image {_iid} [{_role}] {_fn}"
        _intent = str(img.get("intent") or "").strip()
        if _intent:
            _line += f" — intent: {_intent}"
        lines.append(_line)
    return _render_items(f"experiment {g.get('group_id')} — variable: {g.get('variable') or '(none)'}:", [(str(g.get("group_id")), lines)], seen)


async def _f_tracking_episode(query: str, seen: set[str]) -> FetcherResult:
    # CONSENT-GATED (unchanged semantics): an episode reaches the AI only when
    # the USER submits feedback (that submission IS the consent) and the
    # frontend attaches it. This fetcher only states the gate.
    return ("(episodes are CONSENT-GATED — they reach you only when the user submits feedback, which attaches that one episode to the next message; they are never fetched automatically)", 0, [])


async def _f_stall_history(query: str, seen: set[str]) -> FetcherResult:
    from backend.stall_history import get_stalled_urls
    fn = (query or "").strip()
    if not fn:
        return "(stall_history needs a model filename)", 0, []
    urls = get_stalled_urls(fn)
    if not urls:
        return (f"(no stalled URLs recorded for '{fn}' — 0)", 0, [])
    items = [(u, [f"  {u}"]) for u in urls]
    return _render_items(f"stalled URLs for {fn} ({len(urls)}):", items, seen)


async def _f_nodes_search(query: str, seen: set[str]) -> FetcherResult:
    from backend.custom_node_registry import search_node_pack
    name = (query or "").strip()
    if not name:
        return "(nodes_search needs a node class name)", 0, []
    txt = await asyncio.to_thread(search_node_pack, name)  # downloads: keep it off the server loop
    if not txt:
        return (f"(no pack found for node '{name}' — 0)", 0, [])
    return _render_items(f"node pack for '{name}':", [(name, [txt])], seen)


async def _f_env_status(query: str, seen: set[str]) -> FetcherResult:
    from backend.config import HF_TOKEN, CIVITAI_API_KEY
    from backend.config import openrouter_api_key
    lines = [
        f"- HuggingFace token configured: {'yes' if HF_TOKEN else 'no'}",
        f"- Civitai token configured: {'yes' if CIVITAI_API_KEY else 'no'}",
        f"- OpenRouter key configured: {'yes' if openrouter_api_key() else 'no'}",
        "- (API keys themselves are never shared with the assistant)",
    ]
    return "\n".join(lines), 3, []


# --------------------------------------------------------------------------
# Characters & body types (2026-09-27, Mods_to_make.md line 11)
# --------------------------------------------------------------------------

def _physique_lora_str(l: Any) -> str:
    """Render one physique-LoRA entry.

    A physique LoRA is either FIXED ({"filename": "...", "strength": 1.0}) or a
    RANGED slider ({"filename": "...", "strength_range": [2, 5]}) whose strength
    is sampled per image for natural variation. This renders both forms.
    """
    if not isinstance(l, dict):
        return str(l)
    fn = str(l.get("filename") or l.get("name") or "?")
    rng = l.get("strength_range")
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        return f"{fn}@{rng[0]}-{rng[1]} (sample within range)"
    return f"{fn}@{l.get('strength')}"


def _character_summary_line(c: dict[str, Any]) -> str:
    """One token-efficient line for a character (id · name · gender · build · lora)."""
    bits = [str(c.get("id") or "?")]
    bits.append(str(c.get("name") or "(unnamed)"))
    if c.get("gender"):
        bits.append(str(c["gender"]))
    attrs = c.get("attributes") or {}
    phys = attrs.get("build") or ""
    if phys:
        bits.append(str(phys)[:60])
    bits.append("lora:yes" if c.get("character_lora") else "lora:none")
    refs = c.get("reference_images") or []
    if refs:
        bits.append(f"refs:{len(refs)}")
    return " · ".join(bits)


def _body_type_summary_line(b: dict[str, Any]) -> str:
    """One token-efficient line for a body type.

    A body type's physique is the EIGHT body-part attributes (arms, breasts,
    waist, back, glutes, thighs, hamstrings, calves) — the summary lists which
    are described; fetch body_type_get for the full text.
    """
    bits = [str(b.get("id") or "?")]
    bits.append(str(b.get("name") or "(unnamed)"))
    if b.get("gender"):
        bits.append(str(b["gender"]))
    attrs = b.get("attributes") or {}
    if attrs:
        bits.append("physique: " + ", ".join(str(k) for k in attrs.keys()))
    elif b.get("physique"):
        bits.append(str(b["physique"])[:60])
    if b.get("ranges"):
        bits.append("ranges:" + ",".join(str(k) for k in b["ranges"].keys()))
    bits.append("lora:yes" if b.get("body_lora") else "lora:none")
    if b.get("reference_image"):
        bits.append("ref:yes")
    return " · ".join(bits)


async def _f_characters(query: str, seen: set[str]) -> FetcherResult:
    from backend.characters import list_characters
    chars = list_characters()
    if not chars:
        return ("(no characters saved — 0. The user creates them in the Characters view.)", 0, [])
    items = [(str(c.get("id")), [f"  {_character_summary_line(c)}"]) for c in chars]
    return _render_items(f"{len(chars)} character(s) (fetch character_get for one):", items, seen)


async def _f_character_get(query: str, seen: set[str]) -> FetcherResult:
    from backend.characters import get_character, list_characters
    cid = (query or "").strip()
    if not cid:
        return "(character_get needs a character id or name)", 0, []
    c = get_character(cid) or next(
        (x for x in list_characters() if str(x.get("name", "")).lower() == cid.lower()), None
    )
    if not c:
        return (f"(no character '{cid}' — 0. Fetch characters for the ids.)", 0, [])
    lines = [f"character {c.get('id')} — {c.get('name')}"]
    if c.get("gender"):
        lines.append(f"  gender: {c['gender']}")
    if c.get("base_family"):
        lines.append(f"  base family (PINNED): {c['base_family']} — pick a base model of this family (the trained LoRA only works on its family)")
    if c.get("base_model"):
        lines.append(f"  base model (trained on): {c['base_model']}")
    if c.get("attributes"):
        lines.append("  attributes: " + "; ".join(f"{k}={v}" for k, v in c["attributes"].items()))
    if c.get("trigger_word"):
        lines.append(f"  trigger word (include in the prompt): {c['trigger_word']}")
    if c.get("character_lora"):
        lines.append(f"  character lora (QUEUE this add_model + use the trigger word): {c['character_lora']}")
    else:
        lines.append("  character lora: NONE YET — this character cannot reproduce its person until a LoRA is trained for it.")
    if c.get("lora_stages"):
        lines.append("  lora stages (piecewise progress — RESUME from the first not 'done'):")
        for st in c["lora_stages"]:
            if isinstance(st, dict):
                lines.append(f"    {st.get('stage') or '?'}: {st.get('status') or '?'} (lora: {st.get('lora') or '-'})")
    if c.get("body_type_id"):
        lines.append(f"  body type: {c['body_type_id']}")
    if c.get("reference_images"):
        lines.append("  reference images: " + ", ".join(str(r) for r in c["reference_images"]))
    if c.get("face_reference"):
        lines.append(f"  face reference (ReActor face swap): {c['face_reference']}")
    if c.get("notes"):
        lines.append(f"  notes: {c['notes']}")
    return _render_items(f"character {c.get('id')} — {c.get('name')}:", [(str(c.get("id")), lines)], seen)


async def _f_body_types(query: str, seen: set[str]) -> FetcherResult:
    from backend.body_types import list_body_types
    items_list = list_body_types()
    if not items_list:
        return ("(no body types saved — 0. The user creates them in the Characters view.)", 0, [])
    items = [(str(b.get("id")), [f"  {_body_type_summary_line(b)}"]) for b in items_list]
    return _render_items(f"{len(items_list)} body type(s) (fetch body_type_get for one):", items, seen)


async def _f_body_type_get(query: str, seen: set[str]) -> FetcherResult:
    from backend.body_types import get_body_type, list_body_types
    bid = (query or "").strip()
    if not bid:
        return "(body_type_get needs a body type id or name)", 0, []
    b = get_body_type(bid) or next(
        (x for x in list_body_types() if str(x.get("name", "")).lower() == bid.lower()), None
    )
    if not b:
        return (f"(no body type '{bid}' — 0. Fetch body_types for the ids.)", 0, [])
    lines = [f"body type {b.get('id')} — {b.get('name')}"]
    if b.get("gender"):
        lines.append(f"  gender: {b['gender']}")
    if b.get("base_family"):
        lines.append(f"  base family (PINNED): {b['base_family']} — pick a base model of this family (the trained LoRA only works on its family)")
    if b.get("base_model"):
        lines.append(f"  base model (trained on): {b['base_model']}")
    attrs = b.get("attributes") or {}
    if attrs:
        lines.append("  physique attributes:")
        for k, v in attrs.items():
            lines.append(f"    {k}: {v}")
    if b.get("physique"):
        lines.append(f"  physique summary: {b['physique']}")
    if b.get("ranges"):
        lines.append("  ranges (sample within each): " + "; ".join(f"{k}: {v}" for k, v in b["ranges"].items()))
    if b.get("free_attributes"):
        lines.append("  free attributes (MUST vary every image): " + ", ".join(str(x) for x in b["free_attributes"]))
    if b.get("trigger_word"):
        lines.append(f"  trigger word (include in the prompt): {b['trigger_word']}")
    if b.get("body_lora"):
        lines.append(f"  body lora (QUEUE this add_model + use the trigger word): {b['body_lora']}")
    else:
        lines.append("  body lora: NONE YET — this body type cannot reproduce its physique until a LoRA is trained for it.")
    if b.get("reference_image"):
        lines.append(f"  reference image (a picture of this physique): {b['reference_image']}")
    if b.get("notes"):
        lines.append(f"  notes: {b['notes']}")
    return _render_items(f"body type {b.get('id')} — {b.get('name')}:", [(str(b.get("id")), lines)], seen)


async def _f_characters_and_body_types(query: str, seen: set[str]) -> FetcherResult:
    """Both lists in one fetch (for the create-image request-type map)."""
    from backend.characters import list_characters
    from backend.body_types import list_body_types
    chars = list_characters()
    bts = list_body_types()
    if not chars and not bts:
        return ("(no characters or body types saved — 0. The user creates them in the Characters view.)", 0, [])
    lines = [f"{len(chars)} character(s) (fetch character_get for one):"]
    for c in chars:
        lines.append(f"  {_character_summary_line(c)}")
    lines.append(f"{len(bts)} body type(s) (fetch body_type_get for one):")
    for b in bts:
        lines.append(f"  {_body_type_summary_line(b)}")
    keys = [str(c.get("id")) for c in chars] + [str(b.get("id")) for b in bts]
    return "\n".join(lines), len(keys), keys


async def _f_reference_images(query: str, seen: set[str]) -> FetcherResult:
    """List the user's stored reference pictures (filenames only).

    STAGE 5 GAP FIX (2026-10-02): the user stores reference pictures locally
    (the app's reference_images store) and can attach one to a generation as
    img2img, a ReActor face swap, or a pose match. This fetcher lets the AI see
    WHICH pictures are stored so it can name one in a generation action's
    reference_image / face_reference / control_reference field.
    """
    from backend.reference_images import list_reference_images
    items_list = list_reference_images()
    if not items_list:
        return ("(no reference images stored — 0. The user adds them with the picture button in the AI panel.)", 0, [])
    items = [(str(it.get("filename")), [f"  {it.get('filename')}"]) for it in items_list]
    return _render_items(f"{len(items_list)} stored reference image(s):", items, seen)


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

FETCHERS: dict[str, Fetcher] = {
    "pod_state": _f_pod_state,
    "gpu_catalog": _f_gpu_catalog,
    "gpu_preferences": _f_gpu_preferences,
    "models_library": _f_models_library,
    "models_search": _f_models_search,
    "model_get": _f_model_get,
    "default_models": _f_default_models,
    "system_rules": _f_system_rules,
    "start_pod": _f_start_pod,
    "start_pod_video": _f_start_pod_video,
    "settings_library": _f_settings_library,
    "guidelines_toc": _f_guidelines_toc,
    "guidelines_section": _f_guidelines_section,
    "nano_banana_guidelines": _f_nano_banana_guidelines,
    "prompt_template": _f_prompt_template,
    "guidelines_essential": _f_guidelines_essential,
    "guidelines_occasional": _f_guidelines_occasional,
    "open_questions": _f_open_questions,
    "knowledge_toc": _f_knowledge_toc,
    "knowledge_section": _f_knowledge_section,
    "taste_profile": _f_taste_profile,
    "taste_calibration_log": _f_taste_calibration_log,
    "feedback_criteria": _f_feedback_criteria,
    "prompt_blueprint": _f_prompt_blueprint,
    "recipes_list": _f_recipes_list,
    "recipe_get": _f_recipe_get,
    "recipes_search": _f_recipes_search,
    "favorites_recipes": _f_favorites_recipes,
    "queue_state": _f_queue_state,
    "training_pods": _f_training_pods,
    "logs_tail": _f_logs_tail,
    "thinking_history": _f_thinking_history,
    "pod_logs": _f_pod_logs,
    "image_metadata": _f_image_metadata,
    "images_recent": _f_images_recent,
    "experiments_history": _f_experiments_history,
    "experiment_get": _f_experiment_get,
    "tracking_episode": _f_tracking_episode,
    "stall_history": _f_stall_history,
    "nodes_search": _f_nodes_search,
    "env_status": _f_env_status,
    "characters": _f_characters,
    "character_get": _f_character_get,
    "body_types": _f_body_types,
    "body_type_get": _f_body_type_get,
    "characters_and_body_types": _f_characters_and_body_types,
    "reference_images": _f_reference_images,
    "video_settings": _f_video_settings,
    "video_loras": _f_video_loras,
    "video_workflows": _f_video_workflows,
}

# One line per fetcher — printed in Tier 0 so the AI always knows what exists.
# The [repeat: ...] tag tells the model whether a repeated fetch can yield NEW
# information (user mandate 2026-09-26): "no — complete set" means the first
# fetch already returned everything that fetcher can ever return; "yes — new
# query" means a different query selects a different subset; "yes — live data"
# means the data changes over time. The app ALSO dedupes repeats (it never
# re-sends an item already sent this turn), so a repeat is always safe.
CATALOG_LINES: list[str] = [
    "pod_state — pod status, GPU, cost, runtime, ComfyUI URL, last generation error [repeat: yes — live data]",
    "thinking_history — your OWN reasoning blocks from earlier in THIS session (opt-in; fetch only when you need to recall how you reasoned before) [repeat: yes — live data]",
    "gpu_catalog — GPU list + prices (informational; you have NO GPU control) [repeat: yes — new query]",
    "gpu_preferences — blacklisted GPU+cloud pairs (USER-OWNED, informational) [repeat: no — complete set]",
    "models_library — the FULL model library, all types, shuffled, with URLs + knowledge lines (LAST-RESORT fallback — prefer models_search) [repeat: no — complete set]",
    "models_search — fuzzy ranked search across models + settings; REQUIRES a query; returns up to 25 matches [repeat: yes — new query]",
    "model_get — one model's full record by filename [repeat: yes — new filename]",
    "default_models — the standing DEFAULT MODEL STACK the app injects for a normal image (base + text encoder + VAE + the standing LoRAs with strengths) [repeat: no — complete set]",
    "start_pod — STARTS the GPU pod right now with the default model stack, IN THE BACKGROUND (it answers at once; do not wait for it), so it boots while you design; use it ONLY as the rule in the request-type map says (a normal image request on the default base family when the live app state shows no pod running or starting); it returns started, no action needed, or refused with the reason [repeat: no — never call it twice]",
    "start_pod_video — STARTS the GPU pod right now for a VIDEO request, IN THE BACKGROUND (it answers at once; do not wait for it): the pod boots with the default image stack (for the opening still) AND the saved default video set of the model choice you name; the query is the model choice (minimax, wan22, wan22_i2v, wanh3 (the WanH3 Hybrid) or wani2vh3 (the separate Pseudo-hybrid, a different model); none = MiniMax H3), plus the word draft for a draft, quick or cheap test, plus the word still when a WanH3 film opens from a still (the pod then boots the Wan I2V pair; never without a still), plus the clip length as a number followed by s (none = 5 seconds), which sizes the GPU; use it ONLY as the video rule in the request-type map says [repeat: no — never call it twice]",
    "settings_library — the settings building blocks [repeat: yes — new query]",
    "guidelines_toc — section list of the guidelines file [repeat: no — complete set]",
    "guidelines_section — one full verbatim guidelines section by name [repeat: yes — new section]",
    "nano_banana_guidelines — full Nano Banana (Gemini Web) guidelines and experiment notes [repeat: no — complete file]",
    "prompt_template — the image prompt skeleton and criteria, read from its OWN live file; the app ALWAYS sends it in the system prompt, so fetch it only to read the exact text before proposing an edit [repeat: no — complete set]",
    "system_rules — YOUR OWN RULES (the system-prompt rules, in two live files), read before proposing an approval-gated edit (target system_rules): give a phrase as the query to get the matching paragraph(s) with the lines around them, or no query to list the headings [repeat: yes — new query]",
    "guidelines_essential — the [ESSENTIAL] tier lines only [repeat: no — complete set]",
    "guidelines_occasional — EVERY [OCCASIONAL] tier line in the file, grouped by section (the full seasoning rack, so no preference is missed) [repeat: no — complete set]",
    "open_questions — the experiment queue (unconfirmed hypotheses). Fetch it ONLY when the user asks for an experiment — NEVER include it in a normal image generation's fetch block [repeat: no — complete set]",
    "knowledge_toc — the reference manual's section list [repeat: no — complete set]",
    "knowledge_section — one full verbatim manual section by number/title [repeat: yes — new section]",
    "taste_profile — the user's full distilled visual taste profile [repeat: no — complete set]",
    "taste_calibration_log — consent-gated calibration history (states the gate) [repeat: no]",
    "feedback_criteria — the per-criterion list the visual analysis predicts against [repeat: no — complete set]",
    "prompt_blueprint — the PROMPT SKELETON categories + the GRADING CRITERIA together (design every prompt against both) [repeat: no — complete set]",
    "recipes_list — recipe ids/names only [repeat: no — complete set]",
    "recipe_get — one recipe's TOOL KNOWLEDGE by id/name: model stack + strengths + settings + the user's notes (prompt/negative/seed WITHHELD — knowledge, never a template) [repeat: yes — new recipe]",
    "recipes_search — fuzzy search of recipe NAMES; each match's model stack + strengths + settings + notes (prompt/negative/seed WITHHELD) [repeat: yes — new query]",
    "favorites_recipes — the user's FAVORITED images as tool knowledge only. With no query: a summary of what recurs (base models, LoRAs + strengths, settings, STYLE wording for lighting/camera/surface realism, counts). With a query (a number of newest favorites, or part of a file name, date or model name): the details of those. Subject, scene and seed are WITHHELD — designs are never shown [repeat: only with a different query]",
    "queue_state — generation queue jobs [repeat: yes — live data]",
    "training_pods — the LoRA training pods (running + recently finished): name · state · GPU · elapsed · cost · progress · last log line. You can SEE them and report on them, and you can START one with the train_lora action (the LoRA-creation conversation is the consent); you can NEVER cancel or control a running training — only the user can [repeat: yes — live data]",
    "logs_tail — recent app log lines (your own prior turns are filtered out) [repeat: yes — live data]",
    "pod_logs — archived pod-side logs for a pod [repeat: yes — new pod]",
    "image_metadata — one image's full metadata [repeat: yes — new image]",
    "images_recent — recent outputs list [repeat: yes — live data]",
    "experiments_history / experiment_get — experiment groups (fetch ONLY when the user EXPLICITLY asks to compare with a past experiment; never for designing a new one) [repeat: yes — new group]",
    "tracking_episode — consent-gated episode for one image (states the gate) [repeat: no]",
    "stall_history — stalled URLs for a model filename [repeat: yes — new filename]",
    "nodes_search — custom-node registry lookup [repeat: yes — new node]",
    "env_status — which API tokens are configured (never the secrets) [repeat: no — complete set]",
    "characters — saved characters (locked people): id · name · gender · physique · lora · refs [repeat: no — complete set]",
    "character_get — one character's full definition by id/name [repeat: yes — new character]",
    "body_types — saved body types (locked physique, free person) [repeat: no — complete set]",
    "body_type_get — one body type's full definition by id/name [repeat: yes — new body type]",
    "characters_and_body_types — both lists in one fetch [repeat: no — complete set]",
    "reference_images — the user's stored reference pictures (filenames only) [repeat: no — complete set]",
    "video_settings — per-family video canvas/fps/sampler/encoder defaults + where the saved video preferences live [repeat: no — complete set]",
    "video_loras — search the LoRA library by words (query = the words): each word is matched against name, base model, summary and notes, results are ranked, the top 25 are shown; a word naming a base-model family limits results to that family; nothing is listed when no word matches, with URL + purpose [repeat: yes — new query]",
    "video_workflows — stored VIDEO graphs/recipes in the library (node classes + LoRAs) so a proven graph can be REUSED [repeat: yes — new query]",
    "web tools — read-only lookups (max 3/turn, via the ```web-tool block): the block key is the "
    "BARE tool name — search, fetch, node_pack, model_info — never prefixed with web_",
]

# The request-type map (Tier 0). "Required" = fetch (or explicitly reason why not)
# before acting. The AI may ALWAYS fetch more than the map lists.
REQUEST_TYPE_MAP_LINES: list[str] = [
    "- create image(s) — CONCEPT-FIRST, TWO ROUNDS. The app ALREADY ATTACHED the live pod/queue state at the start of this turn — do NOT fetch pod_state or queue_state. ROUND 1 (creative inputs — no taste): "
    "guidelines_section \"Broad themes\" (the user's stated preferences — the concept-pass exploration seed; broad territory, never concepts; DESPITE that freedom to roam and explore, the user's EXPECTATION is the broad themes and hardcore sexual content, not only softcore posing), prompt_blueprint, "
    "guidelines_essential, "
    "guidelines_section \"Model selection\", guidelines_section \"Prompt design\", "
    "guidelines_section \"Negative prompt design\", "
    "guidelines_section \"Workflow settings (steps / CFG / sampler / resolution)\", "
    "guidelines_section \"LoRA usage\", "
    "guidelines_section \"Subject & anatomy priorities\", guidelines_section \"Prompting notes\", "
    "guidelines_section \"Speed discipline\", "
    "characters_and_body_types, reference_images, default_models. EARLY POD START: in this FIRST fetch round, also include start_pod, but ONLY when the request will generate a normal image on the default base family AND the live app state shows no pod running or starting; never include start_pod for chat, questions, edits, video (a video request uses start_pod_video instead), a different base model, or an unusual VRAM need, and never call it twice in one turn; it boots the pod while you design, and your plan then keeps its normal launch_pod step (the app reuses the pod that is already starting). IMMEDIATELY after this round — before ANY other fetch — "
    "in your visible reply, state ONLY the concept you selected for each image, its vibe, and why (STEP 5 PART A — never the discarded ones). The six-concept divergence happens in your REASONING, never the visible reply: for EVERY image write six concepts one line each under the image's label, then the two survivors, then your choice — never mentally and never one shared pool (this write-out is required process and is EXEMPT from Speed discipline, never verbosity — you may NOT state any selected concept until the six for EVERY image are written); the count is six times the number of images. That choice is LOCKED, and the concept pass must never see the user's likes. ROUND 2 "
    "(seasoning + models + settings, in ONE round, after the concept is written): fetch the user's taste — "
"guidelines_occasional (EVERY [OCCASIONAL] preference in the file, so no preference is missed), "
    "guidelines_section \"Genre & scene affinities\", "
    "guidelines_section \"Mood, lighting & atmosphere\", guidelines_section \"Composition & camera\", "
    "taste_profile — so taste SEASONS the LOCKED concept and never seeds it, and may nudge the world but "
    "never re-choose the concept; apply a preference ONLY where it fits the concept's vibe (drawing NONE is a correct result), "
    "then state the refinement — STEP 5 PART B. In this SAME round fetch models_search with a BROAD query derived from "
    "the final concept (models_library is a LAST-RESORT fallback), and fetch settings_library if the "
    "chosen model documents no settings. Search efficiently and decide for yourself when you have "
    "enough — a search that returns matching records is enough to choose from; plan your searches "
    "together and put every query you need into this same round. "
    "Do NOT fetch open_questions for a normal generation — it is the experiment queue and is fetched ONLY when the user asks for an experiment. "
    "If a needed guidelines "
    "section is not listed, fetch "
    "guidelines_toc first to see the full list. THE MODEL SET IS THE DEFAULT STACK (HARD RULE) — for every IMAGE job, INCLUDING a video's opening still; the VIDEO job itself never inherits it (see the video route): for an image emit ONE use_default_models step; add only what DIFFERS with add_model (a character/body-type LoRA, a style, an extra); use remove_models ONLY when the scene genuinely skips a default or a body type must not carry it. Use a full explicit models list ONLY for a base-model change or an experiment; a video job names its model choice instead (see the video route). COMPANION FETCH (HARD RULE, only when you DEVIATE from the default base): a diffusion-model "
    "(raw UNET) route REQUIRES a text encoder + a VAE queued alongside it — when a diffusion-model route "
    "is a candidate, fetch the companion text encoder + VAE (models_library, model_get, or a targeted "
    "models_search) BEFORE concluding the route is unavailable; never abandon a diffusion route for lack "
    "of companion URLs without first checking the library, and never choose a self-contained checkpoint "
    "route MERELY to avoid the companion fetch.",
    "- create Nano Banana image(s) — STANDALONE NATURAL-LANGUAGE GENERATOR. Fetch `nano_banana_guidelines` (and `characters_and_body_types` only if a named character or body type is requested). Skip all ComfyUI-only fetches (`default_models`, `models_search`, `settings_library`, `guidelines`, `start_pod`, LoRA/negative-prompt sections, and `prompt_blueprint`). Write plain natural-language prose prompts guided solely by `nano_banana_guidelines` and emit `generate_nano_banana` actions directly with no pod boot.",
    "- create video(s) — VIDEO GENERATION (user mandate 2026-11-23): VIDEO PLAN CHECKLIST (user decision 2026-12-20) — a video is normally TWO jobs: JOB 1 = the OPENING STILL, a normal high-quality IMAGE designed exactly like an image request (the default image stack via \"use_default_models\": true on ITS enqueue_generation, a photographic still prompt, image settings, no frames); JOB 2 = the MiniMax H3 VIDEO that starts from that still. The VIDEO job: (1) carries \"use_video_default_models\": true (top level of its enqueue_generation) plus \"model_choice\" (minimax, wan22, wan22_i2v, wanh3 (the WanH3 Hybrid) or wani2vh3 (the separate Pseudo-hybrid, a different model)): the app loads the saved default video set of that model choice and NOTHING from the image stack, and the job never carries \"use_default_models\": true; name only the extras for this plan with add_models / remove_models (they never change the saved set); (2) its params carry frames (17k+5 grid; with no length given and no saved preference the video is 5 seconds), fps 24 and \"auto_first_frame\": true; (3) sampler res_multistep, scheduler simple, steps 8, cfg 1.0, the full-size canvas 2048x1152 (omit width and height; draft: 1344x768 + the 4-step turbo LoRA); (4) its prompt continues the still with MOTION over time (camera move + action); (5) its params carry NO color_grade unless the user explicitly asked for a colour grade or look (COLOUR GRADE rule in the Tier-0 video section and knowledge 13.1a). EARLY VIDEO POD START: in the FIRST fetch round of a clear video request, when the live app state shows no pod running or starting, also include start_pod_video (the query names the video model choice, the word draft when the user asks for a draft, quick or cheap test, the word still when a WanH3 film opens from a still, and the length in seconds as a number followed by s when known) so the pod boots with the image stack and the default video set of that model choice while you design; never for chat, questions or edits, and never twice in one turn; do NOT also call start_pod. Queue the video set with a use_video_default_models step (model_choice, plus add_models / remove_models for this plan only) before launch_pod, so the pod downloads it. The image-creation route applies "
    "verbatim (two rounds; the app already attached pod_state + queue_state, and a video uses its model choice's default video set rather than the image default stack) — fetch "
    "knowledge_section \"13.1a VIDEO GENERATION\" in ROUND 1 (the full video creative process, the "
    "one-job-one-shot rule, the multi-scene rule, the segment-continuity rule, and the H3 settings) — with the video "
    "creative process (the six concepts are VIDEO STORIES, each with its own vibe and its own film/camera "
    "treatment; the guidelines \"Broad themes\" in ROUND 1, the taste LAST in its own round) and the HARD RULE "
    "that ONE JOB IS ONE CONTINUOUS SHOT (a new shot, angle, position or scene is a NEW job tagged "
    "scene_group/scene_index, never a cut inside one job; a film is scenes joined with hard cuts) — plus: models_search "
    "targeting a video-capable family (Wan 2.1 / Wan 2.2, MiniMax H3, or LTX-Video — detect the family "
    "from the model FILENAME) with its companion text encoder + VAE when it is a diffusion model; "
    "a MINIMAX H3 PRUNED CHECKPOINT is typed checkpoints, NOT a diffusion model, but it ALSO needs "
    "a MiniMax H3 text encoder (prefer the smaller, faster-boot "
    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors — NVFP4 AWQ, no Blackwell needed; the larger "
    "qwen3vl_32b_minimax_h3_int8_convrot.safetensors is the higher-quality alternative), the video VAE "
    "minimax_h3_video_vae_fp16.safetensors, AND the audio VAE minimax_h3_audio_vae_fp32.safetensors "
    "queued alongside (H3 makes video+audio together; its record's PRUNED MINIMAX H3 warning says so — "
    "models_search 'minimax h3' finds all of them); for a MiniMax H3 video use sampler res_multistep "
    "with scheduler simple, steps 8, NO turbo LoRA, cfg 1.0, fps 24, "
    "and a canvas that is a multiple of 32. DEFAULT = the full-size canvas 2048x1152 (omit width and height; no upscaler by default; Wan 2.2 renders 1280x704 at 16 fps and the app interpolates it to the user's Wan output fps), 8 steps, no turbo LoRA, with the fp8 "
    "pruned checkpoint minimax_h3_fl2va_pruned_fp8_scaled.safetensors (user decision 2026-12-20, from the "
    "realism comparison; the int8 checkpoint is "
    "about 40% slower with no quality gain, so it stays only a known alternative). When the user asks for "
    "2K, write width 2048 and height 1152 in params (2K is the default full size; no upscaler runs unless the user asks for one, then the optional param upscale is the size factor). When the user asks for CHEAPER or FASTER, keep the full-size canvas at 8 steps (still no turbo). When the user asks for a DRAFT, preview, "
    "framing check or quick test, use DRAFT mode: the draft canvas 1344x768, steps 4 with the 4-step turbo LoRA "
    "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16, and TELL THE USER it is a rough first draft that the final builds on "
    "(turbo skin looks oily and airbrushed), then render the final at the default (full-size canvas, 8 steps, "
    "no turbo, the same seeds). For a long video with no model named, default to the WanH3 Hybrid when its set is available (user default until their own tests). NEVER use the 8-step turbo LoRA (it was no faster and looked worse), and never use "
    "any turbo LoRA on a final render unless the user explicitly asks for it); the app snaps the frame "
    "count to the model's 17-frame grid; if the user attached a reference picture to a MiniMax H3 video, "
    "the app uses it as BOTH the frame-0 guide (the clip starts exactly on it) AND the <Picture 1> identity "
    "reference (the person's look is held through the whole clip) — Wan and LTX videos take no picture, "
    "and a face or pose picture is never allowed on a video; "
    "NO PICTURE AND NO STORED REFERENCE? CREATE THE OPENING IMAGE FIRST (HARD RULE, user mandate "
    "2026-11-24): plan the opening IMAGE as the FIRST enqueue_generation step - designed exactly like "
    "a normal image request (the same concepts, guidelines, fetches, model pick, settings, resolution "
    "and negative prompt), with its OWN image model set and with no frames and no auto_first_frame - "
    "then the MiniMax H3 video as the SECOND enqueue step, the same scene continuing from that still, "
    "with frames, fps and \"auto_first_frame\": true in its params and no reference picture; the video "
    "step MUST come after the image step. If the opening image fails, the video is NOT generated. Wan "
    "and LTX videos stay text-to-video. The app supplies that opening image to the video as <Picture 1> "
    "and as the frame-0 guide, so the video prompt must define <Picture 1>, start the summary with "
    "[keyframe completion], and mark <Picture 1> fully_preserved in every shot. "
    "guidelines_section \"Workflow settings (steps / CFG / sampler / resolution)\" (the user's saved "
    "VIDEO parameter preferences live there); "
    "and models_search for video-capable LoRAs. VIDEO PARAMETER RULE (HARD RULE): honor an explicit value "
    "the user stated; else use the user's SAVED preference when one exists; else decide the value yourself "
    "from the concept you chose, exactly like an image generation's settings (with no length given and no saved preference, use 5 seconds). NEVER ask the user about a "
    "video parameter and never block a generation to ask; the user may choose any length freely — there is "
    "NO length limit. STATE the chosen length, fps and resolution in your reply. NEVER save a video parameter "
    "preference unless the user explicitly says to. The video job must carry \"frames\" and \"fps\" in its params. "
    "AUDIO (HARD RULE): the model generates the clip's audio together with the picture — the app muxes it "
    "into the MP4 — so write overall_soundscape and non_diegetic_music as real content: the room tone, "
    "every audible event at its shot, the ambience and the music (or \"No non-diegetic music.\"), and "
    "on-screen speech as an (Sx) speaker id plus a <d>[Language] exact line</d> at the moment it is said. "
    "Never write N/A in either sound section.",
    "- use a character / body type: characters_and_body_types, reference_images, then character_get / body_type_get for the one the user means. "
    "This route ALSO applies when the request merely DESCRIBES a body or person in words (a shape, build, size, or look) "
    "without naming a saved definition — fetch characters_and_body_types FIRST and check for a match; if a saved "
    "character or body type matches the description, apply THAT definition (lock its attributes verbatim, queue its "
    "locked physique LoRAs at their stored strengths) instead of rebuilding the body from prompt wording",
    "- create a character / body type: characters_and_body_types (the existing list — fetch it ONLY to ensure the new name is unique; NEVER copy any attribute from an existing creation), guidelines_section \"Model selection\" (to find the user's gold-standard / preferred model family to pin), and models_library or a targeted models_search (the gold-standard model's knowledge record)",
    "- refine a character / body type: characters_and_body_types, then character_get / body_type_get for the one the user means, guidelines_section \"Model selection\" (the pinned base family), guidelines_section \"LoRA usage\", and models_search for additional LoRAs of that base family to attach — LoRAs are the FIRST refinement lever (re-tune the attached ones, then search for more); the recipe library ONLY, no web tools",
    "- analyze image(s): taste_profile, image_metadata (if a generated image) — NEVER the model library. "
    "Analyze ONLY the image(s) from the MOST RECENT image turn (the last point in the conversation where "
    "new image(s) appeared); never also analyze older images from earlier in the conversation, even when "
    "they are attached to the current message alongside the recent ones; if no image is actually present "
    "in the recent conversation, ASK which images the user means",
    "- a question about a recorded strength, preference, model, or setting (no generation, no analysis, "
    "no experiment asked): model_get for the named model/LoRA and/or guidelines_section for the named "
    "preference — ONE fetch round, nothing else (never models_search for a model you can already name); "
    "then ONE short reply (the direct answer first, why in a few sentences, under 150 words) and stop",
    "- edit guidelines/knowledge/taste/model notes OR the prompt template (target prompt_template) OR your own rules (target system_rules, fetched with a phrase query): the EXACT target section first (fetch-before-edit)",
    "- research a model/fact: model_get (if a library model) + web tools",
    "- debug a failure: pod_state, logs_tail, queue_state (and model_get if the failure looks model-related)",
    "- app status: pod_state, queue_state",
    "- brainstorm/discuss: none required",
    "- experiment design: DESIGN IT AS A NORMAL GENERATION FIRST — fetch the SAME full set as a create-image request (prompt_blueprint, guidelines_essential, guidelines_section \"Model selection\", guidelines_section \"Prompt design\", guidelines_section \"Negative prompt design\", guidelines_section \"Workflow settings (steps / CFG / sampler / resolution)\", guidelines_section \"LoRA usage\", guidelines_section \"Composition & camera\", guidelines_section \"Mood, lighting & atmosphere\", guidelines_section \"Subject & anatomy priorities\", guidelines_section \"Genre & scene affinities\", guidelines_section \"Prompting notes\", guidelines_section \"Speed discipline\", taste_profile, characters_and_body_types, reference_images, favorites_recipes) so the baseline and every variant are normal-quality images meeting EVERY normal-image standard (framing, face-in-frame, headroom, skin, negatives) — then ALSO fetch open_questions (the current experiment queue — read it BEFORE designing so you can append only NEW future-experiment ideas), guidelines_section Experimentation strategy, and models_search (or models_library fallback) for the tested variable; characters_and_body_types (+ character_get / body_type_get when the user references a saved one to anchor the baseline) is already in the create-image set — the CONSTANTS of the batch are the user's STANDING PREFERENCES (the [ESSENTIAL] items + the pinned gold-standard family + the locked physique LoRAs + the filter-bypass LoRA), so fetch them and hold them identical across every test; the VARIABLE comes from the CURRENT request + the open questions ONLY; do NOT fetch or reuse a PAST experiment's subject, character, model, seed, prompt, or baseline (an experiment is INDEPENDENT in subject/seed/baseline; comparability lives WITHIN a batch — but before re-testing a variable, check the verdict on its LAST test in tracking; a variable whose last test has no verdict must NOT be re-run) — and EVERY enqueue_generation step MUST carry the structured experiment_group / experiment_role / experiment_variable tags as TOP-LEVEL fields (never inside the intent text). When the user has a favorite, REPLAY that favorite's recipe as the experiment baseline and vary ONE variable; after the run, report the delta vs the favorite. At least ONE test in the batch MUST be the TARGET COMBINATION OF SETTINGS AND PARAMETERS you would pick for a normal image of that subject — the full stack written out as ONE generation — so the batch proves what the user actually receives, not only each lever alone.",
    "- video experiment design: fetch guidelines_section \"Video generation\", guidelines_section \"Video parameters\", video_settings, video_loras, video_workflows, open_questions, and guidelines_section Experimentation strategy. Test ONE motion variable at a time (the video LoRA stack and strengths, the text-encoder or checkpoint, the steps / sampler, a quality stage such as hold_identity / refine / interpolate, the prompt's motion and lock wording, or the reference conditioning) with the SAME seed AND the SAME starting image held constant across the whole batch (for image-to-video, make ONE opening still and start every clip in the batch from it). Keep each clip SHORT so the batch stays affordable, and judge the WHOLE clip, not its first frame. Run a baseline plus AS MANY variant clips as the question needs — never cap the batch at two. Every clip is a normal-quality video (six-section prompt, the user's standing video preferences held constant) with the per-clip intent and the experiment_group / experiment_role / experiment_variable tags on every enqueue_generation.",
    "- feedback episode: guidelines_section (META-GUIDELINES), taste_profile",
    "- reproduce a named recipe: recipe_get, pod_state (recipe_get returns TOOL KNOWLEDGE only — the design is still built fresh from the request; never copy a stored prompt/seed)",
    "- learn from my favorites: favorites_recipes (a summary of the model stack, strengths, settings and STYLE wording that recur across the user's starred images, with details by query — never the design, subject or seed). Propose model-knowledge notes + quality guidelines from it; never copy a favorite's scene or prompt.",
    "- physique-focused design / body type: recipes_search (physique/body recipes — tool knowledge only), guidelines_section \"Subject & anatomy priorities\", guidelines_section \"LoRA usage\", models_search",
    "- training pods (\"how is my training going\", \"are my LoRAs ready\", \"what is the training doing\"): training_pods. You can SEE every LoRA training run (its state, GPU, cost, progress and last log line) and report on it, and you can START a training with the train_lora action; you can NEVER cancel or control a running training — only the user can",
    "- create a LoRA / train a character or body-type LoRA (\"make a lora\", \"train a character lora\", \"create a body-type lora\"): knowledge_section \"LoRA creation\" (the FULL workflow), guidelines_section \"Reference images — the ways to use a picture\" (how attachments are used), models_search (the model you would use for a normal generation). ALWAYS fetch the LoRA-creation section before you start.",
    "- general chat: none",
]


def catalog_text() -> str:
    """The fetcher catalog as Tier 0 text (one line per fetcher)."""
    return "\n".join(CATALOG_LINES)


def request_type_map_text() -> str:
    """The request-type map as Tier 0 text."""
    return "\n".join(REQUEST_TYPE_MAP_LINES)


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------

async def run_fetches(
    fetches: list[dict[str, Any]],
    sent_items: dict[str, set[str]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Execute a list of fetch requests locally. Returns (combined_text, receipts).

    Each entry is a single-key dict {"<fetcher>": "<input>"}. `sent_items` is a
    per-turn map {fetcher_name -> set of item keys already sent}; it is MUTATED
    in place so the caller can carry it across rounds. A fetcher skips any item
    whose key is already in its set (dedupe — user mandate 2026-09-26), so a
    repeated fetch never re-sends the same item. Never raises.
    """
    blocks: list[str] = []
    receipts: list[dict[str, Any]] = []
    if sent_items is None:
        sent_items = {}
    turn = sent_items.setdefault(_TURN_KEY, {"chars": 0, "answers": {}})
    for item in fetches:
        if not isinstance(item, dict) or not item:
            continue
        name = str(next(iter(item.keys()))).strip()
        query = str(item.get(name) or "")
        fn = FETCHERS.get(name)
        keys: list[str] = []
        signature = (name, query.strip().lower())
        earlier = turn["answers"].get(signature)
        room = TURN_CHAR_LIMIT - turn["chars"]
        if fn is not None and earlier is not None and name not in _LIVE:
            text = _REPEAT_NOTE
            count = 0
            logger.info('[ContextFetch] %s query="%s" was already answered this turn - sending a short note.', name, query)
        elif fn is None:
            text = (f"(unknown fetcher '{name}' — 0. Fetch knowledge_section 'Context fetch' or see the "
                    f"FETCHER CATALOG in your instructions for the valid names.)")
            count = 0
        elif room <= 0 and name not in _ALWAYS_SENT:
            text = (f"(NOT SENT: this turn's lookups already reached the size limit of {TURN_CHAR_LIMIT} "
                    "characters. Answer from what you have; this lookup can be made in a later turn.)")
            count = 0
            logger.warning("[ContextFetch] %s refused: this turn's lookups already total %d characters (limit %d).", name, turn["chars"], TURN_CHAR_LIMIT)
        else:
            budget = RESULT_CHAR_LIMIT if name in _ALWAYS_SENT else max(_MIN_RESULT_CHARS, min(RESULT_CHAR_LIMIT, room))
            token = _BUDGET.set(budget)
            try:
                # A repeat of live data is run again, to see whether it changed.
                text, count, keys = await fn(query, set() if earlier is not None else sent_items.get(name, set()))
                if len(text) > budget + _MIN_RESULT_CHARS:
                    full = len(text)
                    text = _cut_lines(text, budget, keep_end=name in _KEEP_END)
                    text += (f"\n(LEFT OUT because of the size limit: {full - len(text)} of {full} characters. "
                             "Ask with a narrower query for what is missing.)")
                    keys = []
                    logger.warning("[ContextFetch] %s cut from %d to %d characters (size limit %d).", name, full, len(text), budget)
                if earlier is not None and hash(text) == earlier:
                    text = _REPEAT_NOTE
                    count, keys = 0, []
                    logger.info('[ContextFetch] %s query="%s" was already answered this turn - sending a short note.', name, query)
                else:
                    turn["answers"][signature] = hash(text)
                    turn["chars"] += len(text)
            except Exception as exc:  # never let a fetcher break the turn
                logger.warning("[ContextFetch] fetcher %s failed: %s", name, exc)
                text = f"(fetcher '{name}' failed: {exc})"
                count = 0
                keys = []
            finally:
                _BUDGET.reset(token)
        if keys:
            sent_items.setdefault(name, set()).update(keys)
        chars = len(text)
        logger.info('[ContextFetch] %s query="%s" -> %d new result(s), %d chars', name, query, count, chars)
        receipts.append({"fetcher": name, "query": query, "count": count, "chars": chars})
        header = f'=== {name} "{query}" ({count} new result(s)) ===' if query else f"=== {name} ({count} new result(s)) ==="
        blocks.append(header + "\n" + text)
    return "\n\n".join(blocks), receipts
