"""CASES: batch1218_d_gallery_offline

OFFLINE (no app, no pod, no network, free). Gallery backend rules, using real data read-only:
  1 experiment images match by DATE + NAME (the real 174636_ComfyRunPod_00003_.png collision)
  2 the collections store round-trips (create / rename / add / remove / delete) in a temp folder
  3 the viewer "More" menu order follows the [UI] click counts (and falls back sensibly)
  4 the experiment grid built from the real "breast_wording_test" records has no wrong empty cells
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1218_d_gallery_offline"
needs_app = False
REAL_DIST = Path(r"F:\Stash\comfy-runpod-dashboard\dist")


def _groups() -> list[dict]:
    for base in (REAL_DIST, ROOT / "dist", ROOT):
        p = base / "experiment_history.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8")).get("groups", [])
    return []


async def setup(harness: dict) -> None:
    sys.path.insert(0, str(ROOT))


async def teardown(harness: dict) -> None:
    pass


async def _check_date_name_matching(harness: dict) -> dict:
    from backend.ah_gallery_api import experiment_index, output_key
    groups = _groups()
    if not groups:
        return {"ok": False, "evidence": "no experiment_history.json found to test against"}
    idx = experiment_index(groups)
    fname = "174636_ComfyRunPod_00003_.png"
    old_key = output_key("2026-11-28", fname)
    new_key = output_key("2026-12-17", fname)
    same_name_dates = sorted({k.split("|")[0] for k in idx if k.endswith("|" + fname)})
    ok = old_key in idx and new_key not in idx
    blog("d", f"dates holding {fname} in the experiment index: {same_name_dates}")
    return {"ok": ok, "evidence": f"index has {len(idx)} dated images; {old_key} in index={old_key in idx}; "
                                  f"{new_key} (Tripod Sunday) in index={new_key in idx}; dates={same_name_dates}"}


async def _check_collections_roundtrip(harness: dict) -> dict:
    from backend.ah_gallery_api import CollectionStore
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "gallery_collections.json"
        st = CollectionStore(p)
        if st.list() != []:
            return {"ok": False, "evidence": "a missing file should list as no collections"}
        c = st.create("Favourites to print")
        k1, k2 = "2026-12-17|a.png", "2026-11-28|a.png"   # same name, different days stay separate
        st.change_items(c["id"], [k1, k2, k1], [])
        items = st.list()[0]["items"]
        st.change_items(c["id"], [], [k2])
        after_remove = list(st.list()[0]["items"])
        st.rename(c["id"], "Prints")
        renamed = st.list()[0]["name"]
        again = CollectionStore(p).list()                        # fresh object: proves it was saved to disk
        st.forget_images([k1])
        forgotten = list(st.list()[0]["items"])
        st.delete(c["id"])
        left = st.list()
        stray = [f.name for f in Path(td).iterdir() if f.name != p.name]
        ok = (sorted(items) == sorted([k1, k2]) and after_remove == [k1] and renamed == "Prints"
              and len(again) == 1 and forgotten == [] and left == [] and not stray)
        return {"ok": ok, "evidence": f"after add {items}; after remove {after_remove}; renamed '{renamed}'; reloaded {len(again)}; "
                                      f"after forget {forgotten}; after delete {left}; stray temp files {stray}"}


async def _check_more_ordering(harness: dict) -> dict:
    from backend.ah_gallery_api import viewer_usage_from_lines, rank_viewer_items, DEFAULT_MORE_ORDER
    lines = (['2026-12-01 [UI] Clicked "Animate" in viewer'] * 5 + ['x [UI] Clicked "Show in folder"'] * 9
             + ['x [UI] Clicked "Copy prompt"'] * 2 + ['x Clicked "Animate" without the tag'] * 50)
    counts = viewer_usage_from_lines(lines)
    order = rank_viewer_items(counts)
    fallback = rank_viewer_items({})
    ok = counts.get("show_folder") == 9 and counts.get("animate") == 5 and counts.get("copy_prompt") == 2 \
        and order[:3] == ["show_folder", "animate", "copy_prompt"] and fallback == DEFAULT_MORE_ORDER \
        and sorted(order) == sorted(DEFAULT_MORE_ORDER)
    return {"ok": ok, "evidence": f"counts={counts}; first three={order[:3]}; fallback equals default={fallback == DEFAULT_MORE_ORDER}; nothing lost={sorted(order) == sorted(DEFAULT_MORE_ORDER)}"}


async def _check_experiment_grid(harness: dict) -> dict:
    from backend.ah_gallery_api import build_grid
    g = next((x for x in _groups() if x.get("group_id") == "breast_wording_test"), None)
    if not g:
        return {"ok": False, "evidence": "group breast_wording_test not found in experiment_history.json"}
    grid = build_grid(g)
    cells = [c for r in grid["rows"] for c in r["cells"] if c]
    labels = [r["label"] for r in grid["rows"]]
    shown = grid["total"]
    ok = (len(grid["seeds"]) >= 2 and len(grid["rows"]) >= 3 and grid["missing_cells"] == 0
          and len(cells) == shown and labels[0] and not all(l == labels[0] for l in labels)
          and sum(1 for r in grid["rows"] if r["role"] == "baseline") >= 1)
    return {"ok": ok, "evidence": f"seeds={grid['seeds']}; rows={labels}; images in grid={len(cells)} of {shown}; empty cells={grid['missing_cells']}; run={grid['run']}"}


checks = [
    {"name": "experiments match by date + name (Tripod Sunday collision)", "fn": _check_date_name_matching},
    {"name": "collections store round trip in a temp folder", "fn": _check_collections_roundtrip},
    {"name": "viewer More order follows usage counts", "fn": _check_more_ordering},
    {"name": "experiment grid groups rows by value and columns by seed", "fn": _check_experiment_grid},
]
