"""TEMP probe (read-only): the INPUT_TYPES names for DWPreprocessor
(comfyui_controlnet_aux) and the Krea-2 Ostris Edit nodes. Deleted after.
"""
import re
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)


def show(url: str, cls: str) -> None:
    r = client.get(url)
    print(f"\n=== {url.split('/')[-1]} HTTP {r.status_code} ===")
    if r.status_code != 200:
        return
    t = r.text
    i = t.find(f"class {cls}")
    if i < 0:
        print(f"   class {cls} not found")
        return
    j = t.find("INPUT_TYPES", i)
    print(t[j:j + 900])


# DWPreprocessor in comfyui_controlnet_aux
for path in ("node_wrappers/dwpose.py", "custom_controlnet_aux/dwpose/dwpose.py", "src/custom_controlnet_aux/dwpose/__init__.py"):
    show(f"https://raw.githubusercontent.com/Fannovel16/comfyui_controlnet_aux/main/{path}", "DWPreprocessor")

# Ostris edit nodes — list the repo first
r = client.get("https://api.github.com/repos/ostris/comfyui-krea2-ostris-edit/contents/")
print(f"\n=== ostris repo listing HTTP {r.status_code} ===")
files = []
if r.status_code == 200:
    for it in r.json():
        files.append(it.get("name"))
        print(f"   - {it.get('name')} ({it.get('type')})")
for f in files:
    if f.endswith(".py"):
        show(f"https://raw.githubusercontent.com/ostris/comfyui-krea2-ostris-edit/main/{f}", "Krea2OstrisEditModelPatch")
        show(f"https://raw.githubusercontent.com/ostris/comfyui-krea2-ostris-edit/main/{f}", "TextEncodeKrea2OstrisEdit")
        show(f"https://raw.githubusercontent.com/ostris/comfyui-krea2-ostris-edit/main/{f}", "FluxKontextMultiReferenceLatentMethod")
        show(f"https://raw.githubusercontent.com/ostris/comfyui-krea2-ostris-edit/main/{f}", "FluxKontextImageScale")
        show(f"https://raw.githubusercontent.com/ostris/comfyui-krea2-ostris-edit/main/{f}", "GetImageSize")

client.close()
sys.exit(0)