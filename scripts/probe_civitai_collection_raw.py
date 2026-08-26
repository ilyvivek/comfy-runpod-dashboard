"""TEMP (deleted after use): find the correct Civitai collection-items endpoint
by checking the API spec / trying documented routes."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / "dist" / ".env")
import httpx
from backend import config

headers = {"Authorization": f"Bearer {config.CIVITAI_API_KEY}"}
with httpx.Client(timeout=30.0, follow_redirects=True) as c:
    cid = 17758205
    # Try the documented collection items route variants.
    for path in (f"/collections/{cid}/items?limit=5",
                 f"/collections/{cid}/items?page=1&limit=5",
                 f"/collections/{cid}/items?limit=5&type=Model",
                 f"/collections/{cid}/items?limit=5&type=Image"):
        r = c.get(f"https://civitai.com/api/v1{path}", headers=headers)
        print(f"=== {path} HTTP {r.status_code} ===")
        if r.status_code == 200:
            try:
                d = r.json()
                print("  keys:", list(d.keys()) if isinstance(d, dict) else type(d))
                items = d.get("items") if isinstance(d, dict) else d
                print("  items len:", len(items) if isinstance(items, list) else "n/a")
                if isinstance(items, list) and items:
                    print("  first item:", json.dumps(items[0], default=str)[:1200])
            except Exception as e:
                print("  not json:", r.text[:200])
        else:
            print("  body:", r.text[:120])