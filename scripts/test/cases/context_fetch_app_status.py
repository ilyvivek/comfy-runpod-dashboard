"""CASES: context_fetch_app_status

Request type: APP STATUS (FREE — no pod). The request-type map requires
`pod_state` + `queue_state`. This case asserts the AI FETCHED both before
answering — i.e. it did not answer from memory.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_app_status
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.fetch_case import make_case  # noqa: E402

PROMPT = (
    "What is the current app status? Is a pod running right now, and what is in the "
    "generation queue?"
)

_case = make_case(
    "context_fetch_app_status",
    PROMPT,
    ["pod_state", "queue_state"],
    require_any=False,
    forbid_plan=True,    # a status question must never generate
    require_reply=True,
)

name = _case["name"]
setup = _case["setup"]
teardown = _case["teardown"]
checks = _case["checks"]
