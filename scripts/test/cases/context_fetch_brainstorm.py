"""CASES: context_fetch_brainstorm

Request type: BRAINSTORM / DISCUSS (FREE — no pod). The request-type map
requires NO fetches. This case asserts the AI answered the brainstorm WITHOUT
starting a generation plan (the user explicitly said "do not generate anything
yet") — i.e. it did not over-eagerly plan a generation.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py context_fetch_brainstorm
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpers.fetch_case import make_case  # noqa: E402

PROMPT = (
    "Let's brainstorm ideas for a moody portrait photo series. Do not generate anything "
    "yet — just ideas."
)

_case = make_case(
    "context_fetch_brainstorm",
    PROMPT,
    [],                  # brainstorm/discuss requires no fetches
    require_any=False,
    forbid_plan=True,    # the user said "do not generate anything yet"
    require_reply=True,
)

name = _case["name"]
setup = _case["setup"]
teardown = _case["teardown"]
checks = _case["checks"]
