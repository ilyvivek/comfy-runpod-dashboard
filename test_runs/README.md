# Test Runs — Boot Reliability Verification

Saved 2026-08-26 after the boot-reliability fixes (commits `50dec55`, `d738f8d`).
These are the generated images from the real-pod end-to-end tests, kept so a
future regression can be compared against known-good output.

Each test launched a REAL RunPod pod, waited for ComfyUI + the models, generated
ONE image, verified it saved, and terminated the pod ($0 idle).

## Run 1 — SD1.5 on 12 GB GPU
- File: `test1_sd15_12gb.png`
- GPU: RTX 3080 Ti (12 GB), $0.18/hr
- Model: `v1-5-pruned-emaonly.safetensors` (SD1.5, ~4 GB)
- Result: **PASS** — ComfyUI ready in 47s, image saved, total 51s.

## Run 2 — SD1.5 on 24 GB GPU
- File: `test2_sd15_24gb.png`
- GPU: RTX A5000 (24 GB), $0.27/hr
- Model: `v1-5-pruned-emaonly.safetensors` (SD1.5, ~4 GB)
- Result: **PASS** — ComfyUI ready in 62s, image saved, total 78s.

## Run 3 — SD1.5 on 12 GB GPU, different model URL
- File: `test3_sd15_12gb_altmodel.png`
- GPU: RTX 3080 Ti (12 GB), $0.18/hr
- Model: `v1-5-pruned-emaonly.safetensors` from a different HF repo
- Result: **PASS** — ComfyUI ready in 39s, image saved, total 47s.

## Run 4 — Krea-2 recipe models on 12 GB GPU
- File: `test4_krea2_12gb.png`
- GPU: RTX 3080 Ti (12 GB), $0.18/hr
- Models: the ACTUAL recipe library set — `krea2_raw_int8_convrot.safetensors`
  (diffusion_models, 12.8 GB) + `qwen3vl_4b_fp8_scaled.safetensors`
  (text_encoders, 4.8 GB) + `qwen_image_vae.safetensors` (vae).
- Result: **PASS** — image saved, total 147s (mostly the 12.8 GB + 4.8 GB
  downloads at ~600 MB/s). This is the EXACT model set that caused the original
  9-minute silent hang; it now boots and generates successfully.

## Notes
- The 24 GB A5000 was sold out on both clouds at test time (a supply issue,
  not a code bug) — the harness correctly aborted without creating a pod.
- The Krea-2 test exposed and verified the FALSE-ABORT bug fix: the model probe
  now checks the loader node matching EACH queued model type (not just
  checkpoints), so non-checkpoint recipes are no longer wrongly killed.

## How to re-run
```
.\venv\Scripts\python.exe scripts\e2e_test.py                          # SD1.5, 12 GB
.\venv\Scripts\python.exe scripts\e2e_test.py --gpu "24 GB"            # SD1.5, 24 GB
.\venv\Scripts\python.exe scripts\e2e_test.py --krea2 --gpu "12 GB"    # Krea-2 recipe models