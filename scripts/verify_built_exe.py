"""Verify the freshly-built exe actually contains the expected fix markers.

This is a REAL gate (exit code 1 on any missing marker), not just a dump.
It guards against the stale-bundle failure mode documented in HANDOFF: a
PyInstaller build cache can serve a stale .pyc, so the exe silently ships
old code while the source tree has the fix. Every time a fix is made to a
bundled module, add its marker(s) to the CHECKS dict below.

Markers are string constants / co_names inside the module's compiled code
object, extracted from the exe's PYZ archive.
"""
import sys
from PyInstaller.archive.readers import CArchiveReader

EXE = "dist/ComfyRunPodDashboard.exe"

# module -> list of (label, marker, kind) where kind is "string" (a substring
# of any string constant) or "name" (a co_names entry anywhere in the module).
CHECKS: dict[str, list[tuple[str, str, str]]] = {
    # 2026-12-22 (commit 7306468): single-instance mutex in the entry script (stored outside the PYZ).
    "desktop_app": [
        ("single-instance mutex (2026-12-22)", "Single-instance mutex could not be created", "string"),
    ],
    "backend.comfy_mirror": [
        ("HF ComfyUI source mirror (2026-12-18)", "HuggingFace copy updated:", "string"),
    ],
    "backend.pod_logs_archive": [
        ("full pod boot log relayed to dashboard.log (2026-12-19)", "BOOT TIMELINE SUMMARY", "string"),
    ],
    # NOTE (fix 2026-09-23): a dict literal with a DUPLICATE module key silently
    # keeps ONLY the last entry — earlier markers were never checked (seen live:
    # new agent_loop/assistant markers were added to the FIRST entry and the
    # build gate never ran them). Each module key now appears EXACTLY ONCE.
    "backend.generation_queue": [
        # 2026-10-02 (reference-image feature): a job carries a reference image.
        ("reference-image job field (2026-10-02)", "reference_image", "string"),
        ("AI-designed colour grade step (2026-12-21)", "[VideoGrade] Job %s: %s -> %s", "string"),
        # 2026-11-24 (opening-image rule): a MiniMax H3 video whose opening image
        # failed or is missing does NOT fall back to text-to-video - the job fails.
        ("video opening-image hard fail (2026-11-24)", "no completed image job for that scene", "string"),
        ("queue skips duplicate visibility wait (2026-11-24)", "skip_model_presence_check", "string"),
        # 2026-10-02 ("images with other people"): a job carries an ORDERED list of
        # the real people to place in the image.
        ("face-identities job field (2026-10-02)", "face_identities", "string"),
        # 2026-09-27 (fix, seen live): the queue no longer treats "the file never
        # appeared on a pod that is gone" as a dead URL — it skips the repair
        # entirely when no pod is running.
        ("no-pod guard before URL repair (2026-09-27)", "NOT repairing any URL (a missing file on a gone pod is not a dead link)", "string"),
        # 2026-09-24 (Mods_to_make.md "Now" line 5, user mandate): the
        # duplicate-generation guard was REMOVED — a duplicate when there
        # should not be one is a failure of the AI agent and its instructions,
        # never something the app blocks. NEGATIVE CHECK: the OLD guard strings
        # must be ABSENT from the bundled module. A stale .pyc would still
        # carry them, so this absence IS the freshness proof for this module.
        ("duplicate guard REMOVED (2026-09-24)", "DUPLICATE GENERATION REJECTED", "absent"),
        # 2026-09-27 (Mods_to_make.md line 9): the queue-drain auto-terminate is
        # now a user toggle (default ON).
        ("auto-terminate on drain toggle (2026-09-27)", "Auto-terminate on queue drain", "string"),
        # 2026-09-28 (Mods_to_make.md line 3, seen live 14:08 run): the settle
        # guard no longer blocks on a stale "active" entry with no real progress
        # (218/0 MB at 0 MB/s) — the job submits as soon as ComfyUI is ready.
        ("phantom-download guard (2026-09-28)", "Ignoring a STALE 'active' download entry for", "string"),
        # 2026-09-28: a pod-side download FAILURE now fails the job fast with the
        # real reason instead of waiting out the 5-minute visibility timeout.
        ("failed-download fast fail (2026-09-28)", "The pod could not download %d model file(s) this job needs", "string"),
        ("failed-downloads helper (2026-09-28)", "_failed_downloads_for", "name"),
        # 2026-09-28: the job waits for a REAL pod before touching models (the
        # old path died instantly with "Live download failed: None").
        ("wait for real pod before models (2026-09-28)", "has models to place but no pod is up", "string"),
        # 2026-09-29 (speed): a tiny 1-step warmup preloads the models into VRAM
        # the moment ComfyUI is ready, overlapping the model load with the
        # queue's own model check + the real workflow build.
        ("warmup preload (2026-09-29)", "Warmup submitted (prompt_id=%s) to preload the models into VRAM", "string"),
        # 2026-09-29 (speed): the model-visibility check asks ComfyUI once per
        # TYPE instead of once per model.
        ("parallel visibility check (2026-11-24)", "checked %d model type(s) for visibility (parallel", "string"),
        # 2026-10-01 (user decision, seen live 16:24 run): the pod-disk reclaim
        # is now ON-DEMAND — it never deletes a kept pod's models just because a
        # job finished; it frees space only when a live download would not fit.
        ("on-demand disk reclaim (2026-10-01)", "no reclaim needed, keeping every model on the pod", "string"),
        ("disk-room pre-check (2026-10-01)", "_ensure_disk_room", "name"),
        # NEGATIVE CHECK: the OLD eager reclaim log (deleted the moment a job
        # finished) must be ABSENT — a stale .pyc would still carry it.
        ("eager reclaim removed (2026-10-01)", "Reclaimed %d model file(s) from the pod disk (no pending job needs them)", "absent"),
        # 2026-10-01 (user decision): a queued job on a REUSED pod that needs
        # more VRAM than the running GPU has now warns LOUDLY (never kills).
        ("vram pre-flight warning (2026-10-01)", "needs ~%.1f GB of VRAM but the running GPU", "string"),
        # 2026-11-28 (report "Auto fix inappropriately"): a deliberate pod stop
        # (user Terminate / Retry button / exit failsafe / idle watchdog) marks
        # the job cancelled and SKIPS the AI self-correct.
        ("deliberate-stop skips AI self-correct (2026-11-28)", "stopped because the pod was terminated on purpose", "string"),
        # 2026-12-14: Use VS Code for Agent persisted setting.
        ("use_vscode_agent setting key (2026-12-14)", "use_vscode_agent", "string"),
        ("queue generation timing tracking (2026-12-15)", "record_generation_timing", "name"),
    ],
    "backend.characters": [
        # 2026-09-27 (Mods_to_make.md line 11): saved "locked person" characters.
        ("characters module (2026-09-27)", "Created character", "string"),
        ("character name suggestion (2026-09-27)", "Suggested name", "string"),
        # 2026-09-27 (user decision): a body type's name is a descriptive LABEL,
        # not a person name.
        ("body type name label (2026-09-27)", "You label body types", "string"),
        ("character revert (2026-09-27)", "Reverted character", "string"),
        # 2026-09-27 (physique-LoRA feature): the pinned base-model family field.
        ("character base family (2026-09-27)", "base_family", "string"),
        # 2026-09-27 (fix, seen live): the AI's compact string physique-LoRA form
        # is normalized to the object form (url preserved) — and the log lines no
        # longer contain a non-ASCII arrow that crashed the update with HTTP 500.
        ("physique lora normalization (2026-09-27)", "Normalize a physique_loras list to the canonical object form", "string"),
        # 2026-09-27 (user request): the redundant prompt_template field was
        # removed — a character now carries ONE locked appearance block, and the
        # AI copies it verbatim and appends the scene. The migration drops the
        # old field from stored records + history snapshots.
        ("prompt_template migration (2026-09-27)", "_migrate_drop_prompt_template", "name"),
        ("prompt_template migration log (2026-09-27)", "appearance is now the single locked block", "string"),
        # 2026-09-27 (fix, seen live): the AI sent physique_loras as ONE
        # comma-separated STRING and the normalizer returned [] for any non-list,
        # silently wiping the stored LoRAs (Sienna lost hers). A string is now
        # split on commas into entries.
        ("physique_loras comma-string split (2026-09-27)", "Split a comma-separated physique_loras string", "string"),
        # 2026-09-27 (fix, seen live): a NEGATIVE strength ("@-2") was misread as
        # a range and dropped; a single float is now tried first.
        ("physique_loras negative strength (2026-09-27)", "Could not parse physique-LoRA strength", "string"),
    ],
    "backend.logging_utils": [
        # 2026-09-27 (fix, seen live): a non-ASCII char in a log line crashed a
        # request with HTTP 500 — the console streams are now UTF-8 and a handler
        # failure can never propagate into application code.
        ("stream encoding hardening (2026-09-27)", "harden_stream_encoding", "name"),
        ("stream encoding hardening doc (2026-09-27)", "Make logging bulletproof against non-ASCII characters", "string"),
    ],
    "backend.body_types": [
        # 2026-09-27 (Mods_to_make.md line 11): saved "locked physique, free person" body types.
        ("body types module (2026-09-27)", "Created body type", "string"),
        ("body type revert (2026-09-27)", "Reverted body type", "string"),
        # 2026-09-27 (physique-LoRA feature): the pinned base-model family field.
        ("body type base family (2026-09-27)", "base_family", "string"),
        # 2026-09-27 (user decision): a body type's physique is the EIGHT
        # body-part attributes (arms, breasts, waist, back, glutes, thighs,
        # hamstrings, calves) — free-text each, no subattributes/negatives.
        ("body type 8 physique attributes (2026-09-27)", "hamstrings", "string"),
        # 2026-09-27 (fix, seen live): the shared physique-LoRA normalizer.
        ("body type trained lora field (2026-11-26)", "body_lora", "string"),
        # 2026-10-02 (Stage 5 gap fix): a body type can carry a reference image
        # (a stored picture of its physique).
        ("body type reference image (2026-10-02)", "reference_image", "string"),
    ],
    "backend.comfy_client": [
        # 2026-12-22 (commit 80c548b): stall checks use pod evidence (GPU busy / VRAM / log growth), not a silence timer.
        ("evidence-based stall check (2026-12-22)", "DEAD_EVIDENCE_SECONDS", "name"),
        ("ws reconnect while pod running (2026-12-21)", "still running on the pod", "string"),
        # 2026-11-27 (graph pre-flight): the full /object_info read used to
        # confirm a graph's node classes exist on the pod before a paid run.
        ("object_info pre-flight read (2026-11-27)", "node-schema pre-flight will be skipped", "string"),
        # 2026-10-02 (reference-image feature): the client can upload a local
        # picture to the pod's ComfyUI input folder for img2img.
        ("reference-image upload (2026-10-02)", "Uploaded reference image", "string"),
        # 2026-09-25 (bug fix, seen live run ag_49b75d7b711d): the AI wrote
        # scheduler 'sgmuniform' (ComfyUI requires 'sgm_uniform') and the whole
        # workflow was rejected with HTTP 400. submit_workflow now normalizes
        # sampler/scheduler values against the pod's real /object_info enums
        # BEFORE the POST.
        ("sampler/scheduler enum normalization (2026-09-25)", "normalized '%s' -> '%s'", "string"),
        ("sampler/scheduler enum fallback (2026-09-25)", "matches NO allowed option", "string"),
        # 2026-09-25 (user-approved blind-spot fix): per-LoRA strengths — the
        # chain can hold an NSFW enforcer at 0.8 while a tested slider LoRA
        # rides at its own value (negative values allowed).
        ("per-LoRA strengths in chain (2026-09-25)", "PER-LORA STRENGTHS (2026-09-25", "string"),
        ("submit_workflow returns prompt_id (2026-09-13)", "Workflow submitted. prompt_id=%s", "string"),
        ("listen_progress prompt_id guard (2026-09-13)", "Internal error: listen_progress was called without a prompt_id", "string"),
        ("false-stall /history guard (2026-09-13)", "treating as success, not a stall", "string"),
        ("_prompt_completed helper (2026-09-13)", "_prompt_completed", "name"),
        ("honest stall message (2026-09-13)", "The pod did not report completion for this prompt", "string"),
        # 2026-09-24 (seen live: 10+ pods failed instantly — "clip input is
        # invalid: None" — but the error event raced past the stream connect,
        # so the dashboard mislabeled each instant failure a 120 s "stall").
        ("pre-connect /history failure check (2026-09-24)", "ALREADY FAILED on the pod before the progress stream connected", "string"),
        ("real-error guard in stall watchdog (2026-09-24)", "ComfyUI execution error (from /history)", "string"),
        ("_prompt_history_status helper (2026-09-24)", "_prompt_history_status", "name"),
        # 2026-09-26 (user request): the executing event carries the node's
        # class_type so the dashboard shows "Running node 3 (KSampler)".
        ("node class name on executing (2026-09-26)", "node_class", "string"),
        # 2026-11-24 (lost 30-second clip): the result fetch retries a pod that
        # briefly answers 502 instead of failing the run on ONE answer, and a
        # dead ComfyUI's finished segments are rescued from the pod disk.
        ("result-fetch retry (2026-11-24)", "Result fetch for prompt %s failed on attempt", "string"),
        ("finished-segment rescue (2026-11-24)", "Rescuing %d finished segment(s) from the pod disk", "string"),
        ("rescued segment name prefix (2026-11-24)", "ComfyRunPod_seg", "string"),
    ],
    "backend.time_lock": [
        # 2026-10-02 (Mods_to_make.md line 9): the app is usable only
        # 6:00pm-9:00pm America/Chicago; internet time first, native clock
        # fallback, FAIL-OPEN when unverifiable, plus a watchdog.
        ("time-lock window (2026-10-02)", "America/Chicago", "string"),
        ("time-lock fail-open (2026-10-02)", "staying unlocked (fail-open)", "string"),
        ("time-lock watchdog (2026-10-02)", "terminating every pod", "string"),
        # 2026-10-02 (user: "make the app 24hrs"): the window is now 0-24, so the
        # app NEVER locks. Putting the two constants back to 18/21 restores 6-9pm.
        ("time-lock 24-hour window (2026-10-02)", "WINDOW CHANGED TO 24 HOURS", "string"),
    ],
    "backend.speed_switches": [
        ("speed switches loader (2026-12-23)", "load_speed_switches", "name"),
        ("H3 speed: sparse attention + EasyCache patches (2026-12-24)", "apply_h3_model_patches", "name"),
        ("H3 speed: int8 VAE swap (2026-12-24)", "swap_h3_vae_in_models", "name"),
        ("H3 speed: CUDA graphs drops autotune (2026-12-24)", "fast_values_for", "name"),
        ("H3 speed: BlockSparseAttention node (2026-12-24)", "BlockSparseAttention", "string"),
    ],
    "backend.runpod_manager": [
        ("restored venv repair check (2026-12-24)", "checked the restored Python environment against ComfyUI", "string"),
        ("SageAttention launch flag (2026-12-23)", "SAGE: sageattention installed and imports fine", "string"),
        ("pod version log (2026-12-24)", "[bootstrap] VERSIONS:", "string"),
        ("cu130 over the base python (2026-12-23)", "TORCH: cu130 over the base python - started", "string"),
        ("uv torch installer with pip fallback (2026-12-23)", "torch_install()", "string"),
        ("learned video bytes/token (2026-12-25)", "Video VRAM sizing using learned", "string"),
        ("overlapped ComfyUI launch during downloads (2026-12-21)", "overlapped with model downloads", "string"),
        ("Wan 2.2 MoE sequential VRAM sizing (2026-12-21)", "Wan 2.2 MoE sequential experts", "string"),
        ("HF relative redirect urljoin (2026-12-21)", "urljoin", "name"),
        # 2026-12-18 (cheap GPUs fail to start): ComfyUI source fetch starts at second 0
        # and races GitHub against the user's private HuggingFace copy.
        ("ComfyUI source prefetch race (2026-12-18)", "ComfyUI source PREFETCH won by", "string"),
        # 2026-11-29 (CUDA fix for Blackwell): each pod carries the torch variant
        # for ITS GPU family; the bootstrap builds/uses a per-family venv on the
        # volume and launches ComfyUI with it (cu13 = torch 2.9.0+cu130 for
        # Blackwell sm_120; cu128 = the base image's proven stack for everything
        # else). Without this, Blackwell hangs at "Model Initializing ... 0%".
        ("fast-boot torch-variant helper (2026-11-29)", "_torch_variant_for_gpu", "name"),
        ("fast-boot cu13 torch pin (2026-11-29)", "torch==2.9.0 torchvision==0.24.0", "string"),
        ("fast-boot family venv build log (2026-11-29)", "TORCH: building the $TORCH_VARIANT Python environment", "string"),
        # 2026-11-26 (wetness LoRA 403 fix, seen live 2026-11-25): the LIVE
        # download path now pre-resolves a Civitai/HuggingFace link to its final
        # CDN address (like the launch path) instead of sending the raw link, so
        # the pod's aria2c never has to follow a Civitai 307 redirect (which was
        # rejected with HTTP 403 and left the model missing).
        ("live-download URL pre-resolve (2026-11-26)", "Resolved Civitai URL for live download", "string"),
        # 2026-11-23 (video first-try fix): every pod launch now appends the
        # VideoHelperSuite pack so the video graphs' VHS_VideoCombine is always
        # installed at boot (the 409-into-empty-self-correct failure, seen live).
        ("video pack always-install (2026-11-23)", "video pack always installed", "string"),
        # 2026-11-24 (price guard): the ladder refuses to deploy above the user's
        # per-hour cap, and retries a proven sold-out GPU before escalating.
        ("price guard refuses overspend (2026-11-24)", "Price guard: launch REFUSED", "string"),
        ("proven-GPU capacity retry (2026-11-24)", "is a PROVEN GPU (score %.2f) that is only sold out right now", "string"),
        # 2026-10-02 (Mods_to_make.md line 17): terminate EVERY pod on the
        # account (session + strays) on app close / the 9pm lock.
        ("terminate-all-pods (2026-10-02)", "terminate_all_pods", "name"),
        ("terminate-all-pods log (2026-10-02)", "terminate_all_pods (%s): terminated", "string"),
        # 2026-09-28 (Mods_to_make.md line 5): the GPU launch-order report for the
        # generation card's GPU button (the exact attempt order + the full ranked
        # catalog).
        ("gpu launch-order report (2026-09-28)", "launch_order_report", "name"),
        ("gpu launch-order report doc (2026-09-28)", "The GPU launch-order report for the generation card's GPU button", "string"),
        # 2026-10-01 (user decision): the pod's REAL disk usage is polled from
        # the reporter's /disk endpoint and stored on PodState (the generation
        # card's disk line + the queue's on-demand reclaim read it).
        ("pod disk poll (2026-10-01)", "_poll_disk", "name"),
        ("pod disk state fields (2026-10-01)", "disk_free_gb", "string"),
        # 2026-10-01 (fix, seen live 16:28 run): a model already downloading on
        # the pod is SKIPPED instead of queued again (the same 8 models were
        # queued 3x, restarting in-flight downloads).
        ("duplicate download skip (2026-10-01)", "is ALREADY downloading on pod", "string"),
        # 2026-10-01 (second-generation failure, seen live 18:58 run pod
        # 2587nl17iwjrpq): the live-download request now VERIFIES the pod
        # actually accepted it (the pod's /download route was missing, so the
        # request fell through to a catch-all that returned HTTP 200 and the
        # app logged a FALSE success) + an in-flight dedupe stops the same file
        # being queued several times within milliseconds.
        ("live download accepted check (2026-10-01)", "was NOT accepted by the pod", "string"),
        ("live download in-flight dedupe (2026-10-01)", "skipped (in-flight dedupe)", "string"),
        # 2026-09-29 (speed): the resolved-URL cache (the bootstrap pass and the
        # size pass share ONE resolution) and the measured-size persistence
        # (future launches skip the size HEAD). Markers are the getattr string
        # literals (a # comment is NOT a compiled constant).
        ("resolved-url cache (2026-09-29)", "_resolved_url_cache", "string"),
        ("persist measured sizes (2026-09-29)", "_pending_sizes", "string"),
        # 2026-09-24 (Mods_to_make.md line 19): stray-pod scanner — READ-ONLY
        # account pod list + one-pod termination for pods the session does not
        # own (seen live need: the user had to open the RunPod console to
        # check for stray billing).
        ("stray-pod scanner list (2026-09-24)", "Pod scan: %d pod(s) on the account", "string"),
        # 2026-09-26 (user request): the boot-progress event carries the model
        # count so the dashboard can show "3 of 5 models".
        ("boot model count in progress (2026-09-26)", "files_total", "string"),
        ("stray-pod terminate guard (2026-09-24)", "That is this app session's own pod", "string"),
        # 2026-11-26 (user decision): training pods get a 5-minute boot budget.
        ("training pod boot budget (2026-11-26)", "s base + %.0f s for %.0f MB of model downloads", "string"),
        ("deploy ladder walks past transient RunPod errors (2026-09-13)", "hit a TRANSIENT RunPod error", "string"),
        ("per-job VRAM floor (2026-09-21)", "Per-job VRAM floor", "string"),
        # 2026-10-01 (plumbing): the VRAM floor sizes for the job's ACTUAL
        # canvas when the caller knows it (the AI may now choose the size).
        # MARKER LESSON: a parameter name lives in co_varnames and a type
        # annotation is not a string constant — the marker is the real log line.
        ("per-job resolution VRAM floor (2026-10-01)", "VRAM floor sized for the job's ACTUAL canvas", "string"),
        ("baked-image disk budget (2026-09-22)", "occupies ~%.1f GB of the container disk", "string"),
        ("honest baked stage label (2026-09-22)", "ComfyUI already installed (pre-built image)", "string"),
        ("no-setup-progress warning (2026-09-22)", "has produced NO setup progress after", "string"),
        ("bootstrap disk diagnostics (2026-09-22)", "Disk space after downloads:", "string"),
        # SESSION 93 (2026-09-22): the ComfyUI source is fetched as a TARBALL
        # first (one HTTP GET from GitHub's codeload CDN) with the original
        # `git clone` kept as the last-resort fallback — the fix for the stalled
        # "Cloning into '/ComfyUI'..." boots (4 of the last 7 toggle-OFF
        # launches never booted).
        ("tarball-first ComfyUI source (2026-09-22)", "codeload.github.com/comfyanonymous/ComfyUI/tar.gz", "string"),
        ("ComfyUI git-clone fallback kept (2026-09-22)", "could not obtain ComfyUI (tarball + git clone both failed)", "string"),
        ("boot-phase timing lines (2026-09-22)", "[bootstrap] TIMING: ComfyUI source ready at", "string"),
        ("comfy source elapsed heartbeat (2026-09-22)", "/tmp/comfy_phase.txt", "string"),
        ("parallel model-size HEADs (2026-09-22)", "_model_size_cache", "string"),
        # SESSION 93 (2026-09-22): the pip install now runs in the BACKGROUND
        # so it overlaps the ~19.5 GB of model downloads instead of adding to
        # them (the two costs used to be serial and pushed a healthy boot past
        # the 5-minute budget).
        ("pip install overlapped with downloads (2026-09-22)", "ComfyUI deps install STARTED in the background", "string"),
        ("pip install awaited before ComfyUI, non-fatal since 2026-11-29", "pip install of ComfyUI requirements FAILED or timed out", "string"),
        ("install marker write can no longer fail the pip step (2026-12-19)", 'mkdir -p "$(dirname "$VENV_MARKER")"', "string"),
        # 2026-09-24 (user request): GPU blacklist + stats hooks.
        ("deploy ladder blacklist filter (2026-09-24)", "user-blacklisted GPU+cloud pairs, never attempted", "string"),
        # 2026-09-27 (user mandate): the ladder is ordered by the measured GPU
        # performance score (the favorites list was removed).
        ("deploy ladder performance order (2026-09-27)", "GPU performance order (after your manual pick)", "string"),
        # The wedge-guard string sits in the SAME edited block as the
        # pair_key-as-_pair_key import fix, so its presence proves the fresh
        # module (whole-file compile) is bundled. The import statement itself
        # has NO string constant ("pair_key as _pair_key" is source text; the
        # bound name is a co_varnames local the walker never collects) — a
        # marker for it can NEVER pass (marker lesson 2026-09-24).
        ("ladder-prep wedge guard (2026-09-24)", "pod-state guard reset so the app can never wedge", "string"),
        ("gpu stats launch hook (2026-09-24)", "GPU stats launch record failed", "string"),
        ("gpu stats boot hook (2026-09-24)", "GPU stats boot record failed", "string"),
        # 2026-09-23 (Mods_to_make.md "Now"): second-precision runtime so the
        # dashboard's "Active time" line can show mm:ss.
        ("second-precision runtime for mm:ss (2026-09-23)", "runtime_seconds", "string"),
        # 2026-09-24 (Mods_to_make.md "Now"): the ephemeral-template HTTP-500
        # (RunPod "Error saving template") is retried with backoff — seen live
        # killing a whole 5-image batch plan.
        ("template-500 retry with backoff (2026-09-24)", "Retrying ephemeral template creation", "string"),
        # 2026-09-30: the retry was extended to 5 attempts (3/6/12/24 s) after
        # the 09-30 outage kept 500-ing for minutes; the payload size is now
        # logged with every failure.
        ("template-500 retry exhausted message (2026-09-30)", "failed after 5 attempts", "string"),
        ("template payload size log (2026-09-30)", "payload %d bytes", "string"),
        # 2026-09-30: the status reporter is embedded gzip+base64 (34 KB ->
        # 12 KB) so the launch payload no longer trips RunPod's template-save
        # 500 on big model queues; the light turns RED on a template failure.
        ("bootstrap helper gzip embedding (2026-09-30)", "PODSTATUSB64EOF", "string"),
        ("template-failure red light (2026-09-30)", "Launch template FAILED:", "string"),
        # 2026-11-25 (seen live): a 17-model video experiment produced a ~65 KB
        # bootstrap script and RunPod refused the template (HTTP 400). The WHOLE
        # script is now gzip+base64'd (decoded to /tmp/boot.sh on the pod), plus a
        # local too-large guard that names the cause instead of a bare 400.
        ("bootstrap whole-script gzip embedding (2026-11-25)", "BOOTB64EOF", "string"),
        ("template payload too-large guard (2026-11-25)", "The launch payload is TOO LARGE", "string"),
        # 2026-09-24 (Mods_to_make.md "Now"): tarball outcome diagnostics — the
        # bootstrap pushes success/failure/fallback status details so the
        # ComfyUI-source phase is visible in dashboard.log (was lost to rotation).
        ("tarball success detail (2026-09-24)", "ComfyUI source fetched via tarball", "string"),
        ("tarball failure diagnostic (2026-09-24)", "ComfyUI tarball attempt $attempt FAILED", "string"),
        ("git-clone fallback diagnostic (2026-09-24)", "using the git clone fallback", "string"),
        # 2026-09-28 (Mods_to_make.md line 3): the live-download early return now
        # carries the plural `errors` key (the queue logged "None" before).
        ("live download key consistency (2026-09-28)", "No pod is running to download onto (the pod was terminated or never started).", "string"),
        # 2026-09-28: the ladder relays which option it is trying (the boot light
        # no longer looks frozen on "Launch template created").
        ("ladder progress relay (2026-09-28)", "Trying ", "string"),
        ("exhausted launch stage (2026-09-28)", "No GPU available (", "string"),
        ("sold-out launch stage (2026-09-28)", "sold out (no capacity)", "string"),
        # 2026-11-21 (RunPod REST v1 retired 2026-11-15; its DNS answers NXDOMAIN
        # and broke every launch with "getaddrinfo failed"): the app now talks to
        # REST v2 — the v2 base URL and the nested pod create body
        # (gpu{id,count}/cloud/disk/env/startJupyter; no volume/public-IP fields;
        # list responses wrapped+paged; status/startedAt renames).
        ("REST API v2 base URL (2026-11-21)", "https://api.runpod.io/v2", "string"),
        ("REST v2 pod deploy body (2026-11-21)", "startJupyter", "string"),
        # 2026-11-27 (report "GPU race table"): the race relays WHICH pod won and
        # why each loser lost, so the in-app log can show the outcome.
        ("race results relay (2026-11-27)", "SELECTED — highest-scoring pod that accepted", "string"),
        ("per-pod boot-stats dedupe (2026-12-13)", "skipping duplicate boot record", "string"),
        ("per-pod boot-failure dedupe (2026-12-13)", "skipping duplicate boot failure record", "string"),
        ("pod ca-certificates refresh (2026-12-13)", "ca-certificates", "string"),
        ("boot stats scoped to runpod_pod only (2026-12-15)", "_is_runpod_pod", "varname"),
        ("bootstrap skips apt when tools installed (2026-12-15)", "Download tools already installed", "string"),
        ("modal gpu order planner (2026-12-15)", "_plan_modal_gpu_order", "name"),
    ],
    "backend.image_builder": [
        ("GHCR image size query (2026-09-22)", "_ghcr_image_size_gb", "name"),
        ("baked-image extracted-size estimate (2026-09-22)", "base_image_size_gb", "name"),
        ("base image size backfill (2026-09-22)", "Backfilled the base image size", "string"),
    ],
    "backend.model_hosting": [
        # SESSION 100b (2026-09-23): Zenodo + Cloudflare R2 hosting providers —
        # the stall popup can upload a stalled model to the user's own free
        # hosting so future pods download from a stable direct link.
        ("Zenodo re-hosted metadata string (2026-09-23)", "re-hosted by the Comfy RunPod Dashboard", "string"),
        ("Zenodo size check before publish (2026-09-23)", "Zenodo size check FAILED before publish", "string"),
        ("Zenodo direct link format (2026-09-23)", "/files/", "string"),
        ("R2 multipart upload (2026-09-23)", "multipart_chunksize", "string"),
        ("R2 size warning (2026-09-23)", "free tier holds", "string"),
        ("provider routing helper (2026-09-23)", "_upload_to_provider", "name"),
        ("Civitai re-host auth fix (2026-09-23)", "Re-host download for", "string"),
        ("Civitai re-host resolver use (2026-09-23)", "resolve_final_download_url", "name"),
        ("Zenodo streamed PUT fix (2026-09-23)", "STREAMED (2026-09-23 fix", "string"),
        ("Re-host progress events (2026-09-23)", "download_done", "string"),
    ],
    "backend.civarchive": [
        # 2026-09-23 (user mandate): civarchive.com mirrors are the FIRST stop
        # in every model-URL search — strict EXACT-filename match only.
        ("civarchive mirror search (2026-09-23)", "mirror URL(s) for", "string"),
        ("civarchive strict-match guard (2026-09-23)", "strict-match mandate", "string"),
        # 2026-09-24 (Mods_to_make.md line 3): NAME-based fallback — the exact
        # filename misses models archived under their human name (seen live:
        # realismByStableYogi found manually by name, 0 by filename).
        ("civarchive name-based fallback (2026-09-24)", "Name fallback for", "string"),
        ("civarchive name query derivation (2026-09-24)", "no usable name tokens", "string"),
        # 2026-09-27 (fix, seen live): find_model_url only returns a mirror on a
        # host the agent's add_model guard ACCEPTS (the shared ALLOWED_MODEL_HOSTS
        # list), so the repair tool never SAVES a URL the agent will later REJECT.
        ("civarchive mirror host filter (2026-09-27)", "is_allowed_model_host", "name"),
    ],
    "backend.url_repair": [
        # 2026-09-27 (user mandate): VERIFY-BEFORE-REPAIR — a model is only
        # repaired when its CURRENT url is proven dead (404/410); a URL that
        # verifies alive is left completely untouched.
        ("verify-before-repair guard (2026-09-27)", "but its URL is ALIVE", "string"),
        # 2026-09-27 (fix, seen live): the SINGLE SOURCE OF TRUTH for which
        # hosts a model may be pulled from — shared by the agent's add_model
        # guard AND the civarchive mirror resolver, so the repair tool can never
        # save a URL the agent will reject. ModelScope was added (user mandate).
        ("shared model-host allowlist (2026-09-27)", "ALLOWED_MODEL_HOSTS", "name"),
        ("model-host allowlist helper (2026-09-27)", "is_allowed_model_host", "name"),
        ("modelscope host allowed (2026-09-27)", "modelscope.ai", "string"),
        # 2026-11-26: the app's own trained-LoRA Zenodo fallback must be accepted.
        ("zenodo host allowed (2026-11-26)", "zenodo.org", "string"),
    ],
    "backend.config": [
        # 2026-09-24 (Mods_to_make.md line 9): the OpenRouter key is re-read
        # FRESH from dist\.env on every request (edits land without restart;
        # a stale Windows-env value can no longer shadow the file).
        ("fresh env key re-read (2026-09-24)", "The CURRENT OpenRouter key from dist", "string"),
        ("stale-env shadowing fix (2026-09-24)", "load_dotenv does NOT override", "string"),
    ],
    "backend.civitai": [
        # 2026-09-24 (Mods_to_make.md line 21): non-Civitai URLs resolve model
        # INFO by searching Civitai with the name derived from the filename.
        ("non-Civitai name fallback (2026-09-24)", "matched_via", "string"),
        ("non-Civitai name error message (2026-09-24)", "no Civitai model matched the name", "string"),
        # 2026-09-23 (user mandate): civitai.red is the FIRST stop — the red
        # variant of a known version id + a red-domain exact-filename search.
        ("civitai.red API base (2026-09-23)", "https://civitai.red/api/v1", "string"),
        ("civitai.red variant helper (2026-09-23)", "red_variant_url", "name"),
        ("civitai.red mirror search (2026-09-23)", "Searching the civitai.red mirror first", "string"),
        # 2026-09-23 (user-approved plan): model-page description fetch.
        ("model description fetch (2026-09-23)", "fetch_model_description", "name"),
        ("description cleaner (2026-09-23)", "_clean_description", "name"),
        # 2026-09-26 (root-cause fix): Civitai's `type` is a COARSE category
        # ("Checkpoint" for ANY full model, including raw UNETs). The `baseModel`
        # is the precise signal — a raw-UNET base (Krea 2, ZImageTurbo) is
        # classified as diffusion_models AT THE SOURCE so the library stores the
        # correct type from the moment the model is added.
        ("raw-UNET base classifier (2026-09-26)", "_is_raw_unet_base", "name"),
        ("raw-UNET base set (2026-09-26)", "_RAW_UNET_BASE_MODELS", "name"),
        ("raw-UNET source reclassification (2026-09-26)", "classifying it as diffusion_models", "string"),
        ("civitai redirect resolve 3-attempt retry (2026-12-15)", "after 3 attempts:", "string"),
    ],
    "backend.agent_loop": [
        ("plan safety guard for missing launch_pod/models (2026-12-30)", "Safety guard: plan had generation job(s) without launch_pod/models", "string"),
        # 2026-12-13 (AI-controlled early pod start): start_pod fetcher backend, the
        # reuse of an already-starting pod, and the turn-end stop rule.
        ("early pod start (2026-12-13)", "start_pod_early", "name"),
        ("early pod background launch task (2026-12-13)", "_early_launch_task", "name"),
        ("launch_pod waits for the early race (2026-12-13)", "waiting for the early race already in flight", "string"),
        ("early pod turn-end stop rule (2026-12-13)", "early_pod_turn_end", "name"),
        ("launch_pod reuses a running pod (2026-12-13)", "REUSING it, no second launch", "string"),
        # 2026-11-30 (user decision): the default model stack is SET BY THE AGENT;
        # the app only stores and resolves it (no user editor).
        ("default stack agent save (2026-11-30)", "Proposal sent to the user for approval (", "string"),
        # 2026-11-30 (user request): the plan's add_model links are checked in
        # PARALLEL once at plan start; the steps reuse the stored result.
        ("parallel model URL check (2026-11-30)", "Parallel model check:", "string"),
        # 2026-11-27 (graph-as-data, Layer 1): an enqueue step may carry a
        # complete inline graph; it is passed to the job and submitted verbatim.
        ("inline graph on enqueue (2026-11-27)", "carries an INLINE GRAPH", "string"),
        # 2026-11-27 (video first-try fix, seen live 14:59): the model wrote
        # "auto_first_frame" on the ACTION instead of inside "params"; the job is
        # built from "params" alone, so it was dropped and the paid video ran as
        # text-to-video with no still. The handler now normalizes known video
        # fields from the action into params and warns.
        ("top-level video field normalization (2026-11-27)", "was written on the ACTION instead of inside 'params'", "string"),
        # 2026-11-25 (agent-decides-use): the agent applies ONLY the reference
        # field its own action names — the app no longer pre-seeds img2img.
        ("reference-image is action-only (2026-11-25)", "reference_image", "string"),
        # 2026-11-23 (video first-try fix): the self-correct prompt now tells the
        # AI to fix a missing custom node with add_custom_node + launch_pod instead
        # of looping on fetches (the empty-reply failure, seen live).
        ("self-correct missing-node fix (2026-11-23)", "ComfyUI is missing a custom node the workflow needs", "string"),
        # 2026-11-23 (seen live twice): the self-correct loop must capture + log
        # the model's reasoning (the "(empty)" reply had an invisible cause) and
        # must act on the named companion models instead of burning fetch rounds.
        ("self-correct reasoning capture (2026-11-23)", "self-correct reasoning", "string"),
        ("self-correct companion fix (2026-11-23)", "The error names required companion models", "string"),
        # 2026-10-02 ("images with other people"): the agent carries the ORDERED
        # list of real people into every generation of the run.
        ("face-identities server state (2026-10-02)", "_server_face_identities", "name"),
        # 2026-09-25 (user-approved plan): visual-taste actions refused inside
        # autonomous plans (they are approval-gated cards).
        ("visual-taste plan refusal (2026-09-25)", "cannot run inside an autonomous plan", "string"),
        # 2026-09-27 (Mods_to_make.md line 11): the AI can create/edit characters
        # and body types (approval-required).
        ("create_character action (2026-09-27)", "Character created", "string"),
        ("create_body_type action (2026-09-27)", "Body type created", "string"),
        # 2026-09-27 (seen live): the create payload is normalized (nested /
        # "changes" / top-level) so a wrong shape never saves a blank record.
        # MARKER LESSON: the marker must be a real STRING CONSTANT, not comment
        # text — it points at the warning log line the normalization emits.
        ("create payload normalization (2026-09-27)", "create_character action had no 'character' object", "string"),
        # 2026-09-25 (user mandate: the app + AI resolve dead URLs alone): a
        # URL the app VERIFIED dead is recorded in the PERSISTED never-again
        # store (stall_history.json) so every future app start flags it.
        ("dead URL persisted to never-again store (2026-09-25)", "recorded in the never-again store", "string"),
        # 2026-09-24 (Mods_to_make.md "Now" line 3, UI merge): the agent's
        # launch_pod shares the manual path's boot-stage / live-download /
        # pod-ready relays, so the four boot lights + ready toast track agent
        # launches too.
        ("UI merge shared relays in launch_pod (2026-09-24)", "shared UI relays wired", "string"),
        # 2026-09-24 (Mods_to_make.md line 25): civarchive.com URLs are a
        # legitimate add_model source (the stall search itself proposes them).
        # MARKER FIX (2026-09-24): the old marker string carried source-text
        # quotes/comma ('"civarchive.com",') which is NEVER a compiled constant
        # — it only "passed" before because the duplicate-key bug meant this
        # entry was overridden and never checked. The real constant is plain.
        ("add_model civarchive host allowed (2026-09-24)", "civarchive.com", "string"),
        # 2026-09-27 (fix, seen live): the add_model host guard now uses the
        # SHARED allowlist (backend/url_repair.ALLOWED_MODEL_HOSTS) and accepts
        # ModelScope — the error text names it.
        ("add_model modelscope host allowed (2026-09-27)", "modelscope.ai", "string"),
        # 2026-09-24 (user request): GPU blacklist in the launch path.
        ("launch blacklist filter (2026-09-24)", "blacklisted on all clouds) from the launch candidates", "string"),
        # 2026-09-27 (user mandate): the auto-pick is ordered by the measured
        # GPU performance score (the favorites list was removed).
        ("launch performance-order auto-pick (2026-09-27)", "App auto-pick GPU performance order", "string"),
        ("strict GPU mode (2026-09-24)", "STRICT GPU MODE: only", "string"),
        # Merged from the former duplicate entry (session-116 lesson: each
        # module key must appear EXACTLY ONCE).
        ("session-66 httpx _sanitize patch", "payload = _sanitize", "string"),
        ("enqueue comparison tags (2026-09-24)", "experiment comparison job", "string"),
        ("autonomous agent: launched_pod field (2026-09-21)", "launched_pod", "name"),
        ("autonomous agent: pod auto-stop reason (2026-09-21)", "agent plan complete — pod auto-stopped", "string"),
        ("self-correct empty-reply diagnostics (2026-09-23)", "self-correct reply had NO actions and NO plan", "string"),
        ("edit_model_notes action registered (2026-09-23)", "edit_model_notes", "string"),
        ("edit_model_notes handler (2026-09-23)", "Model knowledge updated", "string"),
        # 2026-09-25 (context-fetch redesign): the agent loop uses the shared
        # Tier 0 prompt and runs the same context-fetch loop.
        ("agent uses shared Tier 0 (2026-09-25)", "build_system_prompt", "name"),
        ("agent context-fetch loop (2026-09-25)", "agent round %d/8: executed %d fetch(es)", "string"),
        # 2026-09-28 (Mods_to_make.md line 3): the self-correct prompt now allows
        # ONE fetch round only (8 rounds of the same fetchers produced no fix).
        ("self-correct one-fetch-round rule (2026-09-28)", "HARD RULE — ONE FETCH ROUND ONLY", "string"),
        ("self-correct no-refetch rule (2026-09-28)", "Do NOT request the same fetchers again", "string"),
        # 2026-11-28 (report "Auto fix inappropriately"): a deliberate pod stop
        # during a run stops the run instead of burning a self-correct round.
        ("deliberate-stop stops run (2026-11-28)", "the pod was terminated on purpose", "string"),
    ],
    "backend.stall_history": [
        # 2026-09-26 (user mandate): the stall history was REDESIGNED — a URL is
        # never-again only when VERIFIED dead (404/410) OR it stalled on 2
        # consecutive uses on 2 DIFFERENT trusted GPU+cloud pairs. A lone slow
        # download is only an observation (speed is a node property, not a URL
        # property). These markers prove the new logic is in the bundle.
        ("stall history dead-URL record (2026-09-26)", "Recorded VERIFIED-DEAD URL for", "string"),
        ("stall history never-again list (2026-09-26)", "now in the never-again list", "string"),
        ("stall history observation record (2026-09-26)", "Stall observed for", "string"),
        ("stall history 2-trusted-GPU promotion (2026-09-26)", "PROMOTED to never-again", "string"),
        ("stall history success resets chain (2026-09-26)", "consecutive-stall chain is reset", "string"),
    ],
    "backend.main": [
        ("gallery hides long-form segment pieces (2026-12-23)", "_SEG_PIECE_RE", "name"),
        ("video color grade endpoint (2026-12-21)", "/api/video/grade", "string"),
        ("video extend-frame endpoint (2026-12-21)", "/api/video/extend-frame", "string"),
        # 2026-12-13 (faster gallery/viewer): one-picture details, output index, warm cache, thumbnail cleanup.
        ("one-picture details endpoint (2026-12-13)", "outputs_details", "name"),
        ("new-output cache warm-up (2026-12-13)", "_start_warm_new_outputs", "name"),
        ("orphan thumbnail cleanup (2026-12-13)", "_cleanup_orphan_thumbnails", "name"),
        ("early pod retry endpoint (2026-12-13)", "pod_early_start", "name"),
        ("skip pod_ready(False) on deliberate terminate (2026-12-13)", "pod was deliberately terminated (not a ComfyUI timeout)", "string"),
        ("skip aggregate multi-file size record (2026-12-13)", "Skipping single-file size record for", "string"),
        # 2026-11-27 (graph pre-flight, Layer 2): a graph using a node class the
        # pod lacks is refused with the missing node + its pack named.
        ("graph pre-flight node classes (2026-11-27)", "GRAPH PRE-FLIGHT: the pod's ComfyUI has NO node class", "string"),
        # 2026-11-27 (graph-as-data, Layer 1): an agent-supplied inline graph is
        # submitted verbatim and the app's builder is skipped.
        ("inline graph source (2026-11-27)", "AGENT-SUPPLIED INLINE GRAPH", "string"),
        # 2026-11-27 (seen live 17:01): a VIDEO job may name the recipe id; the
        # app resolves it to the recipe's stored VIDEO graph (images unaffected).
        ("recipe id video graph fallback (2026-11-27)", "was a RECIPE id", "string"),
        # 2026-11-25 (reports round): a small cached JPEG preview endpoint so the
        # gallery / Current Generations panel / viewer strip never load the
        # full-resolution file for a tile.
        ("output thumbnails (2026-11-25)", "/api/outputs/thumb", "string"),
        # 2026-11-24 (pod version skew, seen live): the app asks the pod which
        # inputs its MiniMax H3 reference nodes accept, renames them, and falls
        # back to the always-supported first_frame graph instead of failing.
        ("pod node schema adaptation (2026-11-24)", "Node-schema adaptation failed", "string"),
        # 2026-11-27 (H3 reference fix): the picture goes into the node's
        # AUTOGROW group as a slot->image dict, not as a flat per-slot keyword.
        ("H3 reference group-dict adapter (2026-11-27)", "takes its picture group", "string"),
        ("minimax first_frame fallback (2026-11-24)", "rewritten to the first_frame fallback", "string"),
        # 2026-11-24 (reference sheet): the AI-facing sheet note, and the video
        # guard that starts the clip from the sheet's first photo (never the grid).
        ("reference-sheet note (2026-11-24)", "A REFERENCE SHEET IS ATTACHED", "string"),
        ("reference-sheet video first-photo guard (2026-11-24)", "cannot take several reference pictures, so the video starts from the sheet's FIRST photo", "string"),
        # 2026-10-02 (Mods_to_make.md line 9): the time-lock middleware refuses
        # API calls (HTTP 423) outside the window; the status endpoint stays open.
        ("time-lock middleware (2026-10-02)", "The app is time-locked outside 6:00pm-9:00pm America/Chicago.", "string"),
        ("time-lock status endpoint (2026-10-02)", "/api/time-lock/status", "string"),
        # 2026-10-02 ("images with other people"): the generate endpoint uploads
        # EVERY attached identity picture to the pod, in order.
        ("identity upload loop (2026-10-02)", "Identity picture %d of %d", "string"),
        # 2026-10-02 (Mods_to_make.md line 17): terminate-all endpoint.
        ("terminate-all endpoint (2026-10-02)", "/api/pods/terminate-all", "string"),
        ("park endpoint (2026-12-23)", "/api/pod/park", "string"),
        # 2026-10-02 (reference-image feature): the reference-image endpoints.
        ("reference-image endpoints (2026-10-02)", "Reference images listed", "string"),
        # 2026-11-24 (image-to-video from a generated image): the Animate button
        # copies the chosen output into the reference store via this endpoint.
        ("reference-from-output endpoint (2026-11-24)", "copied into the reference store as", "string"),
        # 2026-11-24 (reference-picture recipe): the recipe block handed to the
        # AI, and the note when the attached picture has no embedded recipe.
        ("reference-picture recipe in context (2026-11-24)", "RECIPE OF THE ATTACHED PICTURE", "string"),
        ("no-recipe note (2026-11-24)", "NO embedded generation recipe", "string"),
        # 2026-10-02 (Stage 5 gap fix): a character's stored face_reference is
        # applied to a run (the ACTIVE character, or one named in the goal) when
        # no explicit face chip is set.
        ("character face reference helper (2026-10-02)", "_character_face_reference", "name"),
        ("character face reference applied log (2026-10-02)", "applying character face reference", "string"),
        ("active character request field (2026-10-02)", "active_character", "name"),
        # 2026-09-28 (Mods_to_make.md line 5): the GPU launch-order endpoint.
        ("gpu launch-order endpoint (2026-09-28)", "/api/gpu/launch-order", "string"),
        # 2026-11-27: the stall relay and its dedupe were removed together with
        # the model blacklist / slow-download window (report "Model blacklisting").
        # 2026-09-25 (user-approved plan): visual-taste apply + log endpoints.
        ("visual-taste apply endpoint (2026-09-25)", "/api/assistant/visual-taste/apply", "string"),
        ("visual-taste log endpoint (2026-09-25)", "/api/assistant/visual-taste/log", "string"),
        # 2026-09-25 (user mandate): ONE unified memory-edit endpoint replaces
        # the six legacy edit endpoints for the AI path.
        ("unified edit endpoint (2026-09-25)", "/api/assistant/edit/apply", "string"),
        # module-level pod-ready relay shared by the manual, agent, and
        # queue-worker launch paths.
        ("shared pod-ready relay (2026-09-24)", "Pod-ready already announced for this launch", "string"),
        # 2026-09-26 (user request): two new per-job progress events for the
        # two-column generation tracker.
        ("workflow accepted event (2026-09-26)", "workflow_accepted", "string"),
        ("gallery download started event (2026-09-26)", "gallery_download_started", "string"),
        # 2026-09-27 (user mandate): the GPU performance reset endpoint.
        ("gpu stats reset endpoint (2026-09-27)", "/api/gpu/stats/reset", "string"),
        # 2026-09-27 (Mods_to_make.md line 11): the queue panel's "Cancel all".
        ("queue cancel-all endpoint (2026-09-27)", "/api/queue/cancel-all", "string"),
        # 2026-09-25 (user-approved blind-spot fix): per-LoRA strengths read
        # from params.lora_strengths (negative values allowed for sliders).
        # 2026-09-25 (no-interference mandate): the log text now says VERBATIM
        # (the old clamp is gone — the AI's values pass through unchanged).
        ("per-LoRA strengths applied verbatim (2026-09-25)", "Per-LoRA strengths applied VERBATIM: ", "string"),
        ("no-strength-clamp warning (2026-09-25)", "passing it through VERBATIM (no clamp, app never changes AI values)", "string"),
        ("identical-graph watchdog (2026-09-25)", "IDENTICAL-GRAPH WATCHDOG", "string"),
        ("experiment applied-params record (2026-09-25)", "lora_strengths", "string"),
        ("stall-search civitai.red first source (2026-09-23)", "Stall search civitai.red variant failed for", "string"),
        # 2026-09-24 (Mods_to_make.md "Now"): experiment endpoints + image-ID
        # resolution in chat + the comparison record on save.
        # BLINDING REMOVED (user decision 2026-09-25): the unblind endpoint is
        # GONE — the marker now points at the full-group endpoint that serves
        # the Experiment Viewer (every image from every run).
        ("experiment full-group endpoint (2026-09-25)", "/api/experiments/group/", "string"),
        ("experiment run-batch endpoint (2026-09-24)", "/api/experiments/batch/", "string"),
        ("experiment comparison recorded log (2026-09-24)", "Experiment comparison recorded", "string"),
        ("chat image-ID resolution helper (2026-09-24)", "_with_experiment_refs", "name"),
        ("stall-search civarchive source (2026-09-23)", "Stall search civarchive failed for", "string"),
        ("stall-search AI fallback order fix (2026-09-23)", "no candidate survived the same-URL exclusion", "string"),
        # 2026-09-23 (Mods_to_make.md "Now"): stall-history exclusion in the
        # stall search + the ask-AI image attachment plumbing.
        # 2026-09-23 (variant fix): the old "in the STALL HISTORY" log text was
        # reworded — the marker follows the new text.
        ("stall-search history exclusion (2026-09-23)", "candidate is KNOWN-BAD (in the stall history", "string"),
        ("stall-search variant-aware exclusion (2026-09-23)", "civitai.red / civitai.com twin of a stalled URL", "string"),
        ("stall-search variant helper (2026-09-23)", "VARIANT-AWARE EXCLUSION", "string"),
        ("ask-AI image attachment endpoint (2026-09-23)", "image_data", "name"),
        # 2026-09-23 (user-approved plan): model-knowledge enrichment — startup
        # catch-up sweep + post-import hook + the user-approved apply endpoint.
        ("knowledge sweep startup task (2026-09-23)", "_enrich_missing_knowledge_task", "name"),
        ("post-import knowledge enrichment (2026-09-23)", "enrich_models_for_filenames", "name"),
        ("model knowledge apply endpoint (2026-09-23)", "/api/models/notes/apply", "string"),
        # 2026-09-24 (user request): GPU preferences + stats endpoints.
        ("gpu preferences endpoint (2026-09-24)", "/api/gpu/preferences", "string"),
        ("gpu stats endpoint (2026-09-24)", "/api/gpu/stats", "string"),
        ("gpu catalog annotation (2026-09-24)", "blacklisted_clouds", "string"),
        # 2026-09-27 (user request): vision-capability flag on each model +
        # the attached-image experiment-context helper for the "Include images
        # in messages" option.
        ("vision flag in model list (2026-09-27)", "vision", "string"),
        ("attached-image context helper (2026-09-27)", "_with_attached_image_context", "name"),
        ("attached-image context block (2026-09-27)", "The images attached to this message, in order:", "string"),
        # 2026-09-27 (user mandate): the GHCR baked-image self-heal is now a
        # BACKGROUND task so startup never waits on the network. (Marker is a
        # STRING, not the nested function name — a nested def's name lives in
        # co_varnames, which the walker never collects; marker lesson 2026-09-24.)
        ("baked-image self-heal non-blocking (2026-09-27)", "Baked-image self-heal running in the BACKGROUND", "string"),
        # 2026-09-27 (Mods_to_make.md line 9 + line 11): queue auto-terminate
        # toggle + the characters / body-types endpoints.
        ("queue auto-terminate endpoint (2026-09-27)", "/api/queue/auto-terminate", "string"),
        ("characters endpoints (2026-09-27)", "/api/characters", "string"),
        ("body-types endpoints (2026-09-27)", "/api/body-types", "string"),
        # 2026-09-27 (physique-LoRA feature): the read-only model-library endpoint
        # the UI picker uses to attach physique LoRAs.
        ("model library endpoint (2026-09-27)", "/api/models/library", "string"),
        # 2026-09-27 (Mods_to_make.md line 11, Phase 3): revert endpoints + the
        # chat name-resolution helper.
        ("character revert endpoint (2026-09-27)", "/api/characters/{char_id}/revert", "string"),
        ("body-type revert endpoint (2026-09-27)", "/api/body-types/{body_id}/revert", "string"),
        ("character name resolution in chat (2026-09-27)", "_with_character_refs", "name"),
        # 2026-12-14: Use VS Code for Agent + Studio MCP endpoints.
        ("Use VS Code for Agent toggle log (2026-12-14)", "Use VS Code for Agent set to %s.", "string"),
        ("agent-mode settings endpoint (2026-12-14)", "/api/settings/agent-mode", "string"),
        ("studio launch-pod endpoint (2026-12-14)", "/api/studio/launch-pod", "string"),
        ("studio context-fetch endpoint (2026-12-14)", "/api/studio/context-fetch", "string"),
        ("studio early-pod reuse log (2026-12-14)", "Studio pod launch reusing early-started pod launch already in flight.", "string"),
        ("queued model lora strength fallback (2026-12-14)", "Seeded per-LoRA strength from queued model dict", "string"),
    ],
    "backend.assistant": [
        ("Stage 2 Plan-Writer GPU-reported max uncut clip length (2026-12-27)", "GPU-reported max uncut single clip length per MiniMax H3 or WanH3 Hybrid clip", "string"),
        ("content-refusal reroute to the next endpoint (2026-12-19)", "REFUSED the reply as inappropriate content", "string"),
        # 2026-12-13: cache-stable stepped history window + the system_rules edit target.
        ("stepped history window (2026-12-13)", "_stepped_history_window", "name"),
        ("early pod turn-end hook (2026-12-13)", "_early_pod_turn_end_safe", "name"),
        # 2026-11-29 (puppy-pose verdict edit rejected 9x): the LIVE Tier-0 prompt
        # now states the edit `target` is exactly one plain token — the section
        # name never goes inside `target` (a colon-appended target is skipped as
        # "unknown target" and silently drops the whole edit).
        # 2026-11-27 (graph-as-data, Layer 1): the inline graph field + the new
        # video fetchers are documented in the live Tier-0 prompt.
        ("inline graph field doc (2026-11-27)", "INLINE GRAPH FIELD (2026-11-27)", "string"),
        # 2026-11-27 (seen live 16:14): the Tier-0 carve-out allowing a stored
        # video GRAPH to be reused (the recipe rule is about prompts/scenes).
        ("stored video graph reuse rule (2026-11-27)", "REUSING A STORED VIDEO GRAPH IS ALLOWED — VIDEO JOBS ONLY", "string"),
        # 2026-11-28: the Tier-0 RECORD-AND-RETIRE rule now also requires fetching the
        # open-question queue FRESH in the same reply before composing an edit (a stale
        # copy from an earlier turn failed live with "that open question was not found").
        # 2026-11-25 (report "Not using selected endpoint"): the model+endpoint
        # selection is now persisted to the ONE data store and restored at
        # startup, so the first message no longer races the frontend's restore.
        ("persisted model+endpoint selection (2026-11-25)", "Restored the saved model+endpoint selection", "string"),
        # 2026-10-02 (Mods_to_make.md line 23): exact OpenRouter token usage.
        ("usage summary (2026-10-02)", "_usage_summary", "name"),
        # 2026-11-23: re-requesting the SAME fetcher set as the previous round now
        # counts as no-progress (logs_tail always reports new lines, so the
        # all-zero-receipts check alone let a model burn all 8 rounds).
        ("no-progress same-fetcher check (2026-11-23)", "logs_tail ALWAYS returns", "string"),
        # 2026-11-23 (video first-try fix): the Tier 0 VIDEO PACK REQUIREMENT now
        # states the app always installs the pack and gives the exact self-correct
        # action (add_custom_node + launch_pod + STOP) for a reused pod.
        ("tier0 video pack requirement (2026-11-23)", "VIDEO PACK REQUIREMENT (HARD RULE):", "string"),
        # 2026-11-24 (opening-image rule): the LIVE Tier 0 tail now requires the
        # opening image step first and fails the video when no opening image exists.
        # 2026-10-02 ("images with other people"): the LIVE Tier 0 now teaches the
        # four ways a picture can be used plus the multi-person rule. These are
        # markers for the Tier 0 text specifically (NOT the dead legacy strings).
        ("people-list action field (2026-10-02)", "face_identities", "string"),
        # 2026-11-24: the guideline write-time validator logs a CONFUSION when an
        # approved guideline edit writes an untagged taste line, a run-on line, or
        # a duplicate; the LIVE Tier 0 now requires a tier tag on every taste line.
        ("guideline write validator (2026-11-24)", "a taste line was recorded with NO tier tag", "string"),
        ("taste-line tier rule in Tier 0 (2026-11-24)", "WRITING A NEW TASTE LINE", "string"),
        ("usage accumulate (2026-10-02)", "_add_usage", "name"),
        ("stream usage request (2026-10-02)", "include_usage", "string"),
        # 2026-10-02 (Mods_to_make.md line 25): opt-in thinking history.
        ("thinking history store (2026-10-02)", "record_thinking", "name"),
        ("thinking history clear (2026-10-02)", "clear_thinking_history", "name"),
        # 2026-10-02 (Mods_to_make.md lines 3/5): app/pod state must be the FINAL
        # fetch; re-fetch it if anything follows.
        # 2026-10-02 (Stage 5 gap fix): the create_character / create_body_type
        # action shapes now list the reference-image fields.
        ("create_character face_reference shape (2026-10-02)", "optional stored reference picture filename whose face is swapped onto every image", "string"),
        ("create_body_type reference_image shape (2026-10-02)", "optional stored reference picture filename showing this physique", "string"),
        # 2026-09-30 (Approve-All failure, seen live 16:57): the AI anchored a
        # model-knowledge edit's `find` on the head-line `url:` segment — the
        # head line (filename | url | strength | loader) is app plumbing and
        # NOT editable; the new Tier 0 hard rule says so.
        ("model head line not editable rule (2026-09-30)", "THE MODEL'S HEAD LINE IS NOT EDITABLE", "string"),
        # 2026-09-30 session 223 (edits failed AGAIN, seen live 19:21-20:15): the
        # detailed edit rules previously lived ONLY in the dead legacy
        # ACTION_INSTRUCTIONS string — the LIVE Tier 0 now carries the MEMORY
        # EDITS block (structured append + re-fetch-on-rejection).
        ("never resend the same find (2026-09-30)", "NEVER RESEND THE SAME TEXT", "string"),
        # 2026-11-26 (seen live 19:13): the AI removed 26 open questions with a
        # find/replace shape, so every card was malformed and nothing saved. The
        # LIVE Tier 0 now carries the open-questions shape (op/section/kind/text)
        # and the exact model-append field tokens.
        ("collapsed-substring splice fallback (2026-09-30)", "collapsed-substring splice", "string"),
        # 2026-10-01 session 225 (edits failed AGAIN, seen live 11:30): the AI's
        # `find` ended with a period the file did not have, so every match
        # failed. The LIVE Tier 0 now states VERBATIM includes punctuation, and
        # _apply_md_edit gained a trailing-punctuation-tolerant fallback.
        ("trailing-punctuation-tolerant fallback (2026-10-01)", "trailing-punctuation-tolerant match at char", "string"),
        # 2026-10-01 (user decision): open questions live in their own file; the
        # reproducibility test + the confirmed-model-name exception.
        ("open questions own file rule (2026-10-01)", "open questions live in their OWN file", "string"),
        ("confirmed model name exception (2026-10-01)", "CONFIRMED, user-verified model choice", "string"),
        # 2026-10-01 (seen live 14:03): the AI added open_questions to a NORMAL
        # create-image fetch block — the rule now says DO NOT FETCH it.
        ("open questions not fetched for normal gen (2026-10-01)", "DO NOT FETCH the open questions for a normal", "string"),
        # 2026-10-01 (user mandate, seen live 08:01-08:06): the AI emitted an
        # edit_body_type card in the SAME reply as the test generation — the
        # permanent change landed before any image at the new size existed. The
        # LIVE Tier 0 now carries the prove-it-with-images rule.
        # 2026-10-02 (seen live 08:45-08:47): the AI's open_questions edit
        # retry used a find/replace shape (renders an empty card) and a pending
        # card was lost when the pod was terminated. The LIVE Tier 0 now fixes
        # the open-questions edit shape and adds the re-propose rule.
        ("open-questions edit shape fixed (2026-10-02)", "THE OPEN-QUESTIONS EDIT SHAPE IS FIXED", "string"),
        ("pending card lost on pod terminate (2026-10-02)", "A PENDING CARD IS LOST WHEN THE POD IS TERMINATED", "string"),
        # 2026-09-28 (Mods_to_make.md line 7): characters/body types are NEVER
        # used unless the user explicitly asks.
        # 2026-09-30 (user mandate): the two-layer knowledge design — quality
        # vs taste, the exploration rule, the feedback rule, the
        # recipes/favorites-are-knowledge rule, and the direct learn-from-
        # favorites action (wording simplified 2026-09-30 after a model
        # degenerated on the abstract phrasing).
        # 2026-09-28 (Mods_to_make.md line 9): pod/queue state is the FINAL fetch
        # before every plan.
        # 2026-09-28 (plan-drop fix): an app-plan block missing its final closing
        # brace is now REPAIRED and used instead of dropped, and the retry
        # message names both common causes.
        ("unbalanced plan recovery (2026-09-28)", "Plan block was UNBALANCED (missing a closing brace)", "string"),
        ("retry names both JSON causes (2026-09-28)", "TWO COMMON CAUSES", "string"),
        # 2026-09-25 (regression fix, seen live run ag_68886e79ba86): the AI
        # emitted add_model with only a url, so the LoRAs typed as checkpoints.
        # The instruction now requires filename + model_type on every add_model.
        # 2026-11-28 (user mandate): recording an experiment result must remove
        # the open question it answers in the SAME reply (ordering prerequisite),
        # and a superseded model claim is retired rather than stacked.
        # 2026-09-27 (Mods_to_make.md lines 3 + 7): the discard now uses the
        # same most-unique/creative criterion; a question gets a prose answer.
        ("discard least unique (2026-09-27)", "DISCARD THE LEAST UNIQUE", "string"),
        # 2026-09-28 (Mods_to_make.md line 15): fetch pod/queue state before
        # planning and never add launch_pod when a pod is already running.
        # 2026-11-27 (user mandate): a pod/billing plan MUST be built on a
        # SAME-TURN pod_state+queue_state read; the app refuses a stale-state plan.
        # 2026-09-28 (Mods_to_make.md line 9): image analysis is on request, not
        # mandatory.
        ("image analysis on request (2026-09-28, reworded 2026-09-30)", "ANALYSIS IS NEVER AUTOMATIC", "string"),
        # 2026-09-27 (Mods_to_make.md line 11): the CHARACTERS & BODY TYPES
        # instruction section + the create/edit actions.
        ("create_character action reference (2026-09-27)", "create_character", "string"),
        # 2026-09-27 (physique-LoRA feature): the locked physique-LoRA rules +
        # the "refine the character, not the taste profile" rule.
        # 2026-09-27 (user decision): a body type uses the physique-only
        # attribute set (name/label + gender + the EIGHT physique attributes).
        # 2026-09-27 (Mods_to_make.md line 3): the AI must ASK the user for the
        # customization options before creating a character/body type, and must
        # fill in EVERY attribute (never leave one blank).
        ("character creation never-ask exception (2026-09-27)", "CHARACTER-CREATION EXCEPTION", "string"),
        # 2026-09-27 (user mandate): the create action shape (definition under
        # "character"/"body_type", never "changes"), the name-fits-attributes
        # rule, and the gold-standard base-family rule.
        # 2026-09-27 (Mods_to_make.md line 9 + the Approve-All failure): model
        # knowledge edits must use a RECOGNIZED field label (never an invented
        # one like USER-VERIFIED/NOTES), and the author-vs-AI separation is
        # spelled out.
        ("recognized model-knowledge field labels (2026-09-27)", "MODEL-KNOWLEDGE EDITS USE A RECOGNIZED FIELD LABEL", "string"),
        ("author vs your notes (2026-09-27)", "AUTHOR NOTES vs YOUR NOTES", "string"),
        # 2026-09-29 (seen live 23:54): the writable-labels list wrongly INCLUDED
        # `author says`, so the AI appended to the author's civitai_summary and the
        # app rejected it. `author says` is now explicitly READ-ONLY.
        ("author-says is read-only (2026-09-29)", "READ-ONLY — NEVER edit it, never append to it", "string"),
        # 2026-09-27 (Mods_to_make.md line 5): no open-question/guideline changes
        # while an experiment is still running.
        ("no open-question changes while running (2026-09-27)", "NO OPEN-QUESTION OR GUIDELINE CHANGES WHILE AN EXPERIMENT IS RUNNING", "string"),
        # 2026-09-27 (Mods_to_make.md line 3): the done event carries the AI's
        # FULL raw output so the frontend can store it in the chat history.
        ("raw reply in done event (2026-09-27)", "raw_reply", "string"),
        # 2026-09-27 (Approve-All failure): record_feedback requires the output.
        ("record_feedback output required (2026-09-27)", "The \"output\" field is REQUIRED", "string"),
        # 2026-09-27 (user mandate): an answered open question is removed from
        # the guidelines once the experiment results are back; open questions
        # are experiment-only and never steer a normal generation.
        ("answered open question removed (2026-09-27)", "AN ANSWERED OPEN QUESTION IS REMOVED", "string"),
        ("open questions experiment-only (2026-09-27)", "OPEN QUESTIONS ARE FOR EXPERIMENTS ONLY", "string"),
        # 2026-09-27 (user request): a character carries ONE locked appearance
        # block — the AI copies it VERBATIM and appends the scene (the redundant
        # prompt_template field was removed).
        # 2026-09-27 (user mandate): refining a character/body type is LoRA-FIRST
        # (re-tune attached LoRAs, then search the library for more, then prose).
        # 2026-09-25 (regression fix, seen live): the plan's final step must be
        # enqueue_generation (the queue returns instantly); the legacy `generate`
        # blocks the whole run. Per-LoRA strengths must ride in the enqueue
        # params; and a single final image should use the model's BEST preset.
        # 2026-09-26 (user clarification): never invent numeric settings — fetch
        # settings_library or use the model's documented settings.
        # 2026-10-01 (user decision): the old "resolution is app-owned" mandate
        # was REPLACED by the resolution-follows-framing rule (marker above).
        # 2026-09-26 (user mandate): read the chosen models' full records before
        # finalizing a generation plan.
        # 2026-09-26 (user mandate): cut redundant output tokens — write each
        # thing once, the plan's steps carry actions only, and search efficiently.
        # 2026-09-26 (user mandate): cut output tokens — the app labels steps
        # automatically (no note field), the thinking stays brief, and searches
        # are planned together.
        ("thinking-brevity rule (2026-09-26)", "Keep your thinking brief", "string"),
        ("no step note field (2026-09-26)", "pauses there for the user to choose; the app labels the step automatically", "string"),
        # 2026-09-25 (instruction fix, seen live runs ag_545a556d35ec + ag_c137823b512d):
        # the AI omitted the settings from the enqueue params (the queue rebuilt with
        # Flux-era defaults) and emitted add_model as separate cards beside a plan
        # (build_workflow found an empty queue). Both fixed via AI instructions only.
        # 2026-09-25 (bug fix, seen live run ag_29b8110bc31a): the AI put the
        # prompt only in set_prompt, so the enqueue job's params had NO prompt
        # and the queue built an EMPTY-prompt graph (a random image). The job
        # must be self-contained.
        ("json_repair fallback for broken plans (2026-09-21)", "_repair_json", "name"),
        # 2026-09-26 (user request): the PROMPT VIEWER — every user message is a
        # button that shows the exact prompt sent to the AI, as collapsible named
        # pieces. The system prompt is now built as four labeled parts (joined
        # byte-identically), and the done event carries prompt_parts + model.
        ("prompt viewer: system prompt parts helper (2026-09-26)", "build_system_prompt_parts", "name"),
        ("prompt viewer: base-rules part label (2026-09-26)", "System prompt ", "string"),
        ("prompt viewer: fetch-round label (2026-09-26)", "Context-fetch results (round ", "string"),
        ("prompt viewer: attached-image note (2026-09-26)", "image data omitted from this view", "string"),
        ("prompt viewer: prompt_parts payload key (2026-09-26)", "prompt_parts", "string"),
        # 2026-09-25 (bug fix, seen live run ag_4eb6d9b4f8b1): the model emitted
        # set_prompt with the text under "prompt" instead of "value", so the
        # frontend CLEARED the prompt box. _normalize_plan_steps now maps the
        # alias to "value".
        ("set_prompt field-name tolerance (2026-09-25)", "instead of 'value'", "string"),
        # 2026-09-25 (user-approved plan): the reply parser extracts ALL
        # app-actions AND app-plan blocks independently (combined replies work;
        # the old parser dropped the actions when a plan was present) and is
        # brace-balanced so trailing prose after a block survives.
        ("combined actions+plan parser (2026-09-25)", "COMBINED REPLY: ", "string"),
        # 2026-09-25 (Approve-All failure fix, seen live 06:45): the SAME
        # approved edit was applied twice (duplicate action card) and the
        # duplicate guideline line made the NEXT edit reject ("search text
        # found 2 times"), stopping the batch. The already-applied guard
        # rejects an edit whose NEW text is already in the file verbatim.
        ("already-applied double-approval guard (2026-09-25)", "already-applied guard", "string"),
        # 2026-09-25 (user mandate: logs must contain the ENTIRE edits): the
        # old single-line dumps were sliced to 2000/4000 chars and cut off
        # later actions in multi-card replies. Each action now logs in full
        # on its own line.
        ("per-action full-fidelity proposal log (2026-09-25)", "Proposed action %d/%d: %s", "string"),
        ("per-action full-fidelity behavior log (2026-09-25)", "AI ACTION %d/%d: %s", "string"),
        ("future-experiment ideas instruction (2026-09-25)", "FUTURE-EXPERIMENT IDEAS MUST BE SAVED", "string"),
        # 2026-09-27 (user report: the AI stopped proposing future-experiment
        # ideas after the fetch upgrade): the instruction now REQUIRES fetching
        # guidelines_open_questions first, because the guidelines are no longer
        # pre-loaded.
        ("future-experiment fetch requirement (2026-09-27)", "experiment batch is to fetch open_questions", "string"),
        ("visibility over cinematics rule (2026-09-25)", "VISIBILITY OVER CINEMATICS", "string"),
        # 2026-09-25 (Mods_to_make.md "Now" line 3): the PROMPT SKELETON hard
        # rule is KEPT, but the visible self-check line was REMOVED 2026-09-28
        # (the skeleton is now a silent design floor); blinding removal texts in
        # the comparison-tags instructions.
        ("prompt skeleton hard rule (2026-09-25)", "PROMPT SKELETON — EVERY CATEGORY, EVERY GENERATION", "string"),
        # 2026-09-28: the skeleton is a silent DESIGN FLOOR (no printed line) and
        # the "Request type" phase-1 line was removed from the AI's output.
        ("skeleton silent design floor (2026-09-28)", "The skeleton is a DESIGN FLOOR", "string"),
        # 2026-09-27 (user decision): design against the grading criteria; the
        # analysis must record the per-criterion round and never cite the
        # tested variable as a reason.
        ("design against grading criteria (2026-09-27)", "DESIGN AGAINST THE GRADING", "string"),
        ("round object required in analysis edit (2026-09-27)", "carry a round object with a match/partial/miss prediction", "string"),
        ("never cite the tested variable (2026-09-27)", "NEVER cite the tested variable", "string"),
        ("blinding removed from comparison tags (2026-09-25)", "BLINDING REMOVED (user decision 2026-09-25)", "string"),
        # NEGATIVE CHECK: the old greedy end-of-reply regex (which deleted all
        # trailing prose and made the plan win over the actions) must be ABSENT.
        ("old greedy end-of-reply regex REMOVED (2026-09-25)", "app-actions\\s*(\\{.*\\})[^}]*$", "absent"),
        # 2026-09-24 (Mods_to_make.md "Now"): comparison-tag instructions —
        # intent stays mandatory and unchanged; the tags are IN ADDITION.
        ("comparison tags instruction (2026-09-24)", "COMPARISON TAGS ARE MANDATORY", "string"),
        ("comparison tags action doc (2026-09-24)", "COMPARISON EXPERIMENTS (user request 2026-09-24)", "string"),
        ("no-double-quotes retry instruction (2026-09-21)", "contains NO double-quote characters at all", "string"),
        # SESSION 94 (2026-09-22): the model sometimes wraps a GOOD plan in an
        # INVENTED dict schema (app_plan / launch_pod / model_queue_downloads /
        # comfyui_workflow_build / generate) — the old parser silently read it
        # as a 0-step plan and nothing ever ran. The converter now maps the
        # invented keys onto real steps so the plan runs.
        ("invented dict-plan converter (2026-09-22)", "Plan block used an INVENTED schema", "string"),
        ("invented dict-plan converter helper (2026-09-22)", "_convert_invented_plan_dict", "name"),
        # 2026-09-22 plan-extraction hardening: a Markdown/YAML-filled app-plan
        # fence is honestly flagged (the old parser treated it as prose and the
        # retry message lied), and name-only steps are caught BEFORE the
        # AgentLoop fails mid-run.
        ("markdown-plan fence fallback (2026-09-22)", "the app-plan block's JSON was INCOMPLETE", "string"),
        ("plan step-shape validator (2026-09-22)", "_normalize_plan_steps", "name"),
        ("plan job check, video job without a length (2026-12-23)", "PLAN JOB CHECK", "string"),
        ("unrunnable-step honest retry (2026-09-22)", "UNRUNNABLE step(s)", "string"),
        # SESSION 99 (2026-09-23, user-approved after run-1 analysis): LOW
        # reasoning effort is now requested for ALL models (OpenRouter ignores
        # it where unsupported) and a SPEED FACT line tells the AI its thinking
        # time directly delays the user's image.
        ("reasoning effort low for ALL models (2026-09-23)", "EXTENDED 2026-09-23 to ALL models", "string"),
        ("speed-fact prompt line (2026-09-23)", "SPEED FACT (user mandate 2026-09-23)", "string"),
        # 2026-09-23 (Mods_to_make.md "Now"): per-image independent design —
        # the AI must NOT reuse the pod's loaded/queued models for a new image.
        ("independent per-image design rule (2026-09-23)", "EVERY IMAGE IS DESIGNED FROM SCRATCH", "string"),
        ("no-duplicate-work rule (2026-09-23)", "NO DUPLICATE WORK (user mandate 2026-09-23", "string"),
        # 2026-09-24 (Mods_to_make.md "Now"): the queued-model list is BLINDED
        # (count only, no filenames/URLs) + the prompt box is labelled as the
        # PREVIOUS design.
        ("snapshot queued-list blinding (2026-09-24)", "deliberately NOT shown", "string"),
        ("prompt-box previous-design label (2026-09-24)", "PREVIOUS design — context only, NEVER copy", "string"),
        # 2026-09-24 (user-approved): DIVERGE-THEN-SEASON creative process +
        # the no-combination-is-proven rule + the checklist contradiction fixes.
        ("diverge-then-season process (2026-09-24)", "DIVERGE-THEN-SEASON", "string"),
        # 2026-09-28: the CONCEPT TRAIL line was replaced by a clean
        # "Selected concept" block emitted before the model search.
        ("selected-concept block (2026-09-28)", "Selected concept:", "string"),
        # 2026-11-25 (user mandate): the concept pass names each concept's VIBE
        # (the feeling the image should leave in the viewer) and the seasoning
        # pass applies a preference ONLY where it fits that vibe.
        ("concept vibe in round-1 (2026-11-25)", "single feeling the image should leave in the viewer", "string"),
        ("seasoning vibe-fit gate (2026-11-25)", "FIT TO THE VIBE COMES FIRST", "string"),
        # 2026-11-25 (user mandate): the Broad themes list is fetched in ROUND 1
        # and steers the concept pass as broad territory, never a menu.
        ("broad themes in concept pass (2026-11-25)", "BROAD THEMES (user mandate 2026-11-25)", "string"),
        ("broad themes wander-outside rule (2026-11-25)", "roam freely OUTSIDE it", "string"),
        ("recorded-evidence-is-valid rule (2026-09-26)", "RECORDED EVIDENCE IS VALID JUSTIFICATION", "string"),
        ("always add_model rule (2026-09-24)", "add_model for an already-present file is FREE", "string"),
        ("model-library snapshot line (2026-09-24)", "MODEL LIBRARY: ", "string"),
        ("unknown-purpose-is-legitimate rule (2026-09-24)", "UNKNOWN PURPOSE IS NOT A DISQUALIFIER", "string"),
        ("use_recipe-forbidden rule (2026-09-24)", "Never emit use_recipe", "string"),
        ("recipes-hidden snapshot how-to line (2026-09-24)", "HOW TO SELECT", "string"),
        ("originality feedback criterion (2026-09-24)", "originality", "string"),
        # 2026-09-27 (Mods_to_make.md "Now" lines 19 + 27): concept-selection
        # wording, the plan non-ASCII ban, and the form-fill-actions-in-plan rule.
        ("concept-selection wording (2026-09-27)", "most unique, creative, interesting story", "string"),
        ("plan non-ASCII ban (2026-09-27)", "ALSO FORBIDDEN inside every plan string", "string"),
        ("form-fill-actions-in-plan rule (2026-09-27)", "NEVER emit the form-fill actions", "string"),
        # 2026-09-23 (user-approved plan): model knowledge in the snapshot +
        # the model_info web tool + comparison-verdict instructions.
        # NOTE: _knowledge_lines is a NESTED function (referenced via LOAD_FAST),
        # so its name never appears in co_names — the marker is the UNKNOWN
        # string constant inside it instead (walker lesson 2026-09-22).
        ("model knowledge snapshot lines (2026-09-23)", "purpose: UNKNOWN", "string"),
        ("model_info web tool (2026-09-23)", "_model_info_lookup", "name"),
        ("model_info parser key (2026-09-23)", "model_info", "string"),
        ("comparison verdicts instruction (2026-09-23)", "COMPARISON VERDICTS ON THE MODEL", "string"),
        ("model knowledge lookup instruction (2026-09-23)", "MODEL KNOWLEDGE + LOOKUP ROUTING", "string"),
        # 2026-09-23 (user-approved AI-search policy): generation-only selection
        # scope + research-is-different wording + edit_model_notes url field.
        ("AI-search policy reword (2026-09-23)", "RESEARCH IS DIFFERENT", "string"),
        ("model_info research pointer (2026-09-23)", "knowledge section 13.5", "string"),
        # 2026-09-23 (live confusion fix): model_info is Civitai-link-only —
        # the lookup instruction + snapshot UNKNOWN line now route by URL type.
        ("lookup routing by URL type (2026-09-23)", "ROUTED BY THE MODEL'S URL TYPE", "string"),
        # 2026-09-23 (Mods_to_make.md "Now"): model-selection rules (KEPT) — but
        # the printed per-model rationale was REMOVED 2026-09-28 (the plan card
        # now shows the model set); + the ask-AI image attachment (multimodal).
        ("model-selection rule (2026-09-23)", "MODEL SELECTION (user mandate 2026-09-23", "string"),
        ("rationale no-longer-printed rule (2026-09-28)", "NO LONGER written into the reply", "string"),
        ("ask-AI multimodal content builder (2026-09-23)", "_build_user_content", "name"),
        # 2026-09-24 (user mandate): BOTH reply-form guards (plan-or-actions +
        # prose-without-plan) DELETED — they swallowed approval cards. The
        # marker is the AI-facing criteria list line (comments never reach the
        # compiled bundle — lesson 2026-09-24).
        ("guards removed + color_grading prompt line (2026-09-24)", "framing, angles, color_grading.", "string"),
        # 2026-09-24 (user mandate — anti-repetition): per-run SHUFFLE of the
        # building-blocks lists + the NO-EXAMPLES rule (the fixed scene list
        # in DIVERGE-THEN-SEASON anchored the AI to laundromat/greenhouse).
        ("per-run building-blocks shuffle (2026-09-24)", "LIST ORDER IS RANDOM", "string"),
        ("read-every-model rule (2026-09-24)", "READ EVERY ENTRY", "string"),
        ("no-examples rule in prompt (2026-09-24)", "NO EXAMPLES RULE", "string"),
        # NOTE: the knowledge-file rule ("NO EXAMPLES IN THE INSTRUCTIONS") is
        # verified as a DATA-FILE marker at the bottom of main() —
        # assistant_knowledge.md is bundled data, not compiled code, so it can
        # never appear in co_consts (false-alarm lesson 2026-09-24).
        # 2026-09-24 (user request): GPU preferences informational line.
        ("gpu prefs snapshot line (2026-09-24)", "GPU preferences (USER-OWNED, context only)", "string"),
        # 2026-09-24 (Mods_to_make.md "Now" line 3): the generation queue's
        # jobs (status + prompt excerpt + model count) are listed in the
        # snapshot so the AI can see what is already enqueued.
        ("generation queue in snapshot (2026-09-24)", "GENERATION QUEUE:", "string"),
        # 2026-09-25 (user-approved plan): VISUAL TASTE ANALYSIS — the
        # mandatory per-criterion image analysis + the visual taste profile.
        # 2026-09-28 (Mods_to_make.md line 9): the protocol header no longer says
        # MANDATORY — analysis is on request.
        ("visual analysis protocol (2026-09-28)", "VISUAL ANALYSIS PROTOCOL (images are attached)", "string"),
        # 2026-09-25 (user-approved format rework): three-part analysis —
        # verdict+grade / flowing paragraph / worth-your-attention.
        ("three-part analysis format (2026-09-25)", "OVERALL VERDICT (1-2 sentences max)", "string"),
        ("worth-your-attention part (2026-09-25)", "WORTH YOUR ATTENTION", "string"),
        # 2026-09-25 (user mandates after the live salvage): silent agreement +
        # mandatory approval cards before any save claim.
        # 2026-09-28 (Mods_to_make.md line 33): the SILENT AGREEMENT rule was
        # REMOVED — silence is NOT agreement. NEGATIVE CHECK: the old rule string
        # must be ABSENT from the bundled module (a stale .pyc would still carry
        # it, so this absence IS the freshness proof).
        ("silent-agreement rule REMOVED (2026-09-28)", "SILENT AGREEMENT", "absent"),
        ("edits-before-save-claim rule (2026-09-25)", "EDITS ARE MANDATORY BEFORE ANY SAVE CLAIM", "string"),
        # 2026-09-25 (Mods_to_make.md "Now" line 15): an image-analysis reply
        # may ONLY propose approval cards — never an app-plan block or a
        # generation offer. Generation belongs to the user, in the AI panel.
        ("no-plan rule in visual protocol (2026-09-25)", "NO GENERATION PLANS FROM AN ANALYSIS", "string"),
        # CONTEXT-FETCH REDESIGN (user-approved plan 2026-09-25): the visual
        # taste profile is NO LONGER injected into the snapshot — it is fetched
        # via the `taste_profile` fetcher. NEGATIVE CHECK: the old injection log
        # string must be ABSENT (a stale .pyc would still carry it).
        ("visual taste profile injection REMOVED (2026-09-25)", "Visual taste profile included in the snapshot", "absent"),
        # The Tier 0 base prompt + the two-phase fetch protocol + the parser and
        # executor + the round guard.
        ("Tier 0 builder helper (2026-09-25)", "build_system_prompt", "name"),
        ("context-fetch parser (2026-09-25)", "_extract_context_fetches", "name"),
        ("context-fetch executor (2026-09-25)", "_run_context_fetches", "name"),
        ("context-fetch results message (2026-09-25)", "Fetch more with another ```context-fetch block", "string"),
        ("context-fetch round guard (2026-09-25)", "round %d/8: executed %d fetch(es)", "string"),
        # 2026-09-26 (user mandate): repeats are NEVER blocked — the app DEDUPES
        # instead (a repeated fetch only returns items not already sent this turn,
        # via _sent_items). The ONLY guard left is the 8-round cap, which forces
        # one final answer. These markers prove the new behavior is bundled.
        ("fetch cap-only finalize (2026-09-26)", "you have used all 8 fetch rounds", "string"),
        ("fetch forced-finalize guard (2026-09-25)", "forcing a final answer", "string"),
        # 2026-09-26 (instruction fix, seen live run 1): the AI abandoned a
        # diffusion-model route because it never fetched the companion text
        # encoder + VAE. The rule now requires the companion fetch first.
        # 2026-09-26 (user clarification): close the loophole — never pick a
        # self-contained checkpoint route merely to avoid the companion fetch.
        # 2026-09-26 (instruction-only fix, seen live run 23:45): the model emitted
        # the fetch block as a LIST OF BARE STRINGS ("fetcher: input") instead of a
        # list of objects, so the parser dropped the whole block and no plan was
        # produced. The Tier 0 fetch-format rule now states the list-of-objects
        # shape (same as a plan's step list), forbids bare strings, and adds a
        # self-check. These markers prove the strengthened rule is bundled.
        # 2026-09-26 (run-1 gap): the enqueue_generation action omitted the
        # TOP-LEVEL models list (session-151 removed the app fallback), so the job
        # was refused. The Tier 0 rule now requires the top-level models list.
        # 2026-09-25 (bug fix, seen live run ag_fcb228ed1a45): the context-fetch
        # redesign condensed the old ACTION_INSTRUCTIONS into Tier 0 and DROPPED
        # the mandatory plan shape/order + the "must end with generate" rule, so
        # the agent emitted launch_pod-first, build_workflow-last plans. These
        # markers prove the restored rules are in the bundled Tier 0 prompt.
        # 2026-10-01 (user decision): the AI may now CHOOSE the canvas size per
        # image (multiples of 16, >= 2 MP, no hard cap).
        # 2026-10-02 (user decision): the resolution-follows-framing rule is
        # REMOVED — the canvas size has NO connection to framing.
        ("tier0 canvas-size rule (2026-10-02)", "CANVAS SIZE (user decision 2026-10-02)", "string"),
        ("resolution-follows-framing rule REMOVED (2026-10-02)", "RESOLUTION FOLLOWS THE FRAMING", "absent"),
        # 2026-10-01 (user decision): the AI learns WHERE each kind of knowledge
        # is recorded (general lessons -> guidelines; model-specific -> model
        # record) instead of a "check both files" rule.
        ("tier0 form-fill canonical rule (2026-09-25)", "FORM-FILL CANONICAL RULE", "string"),
        # 2026-11-24 (plan-first fix): the prompt/negative text must ride in the
        # action's "value" field, named explicitly so the model stops renaming it.
        ("payload-size log line (2026-09-25)", "Payload assembled: %d chars", "string"),
        ("unified edit target list (2026-09-25)", "taste_profile | model:<filename>", "string"),
        # 2026-09-25 (user mandate): the six legacy edit actions are RETIRED in
        # favour of ONE `edit` action; a typeless action is dropped loudly.
        ("unified edit action doc (2026-09-25)", "THE ONE MEMORY-EDIT ACTION", "string"),
        ("typeless-action guard (2026-09-25)", "Dropping a TYPELESS action", "string"),
        ("legacy edit normalization (2026-09-25)", "normalized to edit (target=", "string"),
        ("request_visual_log action doc (2026-09-25)", "request_visual_log", "string"),
        # 2026-09-26 (seen live): the Tier 0 prompt now forbids FABRICATING fetch
        # results (no [RESULTS] sections) and demands well-formed context-fetch
        # blocks. This marker proves the instruction is in the bundled module.
        # 2026-09-27 (seen live: an experiment ran but the AI wrote the group id
        # INSIDE the intent text, so the images were never tagged): the
        # comparison tags are now a HARD RULE with a mandatory self-check, and
        # the visual-analysis protocol compares attached experiment images.
        ("experiment tags are top-level fields (2026-09-27)", "TOP-LEVEL keys on the action object", "string"),
        ("experiment self-check rule (2026-09-27)", "EXPERIMENT SELF-CHECK", "string"),
        ("experiment analysis from attached images (2026-09-27)", "belong to an EXPERIMENT", "string"),
        # 2026-09-27 (user mandate): experiment THOROUGHNESS (no cap) + the
        # character LoRA-stack-at-creation rule + the source-priority rule.
        ("experiment thoroughness rule (2026-09-27)", "THOROUGHNESS OVER BREVITY", "string"),
        ("source priority rule (2026-09-27)", "SOURCE PRIORITY — THE USER AND YOUR OWN NOTES OUTWEIGH OUTSIDE CLAIMS", "string"),
        # 2026-09-27 (user mandate): the character LoRA stack must be PROVEN +
        # user-PREFERRED only — never a LoRA chosen from the author's notes.
        # 2026-09-27 (user mandate): new creations are INDEPENDENT of past
        # creations, and an experiment is designed from the current request +
        # the open questions only (comparability is within-batch).
        ("experiment is independent (2026-09-27)", "AN EXPERIMENT IS INDEPENDENT", "string"),
        # 2026-09-27 (user mandate): an experiment's BASELINE is the user's
        # preferred image (the preferences are held constant and only the tested
        # variable changes), a test is a TWO-PART check (target effect AND no
        # preference damage), the reply prints a "Held constant this batch:"
        # line, and preference-regression lessons are recorded after rating.
        ("experiment two-part check (2026-09-27)", "A TEST IS A TWO-PART CHECK", "string"),
        ("held-constant-this-batch line (2026-09-27)", "Held constant this batch:", "string"),
        ("preference-regression lesson (2026-09-27)", "PREFERENCE-REGRESSION LESSON", "string"),
        # 2026-09-27 (user request): when the plan parser rejects an app-plan
        # block, it now logs a plain-English diagnosis (quote/brace balance) plus
        # the FULL raw block, so the exact break is visible in dashboard.log.
        ("rejected plan block diagnosis (2026-09-27)", "REJECTED PLAN BLOCK — diagnosis:", "string"),
        # 2026-09-27 (Mods_to_make.md lines 3/5/7/11): the experiment-announcement
        # ban, the running-average guidance refinement, one-batch-at-a-time, and
        # the check-history-before-fetching rule (backend + dist copies synced).
        ("never announce a running experiment (2026-09-27)", "NEVER ANNOUNCE OR RECORD A RUNNING EXPERIMENT", "string"),
        ("new results refine the guidance (2026-09-27, reworded 2026-09-30)", "NEW RESULTS REFINE THE GUIDANCE", "string"),
        ("one batch at a time rule (2026-09-27)", "ONE BATCH AT A TIME", "string"),
        # 2026-09-30 (user mandate): the evidence-weight system (updated state of
        # evidence, weight tags, coverage, movement rules, hypotheses-not-mandates).
        # 2026-09-30 (user mandate, after the 11:22 degeneration + the auto-analysis
        # report): concrete wording for the evidence rules + a direct action line;
        # analysis is ON REQUEST only; discussion before edits.
        ("analysis is never automatic (2026-09-30)", "ANALYSIS IS NEVER AUTOMATIC", "string"),
        ("edits only after discussion (2026-09-30)", "EDITS ONLY AFTER DISCUSSION (user mandate 2026-09-30)", "string"),
        # 2026-09-30 addendum 3 (user reports after the session-220 build): the
        # bare-question path is now a rigid 3-step procedure; weight 8 is
        # reserved for user-dictated standing facts; the AI never asks the user
        # to classify its own memory rules; analysis targets the most recent
        # image turn only.
        ("which images to analyze rule (2026-09-30)", "WHICH IMAGES TO ANALYZE (direct action)", "string"),
        # 2026-10-02 (reference-image stages 2-5): the Tier 0 block teaching the
        # AI the ways to use a picture + the user-only training rule.
        ("reference pictures block (2026-10-02)", "REFERENCE PICTURES (user request 2026-10-02)", "string"),
        ("face-swap mode (2026-10-02)", "SWAP THIS FACE (ReActor)", "string"),
        ("pose-control mode (2026-10-02)", "MATCH THIS POSE (Krea-2 pose ControlNet)", "string"),
        ("LoRA creation by the agent (2026-11-26)", "CREATING A LoRA (user decision 2026-11-26)", "string"),
    ],
    "backend.graph_validate": [
        # 2026-11-27 (graph pre-flight, Layer 2): the new module that checks a
        # graph's node classes, model files and LoRA base models before a run.
        ("graph pre-flight module (2026-11-27)", "missing_node_classes", "name"),
        ("graph pre-flight LoRA check (2026-11-27)", "lora_base_mismatches", "name"),
    ],
    "backend.tier0_rules": [
        # 2026-12-13: the Tier-0 rules live in two LIVE files loaded by this module.
        ("tier0 rules module logger (2026-12-13)", "Tier0Rules", "string"),
        ("tier0 rules seed log (2026-12-13)", "Seeded the editable rules file", "string"),
        ("tier0 rules bundled fallback (2026-12-13)", "bundled template", "string"),
    ],
    "backend.prompt_template": [
        # 2026-12-01 (user mandate): the image prompt template lives in its OWN
        # live file (read at request time), so the agent can edit it with NO rebuild.
        ("prompt-template module logger (2026-12-01)", "PromptTemplate", "string"),
        ("prompt-template seed log (2026-12-01)", "Seeded the editable prompt-template file", "string"),
    ],
    "backend.custom_node_registry": [
        # 2026-11-27 (seen live 16:14): the registry must answer for a core node
        # ("built-in, needs no pack") and for a locally verified pack (VHS_*),
        # instead of reporting "no pack found" for both.
        ("registry core-node answer (2026-11-27)", "is a BUILT-IN ComfyUI node", "string"),
    ],
    "backend.default_models": [
        # 2026-11-30 (user decision): the standing Default Model Stack module.
        ("default stack data file (2026-11-30)", "default_models.json", "string"),
        ("default stack logger (2026-11-30)", "DefaultModels", "string"),
    ],
    "backend.context_fetchers": [
        # 2026-12-13: start_pod (AI-controlled early pod start) + system_rules (read the AI's own rules).
        ("start_pod fetcher (2026-12-13)", "_f_start_pod", "name"),
        ("system_rules fetcher (2026-12-13)", "_f_system_rules", "name"),
        ("nano_banana_guidelines fetcher (2026-12-27)", "_f_nano_banana_guidelines", "name"),
        ("start_pod rule in the request-type map (2026-12-13)", "EARLY POD START: in this FIRST fetch round, also include start_pod", "string"),
        # 2026-11-27 (video memory + reuse): three video fetchers.
        ("video fetchers (2026-11-27)", "video_workflows", "string"),
        ("video route colour grade pointer (2026-12-21)", "its params carry NO color_grade unless the user explicitly asked for a colour grade or look", "string"),
        ("video LoRA fetcher (2026-11-27)", "video_loras", "string"),
        # 2026-11-27 (video memory): the per-family defaults fetcher.
        ("video settings fetcher (2026-11-27)", "VIDEO SETTINGS", "string"),
        # 2026-11-27 (seen live 16:14): the fetcher must NOT print a step count
        # that contradicts the family's own generation knowledge.
        ("video settings no step count (2026-11-27)", "the STEP COUNT is NOT here", "string"),
        # 2026-11-27 (seen live 17:01): the fetcher must name the WORKFLOW id to
        # pass, not the recipe id (the agent passed rc_ and got a 404).
        ("video workflow id label (2026-11-27)", "pass THIS id in a job's", "string"),
        # 2026-10-02 (Mods_to_make.md line 25): the opt-in thinking_history fetcher.
        ("thinking_history fetcher (2026-10-02)", "thinking_history", "string"),
        # 2026-11-30: the app ATTACHES the live pod/queue state at the start of
        # the turn, so the map now tells the model NOT to fetch it again.
        ("app-state pre-attached (2026-11-30)", "ALREADY ATTACHED the live pod/queue state at the start of this turn", "string"),
        # 2026-09-25 (regression fix, seen live): a generation request must fetch
        # the settings/prompting/LoRA guidance too, not just the essentials —
        # yesterday's always-sent block carried it, the fetch map did not.
        ("create-image map requires settings guidelines (2026-09-25)", "guidelines_section \"Workflow settings (steps / CFG / sampler / resolution)\"", "string"),
        # 2026-09-25 (user-approved plan): the context-fetch layer — the local
        # data catalog the assistant fetches on demand.
        ("context fetchers module (2026-09-25)", "Context-fetch layer", "string"),
        # 2026-09-27 (Mods_to_make.md line 11): the character / body-type fetchers.
        ("characters fetcher (2026-09-27)", "characters_and_body_types", "string"),
        # 2026-10-02 (Stage 5 gap fix): the reference_images fetcher + the body
        # type's reference-image render.
        ("reference_images fetcher (2026-10-02)", "stored reference image(s)", "string"),
        ("body type reference image render (2026-10-02)", "reference image (a picture of this physique)", "string"),
        # 2026-09-27 (user mandate): the experiment-design map no longer fetches
        # past experiment groups — design from the current request + open
        # questions only, and the verdict on a variable's LAST test gates
        # whether it may be re-run (user mandate 2026-11-21).
        ("experiment design independence (2026-09-27)", "an experiment is INDEPENDENT in subject/seed/baseline", "string"),
        # 2026-09-27 (user mandate): the experiment-design map now fetches the
        # user's preference constants (guidelines_essential + the anatomy / LoRA /
        # model sections) so the baseline is the user's preferred image.
        ("experiment design preference constants (2026-09-27)", "the CONSTANTS of the batch are the user's STANDING PREFERENCES", "string"),
        ("character_get fetcher (2026-09-27)", "character_get needs a character id or name", "string"),
        # 2026-09-27 (physique-LoRA feature): the base-family + physique-LoRA
        # renderers in character_get / body_type_get.
        ("body lora renderer (2026-11-26)", "body lora (QUEUE this add_model", "string"),
        ("base family renderer (2026-09-27)", "base family (PINNED)", "string"),
        # 2026-09-27 (user decision): body_type_get renders the eight physique
        # attributes one per line.
        ("body type attribute renderer (2026-11-26)", "physique attributes:", "string"),
        # 2026-09-27 (user request): the redundant prompt-template line was
        # removed from character_get — appearance is the single locked block.
        ("prompt template line REMOVED (2026-09-27)", "prompt template: ", "absent"),
        # 2026-09-27 (user mandate): the create-a-character request-type map entry.
        ("create character request-type map (2026-09-27)", "create a character / body type: characters_and_body_types", "string"),
        # 2026-09-27 (user mandate): the refine-a-character request-type map entry
        # (LoRA-first: re-tune attached LoRAs, then search the library for more).
        ("refine character request-type map (2026-09-27)", "refine a character / body type: characters_and_body_types", "string"),
        ("fetcher registry (2026-09-25)", "FETCHERS", "name"),
        # 2026-10-01 (user decision): the open-questions fetcher reads the
        # separate file (replaces guidelines_open_questions).
        ("open questions fetcher (2026-10-01)", "OPEN QUESTIONS — the experiment queue", "string"),
        # 2026-09-30 (seen live: a model degenerated summarizing the bare
        # id/name list): recipes_list now renders a meaningful summary line.
        ("recipes_list summary (2026-09-30)", "summary — fetch recipe_get for one recipe's tool knowledge", "string"),
        # 2026-09-30 (user mandate): recipes/favorites are KNOWLEDGE, never
        # templates — the new scoped fetchers + the withheld-designs wording.
        ("recipes_search fetcher (2026-09-30)", "recipes_search", "string"),
        ("favorites_recipes fetcher (2026-09-30)", "favorites_recipes", "string"),
        ("recipe knowledge-only renderer (2026-09-30)", "a recipe is knowledge, never a template", "string"),
        ("favorites designs withheld (2026-09-30)", "designs are never shown", "string"),
        # 2026-09-30 addendum 3: a bare-question map line (rigid one-fetch
        # procedure) + the analyze-image(s) line scoped to the most recent
        # image turn.
        ("bare-question map line (2026-09-30)", "a question about a recorded strength, preference, model, or setting", "string"),
        ("analyze most-recent-batch map line (2026-09-30)", "MOST RECENT image turn", "string"),
        ("section indexer (2026-09-25)", "_split_sections", "name"),
        ("receipt logging (2026-09-25)", "[ContextFetch] %s query=", "string"),
        ("models_search honest empty (2026-09-25)", "no models matched", "string"),
        ("video_loras ranked search (2026-12-24)", "more weaker matches not shown", "string"),
        ("video_loras no-match message (2026-12-24)", "no LoRA matched those words", "string"),
        ("fetch dedupe renderer (2026-09-26)", "already sent earlier in this turn", "string"),
        ("repeatability tags (2026-09-26)", "[repeat: no — complete set]", "string"),
        ("concept-first request map (2026-11-30)", "CONCEPT-FIRST, TWO ROUNDS", "string"),
        ("companion-fetch in request map (2026-11-30)", "COMPANION FETCH (HARD RULE, only when you DEVIATE from the default base)", "string"),
        ("models_library last-resort rule (2026-09-26)", "LAST-RESORT fallback", "string"),
        # 2026-09-26 (user mandate): the Speed discipline section now reaches the
        # AI during a generation, and the map emphasizes search efficiency.
        ("speed-discipline in create-image map (2026-09-26)", "guidelines_section \"Speed discipline\"", "string"),
        ("search-efficiently in request map (2026-09-26)", "Search efficiently and decide for yourself when you have enough", "string"),
        ("plan-searches-together in request map (2026-11-30)", "together and put every query you need into this same round", "string"),
        ("consent-gated fetchers (2026-09-25)", "CONSENT-GATED", "string"),
        # 2026-09-25 (user mandate: unified store + persisted dead flag): the
        # model-line renderer flags URLs found in the persisted never-again
        # store, not just the in-memory verified-dead set.
        ("persisted never-again dead flag (2026-09-25)", "URL in the NEVER-AGAIN list", "string"),
        # 2026-09-27 (seen live): experiment_get / experiments_history read a
        # non-existent "runs" key, so the AI never saw past experiments' images.
        # Fixed to read the real flat "images" list; the request map now also
        # states the mandatory experiment tags.
        ("experiment_get reads flat images (2026-09-27)", "image(s) in the flat list", "string"),
        ("experiment tags in request map (2026-09-27)", "MUST carry the structured experiment_group", "string"),
        # 2026-09-27 (user decision): the combined prompt_blueprint fetcher
        # (skeleton + grading criteria in two sections) + the image-ID
        # resolution in image_metadata. experiment_get is now EXPLICIT-ONLY
        # (removed from the design map — see the independence marker above).
        ("prompt_blueprint fetcher (2026-09-27)", "PROMPT SKELETON — the categories EVERY prompt must address", "string"),
        ("prompt_blueprint grading criteria section (2026-09-27)", "GRADING CRITERIA — the per-criterion list", "string"),
        ("prompt_blueprint in create-image map (2026-09-27)", "hardcore sexual content, not only softcore posing), prompt_blueprint", "string"),
        ("experiment_get explicit-only (2026-09-27)", "fetch ONLY when the user EXPLICITLY asks to compare with a past experiment", "string"),
        ("image_metadata image-ID resolution (2026-09-27)", "resolved image ID", "string"),
        # 2026-09-27 (user report: the AI stopped proposing future-experiment
        # ideas after the fetch upgrade): a new fetcher returns every section's
        # 'Open questions:' block, and the experiment-design map now requires it.
        # 2026-10-01 (user decision): the open-questions fetcher + the design map
        # now use the separate file (renamed from guidelines_open_questions).
        ("open_questions in design map (2026-10-01)", "open_questions (the current experiment queue", "string"),
        # 2026-11-28 (user mandate): the open-questions fetch now ends with the
        # record-and-retire reminder (remove/replace answered questions).
        ("open-questions fetch reminder (2026-11-28)", "REMINDER: follow RECORDING RESULTS in your rules", "string"),
    ],
    # 2026-09-25 (user mandate): ONE data store — every data file lives in the
    # exe's folder; source mode resolves to dist/ too (no duplicate stores).
    "backend.data_paths": [
        ("data paths module (2026-09-25)", "ONE store location for every local data file", "string"),
        ("data dir helper (2026-09-25)", "data_dir", "name"),
    ],
    "backend.visual_taste": [
        # 2026-09-25 (user-approved plan): the visual taste storage module.
        ("visual taste module (2026-09-25)", "VISUAL TASTE PROFILE (editable memory — target: taste_profile", "string"),
        ("calibration round recorder (2026-09-25)", "record_calibration_round", "name"),
        ("calibration log renderer (2026-09-25)", "render_calibration_log", "name"),
        # 2026-09-25 (unified edit): the profile is rendered in the canonical
        # editable form (target: taste_profile).
        ("editable taste profile (2026-09-25)", "editable memory — target: taste_profile", "string"),
    ],
    "backend.memory_edit": [
        # 2026-09-25 (user mandate): the ONE unified memory-edit dispatcher.
        ("unified edit dispatcher (2026-09-25)", "Unknown edit target", "string"),
        ("canonical model knowledge renderer (2026-09-25)", "render_model_knowledge_line", "name"),
        ("model knowledge line parser (2026-09-25)", "parse_model_knowledge_line", "name"),
        # The UNKNOWN knowledge block moved here from assistant.py (the
        # canonical renderer now lives in this module).
        ("snapshot UNKNOWN routing line (2026-09-23)", "look it up ROUTED BY URL TYPE", "string"),
        # 2026-09-27 (Approve-All failure): the "no change" error now names the
        # valid field labels so the AI can self-correct.
        ("no-change error names valid labels (2026-09-27)", "valid labels:", "string"),
        # 2026-09-29 (seen live 23:54): an edit that only touches the read-only
        # `author says` segment now returns a precise error instead of the
        # confusing "civitai_summary is not settable" message.
        ("author-says read-only error (2026-09-29)", "which is the model author's own description and is READ-ONLY", "string"),
        # 2026-09-30 (Approve-All failure, seen live 16:57): the "find not found"
        # error now names the most common cause — anchoring on the head line.
        ("head-line not-editable error hint (2026-09-30)", "is app plumbing and NOT editable", "string"),
        # 2026-09-30 session 223 (edits failed AGAIN, seen live 19:41+20:15): the
        # STRUCTURED APPEND form — field + append text, no find/replace — removes
        # the anchoring/label failure class mechanically.
        ("structured model-knowledge append (2026-09-30)", "STRUCTURED APPEND", "string"),
        ("appendable knowledge fields list (2026-09-30)", "_APPENDABLE_KNOWLEDGE_FIELDS", "name"),
        ("author-says append rejection (2026-09-30)", "it can never be appended to", "string"),
        # 2026-10-01 (user decision): the open_questions edit target — a
        # structured add/remove, no find/replace.
        ("open questions edit target (2026-10-01)", "Unknown open-question op", "string"),
        # 2026-11-28 (user mandate): op "supersede" retires one segment of a model
        # field and archives it, so a field never stacks two contradictions.
        ("model supersede op (2026-11-28)", "Model knowledge SUPERSEDE on", "string"),
        ("supersede helper (2026-11-28)", "_supersede_model_knowledge", "name"),
    ],
    "backend.open_questions": [
        # 2026-10-01 (user decision): open questions moved OUT of the guidelines
        # into their OWN file, read with the `open_questions` fetch and changed
        # with an `edit` action (target: open_questions).
        ("open questions module (2026-10-01)", "in its OWN file (user decision 2026-10-01)", "string"),
        ("open questions migration (2026-10-01)", "migrate_from_guidelines", "name"),
        ("open questions add (2026-10-01)", "Open question added to", "string"),
        ("open questions remove (2026-10-01)", "Open question removed from", "string"),
        # 2026-11-28 (user mandate): op "replace" updates one question in place.
        ("open questions replace op (2026-11-28)", "Open question updated in", "string"),
        # 2026-11-28: the fetch renders each question as "[kind] text", so the
        # AI copies the tag; add/remove/replace strip it before matching.
        ("open questions kind-tag strip (2026-11-28)", "copy the question EXACTLY as shown, so the tag arrives inside the text.", "string"),
    ],
    "backend.model_tracking": [
        # 2026-09-24 (Mods_to_make.md "Now"): Color grading feedback criterion.
        ("color grading criterion (2026-09-24)", "color_grading", "string"),
        ("color grading label (2026-09-24)", "Color grading", "string"),
        # 2026-09-25 (user-approved plan): six new visual-analysis criteria.
        ("hands & feet criterion (2026-09-25)", "hands_feet", "string"),
        ("depth of field criterion (2026-09-25)", "depth_of_field", "string"),
        ("eye quality criterion (2026-09-25)", "eyes", "string"),
        ("genitals criterion (2026-09-25)", "genitals", "string"),
        ("composition criterion (2026-09-25)", "composition", "string"),
        ("artistic style criterion (2026-09-25)", "artistic_style", "string"),
        ("physique label rename (2026-09-25)", "Body proportions / physique", "string"),
    ],
    "backend.experiments": [
        # 2026-09-24 (Mods_to_make.md "Now"): comparison-experiment history +
        # short user-typable image IDs. BLINDING REMOVED (user decision
        # 2026-09-25): lift_blind is GONE — old "blinded" fields are stripped
        # on load instead (the marker tracks the removal docstring).
        ("experiment history module (2026-09-24)", "New comparison group", "string"),
        ("blinding removed — stripped on load (2026-09-25)", "BLINDING REMOVAL (user decision 2026-09-25)", "string"),
        ("experiment run-batch helper (2026-09-24)", "images_in_same_batch", "name"),
        ("image-ID assignment (2026-09-24)", "assign_image_id", "name"),
        ("chat image-ID resolver (2026-09-24)", "find_image_ids_in_text", "name"),
    ],
    "backend.image_metadata": [
        # 2026-12-13 (faster gallery/viewer): seek-based chunk reader + per-file cache.
        ("per-file metadata cache (2026-12-13)", "cached_png_info", "name"),
        ("one-picture details row (2026-12-13)", "details_row", "name"),
        # 2026-09-24 (Mods_to_make.md "Now"): the 'experiment' PNG chunk
        # (group / role / variable / blinded / image_id) alongside 'intent'.
        ("experiment PNG chunk writer (2026-09-24)", "write_experiment_metadata", "name"),
        ("experiment PNG chunk reader (2026-09-24)", "read_experiment_metadata", "name"),
        # 2026-11-24 (reference-picture recipe): read ONE file's embedded recipe
        # so a generated reference picture's prompt can reach the AI.
        ("reference-picture recipe reader (2026-11-24)", "recipe_for_path", "name"),
        # 2026-11-24 (video metadata): the recipe sidecar written beside a video.
        ("video recipe sidecar writer (2026-11-24)", "generation recipe sidecar", "string"),
        ("video recipe sidecar reader (2026-11-24)", "read_output_recipe_sidecar", "name"),
    ],
    "backend.reference_images": [
        # 2026-10-02 (reference-image feature): the local store for pictures
        # the user feeds the generator.
        ("reference-image store (2026-10-02)", "Saved reference image", "string"),
        # 2026-11-24 (reference sheet): several photos combined into one grid.
        ("reference-sheet builder (2026-11-24)", "Built reference sheet", "string"),
        ("reference-sheet meta reader (2026-11-24)", "reference_sheet_meta", "name"),
    ],
    "backend.face_swap": [
        # 2026-10-02 (Stage 2): ReActor face swap — verified identifiers.
        ("face-swap node class (2026-10-02)", "ReActorFaceSwap", "string"),
        ("face-swap model file (2026-10-02)", "reswapper_256.onnx", "string"),
    ],
    "backend.face_identity": [
        # 2026-10-02 (user request "images with other people" / "my own body"):
        # several real people in one image, as a CHAIN of face swaps. Markers are
        # string constants that sit WHOLLY on one source line (a marker whose
        # phrase wraps across two lines never matches — AGENTS.md).
        ("identity normalizer (2026-10-02)", "normalize_identities", "name"),
        ("identity cap (2026-10-02)", "MAX_IDENTITIES", "name"),
        ("identity chip label (2026-10-02)", "Use these people", "string"),
        ("identity log line (2026-10-02)", "real people are placed in this image", "string"),
    ],
    "backend.control_net": [
        # 2026-10-02 (Stage 4): Krea-2 pose ControlNet — verified identifiers.
        ("control LoRA file (2026-10-02)", "krea2_turbo_openpose_controlnet.safetensors", "string"),
        ("control node class (2026-10-02)", "Krea2OstrisEditModelPatch", "string"),
    ],
    "backend.lora_training": [
        # 2026-10-02 (Stage 3): LoRA training — verified trainer + arch.
        ("training arch (2026-10-02)", "krea2", "string"),
        ("training trainer repo (2026-10-02)", "https://github.com/ostris/ai-toolkit", "string"),
        # 2026-11-26 (fix, seen live): the training bootstrap upgrades PyAV so
        # ComfyUI can start (the image's old av crashed the trainer pod).
        ("training PyAV upgrade (2026-11-26)", "could not upgrade PyAV (av)", "string"),
        # 2026-11-26 (fix, seen live): the trainer command uses python3 and the
        # bootstrap records the ai-toolkit pip result.
        ("training trainer command (2026-11-26)", "python3 -u run.py /tmp/train_config.yaml", "string"),
        ("training ai-toolkit pip result (2026-11-26)", "ai-toolkit pip OK", "string"),
        # 2026-11-26 (fix, seen live): the base weights come from the not-gated
        # Comfy-Org mirror — the gold-standard Krea-2 Turbo the user generates with.
        ("training gold-standard base (2026-11-26)", "Comfy-Org/Krea-2", "string"),
        ("training gold-standard base file (2026-11-26)", "diffusion_models/krea2_turbo_bf16.safetensors", "string"),
    ],
    "backend.recipe_library": [
        ("Wan 2.2 A14B dual-expert MoE (2026-12-21)", "Wan 2.2 A14B dual-expert", "string"),
        ("WanFirstLastFrameToVideo bridge (2026-12-21)", "WanFirstLastFrameToVideo", "string"),
        # 2026-09-27 (fix, seen live): the CLIPLoader type test is now
        # punctuation-insensitive (a "Qwen3-VL" variant fell through to sd3 and
        # Krea-2 rejected the conditioning), the builder prefers a Krea-2
        # encoder when several are queued, and a mismatch warns pre-spend.
        ("krea2 encoder family test (2026-09-27)", "Qwen3-VL / Krea-2 family encoder", "string"),
        # 2026-10-02 ("images with other people"): the builder chains ONE face swap
        # per attached person, each told which face in the image to replace.
        ("identity chain log (2026-10-02)", "Each one is a chained face swap", "string"),
        ("identity chain parameter (2026-10-02)", "face_identities", "string"),
        ("text encoder choice log (2026-09-27)", "Text encoder choice: using", "string"),
        ("pre-spend encoder mismatch warning (2026-09-27)", "is NOT recognised as a Krea-2 (Qwen3-VL) encoder", "string"),
        # 2026-09-23 (user-approved plan): per-model knowledge record helpers.
        ("model knowledge text fields (2026-09-23)", "MODEL_NOTE_TEXT_FIELDS", "name"),
        ("update_model_notes helper (2026-09-23)", "update_model_notes", "name"),
        ("structured knowledge setter (2026-09-23)", "set_model_knowledge_field", "name"),
        ("knowledge merge helper (2026-09-23)", "enrich_model_knowledge_entry", "name"),
        ("missing-knowledge listing (2026-09-23)", "models_missing_knowledge", "name"),
        # 2026-09-23 (user-approved AI-search policy): edit_model_notes can now
        # also set a model's download URL (user-approved card, http-s validated).
        ("edit_model_notes url handler (2026-09-23)", "User-approved URL update on model", "string"),
        ("edit_model_notes url validation (2026-09-23)", "must start with http:// or https://", "string"),
        # 2026-11-27 (video model coverage): VACE / Wan Animate graphs, the
        # same-model detail pass, frame interpolation, and the H3 reference
        # group dict all live in the builder.
        ("video family VACE wiring (2026-11-27)", "WanVaceToVideo", "string"),
        ("video family Animate wiring (2026-11-27)", "WanAnimate2ToVideo", "string"),
        ("video detail pass (2026-11-27)", "Video DETAIL PASS on", "string"),
        ("frame interpolation stage (2026-11-27)", "FrameInterpolationModelLoader", "string"),
        ("H3 reference group dict (2026-11-27)", "ref_images", "string"),
        # 2026-09-24 (seen live: 10+ failed pods): the realismByStableYogi
        # family (v25/v30/...) are raw Krea-2 UNETs — the v30 file slipped the
        # "krea2"-substring check, was queued as a checkpoint, and every
        # workflow on it failed instantly. The FAMILY RULE docstring + the v30
        # known-name entry are the freshness proof.
        ("realismByStableYogi family rule (2026-09-24)", "FAMILY RULE (fix 2026-09-24", "string"),
        ("known krea2 v30 filename (2026-09-24)", "realismbystableyogi_v30int8fp8extended_3215326.safetensors", "string"),
        # 2026-10-01 (plumbing): the workflow builder validates the AI-chosen
        # resolution (multiples of 16, >= 2 MP) and falls back to the model's
        # max 16:9 on an invalid size.
        ("ai-resolution validation helper (2026-10-01)", "Using the AI-chosen resolution", "string"),
        # 2026-10-02 (reference-image feature): the builder emits an img2img
        # graph (LoadImage -> ImageScale -> VAEEncode) when a reference image
        # is provided.
        ("img2img reference-image builder (2026-10-02)", "img2img: starting from reference image", "string"),
        ("ai-resolution invalid fallback (2026-10-01)", "is INVALID (each dimension must be a multiple of 16", "string"),
        # 2026-09-29 (speed): persist measured model sizes so future launches
        # skip the size HEAD.
        ("record measured model sizes (2026-09-29)", "record_model_sizes", "name"),
        ("record measured sizes log (2026-09-29)", "future launches skip the size HEAD", "string"),
        # 2026-11-23 (video 400 failure, seen live): MiniMaxH3SigmaShift REQUIRES
        # shift_video + shift_audio inputs (ComfyUI master node schema) — the graph
        # used to send only "model", so ComfyUI rejected every minimax video job.
        ("minimax sigma shift inputs (2026-11-23)", "MiniMax H3 sigma shift inputs set", "string"),
        # 2026-11-23 (clip=None crash, seen live): MiniMax H3 video now REQUIRES
        # its own text encoder + video VAE (the pruned checkpoint carries no
        # clip/vae) and wires dedicated CLIPLoader/VAELoader nodes when queued.
        ("minimax companion loaders (2026-11-23)", "MiniMax H3 companion loaders wired", "string"),
        # 2026-11-24 (quality + speed, from Comfy-Org's official MiniMax H3 t2v
        # template): the video graph uses the family's own sampler/scheduler
        # (MiniMax res_multistep/simple), snaps the frame count UP to the
        # model's 17-frame grid, and applies MiniMax LoRAs model-only.
        ("minimax frame grid snap (2026-11-24)", "snapped UP to the %d-frame grid", "string"),
        # 2026-11-24 (user decision): H3's own audio is DISCARDED and the
        # attached picture becomes the frame-0 guide + <Picture 1> reference.
        ("minimax reference-to-video (2026-11-24)", "MiniMaxH3ReferenceToVideo", "string"),
        ("minimax frame-0 guide anchor (2026-11-24)", "MiniMaxH3AddGuide", "string"),
        ("minimax res_multistep sampler (2026-11-24)", "res_multistep", "string"),
        # 2026-11-24 (user decision): a reference picture is wired as the
        # frame-0 guide AND as the identity reference, never as first_frame.
        ("minimax reference-to-video log (2026-11-24)", "wired as the", "string"),
        # 2026-11-24 (long-video loss fix): a long H3 clip is built as chained
        # segments, EACH written as its own mp4 on the pod; the app joins them
        # into ONE file on the user's own computer (backend.video_stitch).
        ("minimax long-video per-segment graph (2026-11-24)", "Built a LONG-VIDEO workflow", "string"),
        ("minimax per-segment output (2026-11-24)", "written as its own mp4 on the pod", "string"),
        # 2026-11-24 (user decision): H3's generated audio is decoded and muxed
        # into the MP4.
        ("minimax audio decode node (2026-11-24)", "VAEDecodeAudio", "string"),
        ("minimax audio mux log (2026-11-24)", "generated audio decoded and muxed", "string"),
        # 2026-12-22: WanH3 long videos - pieces 2+ are pseudo-hybrid from the previous last frame.
        ("wanh3 pieces 2+ pseudo-hybrid log (2026-12-22)", "pseudo-hybrid from previous last frame", "string"),
        # 2026-12-24: WanH3 Hybrid can start from a still (Wan I2V draft, H3 opening Native).
        ("wanh3 start-still log (2026-12-24)", "WanH3 Hybrid: starting from still", "string"),
    ],
    "backend.video_segments": [
        # 2026-11-24 (long-video segmentation, user mandate): the planner that
        # sizes a long clip to the cheapest card that holds the models.
        ("long-video segment planner (2026-11-24)", "Long video: targeting the", "string"),
        ("segmenter uses the real video canvas when the job omits size (2026-12-23)", "Segment planning canvas: job has no width/height", "string"),
        ("max_uncut_clip_seconds 2GB LoRA headroom (2026-12-27)", "lora_headroom=%.1f GB", "string"),
    ],
    "backend.video_stitch": [
        ("video frame extractor sseof fallback (2026-12-21)", "-sseof", "string"),
        ("film color grade helper (2026-12-21)", "apply_color_grade", "name"),
        ("AI-designed colour grade applier (2026-12-21)", "apply_designed_grade", "name"),
        ("AI-designed colour grade log (2026-12-21)", "[VideoGrade] Applying the designed colour grade to", "string"),
        ("video frame extractor (2026-12-21)", "extract_video_frame", "name"),
        # 2026-11-24 (user decision): the finished per-segment clips of a long
        # video are joined into ONE file on the user's OWN computer with ffmpeg.
        ("long-video local join (2026-11-24)", "Joining %d finished segment(s) into one video on this computer", "string"),
        ("long-video ffmpeg-missing guard (2026-11-24)", "ffmpeg was not found on this computer", "string"),
    ],
    "backend.recipe_autocomplete": [
        ("resolver civitai.red variant step (2026-09-23)", "civitai.red variant of the old URL", "string"),
        ("resolver civarchive step before HF/Civitai (2026-09-23)", "civarchive lookup for", "string"),
        # 2026-09-25 (bug fix, seen live run ag_953702e4e6b5): the civarchive
        # candidate was returned UNVERIFIED and every mirror pointed back to
        # the same dead HF link — the resolver never reached the HF step that
        # holds the working official URL. Candidates are now verified and a
        # dead one falls through to the next source.
        ("resolver verify-and-continue (2026-09-25)", "continuing to HuggingFace/Civitai", "string"),
        # 2026-11-01 (bug fix, seen live 13:33-13:34): the civitai.red twin was
        # returned WITHOUT verification, so a dead red twin of a dead URL
        # short-circuited the whole repair (the HF step that holds the working
        # link was never reached). The red twin is now verified and a dead one
        # falls through to the next source.
        ("resolver red-variant verify-and-continue (2026-11-01)", "continuing to the next source", "string"),
    ],
    # 2026-09-24 (user request): GPU blacklist + boot-failure threshold.
    # 2026-09-27 (user mandate): the favorites list was REMOVED.
    "backend.gpu_preferences": [
        ("gpu prefs store filename", "gpu_preferences.json", "string"),
        ("gpu prefs blacklist add", "The deploy ladder will never attempt it.", "string"),
        ("gpu prefs favorites removed migration (2026-09-27)", "Removed the retired GPU favorites list", "string"),
        ("gpu prefs prune", "stale blacklist entr(y/ies) for GPU ids no longer in the catalog", "string"),
        ("gpu prefs price cap (2026-11-24)", "no GPU above $%.2f/hr will be attempted", "string"),
        ("gpu prefs multi-provider clouds (2026-12-15)", "VALID_CLOUDS", "name"),
        ("gpu prefs provider price caps (2026-12-15)", "provider_max_price_hr", "string"),
    ],
    "backend.gpu_stats": [
        ("gpu stats store filename", "gpu_stats.json", "string"),
        ("gpu stats boot record", "Boot time recorded", "string"),
        ("per-pod model download speed recorded (2026-12-19)", "Model download speed recorded", "string"),
        ("gpu stats stall record", "Stall event recorded", "string"),
        ("gpu stats boot-failure record", "BOOT FAILURE recorded", "string"),
        ("gpu stats trusted-pair helper (2026-09-26)", "A pair is TRUSTED (high-performing)", "string"),
        ("gpu stats video VRAM sample (2026-12-25)", "Recorded video VRAM sample for", "string"),
        ("gpu stats wilson score (2026-09-27)", "The Wilson score-interval LOWER bound", "string"),
        ("gpu stats performance reset (2026-09-27)", "GPU performance data RESET by the user", "string"),
        ("gpu stats smoothed boot rate (2026-09-27)", "The ranking score: the ADD-ONE SMOOTHED BOOT SUCCESS RATE", "string"),
        ("gpu stats smoothed boot formula (2026-09-27)", "(successes + 1) / (successes + failures + 2)", "string"),
        ("gpu stats cumulative boot total (2026-09-27)", "boot_seconds_total", "string"),
        ("gpu stats per-pair reset (2026-09-28)", "Reliability stats RESET by the user for", "string"),
        ("gpu stats generation timing recorder (2026-12-15)", "record_generation_timing", "name"),
        ("gpu stats expected dollar cost (2026-12-15)", "expected_cost_usd", "name"),
        ("gpu stats dollar weight (2026-12-15)", "DOLLAR_WEIGHT", "name"),
        ("gpu stats exploration bonus (2026-12-15)", "EXPLORATION_BONUS", "name"),
        ("gpu stats modal default timings (2026-12-15)", "MODAL_GPU_DEFAULT_TIMINGS", "name"),
        ("gpu stats rank key (2026-12-15)", "rank_key", "name"),
    ],
    # 2026-09-24 (user request): automatic boot-failure cooldowns.
    "backend.gpu_cooldowns": [
        ("gpu cooldowns store filename", "gpu_cooldowns.json", "string"),
        ("gpu cooldowns started", "COOLDOWN STARTED", "string"),
        ("gpu cooldowns success reset", "streak reset to 0, escalation level reset to base", "string"),
        ("gpu cooldowns full reset (2026-09-27)", "GPU cooldowns RESET by the user", "string"),
        # 2026-09-28 (Mods_to_make.md line 13): manual per-pair cooldown.
        ("gpu cooldowns manual set (2026-09-28)", "MANUAL cooldown set by the user", "string"),
    ],
    # 2026-09-28 (Mods_to_make.md line 27): gallery favorites store.
    "backend.gallery_favorites": [
        ("gallery favorites store filename (2026-09-28)", "gallery_favorites.json", "string"),
        ("gallery favorites toggle (2026-09-28)", "Starred", "string"),
        # 2026-11-30 (user report): deleting a favorited image must unstar it
        # too — the log line below proves the fixed endpoint is bundled.
        ("gallery favorites delete-unstars (2026-11-30)", "Removed deleted image", "string"),
    ],
    "backend.providers.modal_provider": [
        ("modal curated gpu catalog (2026-12-15)", "MODAL_GPU_CATALOG", "name"),
        ("modal list_gpu_types helper (2026-12-15)", "list_gpu_types", "name"),
        ("modal per-gpu all-in rate logging (2026-12-15)", "trying next ranked GPU", "string"),
    ],
    "backend.providers.vast_provider": [
        # 2026-12-15: confirm vanished instance twice before giving up (9fe5696),
        # keep shared R2 boot script across failed offers, skip unreachable hosts
        # within the same deploy, and remove the port 8189 http.server fallback.
        ("vast confirm vanished instance twice (2026-12-15)", "two lookups 5 s apart both empty", "string"),
        ("vast skip unreachable host in same deploy (2026-12-15)", "host already unreachable in this deploy", "string"),
        ("vast temporary 8189 http.server fallback removed (2026-12-15)", "python3 -m http.server 8189", "absent"),
    ],
}


