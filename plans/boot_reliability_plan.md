# Boot Reliability & Performance Plan

## NEW FINDING (2026-08-26, user's real-life run at 18:39)

The user launched the Krea-2 recipe (8 models, incl. the 12.8 GB diffusion model)
on a 24 GB RTX A5000. The A5000 was SOLD OUT on both clouds, so the deploy
ladder walked cheapest-first and landed on an **8 GB RTX 3070** — which cannot
hold a 12.8 GB model. The pod became unresponsive (both port 8189 reporter and
port 8188 ComfyUI returned 404/502 for 5+ minutes) and the user saw nothing, so
they manually terminated.

ROOT CAUSE: the GPU deploy ladder has NO VRAM floor. It walks cheapest-first
across ALL GPUs regardless of whether the GPU can hold the queued models. My
test harness happened to pick a 12 GB GPU, so it never hit this.

FIX (Phase 5): compute a minimum VRAM requirement from the queued model sizes
and SKIP any GPU below it in the ladder. Estimate per-type: diffusion_models/
checkpoints ~13 GB, text_encoders ~5 GB, vae/loras/etc ~1 GB, + 2 GB headroom.
This prevents a 12.8 GB model from ever being deployed to an 8 GB GPU.

## Logging effectiveness analysis (user request)

The unified logging worked well for diagnosis: the log clearly showed the deploy
ladder walking down to the 8 GB GPU, the reporter coming up, then both ports
going dark. The one gap: when the pod became unresponsive, the log only showed
"404/502" — it did NOT record WHY (the pod was on an undersized GPU). The VRAM
floor fix addresses the root cause; a future improvement would log the GPU's
VRAM vs the model requirement at deploy time so the mismatch is visible in the
log itself.

Written 2026-08-26. Goal: make the pod boot sequence fast, consistent, and
diagnosable from launch to first image, and consolidate logging so nothing is
ever hidden. Verified against `dist/dashboard.log` (the exe's real log).

## Evidence from the log (pod gix95519hj9s43, 2026-08-26)

- 17:22:11 pod created, billing $0.18/hr.
- 17:22:14 pod RUNNING.
- 17:22:20 health-check loop starts, budget 544 s (log still prints stale
  "60 s base" text; code uses 180 s).
- 17:22:30 port-8189 reporter up, stage stuck at "Downloading ComfyUI itself".
- 17:22:30 -> 17:31:31 health check polls port 8188, HTTP 404 every time
  (failures #1..#60+).
- 17:31:31 budget expired: "ComfyUI did NOT become ready within 544 seconds."
- 17:35:33 user manually terminated. No image ever generated.

KEY FINDING: `/alllogs` (the pod's own log) returned HTTP 404 for the ENTIRE
session, so the app was flying blind — it knew the pod was stuck but could not
see why. The bootstrap's `exec > >(tee /tmp/bootstrap.log)` redirect likely
interfered with the reporter's ability to read the log, OR the clone/pip step
hung. This is the diagnosability failure at the heart of the problem.

## Phase 1 — Boot reliability (foundation, highest priority)

1. Make the pod-side reporter bulletproof:
   - `/alllogs` must ALWAYS return 200 with content (never 404). If the log
     files are missing, return a clear "(no log yet)" body, not 404.
   - Read the live bootstrap log even if the reporter's own redirect
     interferes. Consider writing the reporter's own output to a separate
     file that is never redirected.
   - Add a `/health` endpoint on the reporter so the dashboard can distinguish
     "reporter up, bootstrap running" from "reporter dead".
2. Add a hard timeout + visible failure to the `git clone` / `pip install`
   step in the bootstrap so a stuck ComfyUI install fails fast and loudly
   instead of hanging for 9 minutes.
3. Fix the stale budget log message ("60 s base" -> the real 180 s base) so
   the log tells the truth.

## Phase 2 — Speed up the boot (no pre-built image)

4. Make the boot budget adaptive to the MEASURED download speed instead of a
   fixed 15 MB/s guess, so healthy pods are not killed.
5. Verify model downloads actually run concurrently (aria2c is backgrounded;
   confirm they do not serialize).

## Phase 3 — Consolidate logging

6. Pod side: write ONE consolidated log on the pod and make /alllogs always
   serve it. Keep per-file logs too, but /alllogs must never 404.
7. Local side: keep the single dashboard.log (already correct — every logger
   tags its name), but stop the log spam:
   - Throttle "Account link verified" (currently every 30 s).
   - Throttle "Pod log fetch" lines so real signals are not buried.

## Phase 4 — Independent test harness (real cheap pod)

8. Build a standalone test script that runs the full boot -> generate ->
   download cycle in a separate environment (its own RunPod pod, its own log
   file) and reports pass/fail + timing for each stage. Reads RUNPOD_API_KEY
   from .env (never logged/committed). Launches a real cheap pod (e.g. RTX
   3080 Ti at $0.18/hr or cheaper) to verify end-to-end.

## Out of scope (per user decision)

- NO pre-built ComfyUI Docker image. Keep the clone-from-scratch approach.
  The pre-built image is a possible future optimization but is NOT needed to
  fix the actual bug (a silent hang), and the user chose not to pursue it now.

## Test instructions (for the user, after implementation)

- Step -> Run the test harness script.
- Expected result -> It launches a real pod, reports each boot stage with
  timing, and either reaches "ComfyUI ready" + generates an image, or fails
  with a visible pod-side log line explaining why.
- What failure looks like -> The harness reports a stage that hung or failed,
  and the pod-side log shows the exact error (no more blind 404s).