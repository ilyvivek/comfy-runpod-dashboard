"""CASES: batch1213_a_gallery_offline

OFFLINE (no app use, no pod, no network, free). Tests the 2026-12-13 gallery speed-up
at the code level: the seek-based PNG text reader and the in-memory metadata cache.
Reads dist/outputs PNGs READ-ONLY; every write happens in a temp folder.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1213_a_gallery_offline
"""
from __future__ import annotations

import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1213_a_gallery_offline"
needs_app = False  # pure-Python case: never touches the running app
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(ctype: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF)


def _synthetic_png(path: Path, text_after_idat: bool = True) -> dict:
    """A tiny valid PNG with a tEXt chunk BEFORE the image data and a tEXt + a compressed iTXt AFTER it."""
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    expect = {"prompt": '{}', "early": "before-idat", "late": "after-idat"}
    itxt_body = b"big\x00" + bytes([1, 0]) + b"\x00" + b"\x00" + zlib.compress(("long " * 400).encode())
    expect["big"] = "long " * 400
    data = PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"tEXt", b"early\x00before-idat")
    data += _chunk(b"tEXt", b"prompt\x00" + expect["prompt"].encode("latin-1"))
    data += _chunk(b"IDAT", idat)
    if text_after_idat:
        data += _chunk(b"tEXt", b"late\x00after-idat") + _chunk(b"iTXt", itxt_body)
    data += _chunk(b"IEND", b"")
    path.write_bytes(data)
    return expect


def _full_read_reference(path: Path) -> dict:
    """The OLD behaviour: read the whole file, walk the chunks (independent reference)."""
    data = path.read_bytes()
    out: dict = {}
    if data[:8] != PNG_SIG:
        return out
    pos = 8
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if ctype == b"tEXt":
            k, _, v = body.partition(b"\x00")
            out[k.decode("latin-1")] = v.decode("latin-1")
        elif ctype == b"iTXt":
            k, _, rest = body.partition(b"\x00")
            comp = rest[0] == 1
            payload = rest[2:].split(b"\x00", 2)[-1]
            if comp:
                payload = zlib.decompress(payload)
            out[k.decode("latin-1")] = payload.decode("utf-8", "replace")
        pos += 12 + length
        if ctype == b"IEND":
            break
    return out


async def _check_reader_synthetic(harness: dict) -> dict:
    from backend.image_metadata import _read_png_text_chunks
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "synthetic.png"
        expect = _synthetic_png(p)
        got = _read_png_text_chunks(p)
        if got != expect:
            return {"ok": False, "evidence": f"seek reader returned {sorted(got)} / values differ from expected {sorted(expect)}"}
        return {"ok": True, "evidence": f"found all {len(got)} text chunks incl. the ones AFTER the image data and the compressed iTXt"}


async def _check_reader_truncated(harness: dict) -> dict:
    from backend.image_metadata import _read_png_text_chunks
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.png"
        _synthetic_png(p)
        full = p.read_bytes()
        results = []
        for cut in (5, 20, 60, len(full) - 30, len(full) - 3):
            q = Path(td) / f"cut{cut}.png"
            q.write_bytes(full[:cut])
            try:
                res = _read_png_text_chunks(q)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "evidence": f"truncated file (cut at {cut} of {len(full)} bytes) CRASHED the reader: {exc!r}"}
            results.append((cut, len(res)))
        (Path(td) / "empty.png").write_bytes(b"")
        (Path(td) / "junk.png").write_bytes(b"not a png at all")
        for nm in ("empty.png", "junk.png"):
            try:
                if _read_png_text_chunks(Path(td) / nm) != {}:
                    return {"ok": False, "evidence": f"{nm} should give an empty result"}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "evidence": f"{nm} crashed the reader: {exc!r}"}
        return {"ok": True, "evidence": f"no crash on truncated/empty/junk files; chunks found per cut: {results}"}


