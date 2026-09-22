# Plan — Pre-built ComfyUI image: pod freezes mid-download (disk exhaustion)

Session 92 (2026-09-22). Diagnosed from `dist/dashboard.log` + the archived
pod-side logs in `dist/pod_logs/<pod_id>/<ts>/`.

## What the user reported

1. "I don't think the app is even trying to use the ComfyUI prebuilt image even
   when the toggle is on."
2. "The ComfyUI download (even without the prebuilt image) is taking so long and
   never even getting to the model download. It just gets stuck at
   'Waiting for ComfyUI'."

## Diagnosis (evidence-backed)

### The pre-built image IS being used

Every launch after the 08:31 self-heal logged:

```
[ImageBuilder] Using the ComfyUI-only base image ghcr.io/comfyrunpod/comfy-base:latest for N queued model(s)
[PodManager]   Launching pod from baked image ghcr.io/comfyrunpod/comfy-base:latest (skips the ComfyUI install floor)
[PodManager]   Baked image manifest present: 0 model(s) baked, 11 custom node(s) baked. Skipping the ComfyUI clone + pip + custom-node install floor.
```

The pod-side bootstrap log for pod `y1jt2bep776mfp` (08:33 run) proves it: it
goes **straight to model downloads** — no `git clone`, no `pip install`:

```
[bootstrap] Starting ComfyUI pod setup at Tue Sep 22 13:36:15 UTC 2026
[bootstrap] Downloading krea2_turbo_fp8_scaled.safetensors (diffusion_models)...
... 7 downloads launched in parallel ...
[bootstrap] All downloads launched in parallel — waiting for them to finish...
```

Downloads ran at **350-600 MiB/s** (the 12 GiB model hit 81% in ~17 s).

### But every baked-image pod FREEZES ~20 s into the downloads

| Run (CST) | Pod | Toggle | Result |
|---|---|---|---|
| 00:15 | t6508pdyvcjncm | OFF | COMFYUI FULLY BOOTED after 106 s |
| 00:24 | c6wsp0uyv43trg | OFF | booted 63 s |
| 07:55 | hrmms9znyd8tuw | OFF | booted 80 s |
| 08:17 | adgei1mr9ka1lq | OFF | booted 83 s, **generated an image** |
| 08:21 | jsa8kuq52srllv | OFF | booted |
| 08:33 | y1jt2bep776mfp | ON | **froze**, never launched ComfyUI |
| 08:41 | uxq2ssjzhi81qr | ON | **froze** |
| 08:47 | wxzf8uhptnj3qv | ON | **froze** |
| 08:53 | dpw08ghf88354p | ON | **froze** |
| 08:55 | gx3ogwkumamtxo | ON | **froze** |

For `y1jt2bep776mfp` the whole container stopped at the same instant
(13:36:36-37 UTC):

- `bootstrap.log` ends at "All downloads launched in parallel — waiting..."
- `gpu.log` (a `while true; echo; sleep 5` loop) ends at `13:36:36`
- `comfyui.log` = `(no comfyui.log yet)` — ComfyUI never started
- the 12 GiB download stopped at 81% (9.9 GiB written)

A container-wide stop of independent processes = the container's filesystem
filled up (all writes fail; the pod is frozen by RunPod).

### Root cause: the disk budget ignores the baked image's own size

`create_pod` sizes the container disk as:

```
min_disk_gb = int((3.0 * 1024.0 + total_model_mb) / 1024.0) + 1
disk_gb     = max(container_disk_gb, min_disk_gb)      # default 30 GB
```

The `3 GB` is the budget for "ComfyUI + python env" — i.e. the **plain base
image**. The baked image carries ComfyUI + 11 custom-node packs + their pip
deps, so it is several GB larger. The container disk holds the image **plus**
the models, so the same model set that fits with the plain image overflows with
the baked image.

Worked example (pod `y1jt2bep776mfp`): models = 19 847 MB → `min_disk_gb` = 23 →
`disk_gb` = 30 GB. The freeze happened after ~16.7 GiB of models were written,
which only adds up if the baked image occupies ~13 GB of the same 30 GB disk.

### Secondary issue 1 — the UI says "Downloading ComfyUI itself" even when it is skipped

`generate_bootstrap_script` emits the stage label **unconditionally**:

```
python3 /tmp/pod_status.py stage "Downloading ComfyUI itself"
if [ ! -d /ComfyUI ]; then timeout 300 git clone ... ; fi
```

On a baked pod the clone is skipped but the stage still says "Downloading
ComfyUI itself" — which is exactly why the user concluded the pre-built image
was being ignored.

### Secondary issue 2 — a frozen pod burns money silently

When the reporter dies with the container, `_poll_boot_progress` returns `None`,
so the stall/auto-terminate logic in `_assess_boot_progress` never runs. The UI
shows "Waiting for ComfyUI" until the (up to 25 min) boot budget expires. The
user terminated manually after ~15 min.

## Fixes

1. **Disk sizing must include the baked image.**
   - `backend/image_builder.py`: record the image's uncompressed size in the
     manifest (`build_base_image` already computes `size_gb`; store it as
     `size_gb` on the `base` entry, and in `record_base_image`/`ensure_base_image_recorded`
     leave it `None` when unknown).
   - `backend/runpod_manager.py` `create_pod`: when `baked_image` is set, replace
     the flat `3 GB` with `max(3 GB, baked_image_size_gb + 2 GB headroom)`;
     fall back to a conservative `15 GB` when the size is unknown.
   - Log the decision loudly ("Disk sized to N GB = baked image X GB + models Y MB + headroom").

2. **Honest stage label.** Only emit `stage "Downloading ComfyUI itself"` when
   the clone will actually run; when the baked image is used emit
   `stage "ComfyUI already installed (pre-built image)"` (and keep the
   "Downloading models" stage).

3. **Freeze detection (protect the $0-idle guarantee).** In
   `wait_until_comfy_ready`, when the reporter has been unreachable AND the
   health check has failed for > 5 minutes, log a loud "pod appears frozen"
   error, dump diagnostics, and auto-terminate instead of waiting out the whole
   budget.

4. **Provable disk diagnostics.** Add `df -h /` (and `du -sh /ComfyUI`) logging
   to the bootstrap before the downloads and after the wait loop, so the next
   run shows the disk filling to 100% in `bootstrap.log`.

5. **Rebuild the exe** (`scripts\build_exe.bat`) — mandatory completion gate.

6. **Verify with the harness** (`.\venv\Scripts\python.exe scripts\test\run.py ai_agent_generate`)
   with the toggle ON: the pod must boot from the baked image AND generate an
   image. (Per AGENTS.md §8a the AI does not run the harness on its own; the
   user runs it, or explicitly approves the AI running it.)

7. **Docs:** update `HANDOFF.md` (Section 2/3/4) and
   `backend/assistant_knowledge.md` (baked-image section) with the disk rule.

## Open question for the user

The harness run the user asked for would currently just reproduce the freeze.
Fix first, then run the harness to confirm the baked image generates an image.