"""Analyze the recipe library state to verify delete behavior (2026-08-31).

Checks:
1. Every model referenced by a remaining recipe still exists in the models map.
2. Every model in the models map is referenced by at least one recipe (no orphans).
3. Every workflow referenced by a remaining recipe still exists.
4. Report the recipe/model/workflow counts.
"""
import json
import sys
from pathlib import Path

path = Path("dist/recipe_library.json")
if not path.exists():
    print("NO LIBRARY FILE at dist/recipe_library.json")
    sys.exit(1)

data = json.loads(path.read_text(encoding="utf-8"))
recipes = data.get("recipes", {})
models = data.get("models", {})
workflows = data.get("workflows", {})

print(f"Recipes: {len(recipes)} | Models: {len(models)} | Workflows: {len(workflows)}")

# 1. Every model referenced by a recipe exists in the models map.
missing_refs = []
for rid, r in recipes.items():
    for m in r.get("models", []):
        fname = m.get("filename")
        if fname and fname not in models:
            missing_refs.append((rid, fname))
print(f"1. Model refs missing from models map: {len(missing_refs)}")
for rid, fname in missing_refs[:10]:
    print(f"   - {rid} -> {fname}")

# 2. Every model in the map is referenced by at least one recipe (no orphans).
used = set()
for r in recipes.values():
    for m in r.get("models", []):
        if m.get("filename"):
            used.add(m["filename"])
orphans = [f for f in models if f not in used]
print(f"2. Orphaned models (in map, used by no recipe): {len(orphans)}")
for f in orphans[:10]:
    print(f"   - {f}")

# 3. Every workflow referenced by a recipe exists.
missing_wf = [rid for rid, r in recipes.items() if r.get("workflow_id") and r["workflow_id"] not in workflows]
print(f"3. Recipes with missing workflow: {len(missing_wf)}")

# 4. Orphaned workflows.
used_wf = {r.get("workflow_id") for r in recipes.values() if r.get("workflow_id")}
orphan_wf = [w for w in workflows if w not in used_wf]
print(f"4. Orphaned workflows: {len(orphan_wf)}")

# 5. Personal notes present?
with_notes = [r.get("name") for r in recipes.values() if r.get("personal_notes")]
print(f"5. Recipes with personal_notes: {len(with_notes)}")

print("ANALYSIS COMPLETE")