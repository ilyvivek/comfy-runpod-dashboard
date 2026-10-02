"""TEMP probe (read-only): the example workflow's node INPUT NAMES for the
Krea-2 control nodes (needed to build API-format nodes). Deleted after.
"""
import json
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)
r = client.get("https://huggingface.co/thedeoxen/Krea-2-pose-controlnet/resolve/main/krea2_controlnet_pose.json")
wf = r.json()
for n in wf.get("nodes", []):
    if n.get("type") in ("Krea2OstrisEditModelPatch", "TextEncodeKrea2OstrisEdit",
                         "FluxKontextMultiReferenceLatentMethod", "FluxKontextImageScale",
                         "GetImageSize", "DWPreprocessor", "LoraLoaderModelOnly",
                         "UNETLoader", "CLIPLoader", "VAELoader", "LoadImage", "KSampler",
                         "EmptyLatentImage", "VAEDecode", "SaveImage", "PreviewImage"):
        ins = [(i.get("name"), i.get("type"), i.get("link")) for i in (n.get("inputs") or [])]
        print(f"{n.get('id')}: {n.get('type')} inputs={ins} widgets={json.dumps(n.get('widgets_values'))[:120]}")
client.close()
sys.exit(0)