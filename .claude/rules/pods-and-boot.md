---
paths:
  - "backend/runpod_manager.py"
  - "backend/pod_status_helper.py"
  - "backend/gpu_*.py"
  - "backend/stall_history.py"
  - "backend/dc_stats.py"
  - "backend/pod_logs_archive.py"
  - "scripts/kill_pods.py"
  - "Dockerfile"
---

# Pods, boot, downloads, stalls

**STALL THRESHOLDS ARE FINAL AND USER-OWNED.** Never change, tune, add or remove: in
`pod_status_helper.py` `SLOW_MBS`, `SLOW_FLAG_S`, `NO_PROGRESS_S`, `HARD_TIMEOUT_S`; in
`runpod_manager.py` the `_assess_boot_progress` windows, the 5-minute zero-byte
auto-terminate and the boot budget. No new "frozen pod" kill either. Stall problems get
diagnostics (logging, `df -h`, dumps) and loud warnings only. The pod-side slow-download
popup window is popup-only and per-model; the boot budget and zero-byte auto-terminate
are separate and stay.

`pod_status_helper.py` is bundled into the exe and embedded in the pod bootstrap — any
change to it needs a rebuild.

## Verified facts
- RunPod REST **v2** only: `https://api.runpod.io/v2/pods` (v1 retired 2026-11-15). v2
  REJECTS unknown fields (HTTP 422). Deploy body: `gpu` = `{id, count}`, `cloud` =
  SECURE|COMMUNITY, `disk` (int GB), `ports` (array), `env` (dict); template `cmd` is an
  ARRAY. List = `GET /v2/pods` → `{"pods": [...], "pagination": {nextCursor, hasNextPage}}`
  (cursor-paginate). Terminate = `DELETE /v2/pods/{id}` (204). Status `GET /v2/pods/{id}`
  has `status` (PROVISIONING/STARTING/RUNNING/EXITED/ERROR/TERMINATED) and `startedAt`.
  Never use the GraphQL deploy mutation (bogus SUPPLY_CONSTRAINT errors).
- Network volumes exist in v2 (`mounts.network: [{volumeId, path}]`, `/v2/network-volumes`):
  Secure Cloud only, mounted at `/workspace`, attached at deploy time only, one per data
  center, pod must deploy in the volume's DC. Take data-center ids from RunPod's own
  error/catalog, never from memory. Billing is per second from container init.
- The `runpod/pytorch` image has no ComfyUI — the bootstrap clones it and pip-installs.
- Live boot progress: the bootstrap starts a status server on pod port **8189** first;
  the app polls `https://{pod_id}-8189.proxy.runpod.net/progress.json`. Port 8189 must stay
  in BOTH the template ports and the deploy body. aria2c runs with `--summary-interval=2`.
- Deploy ladder: every (GPU, cloud) pair on ONE cheapest-first ladder; the user's picked
  GPU goes first; rejections are normal.
- Auth headers in generated bash must be QUOTED (`--header="Authorization: Bearer $TOKEN"`)
  and added only when the token env var is set; an unquoted header made aria2c fetch a URL
  named "Bearer". An HF link resolved to its Xet/CDN domain is no longer
  `huggingface.co` — match the raw link AND the resolved CDN domains.

## Known traps
- The generated bootstrap runs under `set -u`: define every variable at the top; one
  undefined variable silently aborted setup (pods stuck at "Preparing pod").
- Never make a pip wait fatal and never gate the persistence marker on pip (every later
  pod re-downloaded ~21 GB).
- Start model downloads right after apt, before the ComfyUI fetch and pip, so they overlap.
- A dependency repair must run LAST, right before the service starts — a later pip
  install can undo it. Fast-boot paths skip clone-time patches, so idempotent patches need
  an else-branch re-apply.
- On a data-center hop, retire the volume per DC and reuse it; never delete it.
- Dedupe repeated identical rejection trials per session per DC before scoring.
- A deliberate stop must be distinguishable from a failure: record a terminate timestamp
  and check it in every self-correct path (generation queue AND agent loop).
- ~3-minute pod failures are usually the ~21 GB boot download, not bad nodes.
- A spawned subprocess's exit always logs its last lines.
- On "ComfyUI did not become ready", read `dist\pod_logs\<pod>\...\comfyui.log` /
  `bootstrap.log` first — it names the cause.
