"""TEMP probe (read-only): the toolkit/models/registry.py — the arch registry.
Deleted after.
"""
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)
r = client.get("https://raw.githubusercontent.com/ostris/ai-toolkit/main/toolkit/models/registry.py")
print(f"HTTP {r.status_code} ({len(r.text)} chars)")
if r.status_code == 200:
    t = r.text
    print("--- krea lines ---")
    for line in t.splitlines():
        if "krea" in line.lower():
            print(f"   {line.strip()[:220]}")
    print("--- qwen lines ---")
    for line in t.splitlines():
        if "qwen" in line.lower():
            print(f"   {line.strip()[:220]}")
    print("--- first 80 lines ---")
    print("\n".join(t.splitlines()[:80]))
client.close()
sys.exit(0)