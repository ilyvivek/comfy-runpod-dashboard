---
trigger: glob
globs: "backend/generation_queue.py, backend/comfy_client.py, backend/recipe_library.py, backend/image_builder.py, backend/control_net.py, backend/video_*.py, backend/face_*.py, backend/graph_validate.py, backend/custom_node_registry.*, backend/default_models.py, backend/lora_training.py, workflows/**"
description: "Generation queue, ComfyUI API graphs, Krea-2/MiniMax H3/ReActor facts, and workflow traps."
---

# Generation queue, graphs, models, video

Workflow templates live in `workflows/` in ComfyUI **API format**. Outputs go to
`outputs/YYYY-MM-DD/<HHMMSS>_<original>`.

## Verified facts
- Templates contain NO LoraLoader node; at generate time the backend inserts a LoraLoader
  chain for every queued LoRA present on the pod (`ComfyClient.insert_lora_chain`).
- A graph loads ONE text encoder; Krea-2 prefers a Qwen3-VL encoder (CLIPLoader type
  `krea2`; the family test is case- and punctuation-insensitive).
- Krea-2 VAE: use the 2-D image VAE `qwen_image_vae.safetensors`, NEVER the 5-D video VAE
  `Qwen_Image-VAE.safetensors` (size-mismatch crash in AutoencoderKL).
- Krea-2 has only a pose control LoRA (no depth/canny/lineart).
- Video uses MiniMax H3, not Krea-2. Its graph is hand-built — compare against Comfy-Org's
  official `video_minimax_h3_t2v.json` before trusting it. H3's canvas (864x480) is
  legitimately small; the 2MP image minimum must not inflate it.
- ReActor: `inswapper_128` goes in `models/insightface/`, `reswapper_256.onnx` in
  `models/reswapper/`; its requirements omit onnxruntime; ComfyUI cannot list the
  insightface/reswapper/hyperswap/facerestore folders, so they must be in
  `NON_LISTABLE_MODEL_TYPES`. A face swap caps detail at the swap model's resolution.

## Known traps
- Every enqueue job carries the FULL model set (diffusion + text encoder + VAE + LoRAs),
  even on a reused pod. A 409 for a missing text encoder/VAE is fixed by add_model + retry.
- Retrying a failed launch must first clear the failed run's queued jobs (the queue
  persists across pod terminations) or jobs double-enqueue.
- One 502 from `/history` must never fail a finished run — retry and keep finished parts.
- A graph fallback that replaces a node class must convert EVERY node of that class and
  re-wire each one's links.
- A schema group's template is not proof its slot inputs are accepted — require the slot
  name in the schema, else fall back to the proven first_frame graph.
- Long video: save each segment as its own file and join on the PC; size VRAM by RESIDENT
  weights (text encoder + VAEs) + the per-segment working set + headroom; stored model
  sizes can be stale — HEAD-verify before sizing.
- Never assume a companion binary (ffprobe) exists — derive data from ffmpeg itself.
- Record the warm-pod model-visibility confirmation on EVERY passing check, not only the
  "missing" branch.
- URL repair only replaces a URL proven dead (404/410); "file never appeared" is not
  evidence. Never add a model to a blacklist on your own.
- **Extreme LoRA strengths are intentional (2026-12-22):** do not flag out-of-usual-range
  LoRA strengths set by the user or AI (such as `-10` on `areola_size`) as a problem or
  propose clamping.
