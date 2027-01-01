"""Apply the parallel-sessions instruction text edits to the LIVE copies in dist.

Run at rebuild time only: the running (older) exe cannot read the refusal code.
Safe to run twice. Refuses, writing nothing, when an anchor is not found exactly
once. Files are read and written as UTF-8 and backed up before any change.

  python scripts/apply_parallel_ai_text.py           apply
  python scripts/apply_parallel_ai_text.py --check   only report (exit 1: pending)
  --dir <folder>                                     use another folder than dist
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_PLAN_WRITER_LINE = (
    "SUBAGENT (PLAN WRITER): Check the runtime subagents note attached to the turn to see if Plan Writer "
    "is currently configured (optional). When Plan Writer is listed as available, emit `handoff-plan-writer` "
    "when you want the Plan Writer subagent to write the final technical prompt and `app-plan` JSON."
)
_DECLINE_RULE = (
    "DECLINING (HARD RULE): When you decline the user's request, begin your reply with exactly [[DECLINED]] "
    "before any other text. Never write that code otherwise. Asking a question, reporting an error and "
    "reporting that the hourly spending limit is reached are not declining."
)
_PODS_RULE = (
    "PODS AND CHAT SESSIONS (HARD RULE): Every chat session runs its own pod, queue and plan at the same time "
    "as the others, one running pod per session. There is no maximum number of pods: the only limit is the "
    "RunPod account's hourly spending limit, which covers all running pods together, LoRA training included. "
    "When start_pod, a launch or a generation is refused because that limit would be passed, start nothing and"
    " include no launch step; tell the user in plain words that the hourly spending limit is reached and ask "
    "them to try again later. Never offer to wait in line, and never stop, park or reuse another session's pod"
    " to make room."
)

# (file name, anchor, replacement). The replacement must not occur before applying.
EDITS: list[tuple[str, str, str]] = [
    ("tier0_rules.md", _PLAN_WRITER_LINE, _PLAN_WRITER_LINE + "\n\n" + _DECLINE_RULE + "\n\n" + _PODS_RULE),
]


def plan_edits(folder: Path) -> tuple[dict[Path, tuple[bytes, str]], list[str]]:
    """({file: (original bytes, new text)}, problems). Nothing is written here."""
    changed: dict[Path, tuple[bytes, str]] = {}
    texts: dict[Path, str] = {}
    problems: list[str] = []
    for number, (name, anchor, replacement) in enumerate(EDITS, 1):
        path = folder / name
        if not path.is_file():
            problems.append(f"edit {number}: {path} does not exist")
            continue
        raw = path.read_bytes()
        text = texts.get(path, raw.decode("utf-8"))
        if "\r\n" in text:
            anchor, replacement = anchor.replace("\n", "\r\n"), replacement.replace("\n", "\r\n")
        done = text.count(replacement)
        if done == 1:
            print(f"edit {number} ({name}): already applied")
            continue
        found = text.count(anchor)
        if done or found != 1:
            problems.append(f"edit {number} ({name}): expected the anchor exactly once, found {found} "
                            f"(replacement found {done} time(s))")
            continue
        texts[path] = text.replace(anchor, replacement)
        changed[path] = (raw, texts[path])
        print(f"edit {number} ({name}): pending")
    return changed, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dir", default=str(ROOT / "dist"))
    args = parser.parse_args()
    folder = Path(args.dir)
    changed, problems = plan_edits(folder)
    if problems:
        print("REFUSED - nothing was written:\n  " + "\n  ".join(problems))
        return 2
    if args.check:
        print(f"{len(changed)} file(s) still to change" if changed else "All edits are applied.")
        return 1 if changed else 0
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for path, (raw, text) in changed.items():
        backup = folder / "ai-text-backups" / f"{path.stem}.{stamp}{path.suffix}"
        backup.parent.mkdir(exist_ok=True)
        backup.write_bytes(raw)
        path.write_bytes(text.encode("utf-8"))
        print(f"wrote {path} (backup: {backup})")
    print("All edits are applied.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
