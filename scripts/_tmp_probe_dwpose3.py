"""TEMP probe (read-only): DWPose_Preprocessor INPUT_TYPES."""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)
r = client.get("https://raw.githubusercontent.com/Fannovel16/comfyui_controlnet_aux/main/node_wrappers/dwpose.py")
t = r.text
i = t.find("class DWPose_Preprocessor")
j = t.find("INPUT_TYPES", i)
print(t[j:j + 1500])
client.close()
sys.exit(0)