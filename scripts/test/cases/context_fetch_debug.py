"""CASES: context_fetch_debug

Request type: DEBUG A FAILURE (FREE — no pod). The request-type map requires
`pod_state` + `logs_tail` (and `model_get` when the failure is model-related).
This case asserts the AI FETCHED the live pod state and the recent log tail
before diagnosing — i.e. it did not answer from memory.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_debug
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.fetch_case import make_case  # noqa: E402

PROMPT = (
    "My last image generation failed. Check the logs and the pod state, then tell me "
    "what went wrong and why."
)

_case = make_case(
    "context_fetch_debug",
    PROMPT,
    ["pod_state", "logs_tail"],
    require_any=False,
    forbid_plan=False,   # a fix plan is plausible for a debug request
    require_reply=True,
)

name = _case["name"]
setup = _case["setup"]
teardown = _case["teardown"]
checks = _case["checks"]
