"""Print each recipe's personal_notes (2026-08-31)."""
import json
from pathlib import Path

data = json.loads(Path("dist/recipe_library.json").read_text(encoding="utf-8"))
for rid, r in data.get("recipes", {}).items():
    notes = r.get("personal_notes") or ""
    print(f"{rid} | {r.get('name')} | notes={notes[:100]!r}")