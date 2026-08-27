Status: TIERED GHCR PIPELINE IMPLEMENTED 2026-08-27 (user-approved FINAL TIERED
DESIGN, per-family images). Option C (clearer boot sub-stage progress) is DONE
(committed `815509d`, exe REBUILT). Option A (tiered GHCR image) is now
IMPLEMENTED: `backend/image_builder.py` (manifest/selection/build+push/secret
scan), the generated Dockerfile, `scripts/build_image.bat` +
`backend/build_image_cli.py`, baked-image support in the bootstrap +
`_create_ephemeral_template`, stale-check after recipe import/update,
end-of-session auto-rebuild, and the frontend "Baked Image" card
(`GET/POST /api/image/{status,rebuild}`). GHCR facts verified (public FREE, 10 GB
layer cap, 10-min push). **ComfyUI-only BASE image (2026-08-27):** a lean
`<prefix>-base:<tag>` image (ComfyUI + pip + the 11 baked custom nodes +
pod_status_helper, NO models) is now built via `build_base_image()` and used for
EVERY launch when it exists, so the network-bound ComfyUI clone + pip install
floor is skipped on every boot (the main source of node-variance). Option B
(download retry) remains a PROPOSED follow-up. The implementing chat must follow
the "FINAL TIERED DESIGN" section exactly. Written after analyzing the full day
of boot records in `dist/dashboard.log` plus the two successful 24 GB runs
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
- **Answers to user questions (2026-08-27, brainstorm — NOT implemented):**
  - Permanent? YES — the image is permanent infrastructure in a registry (not
    on the local machine, not on the pod). It removes the ComfyUI install floor
    from every future boot. It is MAINTAINED (re-built when ComfyUI updates or
    when new base models are baked), not build-once-forget.
  - Storage charges? NONE. The image lives in the registry, not pod volume.
    Pods stay 100% temporary (volume = 0 GB, unchanged). Terminate deletes the
    container; the image survives in the registry. $0-idle untouched.
  - New pods every time? YES — that is exactly the model. Each pod starts as a
    fresh copy of the image and is terminated after. First pod on a cold RunPod
    node pulls the image (~10–25 GB, datacenter-fast); later pods on the same
    node start almost instantly.
  - TIERED CACHE (user's idea, refined): bake ComfyUI + all custom packs + the
    BIG BASE MODELS (krea2 diffusion ~13 GB, qwen3vl text encoder ~5 GB, vae —
    all HuggingFace, permissive licenses) into the image. Do NOT bake the 5
    Civitai LoRAs (license-restricted + they change often) — they stay
    boot-time downloads. The app tracks which models are already in the image
    (manifest) and only downloads the missing LoRAs/deltas at boot. Net effect:
    boot drops to ~20–60 s on a warm node, and only grows when a NEW model is
    queued that the image doesn't carry.
  - OPEN QUESTION (needs user decision): which private registry (Docker Hub
    private repo vs RunPod's registry) to push the image to.
  - **FOLLOW-UP Q&A (2026-08-27, brainstorm #2 — NOT implemented):**
    - Extra cost of the image? NO extra charge. Image storage in the registry
      is free (Docker Hub private = 1 free private repo; RunPod registry is
      free). The image is only "copied" onto a pod when the pod starts — that
      copy is included in the pod's normal hourly rate. So total cost remains
      $0 while no pod is running, and only the pod's hourly rate while it runs.
    - Where is it stored? The registry is a cloud "locker" on the internet.
      Recommended: a private Docker Hub repo (free, one private repo) OR
      RunPod's own registry. The app holds a private token to pull from it;
      the image is never public.
    - Multiple images (by model family)? YES, possible and RECOMMENDED. Build
      one image per model family or per recipe set (e.g. "krea2-flux base",
      "sdxl base"). Each image is smaller, so the first pod on a cold node
      pulls it faster, and each image stays lean. A recipe only references the
      image that carries its base models.
    - Does a fat image need a bigger/expensive GPU? NO. The image is CPU-side
      storage + the container DISK, not VRAM. It does not change the GPU tier
      required. The only cost is a slightly larger container disk (disk, not
      GPU). A disk of 60–80 GB is fine and inexpensive; the app already sizes
      disk dynamically.
    - Many models but an image only uses 1–2? Keep images SMALL and PER-FAMILY
      precisely for this: the vae/text-encoder base is shared, and each family
      image holds only what that family needs. The rest of a large collection
      stays as boot-time downloads only when actually queued. No GPU or disk
      penalty from models you don't use.
    - Auto-detection of NEW models on recipe import / ComfyUI update? The image
      is built OFFLINE by a build script (NOT by the app at runtime). When you
      import a new recipe or a new model appears, the app does NOT auto-rebuild
      the image — instead the new model downloads at boot like today (with
      option B retry). Rebuilding the image to bake a new base model is a
      ONE-COMMAND script the user runs occasionally (or a "Rebuild image"
      button in the app). The app tracks the image's manifest so it knows what
      is baked vs what must download, and only downloads the delta. A ComfyUI
      update likewise requires an occasional image rebuild — the app keeps the
      boot-time delta logic, so it never breaks, only slows slightly until the
      image is refreshed.
    - Blind spots / enhancements to consider:
      * Cold-node performance: first pod on a new node pulls the image
        (~10–25 GB, datacenter-fast). Mitigation: keep images small per family.
      * The manifest must be source of truth — app logs "N models baked, M to
        download" on every launch so the delta is always visible/auditable.
      * If a baked model's URL/version changes (e.g. Civitai re-issues), the
        app must detect the mismatch and download the new file (never serve a
        stale baked file). The manifest carries the exact source URL + size +
        sha checksum for every baked file so the boot-time verifier compares.

### A2. Brainstorm #3 decisions (2026-08-27, user directives — NOT implemented)

- **AI mix-and-match compatible? YES by construction.** The AI works at
  "pick checkpoint / LoRAs / settings" — it never knows a pod has an image.
  A baked model is just a file already on the pod's disk; ComfyUI loads it
  identically whether baked or downloaded. If the AI's combo needs a model
  NOT in the image, the app downloads the delta at boot. The image is a
  CACHE, never a constraint — it can only make things faster, never prevent
  a choice. Pods are launched per generation session, so the app picks the
  image covering that session's big files and downloads the rest.
- **AUTO-DETECT + AUTO-REBUILD (user wants zero manual work beyond recipe
  import).** Every image carries a manifest. When a recipe import / model
  add introduces a >=1 GB file not in the manifest, the app marks the image
  stale. At END OF SESSION (idle), the app triggers a background rebuild +
  re-push (free, on the user's PC) so the NEXT pod boots refreshed. Between
  the new file appearing and the rebuild finishing, the pod downloads the
  delta at boot — never blocked, never slower than today. ComfyUI updates
  work the same way. NO manual work after the one-time Docker/registry
  login. Rebuilds are BATCHED (at session end), not per import.
- **<1 GB RULE (user directive):** ONLY >=1 GB files get baked into an
  image. EVERYTHING smaller (all LoRAs, VAEs, embeddings, small nodes)
  downloads fresh on every pod — exactly as today. This is license-agnostic
  (user said to drop the license-safety constraint). Simple rule, simple
  manifest: only big files are tracked for baking.
- **REGISTRY DECISION (2026-08-27, REVISED after user research corrected an
  error — RunPod has NO free native image storage):**
  - CORRECTION: I earlier claimed RunPod hosts images for free. That is WRONG.
    RunPod is a client that pulls images from EXTERNAL registries. Its
    "Container Registry" section is a CREDENTIAL MANAGER, not storage. All
    RunPod storage is metered (container disk $0.10/GB/mo, network volumes
    $0.07/GB/mo). Only data transfer is $0. VERIFIED by the user's own search.
  - Therefore the pre-baked image MUST live on a TRULY FREE external host and
    be pulled into the pod's ephemeral container disk at boot:
    * GitHub Container Registry (GHCR): PUBLIC images free + unlimited;
      standard (many ComfyUI images are public). Private GHCR free tier is
      tiny — so keep the image PUBLIC (license constraint dropped by user).
    * Hugging Face Hub: free public image/model hosting, very generous limits,
      same pull-at-boot model.
  - The persistent copy is free on GHCR/HF, so $0-idle is untouched. The pod's
    ephemeral container disk (pro-rated pennies for a minutes-long pod) is the
    only billable item, exactly like today's model-download disk.
  - Migration: images are reproducible from the build script (Dockerfile), so
    moving providers is a re-run of the build — trivial; and GHCR/HF are
    provider-neutral (any host can pull them).
  - PLAN: use GHCR (public) as the primary free host; wire the build+push script
    to GHCR; verify one real pod boots before wiring the auto-rebuild loop.
  - **GHCR RESEARCH (2026-08-27, user's own search — VERIFIED facts):**
    - PUBLIC images: storage + unlimited downloads are 100% FREE on GHCR.
      Total image size unlimited. This is the correct, zero-cost home for our
      image. (Private images would sit in the shared 500 MB Free-tier pool and
      risk future metered billing — AVOID private GHCR.)
    - Public limits: PER-IMAGE-LAYER cap of 10 GB, and a 10-minute push timeout.
      Our biggest single baked file (~13 GB krea2) EXCEEDS the 10 GB layer cap →
      do NOT bake it as one Dockerfile COPY layer. Instead: keep the image lean
      (ComfyUI + custom nodes + a startup manifest script) and fetch the
      >=1 GB models AT BOOT from HF/Civitai as today (option B retry), OR push
      each model as its own separate small layer/image so no layer exceeds 10 GB.
      RECOMMENDED: lean image + boot-time model fetch (keeps every layer tiny,
      dodges the 10 GB cap and the push-time window, and matches the <1 GB rule).
    - Public = anyone can see the image metadata + tags. Must NEVER contain
      secrets/tokens/keys — the app passes tokens as pod ENV VARS at runtime,
      never baked in (already the rule). Public also means the baked model
      weights are download-by-anyone; acceptable now that license-safety is
      dropped, but the user must be aware the image is worldwide-visible.
    - One-way privacy: public cannot be reverted to private → build images with
      the GitHub/general account that ALREADY hosts non-sensitive things, and
      keep the Dockerfile + manifest in the EXISTING repo (never a new public
      secret-bearing repo).
    - No personal-identifying info exposure: the image is just
      ComfyUI+custom-node code + (optionally) model weights + a manifest. No
      user data, no API keys, no analytics. The only "identity" is the GH
      account namespace (e.g. ghcr.io/<username>/comfy-base). If wanted, a
      dedicated throwaway GH account isolates that namespace from the user's
      personal account.
    - GHCR PRICING CORRECTION #2 (2026-08-27, user's search): GHCR is
      CURRENTLY 100% FREE for BOTH public AND PRIVATE images right now. The
      500 MB limit applies only to GitHub Actions artifacts + npm/Maven/nuget,
      NOT containers. Fine-grained PATs work well (no broad classic PATs needed).
      Catch: future-metering possible with a 30-DAY minimum notice. So PRIVATE
      GHCR is a legitimate $0 choice today; use private to even hide the
      ComfyUI+custom-node code if desired. The 10 GB layer cap + 10-min push
      timeout remain VERIFIED and unchanged.
    - 10 GB CAP ROUNDUP (2026-08-27, user question — how to store big models too):
      * Option 1: publish the big models as SEPARATE small images (each model
        its own ghcr.io/you/... image). Free even privately. Works unless a
        single model FILE exceeds 10 GB.
      * Option 2: split a >10 GB model into <10 GB chunk layers (tar parts);
        reassemble at boot. Standard, reliable.
      * Option 3 (RECOMMENDED now): keep the image LEAN (ComfyUI + custom-node
        packs only) and fetch >=1 GB models AT BOOT from HF/Civitai as today +
        option-B retry. Simplest, most robust, no 10 GB risk, matches the
        <1 GB rule. Bake chunked model layers LATER as a follow-up speed
        boost if desired.
    - FINAL RECOMMENDED DESIGN (resolves the 10 GB layer cap): keep the image
      LEAN — ComfyUI + custom-node packs + a startup manifest script, all tiny
      Dockerfile layers (well under the 10 GB cap). The >=1 GB MODELS are NOT
      baked; they are fetched AT BOOT from HF/Civitai as today, protected by
      option-B-style retries. This removes the ComfyUI + pip + custom-node
      install floor (~1.5–3 min) while staying inside every GHCR limit, and it
      matches the user's <1 GB rule. The manifest still logs "N models to
      download" so the delta is always visible.
    - **FINAL TIERED DESIGN (user decision 2026-08-27 — the ONE design to
      implement):**
      * Tier 1 — <1 GB (LoRAs, VAEs, embeddings, small nodes): ALWAYS fetched
        at boot, exactly as today. Never baked. (Matches the user's earlier
        <1 GB rule and keeps images lean.)
      * Tier 2 — 1 GB to <10 GB (e.g. SD15/SDXL checkpoints, qwen3vl text
        encoder ~5 GB, vae ~242 MB is <1 so boot-time, but the 1–5 GB
        checkpoints): AUTOMATICALLY baked into a per-family GHCR image as a
        single layer (fits under the 10 GB cap). Cleanest win: big enough to
        matter, small enough to bake.
      * Tier 3 — >=10 GB (e.g. the 12.8 GB krea2 diffusion model): CANNOT be a
        single GHCR layer. Fetch at boot as today, AND leave the chunked-layer
        trick (split into <10 GB tar parts, reassemble at boot) as the future
        optimization for these.
      * AUTOMATION: a build script reads the recipe library's model list and
        auto-bakes every model whose size_mb is in [1024, ~10*1024) into the
        appropriate family image. The manifest records exact source URL + size
        + sha checksum per baked file; the boot-time verifier compares and
        downloads anything missing/changed. "N models baked, M to download" is
        logged on every launch.
      * No manual judgement per model — the size threshold decides. This is
        the design the implementing chat should follow.

### B. Resilient per-file download retry (smooths the variable tail)
- Today a throttled Civitai file stalls and eventually auto-terminates the pod
  at 5 min. Instead:
  - If a file's measured speed is below ~8 MB/s for 30 s, restart aria2c once
    (new connection set — CDNs often un-throttle on reconnect).
  - Prefer re-resolving the URL (fresh presigned link) on the retry.
  - Keep the 5-min zero-byte guard but let a *moving* download keep going if it
    is actually progressing (currently the ETA-based kill can fire while bytes
    still arrive slowly; adjust to kill only on ZERO growth for the full window).
- **User reaction (2026-08-27): LIKES this idea. Not yet implemented.**

### C. Sharper boot UX (visibility, not speed, but removes "is it stuck?")
- DONE 2026-08-27 — sub-stage `detail` line shows clone/pip/custom-node steps.
  See Status at top; committed `815509d`, exe REBUILT.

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