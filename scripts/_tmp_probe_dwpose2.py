"""TEMP probe (read-only): DWPreprocessor INPUT_TYPES from node_wrappers/dwpose.py."""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)
r = client.get("https://raw.githubusercontent.com/Fannovel16/comfyui_controlnet_aux/main/node_wrappers/dwpose.py")
print(f"HTTP {r.status_code} ({len(r.text)} chars)")
t = r.text
i = t.find("DWPreprocessor")
print("--- around DWPreprocessor ---")
print(t[max(0, i - 200):i + 1600])
client.close()
sys.exit(0)