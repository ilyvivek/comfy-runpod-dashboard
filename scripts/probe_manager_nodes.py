"""Verify the ComfyUI Manager registry's `nodename_pattern` field maps class_types.

AGENTS.md rule 13: verify external identifiers before relying on them. The
registry has NO `nodes` field, but it DOES have `nodename_pattern`. This probe
checks whether `nodename_pattern` can reverse-map a class_type like 'JWFloatDiv'
to a pack + git URL.

Run:  .\\venv\\Scripts\\python.exe scripts\\probe_manager_nodes.py
"""
import json
import re
import sys

import httpx

URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/custom-node-list.json"
TARGET = "JWFloatDiv"


def main() -> int:
    resp = httpx.get(URL, timeout=30.0)
    data = resp.json()
    nodes = data.get("custom_nodes") or []
    print(f"[probe] total entries: {len(nodes)}")

    with_pattern = [n for n in nodes if isinstance(n, dict) and n.get("nodename_pattern")]
    print(f"[probe] entries with nodename_pattern: {len(with_pattern)}")
    if with_pattern:
        print("[probe] sample nodename_pattern values:")
        for n in with_pattern[:5]:
            print("   ", n.get("id") or n.get("title"), "->", json.dumps(n.get("nodename_pattern"))[:200])

    # Try to reverse-map TARGET through nodename_pattern (regex or literal).
    print(f"\n[probe] matching '{TARGET}' against nodename_pattern:")
    found = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        pat = n.get("nodename_pattern")
        if not pat:
            continue
        patterns = pat if isinstance(pat, list) else [pat]
        for p in patterns:
            p = str(p)
            try:
                if re.search(p, TARGET):
                    found.append(n)
                    break
            except re.error:
                # Not a valid regex — try literal substring.
                if p in TARGET:
                    found.append(n)
                    break
    print(f"[probe] entries whose nodename_pattern matches '{TARGET}': {len(found)}")
    for n in found:
        print("   id=", n.get("id"), "| title=", n.get("title"),
              "| ref=", n.get("reference"), "| pattern=", json.dumps(n.get("nodename_pattern"))[:120])

    # Also try a fuzzy substring match on the pattern (some patterns are like 'JWFloat').
    print("\n[probe] entries whose nodename_pattern contains 'Float' or 'Div':")
    for n in nodes:
        if not isinstance(n, dict):
            continue
        pat = n.get("nodename_pattern")
        if not pat:
            continue
        blob = json.dumps(pat)
        if "float" in blob.lower() or "div" in blob.lower():
            print("   id=", n.get("id"), "| title=", n.get("title"),
                  "| ref=", n.get("reference"), "| pattern=", blob[:120])
    return 0


if __name__ == "__main__":
    sys.exit(main())