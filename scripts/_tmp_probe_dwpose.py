"""TEMP probe (read-only): locate DWPreprocessor in comfyui_controlnet_aux and
print its INPUT_TYPES. Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)
r = client.get("https://api.github.com/repos/Fannovel16/comfyui_controlnet_aux/contents/node_wrappers")
print(f"HTTP {r.status_code}")
paths = []
if r.status_code == 200:
    for it in r.json():
        paths.append(it.get("path"))
        if "dw" in it.get("name", "").lower():
            print(f"   MATCH: {it.get('path')}")
for p in paths:
    if "dwpose" in p.lower() or "dw" in p.lower():
        r2 = client.get(f"https://raw.githubusercontent.com/Fannovel16/comfyui_controlnet_aux/main/{p}")
        if r2.status_code == 200:
            t = r2.text
            i = t.find("class DWPreprocessor")
            if i >= 0:
                j = t.find("INPUT_TYPES", i)
                print(f"\n=== {p} INPUT_TYPES ===")
                print(t[j:j + 1400])
client.close()
sys.exit(0)