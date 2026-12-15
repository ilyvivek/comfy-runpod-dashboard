"""Stage the default stack's CivitAI models in the user's R2 for the serverless image build.

User decision 2026-12-15 (option B): RunPod's GitHub builder has no secrets, and every
CivitAI file of the default stack answers 401 without a key. So a Modal CPU container
(never this PC) downloads each file WITH the CivitAI key and streams it into a PRIVATE
R2 object under crd-build/. This script then writes serverless/models.txt with
short-lived presigned GET links (default 8 h) so the image build can fetch them.

  stage:   .\\venv\\Scripts\\python.exe scripts\\providers\\stage_models_r2.py stage
  cleanup: .\\venv\\Scripts\\python.exe scripts\\providers\\stage_models_r2.py cleanup

Secrets travel only inside an ephemeral modal.Secret; nothing secret is printed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import modal  # noqa: E402

# PC-side only: in the Modal container this file sits at /root/<name>.py (no parents[2]).
ROOT = Path(__file__).resolve().parents[2] if modal.is_local() else Path("/")
if modal.is_local():
    sys.path.insert(0, str(ROOT))

if modal.is_local():  # the Modal container has no backend/ package - config is PC-side only
    from backend.config import (  # noqa: E402
        CIVITAI_API_KEY, R2_ACCESS_KEY_ID, R2_ACCOUNT_ID, R2_BUCKET, R2_SECRET_ACCESS_KEY,
    )

PREFIX = "crd-build/"
EXPIRES_S = 8 * 3600
# (ComfyUI models subfolder, filename, CivitAI url) - copied from dist/recipe_library.json.
CIVITAI_FILES = [
    ("diffusion_models", "krea2_turbo_fp8_scaled.safetensors", "https://civitai.com/api/download/models/3072332"),
    ("loras", "Krea2-realism-V2.safetensors", "https://civitai.com/api/download/models/3090634"),
    ("loras", "snofs_krea_v1_4.safetensors", "https://civitai.com/api/download/models/3290120"),
    ("loras", "Pierced_nipples_-_Krea2_epoch_15.safetensors", "https://civitai.com/api/download/models/3182058"),
    ("loras", "saggy-krea-turbo.safetensors", "https://civitai.com/api/download/models/3067822"),
    ("loras", "areola_size_krea2_loraholic.safetensors", "https://civitai.com/api/download/models/3120387"),
    ("loras", "breast_size_v2_krea2_loraholic.safetensors", "https://civitai.com/api/download/models/3131773"),
    ("loras", "ThickThighsSaveLivesKrea.safetensors", "https://civitai.com/api/download/models/3139356"),
]
TOKEN_FREE = [
    ("text_encoders", "qwen3vl_4b_fp8_scaled.safetensors", "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_fp8_scaled.safetensors"),
    ("vae", "qwen_image_vae.safetensors", "https://huggingface.co/Kutches/Anim4/resolve/main/qwen_image_vae.safetensors"),
]

app = modal.App("crd-stage-models")
image = modal.Image.debian_slim(python_version="3.12").pip_install("requests", "boto3")


def _r2(env):
    import boto3
    from botocore.config import Config
    # Newer botocore adds CRC checksums R2 rejects on streamed multipart uploads.
    cfg = Config(request_checksum_calculation="when_required", response_checksum_validation="when_required")
    return boto3.client(
        "s3", endpoint_url=f"https://{env['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=env["R2_ACCESS_KEY_ID"], aws_secret_access_key=env["R2_SECRET_ACCESS_KEY"],
        region_name="auto", config=cfg,
    )


@app.function(image=image, cpu=2.0, memory=2048, timeout=3600)
def copy_one(item: tuple[str, str, str]) -> dict:
    import traceback
    try:
        return _copy_one(item)
    except Exception as exc:  # report the real cause (RemoteError hides it)
        return {"name": item[1], "ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1200:]}


def _copy_one(item: tuple[str, str, str]) -> dict:
    import os
    import requests
    from boto3.s3.transfer import TransferConfig
    sub, name, url = item
    t0 = time.time()
    env = os.environ
    with requests.get(url, headers={"Authorization": f"Bearer {env['CIVITAI_API_KEY']}"},
                      stream=True, allow_redirects=True, timeout=60) as r:
        if r.status_code != 200:
            return {"name": name, "ok": False, "error": f"CivitAI answered HTTP {r.status_code}"}
        r.raw.decode_content = True
        cfg = TransferConfig(multipart_chunksize=64 * 1024 * 1024, max_concurrency=8)
        _r2(env).upload_fileobj(r.raw, env["R2_BUCKET"], PREFIX + name, Config=cfg)
    head = _r2(env).head_object(Bucket=env["R2_BUCKET"], Key=PREFIX + name)
    return {"name": name, "ok": True, "mb": round(head["ContentLength"] / 1048576, 1), "s": round(time.time() - t0, 1)}


def _local_r2():
    import boto3
    return boto3.client(
        "s3", endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID, aws_secret_access_key=R2_SECRET_ACCESS_KEY, region_name="auto",
    )


def stage() -> None:
    secret = modal.Secret.from_dict({
        "CIVITAI_API_KEY": CIVITAI_API_KEY, "R2_ACCOUNT_ID": R2_ACCOUNT_ID, "R2_BUCKET": R2_BUCKET,
        "R2_ACCESS_KEY_ID": R2_ACCESS_KEY_ID, "R2_SECRET_ACCESS_KEY": R2_SECRET_ACCESS_KEY,
    })
    t0 = time.time()
    with app.run():
        results = list(copy_one.with_options(secrets=[secret]).map(CIVITAI_FILES, return_exceptions=True))
    for r in results:
        print("[Stage]", r if isinstance(r, dict) else f"FAILED: {r!r}"[:300])
    if not all(isinstance(r, dict) and r.get("ok") for r in results):
        print("[Stage] Not every file was copied - models.txt NOT rewritten.")
        sys.exit(1)
    s3 = _local_r2()
    lines = [
        "# Models baked into the serverless image. Format: <ComfyUI models subfolder> <filename> <url>",
        "# Token-free files come straight from their public source. The CivitAI files were copied by",
        f"# scripts/providers/stage_models_r2.py into a PRIVATE R2 object; their links are presigned and",
        f"# EXPIRE {EXPIRES_S // 3600} h after {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} - re-run the script before a rebuild.",
    ]
    lines += [f"{s} {n} {u}" for s, n, u in TOKEN_FREE]
    for sub, name, _ in CIVITAI_FILES:
        url = s3.generate_presigned_url("get_object", Params={"Bucket": R2_BUCKET, "Key": PREFIX + name}, ExpiresIn=EXPIRES_S)
        lines.append(f"{sub} {name} {url}")
    (ROOT / "serverless" / "models.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"[Stage] All {len(CIVITAI_FILES)} files staged in {time.time() - t0:.0f} s; serverless/models.txt rewritten with {EXPIRES_S // 3600} h links.")


def cleanup() -> None:
    s3 = _local_r2()
    for _, name, _ in CIVITAI_FILES:
        s3.delete_object(Bucket=R2_BUCKET, Key=PREFIX + name)
        print(f"[Stage] Deleted R2 object {PREFIX}{name}")


if __name__ == "__main__":
    {"stage": stage, "cleanup": cleanup}[(sys.argv[1:] or ["stage"])[0]]()