def _collect(code) -> tuple[list[str], set[str], set[str]]:
    """Return (all string constants, all co_names, all co_varnames) recursively through the module.

    IMPORTANT (fix 2026-09-22): CPython compiles a LIST LITERAL of constants as a
    single TUPLE constant + BUILD_LIST, so the individual strings live inside a
    tuple in `co_consts` — NOT directly in it. The old walker skipped tuples, so a
    marker whose string sits in a `lines += [...]` list (e.g. the bootstrap's
    `df -h` lines) was reported MISSING even though it was in the bundle. Recurse
    into tuples/frozensets too.
    """
    strings: list[str] = []
    names: set[str] = set()
    varnames: set[str] = set()

    def walk(co):
        if co is None:
            return
        if hasattr(co, "co_names"):
            names.update(co.co_names)
        if hasattr(co, "co_varnames"):
            varnames.update(co.co_varnames)
        if hasattr(co, "co_consts"):
            for c in co.co_consts:
                if isinstance(c, str):
                    strings.append(c)
                elif isinstance(c, (tuple, frozenset, list)):
                    for item in c:
                        if isinstance(item, str):
                            strings.append(item)
                        elif hasattr(item, "co_consts"):
                            walk(item)
                elif hasattr(c, "co_consts"):
                    walk(c)

    walk(code)
    return strings, names, varnames


