"""TEMP probe (read-only): the exact Qwen-Image LoRA config (the closest
verified template for Krea-2) + whether the toolkit's model registry names
krea2. Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)

print("=== train_lora_qwen_image_24gb.yaml ===")
r = client.get("https://raw.githubusercontent.com/ostris/ai-toolkit/main/config/examples/train_lora_qwen_image_24gb.yaml")
print(f"HTTP {r.status_code} ({len(r.text)} chars)")
if r.status_code == 200:
    print(r.text)

print("\n=== krea2 in the toolkit model registry ===")
r = client.get("https://api.github.com/search/code?q=krea+repo:ostris/ai-toolkit+in:file+extension:py")
print(f"[code search] HTTP {r.status_code}")
if r.status_code == 200:
    for it in (r.json().get("items") or [])[:10]:
        print(f"   - {it.get('path')}")

client.close()
print("\nPROBE 2 DONE")
sys.exit(0)