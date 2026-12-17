"""Tally how the app is used, from the [UI] / [UI-Pane] lines in dashboard.log.

Run:  .\\venv\\Scripts\\python.exe scripts\\ui_usage_report.py [folder-with-logs]
Reads dashboard.log plus every rotated dashboard.log.YYYY-MM-DD in dist\\ (or the
folder you give) and prints a ranked, plain-English table of what was clicked or
pressed most. Numbers and file names are removed so the same action groups together.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist"
files = sorted(folder.glob("dashboard.log*"))
if not files:
    print(f"No dashboard.log files found in {folder}")
    sys.exit(0)

LINE = re.compile(r"\[(UI|UI-Pane)\] (.*)$")
FILE_RE = re.compile(r"\b[\w\-. ]+\.(png|jpe?g|webp|mp4|webm|gif)\b", re.I)
NUM_RE = re.compile(r"\d+(\.\d+)?")
counts = {"UI": Counter(), "UI-Pane": Counter()}
total = Counter()
for f in files:
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"Could not read {f}: {exc}")
        continue
    for line in text.splitlines():
        m = LINE.search(line)
        if not m:
            continue
        tag, msg = m.group(1), m.group(2)
        msg = FILE_RE.sub("<file>", msg)
        msg = re.sub(r"\(\d+ characters\)", "(N characters)", msg)
        msg = NUM_RE.sub("N", msg)
        counts[tag][msg.strip()] += 1
        total[tag] += 1

print(f"Read {len(files)} log file(s) from {folder}: " + ", ".join(p.name for p in files))
for tag, title in (("UI", "THE APP"), ("UI-Pane", "THE ANTIGRAVITY STUDIO PANE")):
    print(f"\n=== {title}: {total[tag]} interaction(s), {len(counts[tag])} different action(s) ===")
    for i, (msg, n) in enumerate(counts[tag].most_common(60), 1):
        print(f"{i:>3}. {n:>6}x  {msg[:150]}")