def main() -> int:
    outer = CArchiveReader(EXE)
    pyz = outer.open_embedded_archive("PYZ.pyz")

    # Sanity: list every bundled backend module name (helps spot a missing module).
    for k in pyz.toc:
        if "backend." in k.lower():
            print(f"PYZ entry: {k}", flush=True)

    failures = 0
    for module, checks in CHECKS.items():
        try:
            code = pyz.extract(module)
        except KeyError:
            # The entry script (desktop_app) is stored in the outer archive, not in the PYZ.
            try:
                import marshal
                code = marshal.loads(outer.extract(module))
            except Exception:
                print(f"FAIL: module {module} is NOT in the bundle", flush=True)
                failures += 1
                continue
        print(f"\nmodule: {module} (co_filename={code.co_filename})", flush=True)
        strings, names, varnames = _collect(code)
        for label, marker, kind in checks:
            if kind == "name":
                present = marker in names
            elif kind == "varname":
                present = marker in varnames
            elif kind == "absent":
                # NEGATIVE CHECK (2026-09-24): the marker must NOT appear —
                # used when a fix REMOVES code (e.g. the duplicate-generation
                # guard); a stale .pyc would still carry the old strings, so
                # absence proves the fresh module is bundled.
                present = not any(marker in s for s in strings)
            else:
                present = any(marker in s for s in strings)
            print(f"  {'PASS' if present else 'FAIL'}: {label}", flush=True)
            if not present:
                failures += 1

    # DATA-FILE MARKERS (2026-09-24): assistant_knowledge.md is bundled as a
    # DATA file (read at runtime), NOT compiled Python — its text can never
    # appear in a module's co_consts, so a module-marker for it ALWAYS fails
    # (the 2026-09-24 build hit exactly this false alarm). Data files are
    # verified by reading the dist copy directly instead.
    data_file_markers = [
        # 2026-09-28 (Mods_to_make.md lines 7 + 9): the knowledge mirror carries
        # the same two rules.
        # 2026-10-02 (user decision): the framing experiments were REVERTED — the
        # knowledge mirror carries the canvas-size rule (no framing connection)
        # + the where-knowledge-is-recorded rule; the framing learnings are gone
        # from both guidelines files and the old text must be ABSENT.
        ("dist/assistant_knowledge.md", "MINIMAX H3 CLIP LENGTH (HARD RULE"),
        ("backend/assistant_knowledge.md", "MINIMAX H3 CLIP LENGTH (HARD RULE"),
        ("dist/assistant_knowledge.md", "max uncut single clip"),
        ("backend/assistant_knowledge.md", "max uncut single clip"),
        ("dist/assistant_knowledge.md", "MOTION LORAS PER SHOT (HARD RULE"),
        ("backend/assistant_knowledge.md", "MOTION LORAS PER SHOT (HARD RULE"),
        ("dist/assistant_knowledge.md", "FILM PLAN COMPLETENESS (HARD RULE"),
        ("backend/assistant_knowledge.md", "FILM PLAN COMPLETENESS (HARD RULE"),
        ("dist/assistant_knowledge.md", "CANVAS SIZE (user decision 2026-10-02)"),
        ("dist/assistant_knowledge.md", "WHERE KNOWLEDGE IS RECORDED (user decision 2026-10-01"),
        # 2026-11-07 (Krea-2 VAE crash, seen live Nov 7): the knowledge mirror
        # carries the pick-time rule that queues the 2-D image VAE, never the
        # 5-D video VAE.
        ("dist/assistant_knowledge.md", "KREA-2 IMAGE VAE RULE (user mandate 2026-11-07"),
        ("dist/assistant_knowledge.md", "RESOLUTION FOLLOWS THE FRAMING", "absent"),
        ("dist/assistant_guidelines.md", "The canvas ORIENTATION must", "absent"),
        ("dist/assistant_guidelines.md", "Camera-first wording beats trailing framing clauses", "absent"),
        ("backend/assistant_guidelines.md", "The canvas ORIENTATION must", "absent"),
        ("backend/assistant_guidelines.md", "Camera-first wording beats trailing framing clauses", "absent"),
        ("dist/assistant_guidelines.md", "16:9 LANDSCAPE PREFERRED (user mandate, standing rule)"),
        ("dist/assistant_guidelines.md", "COMPOSE THE FRAME ON PURPOSE (user directive)"),
        # 2026-11-25 (user mandate): the live guidelines carry the seasoning
        # vibe-fit rule, and the knowledge mirror carries the concept's vibe.
        ("dist/assistant_guidelines.md", "FIT TO THE VIBE (user mandate 2026-11-25)"),
        ("backend/assistant_guidelines.md", "FIT TO THE VIBE (user mandate 2026-11-25)"),
        ("dist/assistant_knowledge.md", "FIT TO THE VIBE COMES FIRST"),
        ("dist/assistant_guidelines.md", "## Broad themes"),
        ("backend/assistant_guidelines.md", "## Broad themes"),
        ("dist/assistant_knowledge.md", "The Broad themes section"),
        ("dist/assistant_guidelines.md", "IF THE USER ASKS TO ADD SOMETHING TOO SPECIFIC"),
        ("backend/assistant_guidelines.md", "IF THE USER ASKS TO ADD SOMETHING TOO SPECIFIC"),
        # 2026-10-01 session 225 (edits failed AGAIN, seen live 11:30): the
        # verbatim rule now states PUNCTUATION INCLUDED in the knowledge manual
        # and both guidelines files.
        ("dist/assistant_knowledge.md", "PUNCTUATION INCLUDED"),
        ("dist/assistant_guidelines.md", "PUNCTUATION INCLUDED"),
        ("backend/assistant_guidelines.md", "PUNCTUATION INCLUDED"),
        # 2026-10-01 (user decision): the guidelines files no longer carry the
        # open-questions blocks; the knowledge mirror documents the separate file.
        ("dist/assistant_guidelines.md", "Open questions live in their OWN file"),
        ("backend/assistant_guidelines.md", "Open questions live in their OWN file"),
        ("dist/assistant_knowledge.md", "open questions live in their OWN file"),
        ("dist/assistant_knowledge.md", "FETCH the open questions for a normal generation"),
        ("dist/assistant_guidelines.md", "CONFIRMED REALISM LoRA (user-verified 2026-10-01)"),
        ("dist/assistant_knowledge.md", "NEVER USE A CHARACTER OR BODY TYPE UNLESS"),
        ("dist/assistant_knowledge.md", "pod_state AND queue_state at the start of every turn"),
        # 2026-09-28 (plan-drop fix): the knowledge mirror documents the
        # unbalanced-plan recovery + the two-cause retry message.
        ("dist/assistant_knowledge.md", "UNBALANCED PLAN RECOVERY (2026-09-28)"),
        # 2026-09-28 (Mods_to_make.md line 11): the pod-side helper skips a live
        # download of a file already present (source bundled as data).
        ("backend/pod_status_helper.py", "skipping redundant download"),
        ("backend/pod_status_helper.py", "FULL-LOG ARCHIVING (2026-12-18"),
        ("backend/pod_status_helper.py", "TRUE STEP TIMES (2026-12-19"),
        # 2026-10-01 (user decision): the pod-side helper serves the pod's REAL
        # disk usage at /disk and removes a deleted model's leftover .aria2
        # control file so a re-download starts clean (source bundled as data).
        ("backend/pod_status_helper.py", "POD DISK GROUND TRUTH (2026-10-01)"),
        ("backend/pod_status_helper.py", "ARIA2 CONTROL-FILE CLEANUP (2026-10-01)"),
        # 2026-10-01 (second-generation failure, seen live 18:58 run pod
        # 2587nl17iwjrpq): the pod-side helper now SERVES the /download route
        # that triggers a post-launch model download — it was MISSING, so every
        # live download silently did nothing and a job needing a new model
        # waited forever. Source bundled as data.
        ("backend/pod_status_helper.py", "POST-LAUNCH MODEL DOWNLOAD (user mandate 2026-08-25)"),
        # 2026-11-24 (lost 30-second clip): the reporter lists and streams the
        # pod's finished output files, so a run can be rescued after a ComfyUI
        # crash — it is a separate process, so it outlives ComfyUI.
        ("backend/pod_status_helper.py", "FINISHED OUTPUT FILES (2026-11-24)"),
        ("backend/pod_status_helper.py", "RESCUE ONE FINISHED OUTPUT FILE (2026-11-24)"),
        ("dist/assistant_knowledge.md", "NO EXAMPLES IN THE INSTRUCTIONS"),
        # 2026-11-23 (video first-try fix): the knowledge mirror states the app
        # ALWAYS installs the VideoHelperSuite pack on every pod launch.
        ("dist/assistant_knowledge.md", "The app ALWAYS installs this pack on every pod it launches"),
        # 2026-11-23 (video 400 failure): the knowledge mirror records the required
        # MiniMax H3 sigma-shift inputs.
        ("dist/assistant_knowledge.md", "shift_video (model default 12.0)"),
        # 2026-11-23 (clip=None crash): the knowledge mirror records that a
        # MiniMax H3 video requires its own text encoder + video VAE.
        ("dist/assistant_knowledge.md", "A MINIMAX H3 VIDEO ALSO REQUIRES ITS OWN text encoder"),
        # 2026-11-24 (quality + speed): the knowledge mirror records the H3
        # audio VAE companion and the MiniMax optimal-settings block.
        ("dist/assistant_knowledge.md", "MINIMAX H3 OPTIMAL SETTINGS"),
        ("dist/assistant_knowledge.md", "minimax_h3_audio_vae_fp32.safetensors"),
        # 2026-11-24 (video quality): the attached picture is the frame-0 guide AND
        # the <Picture 1> identity reference; the six-section prompt rule and the
        # generated-audio rules are stated in the knowledge mirror.
        ("dist/assistant_knowledge.md", "REFERENCE PICTURE (user decision 2026-11-24, extended"),
        # 2026-11-27 (more video families + quality stages): VACE / Wan Animate are
        # supported, every image-taking family wires the attached picture, and the
        # optional detail-pass / interpolation params are documented.
        ("dist/assistant_knowledge.md", "Wan VACE (filenames containing \"vace\")"),
        ("dist/assistant_knowledge.md", "VIDEO QUALITY STAGES (optional job params, 2026-11-27)"),
        # 2026-11-27 (video first-try fix): the field-placement rule is stated in
        # the knowledge mirror so the agent writes video fields inside params.
        ("dist/assistant_knowledge.md", "INSIDE the enqueue_generation params object, never on the action itself."),
        # 2026-11-27 (video memory + graph-as-data): the dedicated video section
        # in the knowledge mirror, the new guidelines sections, and the video
        # open-questions sections.
        ("dist/assistant_knowledge.md", "Video generation — the graph-as-data route (2026-11-27)"),
        # 2026-11-27 (seen live 16:14): reusing a stored video GRAPH is allowed;
        # the "never copy a recipe" rule is about prompts/scenes/seeds only.
        ("dist/assistant_knowledge.md", "REUSING A STORED VIDEO GRAPH IS ALLOWED (2026-11-27, VIDEO JOBS ONLY)"),
        ("dist/assistant_guidelines.md", "the user's saved video preferences (length or duration,"),
        ("dist/open_questions.json", "Video motion & camera"),
        ("dist/assistant_knowledge.md", "PROMPT STRUCTURE — SIX SECTIONS (HARD RULE, user decision 2026-11-24)"),
        ("dist/assistant_knowledge.md", "Never write \"N/A\" here."),
        # 2026-11-24 (image-to-video from a generated image): the Animate button
        # text (frontend, bundled as data) and the instruction that maps that
        # request to the video's first frame (knowledge mirror).
        ("frontend/app.js", "Make a video from this image"),
        # 2026-12-20: custom video player, video tile previews, video boot limit, H3 2K default.
        ("frontend/ah/ah_player.js", "[AHPlayer]"),
        ("frontend/ah/ah_shell.js", "ah-btn-park"),
        ("frontend/ah/ah_player.css", ".ahp-bar"),
        ("frontend/ah/ah_gallery.js", "attachViewerPlayer"),
        ("frontend/ah/ah_create.js", "ah-out-vid-badge"),
        ("frontend/ah/ah_create.js", "Smaller H3 video decoder"),
        ("frontend/ah/ah_create.js", "isCurrentEarlyBoot"),
        ("frontend/ah/ah_create.js", "Background pod - booting to be parked"),
        ("frontend/ah/ah_create.js", "vidHoverOn"),
        ("frontend/ah/ah_create.js", "data-vid-src"),
        ("frontend/ah/ah_timeline.js", "shots done"),
        ("frontend/app.js", "review before rendering starts"),
        ("frontend/app.js", "wan-output-fps"),
        ("frontend/app.js", "set_threshold_video"),
        ("frontend/app.js", "installActorFetch"),
        ("frontend/ah/ah_create.js", "pressed by ${window.__crdActor"),
        # 2026-12-30: experiments on normal cards, 10-star score, video compare, stop/copy/revert
        ("frontend/app.js", "The user stopped this reply before any of it arrived"),
        ("frontend/app.js", "[Chat] Copy message:"),
        ("frontend/app.js", "Editing an earlier message. Sending replaces everything from that point."),
        ("frontend/app.js", "the unsent draft's own files wait in revertEdit"),
        ("frontend/style.css", ".msg-user-text { white-space: pre-wrap"),
        ("frontend/ah/ah_gallery.js", "ahImageRatings_backup5"),
        ("frontend/ah/ah_gallery.js", "ahRatingsScale"),
        ("frontend/ah/ah_gallery.js", "ah-stars10"),
        ("frontend/ah/ah_gallery.js", "The file may be missing or damaged."),
        ("frontend/ah/ah_create.js", "ah-xp-rate"),
        ("frontend/ah/ah_create.js", "function morphTimeline"),
        ("frontend/ah/ah_create.js", "data-xp-star"),
        ("frontend/ah/ah_create.js", "keep what was half-typed in the chat box"),
        ("backend/main.py", "_actor_log_middleware"),
        ("backend/main.py", "[Actor] %s %s %s%s"),
        ("backend/gpu_preferences.py", "boot_failure_threshold_video_s"),
        ("backend/runpod_manager.py", "user %s threshold %.0f s"),
        ("backend/runpod_manager.py", "(source: ranged GET)"),
        ("backend/runpod_manager.py", "Second health check found pod"),
        ("backend/film_store.py", "film_still_files"),
        ("backend/film_store.py", "recipe has no picture size - using the shot's own still"),
        ("backend/generation_queue.py", "keeps its own saved opening picture"),
        ("backend/assistant_knowledge.md", "MOTION IN SEXUAL VIDEO SHOTS:"),
        ("backend/agent_loop.py", "_plan_job_video_fields"),
        ("backend/agent_loop.py", "Early pod for WanH3 from a still: Wan I2V pair instead of T2V"),
        ("backend/assistant_knowledge.md", "FULL SIZE IS THE DEFAULT for video"),
        ("dist/assistant_knowledge.md", "A request to make a video from the attached picture"),
        # 2026-11-24 (long-video loss fix): each finished segment is saved on the
        # pod as its own file and the segments are joined on the user's OWN
        # computer, so a pod failure can only cost the segment being rendered.
        ("dist/assistant_knowledge.md", "the joining happens on the user's own computer"),
        ("backend/assistant_knowledge.md", "the joining happens on the user's own computer"),
        # 2026-11-24 (long-video segmentation): the knowledge mirror states long
        # H3 videos are split and joined automatically and never mentioned.
        ("dist/assistant_knowledge.md", "LONG VIDEOS ARE SPLIT AUTOMATICALLY"),
        # 2026-11-24 (reference-picture recipe): the knowledge mirror tells the
        # AI to build the concept from the recipe the app attaches.
        ("dist/assistant_knowledge.md", "build the concept and the motion from that prompt"),
        # 2026-09-30 (Approve-All failure, seen live 16:57): the knowledge
        # manual carries the head-line-not-editable rule (falls back to the
        # bundled template when the dist copy is missing).
        ("dist/assistant_knowledge.md", "THE MODEL'S HEAD LINE IS NOT EDITABLE"),
        ("dist/assistant_knowledge.md", "14.6b The realismByStableYogi family"),
        ("dist/assistant_knowledge.md", "READ EVERY MODEL BEFORE CHOOSING"),
        ("dist/assistant_knowledge.md", "COMPARISON TAGS (user request 2026-09-24)"),
        ("dist/assistant_knowledge.md", "NO STRENGTH CLAMP (user mandate 2026-09-25)"),
        ("dist/assistant_knowledge.md", "Visual taste analysis (user-approved plan 2026-09-25)"),
        # 2026-09-28 (Mods_to_make.md lines 7 + 9): the SILENT AGREEMENT rule was
        # REMOVED and image analysis is now on request, not mandatory.
        ("dist/assistant_knowledge.md", "IMAGE ANALYSIS IS ON REQUEST (user mandate 2026-09-28)"),
        ("dist/assistant_knowledge.md", "CARDS RENDER IN THE VISION PANE"),
        # 2026-09-28 (Mods_to_make.md line 15): app-state-aware planning.
        ("dist/assistant_knowledge.md", "APP STATE IS ATTACHED BY THE APP"),
        # 2026-09-25 (Approve-All failure follow-up): the PURPOSE card sent
        # find="UNKNOWN" for an EMPTY field (the card DISPLAYS UNKNOWN for
        # empty) — the knowledge rule now says the display text is not the
        # stored value; empty field => find must be "".
        ("dist/assistant_knowledge.md", "display text is NOT the stored value"),
        # 2026-09-25 (Mods_to_make.md "Now" line 15): the no-plan rule is also
        # in the knowledge file (backend + dist copies kept in sync).
        ("dist/assistant_knowledge.md", "NO GENERATION PLANS FROM AN ANALYSIS"),
        # 2026-09-27 (Mods_to_make.md line 9 + the Approve-All failure): the
        # recognized-field-label rule + the author-vs-AI separation.
        ("dist/assistant_knowledge.md", "RECOGNIZED FIELD LABELS ONLY"),
        ("dist/assistant_knowledge.md", "AUTHOR vs YOUR NOTES"),
        # 2026-09-27 (Mods_to_make.md line 5): no changes while a batch runs.
        ("dist/assistant_knowledge.md", "NO OPEN-QUESTION OR GUIDELINE CHANGES WHILE AN EXPERIMENT IS RUNNING"),
        # 2026-09-25 (Mods_to_make.md "Now" lines 3+5): the prompt skeleton in
        # the knowledge file + the blinding-removal wording; the guidelines
        # Prompting notes section (the AI's own notes layer).
        ("dist/assistant_knowledge.md", "PROMPT SKELETON (user mandate 2026-09-25"),
        # 2026-09-25 (never-again flag): the AI-facing rule for the persisted
        # dead-URL flag on model lines.
        ("dist/assistant_knowledge.md", "NEVER-AGAIN FLAG (2026-09-26)"),
        ("dist/assistant_knowledge.md", "SAMPLER/SCHEDULER NAMES (2026-09-25)"),
        ("dist/assistant_knowledge.md", "BLINDING REMOVED (user decision 2026-09-25)"),
        # 2026-09-27 (user mandate): the two experiment/open-question rules in
        # the knowledge file (backend + dist copies kept in sync).
        ("dist/assistant_knowledge.md", "AN ANSWERED OPEN QUESTION IS REMOVED"),
        ("dist/assistant_knowledge.md", "OPEN QUESTIONS ARE FOR EXPERIMENTS ONLY"),
        ("dist/assistant_guidelines.md", "Prompting notes (user mandate 2026-09-25"),
        # 2026-09-25 (unified edit): the ONE edit action + the vision-analysis
        # independence rule, in both dist copies.
        ("dist/assistant_knowledge.md", "THE ONE MEMORY-EDIT ACTION"),
        ("dist/assistant_knowledge.md", "DETAILS NEVER DRIVE THE VERDICT"),
        ("dist/assistant_knowledge.md", "DESIGN AGAINST THE GRADING CRITERIA"),
        ("dist/assistant_knowledge.md", "prompt_blueprint"),
        ("dist/assistant_guidelines.md", "target: guidelines"),
        # 2026-09-25 (context-fetch redesign): the new protocol section in the
        # knowledge manual + the fetch note in the guidelines file.
        ("dist/assistant_knowledge.md", "Context-fetch protocol (user-approved plan 2026-09-25)"),
        ("dist/assistant_knowledge.md", "MODEL SELECTION — SEARCH FIRST, FULL LIST AS LAST RESORT"),
        ("dist/assistant_knowledge.md", "REPEATS + DEDUPE"),
        # 2026-09-25 (bug fix): the fetch-discipline rule added after the
        # degenerate-loop regression (never re-fetch; always finish phase 2).
        ("dist/assistant_knowledge.md", "FETCH DISCIPLINE (HARD RULES)"),
        ("dist/assistant_guidelines.md", "CONTEXT-FETCH NOTE (2026-09-25)"),
        # 2026-09-25 (bug fix): the plan-shape/order rule + the normalization
        # note added to the knowledge manual (backend + dist copies synced).
        ("dist/assistant_knowledge.md", "ORDER IS MANDATORY"),
        # 2026-09-26 (instruction-only fix): the strengthened fetch-block format
        # rule (list of objects, bare strings forbidden, self-check) in the
        # knowledge manual's context-fetch protocol section.
        ("dist/assistant_knowledge.md", "FETCH BLOCK FORMAT (HARD RULE)"),
        # 2026-09-26 (instruction fix): the companion-fetch rule in the
        # knowledge manual's context-fetch protocol section.
        ("dist/assistant_knowledge.md", "COMPANION FETCH (HARD"),
        # 2026-10-02 (user decision): the framing experiments were REVERTED — the
        # knowledge mirror carries the canvas-size rule (no framing connection).
        ("dist/assistant_knowledge.md", "CANVAS SIZE (user decision 2026-10-02)"),
        ("dist/assistant_knowledge.md", "RESOLUTION FOLLOWS THE FRAMING", "absent"),
        # 2026-09-26 (user mandate): the write-once + search-efficiency rules in
        # the dist copies (backend + dist synced).
        ("dist/assistant_guidelines.md", "WRITE EACH THING ONCE"),
        ("dist/assistant_guidelines.md", "SEARCH EFFICIENTLY, DECIDE WHEN YOU HAVE ENOUGH"),
        # 2026-09-26 (user mandate): the note-field removal + the plan-searches-
        # together clause in the dist copies (backend + dist synced).
        ("dist/assistant_knowledge.md", "pauses there for the user to choose; the app labels the step automatically"),
        ("dist/assistant_guidelines.md", "Plan your searches together and put the queries you"),
        # 2026-09-27 (seen live: an experiment ran but the AI wrote the group id
        # inside the intent, so the images were never tagged): the comparison
        # tags are now a HARD RULE with a self-check, in both dist copies.
        ("dist/assistant_knowledge.md", "HARDENED 2026-09-27 after a live miss"),
        ("dist/assistant_guidelines.md", "hardened 2026-09-27"),
        # 2026-09-27 (user report: the AI stopped proposing future-experiment
        # ideas after the fetch upgrade): the knowledge manual now requires
        # fetching guidelines_open_questions before designing an experiment.
        ("dist/assistant_knowledge.md", "EXPERIMENT DESIGN — READ THE OPEN QUESTIONS FIRST"),
        # 2026-09-27 (Mods_to_make.md line 3): the ask-before-create + fill-every-
        # attribute rules in the knowledge manual (backend + dist copies synced).
        ("dist/assistant_knowledge.md", "ASK BEFORE YOU CREATE"),
        ("dist/assistant_knowledge.md", "FILL IN EVERY ATTRIBUTE"),
        # 2026-09-27 (user mandate): the create-shape + name-fits-attributes +
        # gold-standard base-family rules in the knowledge manual (backend + dist
        # copies synced).
        ("dist/assistant_knowledge.md", "CREATE ACTION SHAPE (HARD RULE"),
        ("dist/assistant_knowledge.md", "NAME FITS THE ATTRIBUTES (HARD RULE"),
        ("dist/assistant_knowledge.md", "PIN THE GOLD-STANDARD BASE FAMILY"),
        # 2026-09-27 (user mandate): the LoRA-first refinement rule in the dist
        # knowledge + guidelines copies.
        ("dist/assistant_knowledge.md", "CREATING A CHARACTER OR BODY TYPE = TRAINING A LoRA"),
        ("dist/assistant_guidelines.md", "Refining a character or body type is LoRA-FIRST"),
        # 2026-09-27 (fix, seen live): the Krea-2 encoder type rule is now
        # punctuation-insensitive and encoder variants are explicitly allowed.
        ("dist/assistant_knowledge.md", "A GRAPH LOADS ONE TEXT ENCODER"),
        ("dist/assistant_knowledge.md", "CASE- AND PUNCTUATION-INSENSITIVE"),
        # 2026-09-27 (user mandate): experiment thoroughness + the character
        # LoRA-stack-at-creation rule + the source-priority rule, in both dist
        # copies (backend + dist kept in sync).
        ("dist/assistant_knowledge.md", "THOROUGH app-plan of test generations"),
        ("dist/assistant_knowledge.md", "A CHARACTER IS ITS TRAINED LoRA"),
        ("dist/assistant_knowledge.md", "SOURCE PRIORITY (user mandate 2026-09-27)"),
        ("dist/assistant_guidelines.md", "Design experiment batches THOROUGHLY"),
        ("dist/assistant_guidelines.md", "Creating a character or body type is LoRA-BROAD"),
        ("dist/assistant_guidelines.md", "SOURCE PRIORITY — THE USER AND YOUR OWN NOTES OUTWEIGH OUTSIDE CLAIMS"),
        # 2026-09-27 (user mandate): the character LoRA stack must be PROVEN +
        # user-PREFERRED only (both dist copies).
        ("dist/assistant_knowledge.md", "A BODY TYPE IS ITS TRAINED LoRA"),
        ("dist/assistant_guidelines.md", "Attach ONLY LoRAs PROVEN to work AND PREFERRED by the user"),
        # 2026-09-27 (user mandate): the experiment baseline / two-part-check
        # rules in the dist knowledge manual + guidelines (backend + dist synced).
        ("dist/assistant_knowledge.md", "AN EXPERIMENT'S BASELINE IS THE USER'S PREFERRED IMAGE"),
        ("dist/assistant_knowledge.md", "A TEST IS A TWO-PART CHECK"),
        ("dist/assistant_guidelines.md", "An experiment's BASELINE must be an image the user actually LIKES"),
        ("dist/assistant_guidelines.md", "An experiment is a TWO-PART test"),
        # 2026-09-27 (Mods_to_make.md lines 3/5/7/11): the same rules in the dist
        # knowledge manual + the live guidelines file (backend + dist synced).
        ("dist/assistant_knowledge.md", "NEVER ANNOUNCE OR RECORD A RUNNING EXPERIMENT"),
        ("dist/assistant_knowledge.md", "NEW RESULTS REFINE THE GUIDANCE"),
        ("dist/assistant_knowledge.md", "THE OPEN-EXPERIMENT LOOP"),
        ("dist/assistant_knowledge.md", "CHECK THE CONVERSATION HISTORY BEFORE YOU FETCH"),
        ("dist/assistant_guidelines.md", "REFINE, DO NOT ERASE"),
        ("dist/assistant_guidelines.md", "NEVER ANNOUNCE OR RECORD A RUNNING EXPERIMENT"),
        ("dist/assistant_guidelines.md", "OPEN EXPERIMENT LOOP"),
        # 2026-09-30 (user mandate): the evidence-weight system in the dist copies.
        ("dist/assistant_knowledge.md", "EVIDENCE — HOW BELIEFS ARE WEIGHTED"),
        ("dist/assistant_knowledge.md", "NO SESSION SPECIFICS"),
        ("dist/assistant_knowledge.md", "GUIDELINES ARE HYPOTHESES, NOT MANDATES"),
        ("dist/assistant_guidelines.md", "UPDATED STATE OF EVIDENCE, NEVER A TRACKING FILE"),
        ("dist/assistant_guidelines.md", "WEIGHT TAG (user mandate 2026-09-30)"),
        ("dist/assistant_guidelines.md", "GUIDELINES ARE HYPOTHESES, NOT MANDATES"),
        ("dist/assistant_guidelines.md", "(evidence: N/10)"),
        # 2026-09-30 (user mandate): the two-layer knowledge design in both the
        # knowledge mirror and the guidelines file (backend + dist synced).
        ("dist/assistant_knowledge.md", "QUALITY vs TASTE — TWO KINDS OF KNOWLEDGE"),
        ("dist/assistant_knowledge.md", "FEEDBACK (HARD RULE"),
        ("dist/assistant_knowledge.md", "RECIPES AND FAVORITES ARE KNOWLEDGE, NEVER TEMPLATES"),
        ("dist/assistant_knowledge.md", "LEARN FROM FAVORITES (direct action"),
        ("dist/assistant_guidelines.md", "QUALITY vs TASTE"),
        ("dist/assistant_guidelines.md", "RECIPES AND FAVORITES ARE KNOWLEDGE, NEVER TEMPLATES"),
        # 2026-09-30 addendum 3: the new rules in the dist copies.
        ("dist/assistant_guidelines.md", "NEVER ASK THE USER ABOUT YOUR OWN MEMORY RULES"),
        ("dist/assistant_guidelines.md", "ONLY when the user stated the fact themselves"),
        ("dist/assistant_guidelines.md", "MOST RECENT image turn"),
        ("dist/assistant_knowledge.md", "WHICH IMAGES TO ANALYZE"),
        ("dist/assistant_knowledge.md", "NEVER ASK THE USER ABOUT YOUR OWN MEMORY RULES"),
        # 2026-10-01 (user mandate): the prove-it-with-images rule in both dist
        # copies (backend + dist synced).
        ("dist/assistant_knowledge.md", "PROVE IT WITH IMAGES BEFORE ANY PERMANENT EDIT"),
        ("dist/assistant_guidelines.md", "PROVE IT WITH IMAGES BEFORE ANY PERMANENT EDIT"),
        # 2026-10-02 (user mandate, seen live): EVERY enqueue job must carry its
        # own complete settings — the build_workflow settings never reach the
        # queued jobs. The rule lives in the knowledge mirror + both guidelines
        # copies (backend + dist synced).
        ("dist/assistant_knowledge.md", "EVERY ENQUEUE JOB CARRIES ITS OWN COMPLETE SETTINGS"),
        ("dist/assistant_knowledge.md", "settings NEVER reach the queued jobs"),
        ("dist/assistant_guidelines.md", "the build_workflow settings never reach the queued jobs"),
        ("backend/assistant_guidelines.md", "the build_workflow settings never reach the queued jobs"),
        ("dist/assistant_guidelines.md", "EVERY JOB CARRIES ITS OWN SETTINGS"),
        ("backend/assistant_guidelines.md", "EVERY JOB CARRIES ITS OWN SETTINGS"),
        # 2026-10-02 (seen live 08:45-08:47): the open-questions edit shape +
        # the pending-card-lost rule in the knowledge mirror and both guidelines
        # files (backend + dist synced).
        ("dist/assistant_knowledge.md", "THE OPEN-QUESTIONS EDIT SHAPE IS FIXED (2026-10-02)"),
        ("dist/assistant_guidelines.md", "in the edit format given in your rules"),
        ("backend/assistant_guidelines.md", "in the edit format given in your rules"),
        # 2026-10-02 (reference-image stages 2-5): the ways to use a picture
        # in the knowledge mirror + both guidelines files (backend + dist synced).
        ("dist/assistant_knowledge.md", "the ways to use a picture"),
        ("dist/assistant_knowledge.md", "SWAP THIS FACE (ReActor)"),
        ("dist/assistant_knowledge.md", "MATCH THIS POSE (Krea-2 pose ControlNet)"),
        ("dist/assistant_knowledge.md", "CREATE A LoRA (user decision 2026-11-26)"),
        ("dist/assistant_knowledge.md", "22. LoRA creation (user decision 2026-11-26)"),
        ("dist/assistant_guidelines.md", "the ways to use a picture"),
        ("backend/assistant_guidelines.md", "the ways to use a picture"),
        ("dist/assistant_guidelines.md", "Only the USER can cancel a training"),
        ("backend/assistant_guidelines.md", "Only the USER can cancel a training"),
        # 2026-12-01 (updated 2026-12-13): the image prompt skeleton lives in its OWN
        # live file so the agent can edit it with NO exe rebuild.
        ("backend/prompt_template.md", "PROMPT SKELETON & CRITERIA — COMPACT CINEMATIC FLOOR"),
        ("dist/prompt_template.md", "PROMPT SKELETON & CRITERIA — COMPACT CINEMATIC FLOOR"),
        # 2026-12-13: the new rule text (experiment flow, early pod start, system_rules target).
        ("backend/tier0_rules.md", "THE `target` VALUE IS EXACTLY ONE OF THE SEVEN PLAIN TOKENS"),
        ("dist/tier0_rules.md", "THE `target` VALUE IS EXACTLY ONE OF THE SEVEN PLAIN TOKENS"),
        ("backend/tier0_rules.md", "start_pod runs in the background: it answers at once"),
        ("dist/tier0_rules.md", "start_pod runs in the background: it answers at once"),
        # 2026-12-20: a video's opening still uses the image stack; the VIDEO job carries its own H3 list.
        ("backend/tier0_rules.md", "A VIDEO WITH ITS OPENING STILL (user decision 2026-12-20)"),
        ("dist/tier0_rules.md", "A VIDEO WITH ITS OPENING STILL (user decision 2026-12-20)"),
        ("dist/assistant_knowledge.md", "JOB 1 = the OPENING STILL"),
        ("backend/tier0_rules.md", "EARLY POD START (HARD RULE)"),
        ("dist/tier0_rules.md", "EARLY POD START (HARD RULE)"),
        ("backend/tier0_rules.md", "Before sending the plan, check its brackets"),
        ("dist/tier0_rules.md", "Before sending the plan, check its brackets"),
        ("backend/tier0_rules.md", "YOUR OWN RULES are the edit target `system_rules`"),
        ("dist/tier0_rules.md", "YOUR OWN RULES are the edit target `system_rules`"),
        ("backend/tier0_rules.md", "confirmatory round (the stress test) IN THE SAME REPLY, automatically"),
        ("dist/tier0_rules.md", "confirmatory round (the stress test) IN THE SAME REPLY, automatically"),
        ("backend/tier0_rules.md", "does NOT close an\n  experiment that has not been stress-tested"),
        ("dist/tier0_rules.md", "does NOT close an\n  experiment that has not been stress-tested"),
        ("backend/assistant_guidelines.md", "you generate the\n  stress test automatically in the SAME reply"),
        ("backend/assistant_knowledge.md", "generate the stress test automatically in the same reply, without"),
        ("dist/assistant_knowledge.md", "generate the stress test automatically in the same reply, without"),
        # 2026-12-13 (user request): the Tier-0 rules moved from assistant.py into two LIVE
        # files (backend/tier0_rules.py loads them), so their text is verified as DATA.
        ('backend/tier0_rules.md', 'FETCH THE QUEUE FRESH BEFORE YOU EDIT IT'),
        ('dist/tier0_rules.md', 'FETCH THE QUEUE FRESH BEFORE YOU EDIT IT'),
        ('backend/tier0_creative_process.md', 'If the opening image fails, the video is NOT generated.'),
        # 2026-12-27: ONLY the GPU-reported max uncut single clip length limits single-clip/shot length (10s cap removed).
        ('backend/assistant_knowledge.md', 'ONLY the GPU-reported max uncut single clip length limits how long a single clip or shot can be'),
        ('dist/assistant_knowledge.md', 'ONLY the GPU-reported max uncut single clip length limits how long a single clip or shot can be'),
        ('backend/tier0_creative_process.md', 'ONLY the GPU-reported max uncut single clip length limits how long a single clip or shot can be'),
        ('dist/tier0_creative_process.md', 'ONLY the GPU-reported max uncut single clip length limits how long a single clip or shot can be'),
        ('backend/tier0_rules.md', "MiniMax H3's model stability ceiling is 10 seconds per uncut clip"),
        ('dist/tier0_rules.md', "MiniMax H3's model stability ceiling is 10 seconds per uncut clip"),
        ('backend/assistant_knowledge.md', 'stability ceiling is 10 seconds per uncut clip'),
        ('dist/assistant_knowledge.md', 'stability ceiling is 10 seconds per uncut clip'),
        ('dist/tier0_creative_process.md', 'If the opening image fails, the video is NOT generated.'),
        # 2026-12-21 long-form stage 1: director-level originality, video length, physics, model choice, designed colour grade.
        ('backend/tier0_creative_process.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('dist/tier0_creative_process.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('backend/tier0_creative_process.md', 'VIDEO LENGTH (HARD RULE): the length comes from the story'),
        ('dist/tier0_creative_process.md', 'VIDEO LENGTH (HARD RULE): the length comes from the story'),
        ('backend/tier0_creative_process.md', 'MOTION AND PHYSICS (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'MOTION AND PHYSICS (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'MODEL CHOICE PER SHOT (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'MODEL CHOICE PER SHOT (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'COLOUR GRADE (HARD RULE): never add a color_grade to any plan unless the user explicitly asks'),
        ('dist/tier0_creative_process.md', 'COLOUR GRADE (HARD RULE): never add a color_grade to any plan unless the user explicitly asks'),
        ('backend/assistant_knowledge.md', 'COLOUR GRADE (HARD RULE): never add a color_grade to any plan unless the user explicitly asks'),
        ('dist/assistant_knowledge.md', 'COLOUR GRADE (HARD RULE): never add a color_grade to any plan unless the user explicitly asks'),
        ('backend/assistant_knowledge.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('dist/assistant_knowledge.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('backend/assistant_guidelines.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('dist/assistant_guidelines.md', 'DIRECTOR-LEVEL ORIGINALITY (HARD RULE, every image and every video)'),
        ('backend/tier0_rules.md', 'THE PASS-OR-FAIL TEST FOR ANY PICTURE OF PEOPLE'),
        ('dist/tier0_rules.md', 'THE PASS-OR-FAIL TEST FOR ANY PICTURE OF PEOPLE'),
        ('backend/tier0_rules.md', 'AN ATTACHED PICTURE PLACES THE FACE, NOT THE BODY'),
        ('dist/tier0_rules.md', 'AN ATTACHED PICTURE PLACES THE FACE, NOT THE BODY'),
        ('backend/tier0_rules.md', 'Do NOT fetch pod_state or'),
        ('dist/tier0_rules.md', 'Do NOT fetch pod_state or'),
        ('backend/tier0_rules.md', 'MEMORY EDITS (the `edit` action — HARD RULES, session 223 2026-09-30)'),
        ('dist/tier0_rules.md', 'MEMORY EDITS (the `edit` action — HARD RULES, session 223 2026-09-30)'),
        ('backend/tier0_rules.md', 'STRUCTURED APPEND form'),
        ('dist/tier0_rules.md', 'STRUCTURED APPEND form'),
        ('backend/tier0_rules.md', 'An OPEN QUESTION uses the STRUCTURED form'),
        ('dist/tier0_rules.md', 'An OPEN QUESTION uses the STRUCTURED form'),
        ('backend/tier0_rules.md', 'weaknesses, use_when, purpose'),
        ('dist/tier0_rules.md', 'weaknesses, use_when, purpose'),
        ('backend/tier0_rules.md', 'VERBATIM MEANS CHARACTER-FOR-CHARACTER'),
        ('dist/tier0_rules.md', 'VERBATIM MEANS CHARACTER-FOR-CHARACTER'),
        ('backend/tier0_rules.md', 'THE REPRODUCIBILITY TEST'),
        ('dist/tier0_rules.md', 'THE REPRODUCIBILITY TEST'),
        ('backend/tier0_creative_process.md', 'PROVE IT WITH IMAGES BEFORE ANY PERMANENT EDIT'),
        ('dist/tier0_creative_process.md', 'PROVE IT WITH IMAGES BEFORE ANY PERMANENT EDIT'),
        ('backend/tier0_creative_process.md', 'NEVER USE A CHARACTER OR BODY TYPE UNLESS THE USER ASKS'),
        ('dist/tier0_creative_process.md', 'NEVER USE A CHARACTER OR BODY TYPE UNLESS THE USER ASKS'),
        ('backend/tier0_creative_process.md', 'QUALITY vs TASTE — TWO KINDS OF KNOWLEDGE'),
        ('dist/tier0_creative_process.md', 'QUALITY vs TASTE — TWO KINDS OF KNOWLEDGE'),
        ('backend/tier0_creative_process.md', 'FEEDBACK (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'FEEDBACK (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'RECIPES AND FAVORITES ARE KNOWLEDGE, NEVER TEMPLATES'),
        ('dist/tier0_creative_process.md', 'RECIPES AND FAVORITES ARE KNOWLEDGE, NEVER TEMPLATES'),
        ('backend/tier0_creative_process.md', 'LEARN FROM FAVORITES (direct action)'),
        ('dist/tier0_creative_process.md', 'LEARN FROM FAVORITES (direct action)'),
        ('backend/tier0_rules.md', 'the app attaches the LIVE pod_state AND queue_state'),
        ('dist/tier0_rules.md', 'the app attaches the LIVE pod_state AND queue_state'),
        ('backend/tier0_rules.md', 'EVERY add_model STEP MUST CARRY BOTH'),
        ('dist/tier0_rules.md', 'EVERY add_model STEP MUST CARRY BOTH'),
        ('backend/tier0_rules.md', 'RECORD AND RETIRE AT CLOSE'),
        ('backend/tier0_rules.md', 'RECORDING RESULTS — THE ONE STANDARD'),
        ('dist/tier0_rules.md', 'RECORDING RESULTS — THE ONE STANDARD'),
        ('backend/tier0_rules.md', 'A replace without new_text saves nothing'),
        ('dist/tier0_rules.md', 'A replace without new_text saves nothing'),
        ('dist/tier0_rules.md', 'RECORD AND RETIRE AT CLOSE'),
        ('backend/tier0_rules.md', 'TO RETIRE TEXT A NEW RESULT SUPERSEDES'),
        ('dist/tier0_rules.md', 'TO RETIRE TEXT A NEW RESULT SUPERSEDES'),
        ('backend/tier0_rules.md', 'include start_pod_video instead (never both)'),
        ('backend/tier0_rules.md', 'the word still when the WanH3 film opens from a still'),
        ('dist/tier0_rules.md', 'the word still when the WanH3 film opens from a still'),
        ('dist/tier0_rules.md', 'include start_pod_video instead (never both)'),
        ('backend/tier0_rules.md', 'FULFILL ONLY THE LATEST REQUEST'),
        ('dist/tier0_rules.md', 'FULFILL ONLY THE LATEST REQUEST'),
        ('backend/tier0_rules.md', 'APP STATE IS ATTACHED BY THE APP'),
        ('dist/tier0_rules.md', 'APP STATE IS ATTACHED BY THE APP'),
        ('backend/tier0_rules.md', "DEFAULT MODEL SETS CHANGE ONLY WITH THE USER'S APPROVAL"),
        ('dist/tier0_rules.md', "DEFAULT MODEL SETS CHANGE ONLY WITH THE USER'S APPROVAL"),
        ('backend/tier0_rules.md', 'APP STATE IS ATTACHED BY THE APP'),
        ('dist/tier0_rules.md', 'APP STATE IS ATTACHED BY THE APP'),
        ('backend/tier0_creative_process.md', 'CHARACTERS & BODY TYPES (saved, reusable)'),
        ('dist/tier0_creative_process.md', 'CHARACTERS & BODY TYPES (saved, reusable)'),
        ('backend/tier0_creative_process.md', 'A CHARACTER IS ITS TRAINED LoRA'),
        ('dist/tier0_creative_process.md', 'A CHARACTER IS ITS TRAINED LoRA'),
        ('backend/tier0_creative_process.md', 'REFINING A CHARACTER OR BODY TYPE'),
        ('dist/tier0_creative_process.md', 'REFINING A CHARACTER OR BODY TYPE'),
        ('backend/tier0_creative_process.md', 'the EIGHT physique attributes'),
        ('dist/tier0_creative_process.md', 'the EIGHT physique attributes'),
        ('backend/tier0_creative_process.md', 'ASK BEFORE YOU CREATE'),
        ('dist/tier0_creative_process.md', 'ASK BEFORE YOU CREATE'),
        ('backend/tier0_creative_process.md', 'FILL IN EVERY ATTRIBUTE'),
        ('dist/tier0_creative_process.md', 'FILL IN EVERY ATTRIBUTE'),
        ('backend/tier0_creative_process.md', 'CREATE ACTION SHAPE (HARD RULE'),
        ('dist/tier0_creative_process.md', 'CREATE ACTION SHAPE (HARD RULE'),
        ('backend/tier0_creative_process.md', 'NAME FITS THE ATTRIBUTES (HARD RULE'),
        ('dist/tier0_creative_process.md', 'NAME FITS THE ATTRIBUTES (HARD RULE'),
        ('backend/tier0_creative_process.md', 'PIN THE GOLD-STANDARD BASE FAMILY'),
        ('dist/tier0_creative_process.md', 'PIN THE GOLD-STANDARD BASE FAMILY'),
        ('backend/tier0_creative_process.md', 'A BODY TYPE IS ITS TRAINED LoRA'),
        ('dist/tier0_creative_process.md', 'A BODY TYPE IS ITS TRAINED LoRA'),
        ('backend/tier0_creative_process.md', 'REFINING A CHARACTER OR BODY TYPE (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'REFINING A CHARACTER OR BODY TYPE (HARD RULE)'),
        ('backend/tier0_rules.md', 'MUST END with enqueue_generation'),
        ('dist/tier0_rules.md', 'MUST END with enqueue_generation'),
        ('backend/tier0_rules.md', 'is DROPPED (the LoRAs then run at the shared default)'),
        ('dist/tier0_rules.md', 'is DROPPED (the LoRAs then run at the shared default)'),
        ('backend/tier0_rules.md', "USE THE MODEL'S OWN DOCUMENTED SETTINGS"),
        ('dist/tier0_rules.md', "USE THE MODEL'S OWN DOCUMENTED SETTINGS"),
        ('backend/tier0_rules.md', 'NEVER INVENT NUMERIC SETTINGS'),
        ('dist/tier0_rules.md', 'NEVER INVENT NUMERIC SETTINGS'),
        ('backend/tier0_rules.md', 'READ ONLY WHAT YOU DEVIATE TO'),
        ('dist/tier0_rules.md', 'READ ONLY WHAT YOU DEVIATE TO'),
        ('backend/tier0_rules.md', 'WRITE EACH THING ONCE (HARD RULE)'),
        ('dist/tier0_rules.md', 'WRITE EACH THING ONCE (HARD RULE)'),
        ('backend/tier0_rules.md', 'The app labels each step automatically from its action'),
        ('dist/tier0_rules.md', 'The app labels each step automatically from its action'),
        ('backend/tier0_rules.md', 'SEARCH EFFICIENTLY AND DECIDE FOR YOURSELF WHEN YOU HAVE ENOUGH'),
        ('dist/tier0_rules.md', 'SEARCH EFFICIENTLY AND DECIDE FOR YOURSELF WHEN YOU HAVE ENOUGH'),
        ('backend/tier0_rules.md', 'settings are a lookup, not a deliberation'),
        ('dist/tier0_rules.md', 'settings are a lookup, not a deliberation'),
        ('backend/tier0_creative_process.md', 'Think about the delta only'),
        ('dist/tier0_creative_process.md', 'Think about the delta only'),
        ('backend/tier0_rules.md', 'Plan your searches together and put the queries you need'),
        ('dist/tier0_rules.md', 'Plan your searches together and put the queries you need'),
        ('backend/tier0_rules.md', 'enqueue_generation params MUST repeat'),
        ('dist/tier0_rules.md', 'enqueue_generation params MUST repeat'),
        ('backend/tier0_rules.md', 'The add_model steps MUST be INSIDE the plan too'),
        ('dist/tier0_rules.md', 'The add_model steps MUST be INSIDE the plan too'),
        ('backend/tier0_rules.md', 'EVERY ENQUEUE JOB CARRIES ITS OWN COMPLETE SETTINGS'),
        ('dist/tier0_rules.md', 'EVERY ENQUEUE JOB CARRIES ITS OWN COMPLETE SETTINGS'),
        ('backend/tier0_rules.md', 'NEVER announce the request type'),
        ('dist/tier0_rules.md', 'NEVER announce the request type'),
        ('backend/tier0_rules.md', 'TWO-PHASE FETCH PROTOCOL (MANDATORY for every request)'),
        ('dist/tier0_rules.md', 'TWO-PHASE FETCH PROTOCOL (MANDATORY for every request)'),
        ('backend/tier0_rules.md', 'FETCH DISCIPLINE (HARD RULES'),
        ('dist/tier0_rules.md', 'FETCH DISCIPLINE (HARD RULES'),
        ('backend/tier0_rules.md', 'NEVER ask the user to fetch data for you'),
        ('dist/tier0_rules.md', 'NEVER ask the user to fetch data for you'),
        ('backend/tier0_rules.md', 'NEVER search for models before the'),
        ('dist/tier0_rules.md', 'NEVER search for models before the'),
        ('backend/tier0_rules.md', 'COMPANION FETCH (HARD RULE)'),
        ('dist/tier0_rules.md', 'COMPANION FETCH (HARD RULE)'),
        ('backend/tier0_rules.md', 'DO NOT DODGE THE FETCH'),
        ('dist/tier0_rules.md', 'DO NOT DODGE THE FETCH'),
        ('backend/tier0_rules.md', 'ANTI-HALLUCINATION (HARD RULES)'),
        ('dist/tier0_rules.md', 'ANTI-HALLUCINATION (HARD RULES)'),
        ('backend/tier0_rules.md', 'FETCH BLOCK FORMAT (HARD RULE)'),
        ('dist/tier0_rules.md', 'FETCH BLOCK FORMAT (HARD RULE)'),
        ('backend/tier0_rules.md', "the SAME shape as a plan's step list"),
        ('dist/tier0_rules.md', "the SAME shape as a plan's step list"),
        ('backend/tier0_rules.md', 'fetcher as a single quoted string'),
        ('dist/tier0_rules.md', 'fetcher as a single quoted string'),
        ('backend/tier0_rules.md', 'SELF-CHECK before you finish the block'),
        ('dist/tier0_rules.md', 'SELF-CHECK before you finish the block'),
        ('backend/tier0_rules.md', 'THE DEFAULT MODEL STACK IS THE NORMAL SET'),
        ('dist/tier0_rules.md', 'THE DEFAULT MODEL STACK IS THE NORMAL SET'),
        ('backend/tier0_rules.md', 'silently drops every add_model extra you'),
        ('dist/tier0_rules.md', 'silently drops every add_model extra you'),
        ('backend/tier0_rules.md', "emit ONE set_prompt and ONE set_negative_prompt step carrying the first image's text"),
        ('dist/tier0_rules.md', "emit ONE set_prompt and ONE set_negative_prompt step carrying the first image's text"),
        ('backend/tier0_rules.md', 'WHERE KNOWLEDGE IS RECORDED (user decision'),
        ('dist/tier0_rules.md', 'WHERE KNOWLEDGE IS RECORDED (user decision'),
        ('backend/tier0_rules.md', 'PLAN SHAPE (HARD RULE'),
        ('dist/tier0_rules.md', 'PLAN SHAPE (HARD RULE'),
        ('backend/tier0_rules.md', 'AGENT PLAN EXECUTION (how the app runs your plan)'),
        ('dist/tier0_rules.md', 'AGENT PLAN EXECUTION (how the app runs your plan)'),
        ('backend/tier0_rules.md', 'never leave it empty'),
        ('dist/tier0_rules.md', 'never leave it empty'),
        ('backend/tier0_rules.md', 'PREREQUISITE GATES: add_model'),
        ('dist/tier0_rules.md', 'PREREQUISITE GATES: add_model'),
        ('backend/tier0_rules.md', 'NEVER write, simulate, or invent result data'),
        ('dist/tier0_rules.md', 'NEVER write, simulate, or invent result data'),
        ('backend/tier0_creative_process.md', 'CREATING A CHARACTER OR BODY TYPE = TRAINING A LoRA'),
        ('dist/tier0_creative_process.md', 'CREATING A CHARACTER OR BODY TYPE = TRAINING A LoRA'),
        ('backend/tier0_creative_process.md', 'BASE FAMILY / BASE MODEL (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'BASE FAMILY / BASE MODEL (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'NEVER copy an attribute or LoRA from'),
        ('dist/tier0_creative_process.md', 'NEVER copy an attribute or LoRA from'),
        ('backend/tier0_rules.md', 'EXPERIMENTS (HARD RULES'),
        ('dist/tier0_rules.md', 'EXPERIMENTS (HARD RULES'),
        ('backend/tier0_rules.md', "THE BASELINE IS THE USER'S PREFERRED IMAGE"),
        ('dist/tier0_rules.md', "THE BASELINE IS THE USER'S PREFERRED IMAGE"),
        ('backend/tier0_rules.md', 'CHECK THE CONVERSATION HISTORY BEFORE YOU FETCH'),
        ('dist/tier0_rules.md', 'CHECK THE CONVERSATION HISTORY BEFORE YOU FETCH'),
        ('backend/tier0_creative_process.md', 'EVIDENCE — HOW BELIEFS ARE WEIGHTED'),
        ('dist/tier0_creative_process.md', 'EVIDENCE — HOW BELIEFS ARE WEIGHTED'),
        ('backend/tier0_creative_process.md', 'NO SESSION SPECIFICS'),
        ('dist/tier0_creative_process.md', 'NO SESSION SPECIFICS'),
        ('backend/tier0_creative_process.md', 'WEIGHT TAG (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'WEIGHT TAG (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'COVERAGE (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'COVERAGE (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'MOVEMENT (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'MOVEMENT (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'SWEEP BEFORE RULING OUT (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'SWEEP BEFORE RULING OUT (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'GUIDELINES ARE HYPOTHESES, NOT MANDATES (HARD RULE)'),
        ('dist/tier0_creative_process.md', 'GUIDELINES ARE HYPOTHESES, NOT MANDATES (HARD RULE)'),
        ('backend/tier0_creative_process.md', 'WHEN ASKED ABOUT A RECORDED STRENGTH, PREFERENCE, OR QUALITY (direct action)'),
        ('dist/tier0_creative_process.md', 'WHEN ASKED ABOUT A RECORDED STRENGTH, PREFERENCE, OR QUALITY (direct action)'),
        ('backend/tier0_creative_process.md', 'HOW MANY DIFFERENT SITUATIONS'),
        ('dist/tier0_creative_process.md', 'HOW MANY DIFFERENT SITUATIONS'),
        ('backend/tier0_creative_process.md', 'never pad it with long justification chains'),
        ('dist/tier0_creative_process.md', 'never pad it with long justification chains'),
        ('backend/tier0_creative_process.md', 'ONLY when the USER stated the fact themselves'),
        ('dist/tier0_creative_process.md', 'ONLY when the USER stated the fact themselves'),
        ('backend/tier0_creative_process.md', 'NEVER ASK THE USER ABOUT YOUR OWN MEMORY RULES'),
        ('dist/tier0_creative_process.md', 'NEVER ASK THE USER ABOUT YOUR OWN MEMORY RULES'),
        ('backend/tier0_rules.md', 'train_lora (START a LoRA training'),
        ('dist/tier0_rules.md', 'train_lora (START a LoRA training'),
        ('backend/assistant_knowledge.md', 'default for all video models that support it (MiniMax H3, WanH3 Hybrid, and Wan 2.2)'),
        ('dist/assistant_knowledge.md', 'default for all video models that support it (MiniMax H3, WanH3 Hybrid, and Wan 2.2)'),
        ('backend/tier0_rules.md', 'default for all video models that support it (MiniMax H3, WanH3 Hybrid, and Wan 2.2)'),
        ('dist/tier0_rules.md', 'default for all video models that support it (MiniMax H3, WanH3 Hybrid, and Wan 2.2)'),
        ('backend/assistant.py', 'handoff-plan-writer'),
    ]
    # FRESH-INSTALL FALLBACK (2026-09-30, user-requested AI-memory reset): the
    # user deleted dist/assistant_guidelines.md + dist/assistant_knowledge.md
    # (the LIVE user-data copies) to reset the AI's memory to a clean slate.
    # On next launch the app re-seeds them from the BUNDLED templates
    # (backend/*.md), so when the dist copy is MISSING the marker is checked
    # against the bundled template instead — that is the file the exe actually
    # carries and the one that will be seeded. Markers that exist ONLY in the
    # deleted learned copies are obsolete and must be removed from the list.
    _DATA_FALLBACKS = {
        "dist/assistant_knowledge.md": "backend/assistant_knowledge.md",
        "dist/assistant_guidelines.md": "backend/assistant_guidelines.md",
        "dist/prompt_template.md": "backend/prompt_template.md",
        "dist/tier0_rules.md": "backend/tier0_rules.md",
        "dist/tier0_creative_process.md": "backend/tier0_creative_process.md",
    }
    for entry in data_file_markers:
        path, marker = entry[0], entry[1]
        kind = entry[2] if len(entry) > 2 else "string"
        try:
            text = open(path, encoding="utf-8").read()
        except OSError:
            fallback = _DATA_FALLBACKS.get(path)
            if fallback:
                try:
                    text = open(fallback, encoding="utf-8").read()
                    print(f"  NOTE: {path} is missing (fresh-install state) — checking against the bundled template {fallback}", flush=True)
                except OSError:
                    text = ""
            else:
                text = ""
        if kind == "absent":
            # NEGATIVE data-file check (2026-10-02): the text must NOT appear —
            # proves a stale pre-revert data copy can never pass the gate.
            present = marker not in text
        else:
            present = marker in text
        print(f"  {'PASS' if present else 'FAIL'}: data-file marker '{marker}' in {path}", flush=True)
        if not present:
            failures += 1

    print("\nRESULT:", "ALL MARKERS IN BUNDLE" if failures == 0 else f"{failures} MARKER(S) MISSING — STALE BUNDLE")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())