"""Fast incremental sync of backend/, frontend/, and workflows/ into dist/_internal/.

Requires one prior full build (scripts\\build_exe.bat) with noarchive=True so
dist\\_internal\\ exists and backend modules are loaded as loose .pyc files.
"""
from __future__ import annotations

import py_compile
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTERNAL = ROOT / "dist" / "_internal"


def _sync_backend() -> int:
    src_dir = ROOT / "backend"
    dst_dir = INTERNAL / "backend"
    if not src_dir.is_dir():
        return 0
    synced = 0
    for py_file in src_dir.rglob("*.py"):
        rel = py_file.relative_to(src_dir)
        pyc_file = dst_dir / rel.with_suffix(".pyc")
        if not pyc_file.exists() or py_file.stat().st_mtime > pyc_file.stat().st_mtime:
            pyc_file.parent.mkdir(parents=True, exist_ok=True)
            py_compile.compile(str(py_file), cfile=str(pyc_file), doraise=True)
            synced += 1
    return synced


def _sync_tree(folder_name: str) -> int:
    src_dir = ROOT / folder_name
    dst_dir = INTERNAL / folder_name
    if not src_dir.is_dir():
        return 0
    synced = 0
    for src_file in src_dir.rglob("*"):
        if not src_file.is_file():
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        if not dst_file.exists() or src_file.stat().st_mtime > dst_file.stat().st_mtime:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            synced += 1
    return synced


def main() -> int:
    t0 = time.perf_counter()
    if not INTERNAL.is_dir():
        print(
            f"ERROR: {INTERNAL} not found. Run scripts\\build_exe.bat once first.",
            file=sys.stderr,
        )
        return 1

    count = 0
    count += _sync_backend()
    count += _sync_tree("frontend")
    count += _sync_tree("workflows")
    elapsed = time.perf_counter() - t0
    print(f"fast_sync: synced {count} file(s) in {elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
