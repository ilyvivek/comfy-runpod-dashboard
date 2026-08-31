"""Quick verification of the import-refinement backend changes (2026-08-31).

Run: python scripts/verify_import_refinement.py
"""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from backend import recipe_library as rl  # noqa: E402


def test_get_recipe_full_joins_urls():
    data = rl._empty_store()
    data["models"]["test_model.safetensors"] = {
        "filename": "test_model.safetensors",
        "type": "checkpoints",
        "url": "https://example.com/test.safetensors",
        "url_status": "embedded",
        "size_mb": 1234,
    }
    data["workflows"]["wf_test"] = {
        "id": "wf_test",
        "name": "wf",
        "graph": {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "test_model.safetensors"}}},
    }
    data["recipes"]["rc_test"] = {
        "id": "rc_test",
        "name": "Test",
        "workflow_id": "wf_test",
        "models": [{"filename": "test_model.safetensors", "type": "checkpoints"}],
        "settings": {"steps": 30, "cfg": 7.0},
        "prompt": "hi",
        "negative_prompt": "",
        "source_image": "123_test.png",
    }
    tmp = pathlib.Path(tempfile.mkdtemp()) / "recipe_library.json"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    rl._library_path = lambda: tmp

    full = rl.get_recipe_full("rc_test")
    assert full is not None, "recipe not found"
    m = full["models"][0]
    assert m["url"] == "https://example.com/test.safetensors", f"URL not joined: {m}"
    assert m["size_mb"] == 1234, f"size not joined: {m}"
    assert full["workflow_graph"] == data["workflows"]["wf_test"]["graph"]
    print("PASS: get_recipe_full joins model URLs + sizes from the shared collection")


def test_remove_endpoint_logic():
    # The endpoint lives in main.py; simulate its dict-pop logic here.
    drafts = {
        "https://civitai.red/images/123": {"name": "a"},
        "https://civitai.red/images/456": {"name": "b"},
    }
    url = "https://civitai.red/images/123"
    norm = url.rstrip("/")
    removed = False
    if norm in drafts:
        del drafts[norm]
        removed = True
    else:
        for stored_url in list(drafts.keys()):
            if stored_url.rstrip("/").endswith(norm) or norm.endswith(stored_url.rstrip("/")):
                del drafts[stored_url]
                removed = True
                break
    assert removed, "draft not removed"
    assert "https://civitai.red/images/123" not in drafts, "draft still present"
    assert len(drafts) == 1, "other drafts should remain"
    print("PASS: consumed draft is removed; other drafts remain")


def test_personal_notes_roundtrip():
    """Personal notes survive confirm_import -> get_recipe_full -> update_recipe."""
    import tempfile
    import pathlib

    data = rl._empty_store()
    tmp = pathlib.Path(tempfile.mkdtemp()) / "recipe_library.json"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    rl._library_path = lambda: tmp

    draft = {
        "name": "Test Recipe",
        "models": [{"filename": "m.safetensors", "type": "checkpoints", "url": "https://x/m.safetensors"}],
        "workflow": {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "m.safetensors"}}},
        "settings": {"prompt": "hi", "negative_prompt": ""},
        "personal_notes": "Great pose, weak realism.",
    }
    res = rl.confirm_import(draft)
    assert res.get("ok"), res
    rid = res["recipe_id"]

    full = rl.get_recipe_full(rid)
    assert full["personal_notes"] == "Great pose, weak realism.", full.get("personal_notes")

    upd = rl.update_recipe(rid, personal_notes="Now the realism is better too.")
    assert upd.get("ok"), upd
    full2 = rl.get_recipe_full(rid)
    assert full2["personal_notes"] == "Now the realism is better too.", full2.get("personal_notes")

    # catalog_for_assistant exposes it
    cat = rl.catalog_for_assistant()
    assert cat["recipes"][0]["personal_notes"] == "Now the realism is better too."
    print("PASS: personal_notes round-trips through confirm/get/update/catalog")


def test_image_only_import():
    """A metadata-less image builds an image-only draft and saves as a reference
    recipe (user mandate 2026-08-31: expanded format support)."""
    import tempfile
    import pathlib

    data = rl._empty_store()
    tmp = pathlib.Path(tempfile.mkdtemp()) / "recipe_library.json"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    rl._library_path = lambda: tmp

    # import_image_only builds a minimal draft.
    draft = rl.import_image_only("my_reference.jpg")
    assert draft.get("ok"), draft
    d = draft["draft"]
    assert d["models"] == [], d
    assert d["workflow"] == {}, d
    assert d["name"] == "my_reference", d
    assert draft["problems"], "should carry a no-metadata note"

    # Saving it requires a source_image (the caller stores it).
    d["source_image"] = "123_my_reference.jpg"
    res = rl.confirm_import(d)
    assert res.get("ok"), res
    rid = res["recipe_id"]

    full = rl.get_recipe_full(rid)
    assert full["models"] == [], full
    assert full["workflow_id"] == "", full
    assert full["source_image"] == "123_my_reference.jpg", full
    print("PASS: image-only import builds a reference recipe (no models/workflow, image stored)")


if __name__ == "__main__":
    test_get_recipe_full_joins_urls()
    test_remove_endpoint_logic()
    test_personal_notes_roundtrip()
    test_image_only_import()
    print("ALL BACKEND CHECKS PASSED")