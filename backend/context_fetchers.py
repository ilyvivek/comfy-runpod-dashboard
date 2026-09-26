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

The web tools (web_search / web_fetch / web_node_pack / web_model_info) are NOT
duplicated here — they keep their existing ```web-tool block machinery.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable, Awaitable

logger = logging.getLogger("ContextFetch")

# A fetcher returns (rendered_text, result_count).
FetcherResult = tuple[str, int]
Fetcher = Callable[[str], Awaitable[FetcherResult]]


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
    # restarts, so a URL the app already verified dead is flagged in EVERY
    # session, not just the one that verified it.
    # STALL vs VERIFIED-DEAD (fix 2026-09-25): ONLY a URL VERIFIED DEAD
    # (HTTP 404/410) earns this hard flag — a transient STALL must NOT condemn
    # a live URL (seen live: a stall on the live gold-standard krea2_turbo URL
    # made the AI refuse the model).
    try:
        if filename:
            from backend.stall_history import get_dead_urls
            if u in get_dead_urls(str(filename)):
                return " | ⚠ URL VERIFIED DEAD (HTTP 404/410 in a previous session) — DO NOT use this URL; pick a DIFFERENT model with a working link"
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
    if kind == "checkpoint":
        head = f"checkpoint: {fn} | url: {url}{_flag} | max_resolution: {_max_res(m)} | loader: CheckpointLoaderSimple (supplies MODEL+CLIP+VAE itself)"
    elif kind == "diffusion model":
        head = f"diffusion model: {fn} | url: {url}{_flag} | max_resolution: {_max_res(m)} | loader: UNETLoader (MODEL only — REQUIRES a text_encoder + vae queued too)"
    elif kind == "text encoder":
        head = f"text encoder: {fn} | url: {url}{_flag} | loader: CLIPLoader (CLIP only)"
    elif kind == "lora":
        head = f"lora: {fn} | url: {url}{_flag} | strength: {m.get('strength') or 'default'} | loader: LoraLoader (applies to MODEL+CLIP)"
    elif kind == "vae":
        head = f"vae: {fn} | url: {url}{_flag} | loader: VAELoader (VAE only)"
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

async def _f_pod_state(query: str) -> FetcherResult:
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
    return "\n".join(lines), len(lines)


async def _f_gpu_catalog(query: str) -> FetcherResult:
    from backend.runpod_manager import runpod_manager
    gpus = await runpod_manager.list_gpu_types()
    q = (query or "").strip().lower()
    if q:
        gpus = [g for g in gpus if q in str(g.get("label") or "").lower()]
    if not gpus:
        return f"(no GPUs matched '{query}' — 0 of 0)", 0
    lines = [f"{len(gpus)} GPU type(s) (informational only — you have NO GPU control; never emit set_gpu):"]
    for g in sorted(gpus, key=lambda x: x.get("cost_per_hr") or 0):
        lines.append(f"    {g.get('label')} — ${g.get('cost_per_hr')}/hr")
    return "\n".join(lines), len(gpus)


async def _f_gpu_preferences(query: str) -> FetcherResult:
    from backend.gpu_preferences import favorite_ids, blacklisted_pairs
    from backend.runpod_manager import runpod_manager
    try:
        gpus = await runpod_manager.list_gpu_types()
    except Exception:
        gpus = []
    favs = favorite_ids()
    blacks = sorted(blacklisted_pairs())
    fav_labels = [next((g["label"] for g in gpus if g.get("id") == f), f) for f in favs]
    lines = [
        f"- GPU favorites (USER-OWNED, context only): {fav_labels or 'none'}",
        f"- Blacklisted GPU+cloud pairs (USER-OWNED, context only): {blacks or 'none'}",
        "- The app's auto-pick prefers favorites and never attempts blacklisted pairs. You have NO control over either list and no action can change them.",
    ]
    return "\n".join(lines), len(favs) + len(blacks)


async def _f_models_library(query: str) -> FetcherResult:
    import random
    from backend.recipe_library import catalog_for_assistant
    from backend.model_blacklist import blacklisted_filenames
    cat = catalog_for_assistant()
    bb = cat.get("building_blocks") or {}
    bl = blacklisted_filenames()
    models = [(k, m) for (k, m) in _iter_models(bb) if m.get("filename") not in bl]
    random.shuffle(models)
    lines = [
        f"FULL MODEL LIBRARY — {len(models)} model(s), order is RANDOM (anti-bias). "
        "MANDATORY READING RULE: read EVERY entry before selecting; position means nothing.",
        "ONLY the models listed here have usable URLs — never invent a URL or filename.",
    ]
    for kind, m in models:
        lines.extend(_render_model(kind, m))
    settings = bb.get("settings") or {}
    for key, vals in settings.items():
        for v in vals:
            lines.append(f"    setting {key}: {v.get('value')}")
    return "\n".join(lines), len(models)


async def _f_models_search(query: str) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant
    from backend.model_blacklist import blacklisted_filenames
    q = (query or "").strip().lower()
    cat = catalog_for_assistant()
    bb = cat.get("building_blocks") or {}
    bl = blacklisted_filenames()
    models = [(k, m) for (k, m) in _iter_models(bb) if m.get("filename") not in bl]
    total = len(models)
    if not q:
        return (f"(models_search needs a query — {total} model(s) exist; use models_library for the full list)", 0)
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
        return (f"(no models matched '{query}' — 0 of {total} total models. Try different words, or fetch models_library for the full list.)", 0)
    lines = [
        f"models_search '{query}': {len(top)} of {total} total model(s) matched (ranked by relevance — read every entry).",
        "ONLY the models listed here have usable URLs — never invent a URL or filename.",
    ]
    for _score, kind, m in top:
        lines.extend(_render_model(kind, m))
    if len(scored) > len(top):
        lines.append(f"    ({len(scored) - len(top)} more weaker match(es) not shown — refine the query or fetch models_library for the full list.)")
    return "\n".join(lines), len(top)


async def _f_model_get(query: str) -> FetcherResult:
    from backend.recipe_library import get_model_entry
    fn = (query or "").strip()
    if not fn:
        return "(model_get needs a filename)", 0
    entry = get_model_entry(fn)
    if not entry:
        return (f"(no model named '{fn}' in the library — 0 of 1. Check the filename, or fetch models_search / models_library.)", 0)
    kind = str(entry.get("type") or "model")
    lines = _render_model(kind, entry)
    return "\n".join(lines), 1


async def _f_settings_library(query: str) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant
    bb = (catalog_for_assistant().get("building_blocks") or {})
    settings = bb.get("settings") or {}
    q = (query or "").strip().lower()
    lines: list[str] = []
    count = 0
    for key, vals in settings.items():
        if q and q not in key.lower():
            continue
        for v in vals:
            lines.append(f"    setting {key}: {v.get('value')}")
            count += 1
    if not lines:
        return (f"(no settings matched '{query}' — 0 of {sum(len(v) for v in settings.values())} total)", 0)
    return "\n".join(lines), count


async def _f_guidelines_toc(query: str) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    if not secs:
        return "(guidelines file not found or empty)", 0
    lines = ["GUIDELINES — table of contents (fetch a section with guidelines_section):"]
    for s in secs:
        if s["level"] == 0:
            continue
        lines.append(f"  {'  ' * (s['level'] - 1)}{s['title']}")
    return "\n".join(lines), len(secs)


async def _f_guidelines_section(query: str) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    sec = _find_section(secs, query)
    if not sec:
        titles = "; ".join(s["title"] for s in secs if s["level"] > 0)
        return (f"(no guidelines section matched '{query}' — 0 of {len(secs)}. Available: {titles})", 0)
    return _section_text(sec), 1


async def _f_guidelines_essential(query: str) -> FetcherResult:
    secs = _index_file(_guidelines_path())
    lines: list[str] = ["[ESSENTIAL] guidelines (apply to EVERY image):"]
    count = 0
    for s in secs:
        hits = [ln for ln in s["lines"] if "[ESSENTIAL]" in ln]
        if hits:
            lines.append(f"  ## {s['title']}")
            lines.extend(f"  {h.strip()}" for h in hits)
            count += len(hits)
    if count == 0:
        return ("(no [ESSENTIAL] lines found in the guidelines file — 0)", 0)
    return "\n".join(lines), count


async def _f_knowledge_toc(query: str) -> FetcherResult:
    secs = _index_file(_knowledge_path())
    if not secs:
        return "(knowledge manual not found or empty)", 0
    lines = ["REFERENCE MANUAL — table of contents (fetch a section with knowledge_section):"]
    for s in secs:
        if s["level"] == 0:
            continue
        lines.append(f"  {'  ' * (s['level'] - 1)}{s['title']}")
    return "\n".join(lines), len(secs)


async def _f_knowledge_section(query: str) -> FetcherResult:
    secs = _index_file(_knowledge_path())
    sec = _find_section(secs, query)
    if not sec:
        titles = "; ".join(s["title"] for s in secs if s["level"] > 0)
        return (f"(no manual section matched '{query}' — 0 of {len(secs)}. Available: {titles})", 0)
    return _section_text(sec), 1


async def _f_taste_profile(query: str) -> FetcherResult:
    from backend.visual_taste import render_profile_for_snapshot
    txt = render_profile_for_snapshot()
    if not txt:
        return ("(no visual taste profile learned yet — 0)", 0)
    return txt, 1


async def _f_taste_calibration_log(query: str) -> FetcherResult:
    # CONSENT-GATED (unchanged semantics): the full calibration log is never fed
    # automatically. The AI must emit a request_visual_log action and the user
    # approves it. This fetcher only states the gate.
    return ("(the full calibration log is CONSENT-GATED — emit a request_visual_log action and the user will approve it; it is never fetched automatically)", 0)


async def _f_feedback_criteria(query: str) -> FetcherResult:
    from backend.model_tracking import get_feedback_criteria
    crit = get_feedback_criteria()
    lines = ["FEEDBACK CRITERIA (the per-criterion list the visual analysis predicts against):"]
    for c in crit:
        lines.append(f"  {c.get('key')}: {c.get('label')} — {c.get('description')}")
    return "\n".join(lines), len(crit)


async def _f_recipes_list(query: str) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant
    recipes = catalog_for_assistant().get("recipes") or []
    if not recipes:
        return ("(no recipes in the library — 0)", 0)
    lines = [f"{len(recipes)} recipe(s) (ids/names only — fetch recipe_get for one):"]
    for r in recipes:
        lines.append(f"  {r.get('id')} — {r.get('name')}")
    return "\n".join(lines), len(recipes)


async def _f_recipe_get(query: str) -> FetcherResult:
    from backend.recipe_library import catalog_for_assistant, get_recipe_full
    q = (query or "").strip()
    if not q:
        return "(recipe_get needs a recipe id or name)", 0
    rec = get_recipe_full(q)
    if not rec:
        for r in catalog_for_assistant().get("recipes") or []:
            if q.lower() in str(r.get("name") or "").lower():
                rec = get_recipe_full(str(r.get("id")))
                break
    if not rec:
        return (f"(no recipe matched '{query}' — 0. Fetch recipes_list to see the ids/names.)", 0)
    lines = [f"recipe {rec.get('id')} — {rec.get('name')}"]
    if rec.get("prompt"):
        lines.append(f"  prompt: {rec.get('prompt')}")
    if rec.get("negative_prompt"):
        lines.append(f"  negative prompt: {rec.get('negative_prompt')}")
    for m in rec.get("models") or []:
        lines.append(f"  model: {m.get('filename')} ({m.get('type')}) url: {m.get('url') or 'MISSING'}")
    for k, v in (rec.get("settings") or {}).items():
        lines.append(f"  setting {k}: {v}")
    if rec.get("notes"):
        lines.append(f"  notes: {rec.get('notes')}")
    return "\n".join(lines), 1


async def _f_queue_state(query: str) -> FetcherResult:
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
    return "\n".join(lines), len(jobs)


async def _f_logs_tail(query: str) -> FetcherResult:
    from backend.assistant import get_recent_logs, _filter_ai_behavior_logs
    try:
        n = int(str(query).strip()) if str(query).strip() else 50
    except ValueError:
        n = 50
    n = max(1, min(n, 200))
    recent = _filter_ai_behavior_logs(get_recent_logs(n))
    if not recent:
        return ("(no recent app log lines — 0)", 0)
    lines = [f"Recent app activity log ({len(recent)} lines, oldest first):"]
    lines.extend(f"    {ln}" for ln in recent)
    return "\n".join(lines), len(recent)


async def _f_pod_logs(query: str) -> FetcherResult:
    from backend.pod_logs_archive import _archive_root
    root = _archive_root()
    if not root.exists():
        return ("(no pod logs archived yet — 0)", 0)
    pods = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
    q = (query or "").strip()
    if q:
        pods = [d for d in pods if q in d.name]
    if not pods:
        return (f"(no archived pod matched '{query}' — 0. Available: {', '.join(d.name for d in sorted(root.iterdir()) if d.is_dir()) or 'none'})", 0)
    pod = pods[0]
    sessions = sorted([d for d in pod.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
    if not sessions:
        return (f"(pod {pod.name} has no archived sessions — 0)", 0)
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
        return (f"(pod {pod.name} session {sess.name} has no .log files — 0)", 0)
    return "\n".join(lines), count


async def _f_image_metadata(query: str) -> FetcherResult:
    from backend.config import OUTPUT_DIR
    from backend.image_metadata import (
        extract_generation_info, summarize_graph, read_intent_metadata, read_experiment_metadata,
    )
    fn = (query or "").strip()
    if not fn:
        return "(image_metadata needs a filename)", 0
    try:
        matches = [f for f in OUTPUT_DIR.rglob(fn) if f.is_file()]
    except Exception as exc:
        return (f"(could not scan outputs: {exc})", 0)
    if not matches:
        return (f"(no output image named '{fn}' — 0)", 0)
    f = matches[0]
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
    return "\n".join(lines), 1


async def _f_images_recent(query: str) -> FetcherResult:
    from backend.image_metadata import recent_generations
    try:
        n = int(str(query).strip()) if str(query).strip() else 10
    except ValueError:
        n = 10
    n = max(1, min(n, 25))
    gens = recent_generations(limit=n)
    if not gens:
        return ("(no recent outputs — 0)", 0)
    lines = [f"{len(gens)} recent output(s) (newest first):"]
    for g in gens:
        lines.append(f"  {g.get('name')} ({g.get('date')})")
    return "\n".join(lines), len(gens)


async def _f_experiments_history(query: str) -> FetcherResult:
    from backend.experiments import list_groups
    groups = list_groups()
    if not groups:
        return ("(no experiments recorded — 0)", 0)
    lines = [f"{len(groups)} experiment group(s) (newest first — fetch experiment_get for one):"]
    for g in groups:
        lines.append(f"  {g.get('group_id')} — {g.get('variable') or g.get('name') or '(untitled)'} ({len(g.get('runs') or [])} run(s))")
    return "\n".join(lines), len(groups)


async def _f_experiment_get(query: str) -> FetcherResult:
    from backend.experiments import get_group
    gid = (query or "").strip()
    if not gid:
        return "(experiment_get needs a group id)", 0
    g = get_group(gid)
    if not g:
        return (f"(no experiment group '{gid}' — 0. Fetch experiments_history for the ids.)", 0)
    lines = [f"experiment {g.get('group_id')} — variable: {g.get('variable') or '(none)'}"]
    for run in g.get("runs") or []:
        lines.append(f"  run {run.get('run_id') or run.get('id')}: {run.get('label') or ''}")
        for img in run.get("images") or []:
            lines.append(f"    image: {img.get('name') or img.get('filename')}")
    return "\n".join(lines), 1


async def _f_tracking_episode(query: str) -> FetcherResult:
    # CONSENT-GATED (unchanged semantics): an episode reaches the AI only when
    # the USER submits feedback (that submission IS the consent) and the
    # frontend attaches it. This fetcher only states the gate.
    return ("(episodes are CONSENT-GATED — they reach you only when the user submits feedback, which attaches that one episode to the next message; they are never fetched automatically)", 0)


async def _f_blacklist_status(query: str) -> FetcherResult:
    from backend.model_blacklist import blacklisted_filenames
    n = len(blacklisted_filenames())
    return (f"{n} model(s) are hidden from your view (names are never shown).", n)


async def _f_stall_history(query: str) -> FetcherResult:
    from backend.stall_history import get_stalled_urls
    fn = (query or "").strip()
    if not fn:
        return "(stall_history needs a model filename)", 0
    urls = get_stalled_urls(fn)
    if not urls:
        return (f"(no stalled URLs recorded for '{fn}' — 0)", 0)
    lines = [f"stalled URLs for {fn} ({len(urls)}):"]
    lines.extend(f"  {u}" for u in urls)
    return "\n".join(lines), len(urls)


async def _f_nodes_search(query: str) -> FetcherResult:
    from backend.custom_node_registry import search_node_pack
    name = (query or "").strip()
    if not name:
        return "(nodes_search needs a node class name)", 0
    txt = search_node_pack(name)
    return txt or f"(no pack found for node '{name}' — 0)", 1 if txt else 0


async def _f_env_status(query: str) -> FetcherResult:
    from backend.config import HF_TOKEN, CIVITAI_API_KEY
    from backend.config import openrouter_api_key
    lines = [
        f"- HuggingFace token configured: {'yes' if HF_TOKEN else 'no'}",
        f"- Civitai token configured: {'yes' if CIVITAI_API_KEY else 'no'}",
        f"- OpenRouter key configured: {'yes' if openrouter_api_key() else 'no'}",
        "- (API keys themselves are never shared with the assistant)",
    ]
    return "\n".join(lines), 3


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
    "settings_library": _f_settings_library,
    "guidelines_toc": _f_guidelines_toc,
    "guidelines_section": _f_guidelines_section,
    "guidelines_essential": _f_guidelines_essential,
    "knowledge_toc": _f_knowledge_toc,
    "knowledge_section": _f_knowledge_section,
    "taste_profile": _f_taste_profile,
    "taste_calibration_log": _f_taste_calibration_log,
    "feedback_criteria": _f_feedback_criteria,
    "recipes_list": _f_recipes_list,
    "recipe_get": _f_recipe_get,
    "queue_state": _f_queue_state,
    "logs_tail": _f_logs_tail,
    "pod_logs": _f_pod_logs,
    "image_metadata": _f_image_metadata,
    "images_recent": _f_images_recent,
    "experiments_history": _f_experiments_history,
    "experiment_get": _f_experiment_get,
    "tracking_episode": _f_tracking_episode,
    "blacklist_status": _f_blacklist_status,
    "stall_history": _f_stall_history,
    "nodes_search": _f_nodes_search,
    "env_status": _f_env_status,
}

# One line per fetcher — printed in Tier 0 so the AI always knows what exists.
CATALOG_LINES: list[str] = [
    "pod_state — pod status, GPU, cost, runtime, ComfyUI URL, last generation error",
    "gpu_catalog — GPU list + prices (informational; you have NO GPU control)",
    "gpu_preferences — favorites + blacklisted pairs (USER-OWNED, informational)",
    "models_library — the FULL model library, all types, shuffled, with URLs + knowledge lines (FALLBACK — prefer models_search)",
    "models_search — fuzzy ranked search across models + settings; reports total match count",
    "model_get — one model's full record by filename",
    "settings_library — the settings building blocks",
    "guidelines_toc — section list of the guidelines file",
    "guidelines_section — one full verbatim guidelines section by name",
    "guidelines_essential — the [ESSENTIAL] tier lines only",
    "knowledge_toc — the reference manual's section list",
    "knowledge_section — one full verbatim manual section by number/title",
    "taste_profile — the user's full distilled visual taste profile",
    "taste_calibration_log — consent-gated calibration history (states the gate)",
    "feedback_criteria — the per-criterion list the visual analysis predicts against",
    "recipes_list — recipe ids/names only",
    "recipe_get — one full recipe by id/name",
    "queue_state — generation queue jobs",
    "logs_tail — recent app log lines (your own prior turns are filtered out)",
    "pod_logs — archived pod-side logs for a pod",
    "image_metadata — one image's full metadata",
    "images_recent — recent outputs list",
    "experiments_history / experiment_get — experiment groups",
    "tracking_episode — consent-gated episode for one image (states the gate)",
    "blacklist_status — count only (names never shown)",
    "stall_history — stalled URLs for a model filename",
    "nodes_search — custom-node registry lookup",
    "env_status — which API tokens are configured (never the secrets)",
    "web_search / web_fetch / web_node_pack / web_model_info — read-only web lookups (max 3/turn, via the ```web-tool block)",
]

