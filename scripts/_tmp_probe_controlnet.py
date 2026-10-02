"""TEMP probe (read-only): the pose-ControlNet example workflow's LINKS (the
exact node wiring) + the control LoRA file URL. Deleted after.
"""
import json
import sys

import httpx

client = httpx.Client(
    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    timeout=30.0,
    follow_redirects=True,
)

print("=== control LoRA file HEAD ===")
r = client.head("https://huggingface.co/thedeoxen/Krea-2-pose-controlnet/resolve/main/krea2_turbo_openpose_controlnet.safetensors")
print(f"HTTP {r.status_code} size={r.headers.get('content-length')}")

print("\n=== example workflow links ===")
r = client.get("https://huggingface.co/thedeoxen/Krea-2-pose-controlnet/resolve/main/krea2_controlnet_pose.json")
print(f"HTTP {r.status_code} ({len(r.content)} bytes)")
if r.status_code == 200:
    wf = r.json()
    nodes = {n.get("id"): n for n in wf.get("nodes", [])}
    for link in wf.get("links", []):
        # [link_id, origin_id, origin_slot, target_id, target_slot, type]
        o = nodes.get(link[1], {})
        t = nodes.get(link[3], {})
        print(f"   {o.get('type')}#{link[1]}[{link[2]}] -> {t.get('type')}#{link[3]}[{link[4]}] ({link[5]})")
    print("\n=== node widget values (key nodes) ===")
    for nid in (2, 3, 1, 32, 33, 35, 34, 24, 21, 28, 38, 25, 7, 6, 8, 9):
        n = nodes.get(nid)
        if n:
            print(f"   {nid}: {n.get('type')} widgets={json.dumps(n.get('widgets_values'))[:200]}")

client.close()
sys.exit(0)