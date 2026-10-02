"""TEMP probe (read-only): the EXACT ai-toolkit LoRA config shape for Krea-2.
Fetches the repo's example configs + README training section. Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)

print("=== repo root listing ===")
r = client.get("https://api.github.com/repos/ostris/ai-toolkit/contents/")
if r.status_code == 200:
    for it in r.json():
        print(f"   - {it.get('name')} ({it.get('type')})")

print("\n=== look for example configs ===")
for path in ("config", "config/examples", "examples"):
    r = client.get(f"https://api.github.com/repos/ostris/ai-toolkit/contents/{path}")
    print(f"[{path}] HTTP {r.status_code}")
    if r.status_code == 200:
        for it in r.json()[:40]:
            print(f"   - {it.get('name')}")

print("\n=== README training section ===")
r = client.get("https://raw.githubusercontent.com/ostris/ai-toolkit/main/README.md")
if r.status_code == 200:
    t = r.text
    i = t.find("## Requirements")
    j = t.find("Training")
    for kw in ("python run.py", "config_example", "yaml", "UI"):
        k = t.find(kw)
        if k >= 0:
            print(f"   [{kw}] ...{t[max(0, k - 150):k + 250]}...".replace("\n", " | "))

client.close()
print("\nPROBE DONE")
sys.exit(0)