"""Pod-side diffusers generation server — REPLACES ComfyUI (user decision 2026-08-26).

Runs INSIDE the RunPod pod. Loads a single .safetensors checkpoint directly
into a HuggingFace diffusers pipeline (no ComfyUI, no node graph, no web UI),
so a cold pod boots in ~60-90 s instead of ~3+ min.

Why this is free: diffusers + torch are open-source and run on the pod GPU we
already rent. There is NO per-image or per-request cost beyond the pod's own
GPU billing.

Endpoints (all JSON):
  GET  /health            -> {"ok": true, "model": "<name>", "pipeline": "sdxl|sd15"}
  POST /generate          -> {"image": "<base64 PNG>", "seed": <int>, "elapsed_s": <float>}
       body: {prompt, negative_prompt, seed, steps, cfg, width, height,
              lora_path?, lora_strength?}
  GET  /progress          -> {"loaded": true, "model": "<name>"}  (for the status reporter)

The bootstrap writes this file to /tmp/diffusers_server.py and launches it with
the checkpoint path + pipeline type as arguments. It listens on 0.0.0.0:8188 so
the RunPod proxy reaches it exactly like ComfyUI did.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import os
import sys
import time
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="[diffusers] %(message)s")
log = logging.getLogger("diffusers")


def _load_pipeline(checkpoint: str, pipeline_type: str):
    """Load a single .safetensors checkpoint into a diffusers pipeline.

    pipeline_type is 'sdxl' or 'sd15'. Uses from_single_file so the SAME
    checkpoint files the app already downloads work unchanged.
    """
    import torch
    from diffusers import StableDiffusionPipeline, StableDiffusionXLPipeline

    dtype = torch.float16
    log.info("Loading checkpoint %s as %s pipeline (dtype=%s)...", checkpoint, pipeline_type, dtype)
    t0 = time.time()
    if pipeline_type == "sdxl":
        pipe = StableDiffusionXLPipeline.from_single_file(
            checkpoint, torch_dtype=dtype, use_safetensors=True,
        )
    else:
        pipe = StableDiffusionPipeline.from_single_file(
            checkpoint, torch_dtype=dtype, use_safetensors=True,
        )
    pipe.to("cuda")
    # Enable memory-efficient attention if available (free, reduces VRAM).
    try:
        pipe.enable_xformers_memory_efficient_attention()
    except Exception:
        pass
    log.info("Pipeline loaded in %.1f s.", time.time() - t0)
    return pipe


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, help="Path to the .safetensors checkpoint")
    ap.add_argument("--pipeline", default="sdxl", choices=["sdxl", "sd15"])
    ap.add_argument("--port", type=int, default=8188)
    args = ap.parse_args()

    if not os.path.exists(args.checkpoint):
        log.error("Checkpoint not found: %s", args.checkpoint)
        return 1

    pipe = _load_pipeline(args.checkpoint, args.pipeline)
    model_name = Path(args.checkpoint).name

    import uvicorn
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel

    app = FastAPI()

    class GenRequest(BaseModel):
        prompt: str = ""
        negative_prompt: str = ""
        seed: int | None = None
        height: int = 1024
        width: int = 1024
        cfg: float = 7.0
        steps: int = 20
        lora_name: str | None = None
        lora_strength: float = 0.8

    @app.get("/health")
    async def health():
        return {"ok": True, "model": model_name, "pipeline": args.pipeline}

    @app.get("/progress")
    async def progress():
        return {"running": True, "model": model_name}

    @app.post("/generate")
    async def generate(req: GenRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="prompt is empty")
        import torch
        seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**32)
        generator = torch.Generator(device="cuda").manual_seed(seed)
        t0 = time.time()
        try:
            # Optional LoRA: load from the pod's loras dir if a name is given.
            if req.lora_name:
                lora_path = f"/ComfyUI/models/loras/{req.lora_name}"
                if os.path.exists(lora_path):
                    pipe.load_lora_weights(lora_path, weight_name=req.lora_name)
                    log.info("Loaded LoRA %s (strength %.2f).", req.lora_name, req.lora_strength)
                else:
                    log.warning("LoRA %s not found on pod — skipping.", req.lora_name)
            result = pipe(
                prompt=req.prompt,
                negative_prompt=req.negative_prompt or None,
                height=req.height,
                width=req.width,
                num_inference_steps=req.steps,
                guidance_scale=req.cfg,
                generator=generator,
            )
        except Exception as exc:
            log.error("Generation failed: %s", exc)
            raise HTTPException(status_code=500, detail=str(exc))
        latency = time.time() - t0
        image = result.images[0]
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        log.info("Generated %dx%d in %.1f s (seed=%d).", req.width, req.height, latency, seed)
        return {"image": b64, "seed": seed, "latency_s": round(latency, 2)}

    log.info("diffusers server listening on 0.0.0.0:%d (model=%s).", args.port, model_name)
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())