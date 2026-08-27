# Boot-Speed Optimization Plan (2026-08-27)

Status: PARTIALLY IMPLEMENTED. Option C (clearer boot sub-stage progress) is DONE
(committed, exe REBUILT). Options A and B remain PROPOSED. Written after analyzing the
full day of boot records in `dist/dashboard.log` plus the two successful 24 GB runs
(10:52, 10:56).

## 1. What the logs proved (verified)

- **Image-save fix WORKS (committed 3d290ad, exe REBUILT):** runs at 10:52 and 10:56 show
  `Stripping subfolder from pod-side output 'Krea2\...png'` then
  `Saved ...outputs\2026-08-27\105202_26-08-10_0252_krea2ksam_00001_.png` —
  DIRECTLY in the date folder, NO subfolder. Confirmed by two saves.
- **Cheapest-fit 24 GB works:** 10:52 run picked RTX 3090 · 24 GB ($0.22/hr) via
  `cheapest_fit` (A5000/commmunity + A5000/secure sold out), booted 116 s, and the
  image generated and saved. The user also confirmed a 24 GB card runs the
  generation to completion. VRAM floor "need >= 21 GB; 19.0 GB loads at once"
  accepted the 24 GB card.
- **Boot-time split per run (all SAME Krea-2 recipe, 8 model(s) ~5.4 GB):**
  - Fast nodes: 81 s (20:33), 103 s, 114 s (multiple), 116 s, 124 s, 125 s
  - Slow/stall nodes: 244 s (21:21), 310 s+ (10:15, terminated), and several
    "Download looks STALLED" warnings (RealisticSnapshotKrea2 at 0.5–2 MB/s,
    ETA 300–3000 s; krea2_raw at ~2 MB/s).
- **What consumes the time on EVERY run (fixed floor, ~2–4 min):**
  1. Pod create + ephemeral template: ~6–8 s
  2. `git clone` ComfyUI into /ComfyUI: ~30–60 s
  3. `pip install -r ComfyUI/requirements.txt`: ~30–90 s
  4. Clone 5 custom nodes + install each repo's requirements: ~30–90 s
  5. ComfyUI first-launch model load: ~10–20 s
- **What consumes the variable time (0–6 min):** downloading ~5.4 GB of models at
  CDN-dependent speed (2 MB/s on a throttled Civitai file → ~45 min, but
  auto-terminate at 5 min stalls; 136 MB/s on a fast node → ~40 s).
- **Hold-ups / concerns seen today:**
  - Civitai R2/delivery-worker files (RealisticSnapshotKrea2, realism_engine,
    krea2_raw) are the stall-prone ones; HF xet-bridge files were consistently
    fast (77–136 MB/s).
  - GPU availability churn: the same GPU oscillates between $0.16 and $0.27/hr
    and is often sold out; the ladder walks (adds seconds, not minutes).
  - One pod vanished from RunPod mid-boot (10:37 e2e) — infra variance.

## 2. Recommended optimizations (biggest lever first)

### A. Pre-baked Docker template image (removes the fixed floor, ~1.5–3 min saved)
- Build a small Docker image based on `runpod/pytorch` that already has:
  ComfyUI cloned, its pip requirements installed, the 5 custom-node packs
  installed, and the pod_status_helper. Publish to the user's Docker Hub (or
  RunPod template image).
- The pod then SKIPS steps 2–4 entirely — it just launches ComfyUI. Boot floor
  drops to ~20–40 s (pod start + ComfyUI launch + model load) + model downloads.
- **$0-idle preserved:** pods stay completely ephemeral; the baked image is
  just the container base, not storage. Terminate-on-session-end unchanged.
- **Effort:** one Dockerfile + build push; verify a pod boots from it. Something
  I could prepare and the user tests via the app.

### B. Resilient per-file download retry (smooths the variable tail)
- Today a throttled Civitai file stalls and eventually auto-terminates the pod
  at 5 min. Instead:
  - If a file's measured speed is below ~8 MB/s for 30 s, restart aria2c once
    (new connection set — CDNs often un-throttle on reconnect).
  - Prefer re-resolving the URL (fresh presigned link) on the retry.
  - Keep the 5-min zero-byte guard but let a *moving* download keep going if it
    is actually progressing (currently the ETA-based kill can fire while bytes
    still arrive slowly; adjust to kill only on ZERO growth for the full window).

### C. Sharper boot UX (visibility, not speed, but removes "is it stuck?")
- The "Downloading ComfyUI itself" stage shows 0/0 MB with no sub-progress.
  Report sub-stages: `cloning comfyui`, `installing pip deps`, `cloning custom
  nodes`, `installing node deps`, so a slow boot reads clearly instead of
  "stuck".
- Show the top-2 slowest current downloads with their live MB/s.

### D. Cheaper/leaner by default (optional, user decision)
- The 8-model Krea-2 recipe downloads 5 LoRAs (~2 GB?) that may not all be used
  in every generation. Downloading only the LoRAs the active workflow actually
  references would cut ~1–2 GB from the variable tail. (Needs the user to decide
  the tradeoff: prompt fidelity vs boot speed.)

## 3. Out of scope / explicitly not doing (mandates)
- NO persistent volumes / network volumes (AGENTS.md §5 — $0-idle).
- NO money-spending on tests by the AI (AGENTS.md §8a — all testing by the user
  in the app).

## 4. Suggested next steps (user-approved only)
1. (C) DONE 2026-08-27 — sub-stage boot progress implemented (backend `detail`
   command + bootstrap detail lines + frontend `progress-detail` line). Exe
   REBUILT. User verifies in the app.
2. (A) Prepare the Dockerfile + build the pre-baked image; user tests one pod.
3. (B) Add the download retry/re-resolve logic; user runs 2–3 pods to compare.
4. Update HANDOFF.md + assistant_knowledge.md as each lands.