"""Temporary probe: create the private template with a verified image. Delete after use."""
import httpx
from dotenv import dotenv_values

key = dotenv_values("dist/.env")["RUNPOD_API_KEY"].strip()
headers = {"Authorization": f"Bearer {key}"}

CANDIDATE_IMAGES = [
    "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404",     # seen in the user's RunPod console
    "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu2204",
    "nvidia/cuda:12.4.1-devel-ubuntu22.04",
]

for image in CANDIDATE_IMAGES:
    payload = {
        "name": "Comfy RunPod Ephemeral",
        "imageName": image,
        "category": "NVIDIA",
        "ports": ["8188/http"],
        "containerDiskInGb": 30,
        "volumeInGb": 0,
        "volumeMountPath": "/ComfyUI",
        "env": {},
        "isPublic": False,
    }
    r = httpx.post("https://rest.runpod.io/v1/templates", json=payload, headers=headers, timeout=30)
    print(f"{image} -> {r.status_code} {r.text[:200]}")
    if r.status_code in (200, 201):
        tpl = r.json()
        print("TEMPLATE CREATED:", tpl.get("templateId"), "with image", image)
        break
