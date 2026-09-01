"""Dump first 60 string constants of backend.agent_loop from the exe,
plus the module's co_filename + co_name, to confirm we're looking at the right module."""
import sys
from PyInstaller.archive.readers import CArchiveReader

EXE = "dist/ComfyRunPodDashboard.exe"
outer = CArchiveReader(EXE)
pyz = outer.open_embedded_archive("PYZ.pyz")

# Sanity: list every name starting with 'backend.agent'
for k in pyz.toc:
    if "backend.agent" in k.lower():
        print(f"PYZ entry: {k}", flush=True)

code = pyz.extract("backend.agent_loop")
print(f"code: {code}", flush=True)
print(f"  co_name: {code.co_name}", flush=True)
print(f"  co_filename: {code.co_filename}", flush=True)
print(f"  co_firstlineno: {code.co_firstlineno}", flush=True)
print(f"  co_argcount: {code.co_argcount}", flush=True)
print(f"  co_names: {code.co_names[:30]}", flush=True)

# Sample 60 strings from the module.
all_strings = []

def walk(co):
    if co is None:
        return
    if hasattr(co, "co_consts"):
        for c in co.co_consts:
            if isinstance(c, str):
                all_strings.append(c)
            elif hasattr(c, "co_consts"):
                walk(c)

walk(code)
print(f"\ntotal string constants: {len(all_strings)}", flush=True)
print("\n--- first 80 strings ---", flush=True)
for s in all_strings[:80]:
    if len(s) > 100:
        s = s[:100] + "..."
    print(f"  {s!r}", flush=True)

print("\n--- strings mentioning 'sanitize' or 'plan' or 'agent' or 'step' ---", flush=True)
keywords = ("sanitize", "plan", "step", "agent", "model", "run", "step_index")
for s in all_strings:
    if any(k in s.lower() for k in keywords) and len(s) > 4:
        if len(s) > 100:
            s = s[:100] + "..."
        print(f"  {s!r}", flush=True)