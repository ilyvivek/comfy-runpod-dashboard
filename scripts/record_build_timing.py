"""Record PyInstaller build phase timings to stdout and dist/build_timings.jsonl."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def main() -> None:
    try:
        if len(sys.argv) < 6:
            return
        t0, t1, t2, t3, t4 = (float(x) for x in sys.argv[1:6])
        precheck_s = round(max(0.0, t1 - t0), 2)
        pyinstaller_s = round(max(0.0, t2 - t1), 2)
        flatten_s = round(max(0.0, t3 - t2), 2)
        verify_s = round(max(0.0, t4 - t3), 2)
        total_s = round(max(0.0, t4 - t0), 2)

        mins = int(total_s // 60)
        secs = int(round(total_s % 60))
        if secs == 60:
            mins += 1
            secs = 0
        print(
            f"[TIMING] Rebuild total: {mins}m {secs}s "
            f"(precheck={precheck_s:.1f}s, pyinstaller={pyinstaller_s:.1f}s, "
            f"flatten={flatten_s:.1f}s, verify={verify_s:.1f}s)"
        )

        git_head = ""
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0:
                git_head = res.stdout.strip()
        except Exception:
            pass

        now_utc = datetime.now(timezone.utc)
        now_local = datetime.now().astimezone()
        entry = {
            "timestamp_local": now_local.isoformat(timespec="seconds"),
            "timestamp_utc": now_utc.isoformat(timespec="seconds"),
            "git_head": git_head,
            "total_s": total_s,
            "precheck_s": precheck_s,
            "pyinstaller_s": pyinstaller_s,
            "flatten_s": flatten_s,
            "verify_s": verify_s,
        }
        out_path = Path("dist") / "build_timings.jsonl"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as exc:
        print(f"[WARN] Could not record build timing: {exc}")


if __name__ == "__main__":
    main()
