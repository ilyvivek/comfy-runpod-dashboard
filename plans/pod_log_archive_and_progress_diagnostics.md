# Plan — Pod-side log archive + workflow-submission diagnostics

**Written 2026-09-01, session 64 (continued).** This plan addresses the
"ComfyUI accepted the workflow but never started executing it" failure
mode seen in the ~5:50 PM run (pod `abxz5rus111que`, Krea-2 turbo set,
5 LoRAs). The pod-side logs were unrecoverable because RunPod pods are
100% ephemeral (AGENTS.md §4) and the dashboard fetched them on demand
without writing to disk. The next failure of this shape will be just as
hard to diagnose unless we (1) write the pod-side logs to local storage
as they happen, (2) dump a structured "graph fingerprint" at submit
time, and (3) replace the 120 s `listen_progress` watchdog with one
that catches the accept-but-stall case during the whole generation.

All three are PURE ADDITIVE logging — no behavior change, no risk of
introducing a new bug, just making the NEXT failure diagnosable from
`dashboard.log` + the saved pod-side folder.

## What the user asked for

1. "Write pod-side logs to local storage" so they persist after
   termination.
2. "Option A + Option B" (graph-fingerprint log + better watchdog).

## Scope of this plan

- Add `pod_logs_archive.py`: writes every pod-side log to
  `dist/pod_logs/<pod_id>/<timestamp>/<which>.log` while the pod is
  alive.
- Add a graph-fingerprint log call right before
  `ComfyClient.submit_workflow`.
- Replace the 120 s `first_event_timeout` check with a long-window
  watchdog that ALSO names the likely cause in the error message.
- Re-archive pod-side logs on every pod termination AND on every
  boot failure.
- AGENTS.md §10a log hygiene: leave `dist/dashboard.log` untouched for
  now (this is an active diagnostic question, not a confirmed fix).

## Design

### 1. Pod-side log archive (`backend/pod_logs_archive.py`, NEW)

Single-purpose module. Pattern: continuously poll the pod's reporter on
port 8189 and append to local files.

**Path layout** (gitignored alongside `backups/`):

```
dist/pod_logs/<pod_id>/<created_at>/bootstrap.log
dist/pod_logs/<pod_id>/<created_at>/comfyui.log
dist/pod_logs/<pod_id>/<created_at>/download.log
dist/pod_logs/<pod_id>/<created_at>/gpu.log
dist/pod_logs/<pod_id>/<created_at>/ls.log
dist/pod_logs/<pod_id>/<created_at>/meta.json    # pod_id, created_at, prompt_id(s) tried
```

Each run gets a timestamped folder so a new pod is a new folder. The
folder survives the pod termination.

**Lifecycle:**

- `start(pod_id)` is called from `create_pod` (after RunPod returns a
  pod_id) — creates the folder, kicks off a background task that
  polls every 10 s and appends.
