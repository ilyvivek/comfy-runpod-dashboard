"""Offline: the AI usage file is read once, then only its new lines. No internet, no pod, own temp folder."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import assistant_usage as au  # noqa: E402

fails = total = 0


def check(name, ok):
    global fails, total
    total += 1
    fails += not ok
    print(("PASS " if ok else "FAIL ") + name)


with tempfile.TemporaryDirectory() as tmp:
    f = Path(tmp) / "ledger.jsonl"
    au.ledger_path = lambda: f
    ids = lambda: [r.get("request_id") for r in au._read_rows()]  # noqa: E731
    check("missing file gives no rows", ids() == [])
    au.record_usage({"request_id": "a", "note": "é—"})
    au.record_usage({"request_id": "b"})
    check("first read", ids() == ["a", "b"])
    parsed, real = [], json.loads
    au.json.loads = lambda s, *a, **k: (parsed.append(1), real(s, *a, **k))[1]
    check("nothing new: same rows, nothing read again", ids() == ["a", "b"] and not parsed)
    au.record_usage({"request_id": "c"})
    check("one new line: only that line is read", ids() == ["a", "b", "c"] and len(parsed) == 1)
    with f.open("ab") as fh:
        fh.write(b'{"request_id": "d"')
    check("half-written line waits", ids() == ["a", "b", "c"])
    with f.open("ab") as fh:
        fh.write(b'}\nnot json\n\n{"request_id": "e"}\r\n')
    check("finished line, broken line and blank line", ids() == ["a", "b", "c", "d", "e"])
    au._read_rows().clear()
    check("a caller's list is its own", len(ids()) == 5)
    f.write_bytes(b'{"request_id": "x"}\n')
    check("shorter replaced file is read afresh", ids() == ["x"])
    f.write_bytes(b'{"request_id": "y"}\n{"request_id": "z"}\n')
    check("longer replaced file is read afresh", ids() == ["y", "z"])
    au.json.loads = real
print(f"{total - fails}/{total} checks passed")
sys.exit(1 if fails else 0)
