"""TEMP probe (read-only): find the Krea-2 arch name in the ai-toolkit model
registry (toolkit/models dir) + the README's Krea lines context. Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)

print("=== toolkit/models listing ===")
r = client.get("https://api.github.com/repos/ostris/ai-toolkit/contents/toolkit/models")
print(f"HTTP {r.status_code}")
if r.status_code == 200:
    for it in r.json():
        n = it.get("name", "")
        if any(k in n.lower() for k in ("krea", "qwen", "flux", "__init__", "lora", "sdxl")):
            print(f"   - {n}")

print("\n=== README Krea lines with context ===")
r = client.get("https://raw.githubusercontent.com/ostris/ai-toolkit/main/README.md")
if r.status_code == 200:
    for line in r.text.splitlines():
        if "Krea" in line:
            print(f"   {line.strip()[:220]}")

client.close()
print("\nPROBE 3 DONE")
sys.exit(0)