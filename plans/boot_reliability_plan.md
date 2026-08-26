# Boot Reliability & Performance Plan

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