# The request-type map (Tier 0). "Required" = fetch (or explicitly reason why not)
# before acting. The AI may ALWAYS fetch more than the map lists.
REQUEST_TYPE_MAP_LINES: list[str] = [
    "- create image(s): models_search (PREFER this; use models_library only as a FALLBACK if search does not surface what you need), guidelines_essential, guidelines_section \"Prompt design\", guidelines_section \"LoRA usage\", guidelines_section \"Workflow settings (steps / CFG / sampler / resolution)\", taste_profile, pod_state, queue_state",
    "- analyze image(s): taste_profile, image_metadata (if a generated image) — NEVER the model library",
    "- edit guidelines/knowledge/taste/model notes: the EXACT target section first (fetch-before-edit)",
    "- research a model/fact: model_get (if a library model) + web tools",
    "- debug a failure: pod_state, logs_tail, model_get (if model-related)",
    "- app status: pod_state, queue_state",
    "- brainstorm/discuss: none required",
    "- experiment design: models_search (or models_library fallback), taste_profile, guidelines_section Experimentation strategy, experiments_history",
    "- feedback episode: guidelines_section (META-GUIDELINES), taste_profile",
    "- reproduce a named recipe: recipe_get, pod_state",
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

async def run_fetches(fetches: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Execute a list of fetch requests locally.

    Each entry is a single-key dict {"<fetcher>": "<input>"}. Returns
    (combined_text, receipts) where receipts is a list of
    {"fetcher", "query", "count", "chars"} for logging + the UI receipt line.
    Never raises.
    """
    blocks: list[str] = []
    receipts: list[dict[str, Any]] = []
    for item in fetches:
        if not isinstance(item, dict) or not item:
            continue
        name = str(next(iter(item.keys()))).strip()
        query = str(item.get(name) or "")
        fn = FETCHERS.get(name)
        if fn is None:
            text = (f"(unknown fetcher '{name}' — 0. Fetch knowledge_section 'Context fetch' or see the "
                    f"FETCHER CATALOG in your instructions for the valid names.)")
            count = 0
        else:
            try:
                text, count = await fn(query)
            except Exception as exc:  # never let a fetcher break the turn
                logger.warning("[ContextFetch] fetcher %s failed: %s", name, exc)
                text = f"(fetcher '{name}' failed: {exc})"
                count = 0
        chars = len(text)
        logger.info('[ContextFetch] %s query="%s" -> %d results, %d chars', name, query, count, chars)
        receipts.append({"fetcher": name, "query": query, "count": count, "chars": chars})
        header = f'=== {name} "{query}" ({count} result(s)) ===' if query else f"=== {name} ({count} result(s)) ==="
        blocks.append(header + "\n" + text)
    return "\n\n".join(blocks), receipts