- `stop()` is called from `terminate_pod` AND from `_dump_pod_diagnostics`
  (so a failed pod's logs are still archived before the pod dies).
- The background task re-uses the existing `runpod_manager.fetch_pod_logs`
  helper — no new HTTP plumbing.
- "Append only the diff": each poll computes a hash of the pod-side
  log content; if it changed since the last write, append the new
  portion (or rewrite the whole file — small enough; no perf concern).

**Wiring:**

- `backend/runpod_manager.py` `create_pod` → call
  `pod_logs_archive.start(pod_id)`.
- `backend/runpod_manager.py` `terminate_pod` → call
  `pod_logs_archive.stop()` (it fetches one final snapshot before the
  pod disappears, so the archive contains the pod's last words).
- `backend/runpod_manager.py` `_dump_pod_diagnostics` → call
  `pod_logs_archive.flush_now()` so the boot-failure dump is preserved.
- `backend/main.py` shutdown (`on_event("shutdown")`) → call
  `pod_logs_archive.stop_all()` so any in-flight archive stops cleanly.

**.gitignore**: add `pod_logs/` so they're never committed.

**User-visible note (NOT in plan — defer to UI):** no UI changes this
session; the folder is debug-only. Later sessions can add a "View
saved pod logs" panel.

### 2. Graph-fingerprint log (`backend/comfy_client.py`, NEW helper)

A static method on `ComfyClient` that summarises the graph being
submitted and logs it in one line. Called from `submit_workflow`
immediately before the HTTP POST.

```python
@staticmethod
def fingerprint(workflow: dict[str, Any]) -> None:
    """Log a one-line summary of the graph being submitted.

    Future-FAILURE DIAGNOSTIC (added 2026-09-01, seen live 17:51:30
    pod abxz5rus111que): ComfyUI accepted the workflow but never
    emitted any progress event for 13 minutes. The dashboard had no
    record of what graph was submitted, so we couldn't distinguish
    "model load stuck" from "graph structurally invalid" from
    "ComfyUI process died mid-load". This logs the EXACT graph so the
    next failure is diagnosable from dashboard.log alone.
    """
    node_count = len(workflow)
    class_types: dict[str, int] = {}
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        ct = str(node.get("class_type") or "?")
        class_types[ct] = class_types.get(ct, 0) + 1
    # Find the primary KSampler and dump its wiring.
    sampler = next(
        (n for n in workflow.values() if isinstance(n, dict) and "sampler" in str(n.get("class_type", "")).lower()),
        None,
    )
    sampler_summary = "(none)"
    if isinstance(sampler, dict):
        si = sampler.get("inputs", {})
        sampler_summary = (
            f"steps={si.get('steps')} cfg={si.get('cfg')} "
            f"sampler={si.get('sampler_name')}/{si.get('scheduler')} "
            f"denoise={si.get('denoise')}"
        )
    # Find loader nodes and dump their filenames.
    loaders: dict[str, str] = {}
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        ins = node.get("inputs", {})
        for field, key in (
            ("ckpt_name", "checkpoint"),
            ("unet_name", "diffusion"),
            ("clip_name", "clip"),
            ("vae_name", "vae"),
        ):
            if field in ins and isinstance(ins[field], str):
                loaders[key] = ins[field]
    lora_chain = [
        n["inputs"].get("lora_name")
        for n in workflow.values()
        if isinstance(n, dict) and n.get("class_type") == "LoraLoader"
        for k in ["lora_name"]
    ]
    lora_names = [
        v for v in [
            (n.get("inputs") or {}).get("lora_name")
            for n in workflow.values()
            if isinstance(n, dict) and n.get("class_type") == "LoraLoader"
        ] if isinstance(v, str)
    ]
    logger.info(
        "[ComfyClient] GRAPH FINGERPRINT: %d nodes, class_types=%s, "
        "loaders=%s, sampler=%s, lora_chain=%d (%s)",
        node_count, sorted(class_types.items()),
        loaders, sampler_summary, len(lora_names), lora_names,
    )
```

Called from `submit_workflow` (line ~478) right before the HTTP POST.

### 3. Better watchdog (`backend/comfy_client.py` `listen_progress`)

Current state (line 516–573): 120 s `first_event_timeout` is enforced
only when `asyncio.wait_for(ws.recv(), timeout=...)` raises a
`TimeoutError` AND no event has been seen yet. After 120 s the
function raises with a generic "stuck before execution" message.

Two changes:

a. **Tighter first-event timeout** — keep at 120 s for now (matches the
   session 58 fix); add a `no_progress_watchdog` that fires later (e.g.
   5 min after first event) and asks ComfyUI `/system_stats` whether
   the model is still loading (so we can name the cause: "still loading
   X GB / Y min, ETA Z").

b. **Long-window "no progress" detector** — between progress events
   (or between `executing` node switches), if the gap exceeds a
   per-phase limit (e.g. 5 min during model load, 2 min during
   sampling), poll ComfyUI `/system_stats` and surface a clear error
   naming the cause. Drop the watchdog at the FIRST progress event.

```python
# Watchdog helper: returns "still loading" / "still sampling" / "no
# data" with a human-readable cause.
async def _diag_pod_progress_state(self, prompt_id: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=5.0) as hc:
            r = await hc.get(f"{self.base_url}/system_stats")
        if r.status_code != 200:
            return f"system_stats returned HTTP {r.status_code}"
        stats = r.json()
        # ComfyUI's /system_stats carries per-device VRAM stats; if VRAM
        # is climbing, the model is still loading. Format a one-liner.
        vram = []
        for dev in stats.get("devices", []) or []:
            used = dev.get("vram_used", 0) / (1024 ** 3)
            total = dev.get("vram_total", 1) / (1024 ** 3)
            vram.append(f"{used:.1f}/{total:.1f} GB")
        return f"VRAM {', '.join(vram) or 'unknown'}"
    except Exception as exc:
        return f"diag unavailable ({exc.__class__.__name__})"
```

Inside `listen_progress` (between the first-event check and the main
loop), add a parallel watchdog task that, after the first event,
ensures subsequent progress events arrive at least every N seconds
(where N scales with steps: e.g. 30 s + 2 s/step). If the gap exceeds
N, fire the diag helper and raise a clear error.

### 4. Wire archive into the live-download poller (optional)

`runpod_manager._watch_live_downloads_loop` (session 61) already
polls the pod-side `/downloads` endpoint while a pod is alive. Reuse
the same pattern for the archive: a single background task polls
everything (`/alllogs`, `/dllog`, `/gpulog`, `/comfylog`,
`/bootstraplog`) every 10 s while the pod is alive, and writes the
diff to the archive folder. No new HTTP plumbing.

## Files to touch

- **NEW** `backend/pod_logs_archive.py` — the archive module.
- `backend/runpod_manager.py` — `create_pod` calls `archive.start()`;
  `terminate_pod` calls `archive.stop()`; `_dump_pod_diagnostics`
  calls `archive.flush_now()`.
- `backend/main.py` — `on_event("shutdown")` calls `archive.stop_all()`;
  existing `pod_logs` GET endpoint stays as-is (still serves from
  port 8189, but the archive is the durable copy).
- `backend/comfy_client.py` — add `fingerprint(workflow)`; call from
  `submit_workflow`; replace 120 s watchdog with the long-window
  watchdog + `system_stats` diag helper.
- `.gitignore` — add `pod_logs/`.
- `scripts/build_exe.bat` — no change (PyInstaller already bundles
  `backend/`; the new module is picked up automatically).
- `dist/dashboard.log` — NOT touched (rule 10a: never delete a log
  documenting an unresolved problem; this is exactly such a moment).
- `HANDOFF.md` — update §2 / §3 with the new "USER MUST VERIFY" steps
  at the end.

## Workflow

1. Confirm plan with user (this document).
2. Switch to Code mode.
3. Implement archive module + wire it in.
4. Implement fingerprint helper + call from submit.
5. Implement the long-window watchdog + `system_stats` diag helper.
6. Update `.gitignore`.
7. `py_compile` check on every modified Python file.
8. Rebuild the exe: `scripts\build_exe.bat` (one run at the end per
   rule 4).
9. Update `HANDOFF.md` §3 with the new verification steps.
10. Commit + push (rule 1).

## Test plan (USER runs, per AGENTS.md 8a — AI does not launch pods)

After the exe is rebuilt:

- Step → Start a pod (any recipe), let it boot, generate once, then
  terminate.
- Expected → `dist/pod_logs/<pod_id>/<timestamp>/` contains
  `bootstrap.log`, `comfyui.log`, `download.log`, `gpu.log`,
  `ls.log`, `meta.json`. `dashboard.log` has
  `[PodLogsArchive] Started archiving for pod X` at create,
  `[PodLogsArchive] Stopped archiving for pod X (final snapshot
  fetched)` at terminate.
- What failure looks like → folder missing → archive task didn't
  start; `dashboard.log` has no `PodLogsArchive` lines → wiring missed
  a call site; archive contents older than the last generate → the
  background task stalled (check exit conditions).

- Step → Force the failure mode: launch the same Krea-2 turbo + 5
  LoRAs set the user ran at 5:50 PM and watch the log.
- Expected → `[ComfyClient] GRAPH FINGERPRINT: 14 nodes,
  class_types=[('CLIPLoader', 1), ('CLIPTextEncode', 2),
  ('EmptyLatentImage', 1), ('KSampler', 1), ('LoraLoader', 5),
  ('SaveImage', 1), ('UNETLoader', 1), ('VAEDecode', 1),
  ('VAELoader', 1)], loaders={...}, sampler=steps=25 cfg=7
  sampler=dpmpp_2m/karras denoise=1.0, lora_chain=5 ([...])`
  appears within ~2 s of pressing Generate.
- Failure → fingerprint missing → the new helper isn't called;
  fingerprint shows class_types without LoraLoader → `insert_lora_chain`
  was skipped (server `is_recipe` was true by mistake); fingerprint
  shows the same LoRA name twice → the double-insert bug is back.

- Step → Same pod, watch the watchdog behaviour.
- Expected → if the model load takes > 2 min, a
  `[ComfyClient] Progress stalled: 0/25 steps for 130 s, model VRAM
  3.2/24 GB (loading)` line appears; if it stays stalled > 5 min the
  generate raises `RuntimeError("Progress stalled at X/Y for Z s;
  ComfyUI reports VRAM ...; usually means ...; terminate and retry")`.
- Failure → no watchdog log → the new code path didn't run; the
  watchdog fires but doesn't fetch `/system_stats` → diag helper
  threw silently (check the try/except).

## Risk assessment

- **Archive module**: pure additive writes, never raises, no new HTTP
  plumbing. Worst case: a bug causes one log file to be skipped for
  a session — no impact on pod operation.
- **Fingerprint log**: one extra log line per generate. No behavior
  change.
- **Watchdog**: replaces an existing watchdog that already raises on
  stall. The new version raises SOONER in some edge cases (a stalled
  pod that emits one fake `executing` event and then hangs). That is
  the desired behaviour (the user wants this caught), not a
  regression.
- **No exe rebuild needed?** Per AGENTS.md §4: exe IS rebuilt at the
  end of this task because backend/ files are bundled. Confirmed.