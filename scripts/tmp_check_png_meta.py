"""TEMP diagnostic: check which PNG text chunks exist in the latest experiment images."""
import struct, zlib, sys
from pathlib import Path

OUT = Path("dist/outputs/2026-09-20")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

def chunks(path):
    data = path.read_bytes()
    if data[:8] != PNG_SIGNATURE:
        return {"_not_png": True}
    out = {}
    pos = 8
    while pos + 12 <= len(data):
        try:
            length = struct.unpack(">I", data[pos:pos+4])[0]
            ctype = data[pos+4:pos+8]
            body = data[pos+8:pos+8+length]
        except struct.error:
            break
        if ctype == b"tEXt":
            key, _, value = body.partition(b"\x00")
            out[key.decode("latin-1", "replace")] = value.decode("latin-1", "replace")
        elif ctype == b"iTXt":
            key, _, rest = body.partition(b"\x00")
            if len(rest) >= 3:
                compressed = rest[0] == 1
                payload = rest[2:].split(b"\x00", 2)[-1]
                try:
                    if compressed:
                        payload = zlib.decompress(payload)
                    out[key.decode("latin-1", "replace")] = payload.decode("utf-8", "replace")
                except Exception:
                    pass
        pos += 12 + length
        if ctype == b"IEND":
            break
    return out

for f in sorted(OUT.glob("*.png")):
    ch = chunks(f)
    keys = sorted(k for k in ch if not k.startswith("_"))
    sizes = {k: len(str(ch[k])) for k in keys}
    print(f"{f.name}: chunks={keys} sizes={sizes}")
    if "prompt" in ch:
        raw = ch["prompt"]
