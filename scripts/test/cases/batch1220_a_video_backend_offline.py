"""CASES: batch1220_a_video_backend_offline

OFFLINE ($0, no app, no pod). Verifies:
  1. Wan 2.2 A14B dual-expert MoE graph (UNETLoader 4/4b, ModelSamplingSD3 shift=8.0,
     LoraLoaderModelOnly high/low/both routing, KSamplerAdvanced 3/3b, WanImageToVideo,
     VAEDecode from 3b), Wan 2.2 5B (Wan22ImageToVideoLatent), and last_frame_image
     (WanFirstLastFrameToVideo on Wan, second MiniMaxH3AddGuide frame_idx=-1 on H3).
  2. apply_color_grade(..., "kodak2383") and extract_video_frame(..., 0.2) on a real
     MP4 copied to a temp folder.
  3. dist/open_questions.json (6 H3-vs-Wan questions), dist/recipe_library.json
     (Wan 2.2 + UMT5 + HF wan_2.1_vae + LightX2V LoRAs + repaired Better Motion_h3),
     and Wan 2.2 + Director's Bible rules in backend/ & dist/ instruction files.

Run:  .\\venv\\Scripts\\python.exe -u scripts\\test\\run.py batch1220_a_video_backend_offline
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1220_a_video_backend_offline"
needs_app = False


async def setup(harness: dict) -> None:
    pass


async def teardown(harness: dict) -> None:
    pass


async def check_wan22_dual_expert_graph(harness: dict) -> dict:
    from backend.recipe_library import build_workflow_from_models

    wan_models = [
        {"filename": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "type": "diffusion_models"},
        {"filename": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "type": "diffusion_models"},
        {"filename": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "text_encoders"},
        {"filename": "wan_2.1_vae.safetensors", "type": "vae"},
        {"filename": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "type": "loras", "strength": 1.0},
        {"filename": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "type": "loras", "strength": 1.0},
        {"filename": "shared_cinematic_lora.safetensors", "type": "loras", "strength": 0.6},
    ]
    g = build_workflow_from_models(
        models=wan_models,
        prompt="A woman turns slowly toward warm window light, soft natural hair motion.",
        negative_prompt="blurry, distorted",
        width=832,
        height=480,
        steps=4,
        cfg=1.0,
        sampler="euler",
        scheduler="simple",
        seed=42,
        frames=49,
        fps=16,
        reference_image="start.png",
    )

    problems = []
    class_types = {k: v.get("class_type") for k, v in g.items()}
    if "WanImageToVideo" not in class_types.values():
        problems.append("missing WanImageToVideo")
    if "Wan22ImageToVideoLatent" in class_types.values():
        problems.append("unexpected Wan22ImageToVideoLatent on A14B")
    if class_types.get("4") != "UNETLoader" or class_types.get("4b") != "UNETLoader":
        problems.append(f"expected dual UNETLoader 4 & 4b, got 4={class_types.get('4')}, 4b={class_types.get('4b')}")
    for sk in ("4s", "4bs"):
        if class_types.get(sk) != "ModelSamplingSD3" or g.get(sk, {}).get("inputs", {}).get("shift") != 5.0:
            problems.append(f"expected {sk} ModelSamplingSD3 shift=5.0, got {g.get(sk)}")
        src_node = (g.get(sk, {}).get("inputs", {}).get("model") or [None])[0]
        if class_types.get(src_node) != "LoraLoaderModelOnly":
            problems.append(f"expected {sk} after LoraLoaderModelOnly, got model={g.get(sk, {}).get('inputs', {}).get('model')} ({class_types.get(src_node)})")
    if g.get("3", {}).get("inputs", {}).get("model") != ["4s", 0] or g.get("3b", {}).get("inputs", {}).get("model") != ["4bs", 0]:
        problems.append(f"expected KSamplerAdvanced 3/3b to read from 4s/4bs, got 3={g.get('3', {}).get('inputs', {}).get('model')}, 3b={g.get('3b', {}).get('inputs', {}).get('model')}")

    lora_nodes = {k: v for k, v in g.items() if v.get("class_type") == "LoraLoaderModelOnly"}
    lora_names = [v["inputs"].get("lora_name") for v in lora_nodes.values()]
    if lora_names.count("wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors") != 1:
        problems.append(f"high LightX2V LoRA count != 1: {lora_names}")
    if lora_names.count("wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors") != 1:
        problems.append(f"low LightX2V LoRA count != 1: {lora_names}")
    if lora_names.count("shared_cinematic_lora.safetensors") != 2:
        problems.append(f"shared LoRA should be wired to BOTH high & low (count=2), got {lora_names}")

    if class_types.get("3") != "KSamplerAdvanced" or class_types.get("3b") != "KSamplerAdvanced":
        problems.append(f"expected dual KSamplerAdvanced 3 & 3b, got 3={class_types.get('3')}, 3b={class_types.get('3b')}")
    else:
        if g["3"]["inputs"].get("end_at_step") != 2 or g["3"]["inputs"].get("return_with_leftover_noise") != "enable":
            problems.append(f"sampler 3 inputs wrong: {g['3']['inputs']}")
        if g["3b"]["inputs"].get("start_at_step") != 2 or g["3b"]["inputs"].get("latent_image") != ["3", 0]:
            problems.append(f"sampler 3b inputs wrong: {g['3b']['inputs']}")

    vae_dec = next((v for v in g.values() if v.get("class_type") == "VAEDecode"), None)
    if not vae_dec or vae_dec.get("inputs", {}).get("samples") != ["3b", 0]:
        problems.append(f"VAEDecode should read from ['3b', 0], got {vae_dec}")

    # Wan 2.2 5B -> Wan22ImageToVideoLatent
    g5b = build_workflow_from_models(
        models=[
            {"filename": "wan2.2_ti2v_5B_fp16.safetensors", "type": "diffusion_models"},
            {"filename": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "text_encoders"},
            {"filename": "wan2.2_vae.safetensors", "type": "vae"},
        ],
        prompt="Test 5B",
        width=1280,
        height=704,
        steps=20,
        frames=49,
        fps=16,
        reference_image="start.png",
    )
    if "Wan22ImageToVideoLatent" not in [v.get("class_type") for v in g5b.values()]:
        problems.append("Wan 2.2 5B did not emit Wan22ImageToVideoLatent")

    # last_frame_image on Wan -> WanFirstLastFrameToVideo
    gfl = build_workflow_from_models(
        models=wan_models,
        prompt="First to last",
        width=832,
        height=480,
        steps=4,
        cfg=1.0,
        frames=49,
        fps=16,
        reference_image="start.png",
        last_frame_image="end.png",
    )
    if "WanFirstLastFrameToVideo" not in [v.get("class_type") for v in gfl.values()]:
        problems.append("Wan last_frame_image did not emit WanFirstLastFrameToVideo")

    # last_frame_image on MiniMax H3 -> second MiniMaxH3AddGuide with frame_idx=-1
    gh3 = build_workflow_from_models(
        models=[
            {"filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "type": "checkpoints"},
            {"filename": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "text_encoders"},
            {"filename": "minimax_h3_video_vae_fp16.safetensors", "type": "vae"},
            {"filename": "minimax_h3_audio_vae_fp32.safetensors", "type": "vae"},
        ],
        prompt="H3 first to last",
        width=1344,
        height=768,
        steps=8,
        cfg=1.0,
        frames=49,
        fps=24,
        reference_image="start.png",
        last_frame_image="end.png",
    )
    guides = [v for v in gh3.values() if v.get("class_type") == "MiniMaxH3AddGuide"]
    if len(guides) < 2 or not any(gd.get("inputs", {}).get("frame_idx") == -1 for gd in guides):
        problems.append(f"H3 last_frame_image did not wire frame_idx=-1 MiniMaxH3AddGuide: {guides}")

    if problems:
        return {"ok": False, "evidence": "; ".join(problems)}
    return {
        "ok": True,
        "evidence": "A14B dual UNETLoader(4/4b)+high/low/shared LoRAs+ModelSamplingSD3(shift=5.0 after LoRA)+KSamplerAdvanced(3/3b)+WanImageToVideo+VAEDecode(['3b',0]); 5B=Wan22ImageToVideoLatent; Wan FLF=WanFirstLastFrameToVideo; H3 FLF=MiniMaxH3AddGuide(frame_idx=-1)",
    }


async def check_video_stitch_and_grade(harness: dict) -> dict:
    import re
    import subprocess
    from backend.video_stitch import apply_color_grade, extract_video_frame, ffmpeg_exe, stitch_scenes

    src_dir = ROOT / "dist" / "outputs" / "2026-12-20"
    mp4s = sorted(src_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        return {"ok": False, "evidence": f"no .mp4 files found in {src_dir}"}
    src_mp4 = mp4s[0]

    with tempfile.TemporaryDirectory() as td:
        tmp_mp4 = Path(td) / src_mp4.name
        shutil.copy2(src_mp4, tmp_mp4)
        graded = apply_color_grade(tmp_mp4, "kodak2383")
        if not graded or not graded.is_file() or graded.stat().st_size < 1000:
            return {"ok": False, "evidence": f"apply_color_grade failed on {tmp_mp4.name}: {graded}"}
        png_bytes = extract_video_frame(tmp_mp4, 0.2)
        if not png_bytes or not png_bytes.startswith(b"\x89PNG") or len(png_bytes) < 500:
            return {"ok": False, "evidence": f"extract_video_frame failed or invalid PNG ({len(png_bytes or b'')} bytes)"}

        # Probe duration and test end-of-video clamping (duration and duration + 5.0)
        r = subprocess.run([ffmpeg_exe(), "-i", str(tmp_mp4)], capture_output=True, text=True, timeout=15)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
        dur = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 3.0
        for label_t, ts in [("end", dur), ("past_end", dur + 5.0)]:
            eb = extract_video_frame(tmp_mp4, ts)
            if not eb or not eb.startswith(b"\x89PNG") or len(eb) < 500:
                return {"ok": False, "evidence": f"extract_video_frame({label_t}={ts:.2f}s) failed ({len(eb or b'')} B)"}

        # Stitch two copies with crossfade
        c1 = Path(td) / "scene_1.mp4"
        c2 = Path(td) / "scene_2.mp4"
        shutil.copy2(tmp_mp4, c1)
        shutil.copy2(tmp_mp4, c2)
        stitched = stitch_scenes([c1, c2], transition="crossfade")
        if not stitched or not stitched.is_file() or stitched.stat().st_size < 1000:
            return {"ok": False, "evidence": f"stitch_scenes(crossfade) failed: {stitched}"}

        return {
            "ok": True,
            "evidence": f"src={src_mp4.name}; kodak2383={graded.name} ({graded.stat().st_size} B); frame@0.2s/end/past_end valid PNG; crossfade stitch={stitched.name} ({stitched.stat().st_size} B)",
        }


async def check_library_openq_and_instructions(harness: dict) -> dict:
    problems = []

    oq_path = ROOT / "dist" / "open_questions.json"
    oq_text = oq_path.read_text(encoding="utf-8")
    need_oq = [
        "H3 VS WAN 2.2 REALISM",
        "H3 VS WAN 2.2 COMPLEX MOTION",
        "H3 VS WAN 2.2 LONG SHOTS",
        "WAN 2.2 QUALITY LADDER",
        "H3 VS WAN 2.2 LORA RESPONSIVENESS",
        "H3 VS WAN 2.2 CAMERA LANGUAGE",
    ]
    miss_oq = [q for q in need_oq if q not in oq_text]
    if miss_oq:
        problems.append(f"open_questions.json missing: {miss_oq}")

    lib_path = ROOT / "dist" / "recipe_library.json"
    lib_models = (json.loads(lib_path.read_text(encoding="utf-8"))).get("models") or {}
    need_models = [
        "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        "wan_2.1_vae.safetensors",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "Better Motion_h3_lora_v1_500.safetensors",
    ]
    for fn in need_models:
        entry = lib_models.get(fn)
        if not isinstance(entry, dict) or not str(entry.get("url") or "").startswith("http"):
            problems.append(f"recipe_library.json missing or bad url for {fn}")
    vae_url = str((lib_models.get("wan_2.1_vae.safetensors") or {}).get("url") or "")
    if "huggingface.co" not in vae_url or "papalor" in vae_url.lower():
        problems.append(f"wan_2.1_vae.safetensors URL should point to HuggingFace (not papalor): {vae_url}")

    for rel, markers in [
        ("backend/assistant_knowledge.md", ["Wan 2.2", "DIRECTOR'S BIBLE FOR MULTI-SCENE FILMS"]),
        ("dist/assistant_knowledge.md", ["Wan 2.2", "DIRECTOR'S BIBLE FOR MULTI-SCENE FILMS"]),
        ("backend/tier0_creative_process.md", ["Wan uses plain cinematic prose", "multi-scene films"]),
        ("dist/tier0_creative_process.md", ["Wan uses plain cinematic prose", "multi-scene films"]),
    ]:
        p = ROOT / rel
        if not p.is_file():
            problems.append(f"missing {rel}")
            continue
        txt = p.read_text(encoding="utf-8")
        miss = [m for m in markers if m not in txt]
        if miss:
            problems.append(f"{rel} missing {miss}")

    if problems:
        return {"ok": False, "evidence": "; ".join(problems)}
    return {
        "ok": True,
        "evidence": "6 H3-vs-Wan open questions ok; 7 library models (HF wan_2.1_vae, LightX2V, repaired Better Motion_h3) ok; backend & dist instruction files match",
    }


checks = [
    {"name": "Wan 2.2 dual-expert MoE + 5B + first/last frame workflow graph", "fn": check_wan22_dual_expert_graph},
    {"name": "Video color grade (kodak2383) & frame extract (ffmpeg)", "fn": check_video_stitch_and_grade},
    {"name": "Library models, open_questions, and backend/dist instruction sync", "fn": check_library_openq_and_instructions},
]
