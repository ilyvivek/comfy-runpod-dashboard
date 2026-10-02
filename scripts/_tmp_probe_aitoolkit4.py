"""TEMP probe (read-only): FULL toolkit/models listing + grep the likely arch
registry file for the exact Krea-2 arch string. Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)

print("=== FULL toolkit/models listing ===")
r = client.get("https://api.github.com/repos/ostris/ai-toolkit/contents/toolkit/models?per_page=100")
print(f"HTTP {r.status_code}")
names = []
if r.status_code == 200:
    for it in r.json():
        names.append(it.get("name", ""))
        print(f"   - {it.get('name')}")

# The arch registry is usually in toolkit/models/__init__.py or get_model.py
for cand in ("__init__.py", "get_model.py", "model_registry.py"):
    r = client.get(f"https://raw.githubusercontent.com/ostris/ai-toolkit/main/toolkit/models/{cand}")
    if r.status_code == 200 and ("krea" in r.text.lower() or "arch" in r.text.lower()):
        t = r.text
        print(f"\n=== {cand} ({len(t)} chars) — krea/qwen lines ===")
        for i, line in enumerate(t.splitlines()):
            low = line.lower()
            if "krea" in low or "qwen" in low:
                print(f"   {line.strip()[:200]}")

client.close()
print("\nPROBE 4 DONE")
sys.exit(0)