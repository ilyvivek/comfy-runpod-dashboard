"""CASES: context_fetch_model_research

Request type: RESEARCH A MODEL (FREE — no pod). The request-type map requires
`model_get` (for a library model) plus web tools. This case asserts the AI
FETCHED the model's own record (model_get or a models_search that surfaces it)
before describing it — i.e. it did not describe the model from memory.

The named model (krea2_turbo_fp8_scaled.safetensors) is the gold-standard Krea-2
raw UNET present in the library.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_model_research
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.fetch_case import make_case  # noqa: E402

PROMPT = (
    "Tell me about the model krea2_turbo_fp8_scaled.safetensors — what is it for, and "
    "how should I use it?"
)

_case = make_case(
    "context_fetch_model_research",
    PROMPT,
    ["model_get", "models_search"],
    require_any=True,    # model_get is ideal; a targeted models_search also surfaces it
    forbid_plan=True,    # a research question must never generate
    require_reply=True,
)

name = _case["name"]
setup = _case["setup"]
teardown = _case["teardown"]
checks = _case["checks"]
