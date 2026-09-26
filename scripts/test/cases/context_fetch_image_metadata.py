"""CASES: context_fetch_image_metadata

Request type: ANALYZE IMAGE(S) — metadata variant (FREE — no pod). The
request-type map requires `image_metadata` (for a generated image) and
`taste_profile`. This case asks about the MOST RECENT generated image's models
and settings, so the AI must FETCH the image's embedded metadata (it cannot know
the latest filename from memory) — i.e. it did not answer from memory.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_image_metadata
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.fetch_case import make_case  # noqa: E402

PROMPT = (
    "Look at the most recent generated image and tell me which models and settings it "
    "used."
)

_case = make_case(
    "context_fetch_image_metadata",
    PROMPT,
    ["image_metadata"],  # the essential fetch; images_recent may precede it
    require_any=False,
    forbid_plan=True,    # a metadata question must never generate
    require_reply=True,
)

name = _case["name"]
setup = _case["setup"]
teardown = _case["teardown"]
checks = _case["checks"]
