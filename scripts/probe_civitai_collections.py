"""TEMP diagnostic (deleted after use): list the user's Civitai collections and
the models/LoRAs in each, then check each model's baseModel for diffusers
compatibility. Writes results to a UTF-8 file (Windows console can't print
emoji). Reads the key from the local .env (never pasted in chat).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / "dist" / ".env")

import httpx
from backend import config

OUT = Path(__file__).resolve().parent / "civitai_compat_report.txt"

# diffusers-compatible base models (from_single_file handles these).
DIFFUSERS_OK = {"SD 1.5", "SD 1.4", "SDXL 1.0", "SDXL Turbo", "SD 2.1", "SD 2.0", "SD 1.5 LCM", "SDXL LCM"}
DIFFUSERS_RISK = {"Pony", "Illustrious", "Flux.1 D", "Flux.1 S", "Flux.1 K", "SD 3", "SD 3.5", "Hunyuan", "Other"}


def classify(base: str) -> str:
    if base in DIFFUSERS_OK:
        return "OK"
    if base in DIFFUSERS_RISK:
        return "RISK"
    return "UNKNOWN"


def main() -> int:
    if not config.CIVITAI_API_KEY:
        print("FATAL: no CIVITAI_API_KEY loaded.")
        return 1
    headers = {"Authorization": f"Bearer {config.CIVITAI_API_KEY}"}
    lines: list[str] = []
    with httpx.Client(timeout=30.0, follow_redirects=True) as c:
        r = c.get("https://civitai.com/api/v1/collections", headers=headers)
        lines.append(f"GET /collections -> HTTP {r.status_code}")
        if r.status_code != 200:
            lines.append("Body: " + r.text[:500])
            OUT.write_text("\n".join(lines), encoding="utf-8")
            return 1
        data = r.json()
        items = data.get("items", data if isinstance(data, list) else [])
        lines.append(f"Found {len(items)} collection(s).")
        for col in items:
            cid = col.get("id")
            cname = col.get("name")
            lines.append(f"\n=== Collection {cid}: {cname} ===")
            r2 = c.get(f"https://civitai.com/api/v1/collections/{cid}", headers=headers)
            if r2.status_code != 200:
                lines.append(f"  (fetch failed HTTP {r2.status_code})")
                continue
            col_data = r2.json()
            # The items may be under 'items' or the response may be a list.
            col_items = col_data.get("items", col_data if isinstance(col_data, list) else [])
            lines.append(f"  {len(col_items)} item(s):")
            for it in col_items:
                model = it.get("model") or it
                mid = model.get("id")
                mname = model.get("name")
                mtype = model.get("type")
                bases = model.get("baseModels") or []
                versions = model.get("modelVersions") or []
                vbase = versions[0].get("baseModel") if versions else None
                base = vbase or (bases[0] if bases else "?")
                lines.append(f"    - [{mtype}] {mname} (id={mid}) baseModel={base} -> {classify(base)}")
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())