async def _check_reader_real_pngs(harness: dict) -> dict:
    from backend.image_metadata import _read_png_text_chunks
    out_dir = ROOT / "dist" / "outputs"
    pngs = sorted(out_dir.rglob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:60] if out_dir.is_dir() else []
    if not pngs:
        return {"ok": True, "evidence": "INCONCLUSIVE: no PNGs in dist/outputs to compare (synthetic check covers the logic)"}
    bad = []
    t_new = t_old = 0.0
    for p in pngs:
        t0 = time.perf_counter(); a = _read_png_text_chunks(p); t_new += time.perf_counter() - t0
        t0 = time.perf_counter(); b = _full_read_reference(p); t_old += time.perf_counter() - t0
        if a != b:
            bad.append(p.name)
    if bad:
        return {"ok": False, "evidence": f"seek reader differs from the full-read reference on {len(bad)} of {len(pngs)} real PNGs: {bad[:5]}"}
    return {"ok": True, "evidence": f"identical results on {len(pngs)} real PNGs"}


async def _check_cache(harness: dict) -> dict:
    import backend.image_metadata as im
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "c.png"
        _synthetic_png(p)
        im.take_cache_counts()
        r1 = im.cached_png_info(p)
        h1, _sh1, m1 = im.take_cache_counts()
        r2 = im.cached_png_info(p)
        h2, _sh2, m2 = im.take_cache_counts()
        if (h1, m1) != (0, 1):
            return {"ok": False, "evidence": f"first read should be 0 hits / 1 miss, got {h1}/{m1}"}
        if (h2, m2) != (0 + 1, 0):
            return {"ok": False, "evidence": f"second read should be 1 hit / 0 misses (from memory), got {h2}/{m2}"}
        if r1 is not r2:
            return {"ok": False, "evidence": "second read did not return the cached object"}
        # change the file (new size AND mtime) -> must re-read
        time.sleep(0.02)
        _synthetic_png(p, text_after_idat=False)
        r3 = im.cached_png_info(p)
        h3, _sh3, m3 = im.take_cache_counts()
        if (h3, m3) != (0, 1):
            return {"ok": False, "evidence": f"after the file changed it should re-read (0 hits / 1 miss), got {h3}/{m3}"}
        # forget -> miss again
        im.forget_cached(p)
        im.cached_png_info(p)
        h4, _sh4, m4 = im.take_cache_counts()
        if (h4, m4) != (0, 1):
            return {"ok": False, "evidence": f"after forget_cached it should re-read, got {h4}/{m4}"}
        # warm_cache -> next read is a hit
        p2 = Path(td) / "w.png"
        _synthetic_png(p2)
        im.warm_cache(p2)
        im.take_cache_counts()
        im.cached_png_info(p2)
        h5, _sh5, m5 = im.take_cache_counts()
        if (h5, m5) != (1, 0):
            return {"ok": False, "evidence": f"a warmed file should be a hit, got {h5}/{m5}"}
        return {"ok": True, "evidence": "miss then hit; re-read after the file changed; re-read after forget; hit after warm_cache"}


async def _check_cache_threadsafe(harness: dict) -> dict:
    import threading
    import backend.image_metadata as im
    with tempfile.TemporaryDirectory() as td:
        files = []
        for i in range(8):
            p = Path(td) / f"f{i}.png"
            _synthetic_png(p)
            files.append(p)
        errors: list[str] = []

        def work():
            try:
                for _ in range(40):
                    for f in files:
                        im.cached_png_info(f)
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        ts = [threading.Thread(target=work) for _ in range(6)]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        if errors or any(t.is_alive() for t in ts):
            return {"ok": False, "evidence": f"concurrent reads failed: {errors[:2]} alive={[t.is_alive() for t in ts]}"}
        return {"ok": True, "evidence": "6 threads x 320 cached reads, no error"}


checks = [
    {"name": "A: seek-based PNG reader finds text chunks after the image data (tEXt + compressed iTXt)", "fn": _check_reader_synthetic},
    {"name": "A: seek-based reader survives truncated, empty and junk files", "fn": _check_reader_truncated},
    {"name": "A: seek-based reader equals a full-file read on real outputs (read-only)", "fn": _check_reader_real_pngs},
    {"name": "A: metadata cache hits from memory, re-reads on change/forget, warm_cache works", "fn": _check_cache},
    {"name": "A: metadata cache is thread-safe", "fn": _check_cache_threadsafe},
]
