"""CASES: batch1219_b_chat_requests_live

LIVE (no pod; ONE short real AI turn with at least one fetch round, a few cents at most) - verifies, on BOTH
1920x1080 and 2560x1440:
  1 the context ring label is hidden on a brand-new empty chat (no bare "0");
  2 the agent chat shows one small ".agent-req-line" per model request, in stream order: at least one
    appears, every one is settled (none waiting / thinking) when the reply has finished, and when the
    agent fetched data there are >= 2 request lines with the fetch lines of the earlier round BETWEEN them.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1219_b_chat_requests_live
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402

name = "batch1219_b_chat_requests_live"
LABEL = "batch1219_b"
needs_app = True
SIZES = [(1920, 1080), (2560, 1440)]
CHAT_PROMPT = ("Look up the details of the models in my model library using your fetch tools, "
               "then tell me in one short sentence how many models you found.")

_DUMP_JS = """() => {
    const box = document.getElementById('assistant-messages');
    const kids = Array.from(box ? box.children : []);
    return kids.map((el, i) => ({
        i,
        req: el.classList.contains('agent-req-line'),
        n: el.dataset ? (el.dataset.n || '') : '',
        state: el.dataset ? (el.dataset.state || '') : '',
        fetch: el.classList.contains('agent-activity') || el.classList.contains('fetch-receipt'),
        text: el.classList.contains('agent-req-line') ? (el.textContent || '').trim() : '',
    }));
}"""


def _s(h: dict) -> dict:
    return h.setdefault("b1219b", {})


async def shots(h: dict, state: str) -> list[str]:
    page = h["driver"].page
    out = []
    for w, hh in SIZES:
        await page.set_viewport_size({"width": w, "height": hh})
        await asyncio.sleep(0.6)
        out.append(await h["driver"].screenshot(f"{LABEL}_{state}_{w}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await asyncio.sleep(0.3)
    return out


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)  # also starts a fresh test session
    page = harness["driver"].page
    await page.set_viewport_size({"width": 1920, "height": 1080})
    await page.evaluate("() => { if (window.AH && !window.AH.isOn()) window.AH.setLook(true, 'harness'); if (window.AH && window.AH.openPage) window.AH.openPage('create'); }")
    await asyncio.sleep(1.0)


async def teardown(harness: dict) -> None:
    # standard_teardown deletes every session this run created and reopens the user's own
    await aflow.standard_teardown(harness, LABEL)


async def check_ctx_ring_empty_chat(harness: dict) -> dict:
    page = harness["driver"].page
    info = await page.evaluate("""() => { const l = document.querySelector('#ai-usage-pill .ah-ctx-lbl');
        const box = document.getElementById('assistant-messages');
        const empty = !box || !box.querySelector('.msg-user');
        if (!l) return { found: false, empty };
        const cs = getComputedStyle(l);
        return { found: true, empty, hidden: l.hidden, display: cs.display, text: (l.textContent || '').trim(), width: Math.round(l.getBoundingClientRect().width) }; }""")
    shot = await shots(harness, "empty_chat_ring")
    ok = info.get("found") and info.get("empty") and (info.get("hidden") or info.get("display") == "none" or info.get("width") == 0)
    return {"ok": bool(ok), "evidence": f"context label on the new empty chat: {info}; shots={shot}"}


async def check_request_lines(harness: dict) -> dict:
    page = harness["driver"].page
    await page.evaluate("() => window.AH && window.AH.openPage('create')")
    await asyncio.sleep(0.6)
    t0 = time.time()
    await harness["driver"].send_prompt(CHAT_PROMPT)
    seen_active = False
    mid_shots: list[str] = []
    mid_taken = False
    busy_seen = False
    deadline = time.time() + 240.0
    idle_since = None
    while time.time() < deadline:
        await asyncio.sleep(1.0)
        busy = await page.evaluate("() => !!(window.__chatState && window.__chatState.busy && window.__chatState.busy())")
        dump = await page.evaluate(_DUMP_JS)
        reqs = [d for d in dump if d["req"]]
        if any(d["state"] in ("waiting", "thinking") for d in reqs):
            seen_active = True
        if reqs and not mid_taken and time.time() - t0 > 2.0:
            mid_shots = await shots(harness, "request_lines_during")
            mid_taken = True
        if busy:
            busy_seen = True
            idle_since = None
        elif busy_seen or time.time() - t0 > 20:
            idle_since = idle_since or time.time()
            if time.time() - idle_since > 3.0:
                break
    await asyncio.sleep(1.0)
    dump = await page.evaluate(_DUMP_JS)
    done_shots = await shots(harness, "request_lines_after")
    reqs = [d for d in dump if d["req"]]
    unsettled = [d for d in reqs if d["state"] in ("waiting", "thinking")]
    fetch_rows = [d for d in dump if d["fetch"]]
    # order: between request line k and request line k+1 there must be at least one fetch line
    order_ok = True
    order_note = []
    for a, b in zip(reqs, reqs[1:]):
        between = [d for d in dump if a["i"] < d["i"] < b["i"] and d["fetch"]]
        order_note.append(f"{a['n']}->{b['n']}: {len(between)} fetch line(s) between")
        if not between:
            order_ok = False
    fetched = len(fetch_rows) > 0
    ok = len(reqs) >= 1 and not unsettled and (not fetched or (len(reqs) >= 2 and order_ok))
    texts = [d["text"] for d in reqs]
    return {"ok": ok, "evidence": (
        f"request lines={len(reqs)} {texts}; still active after the reply={len(unsettled)}; saw a waiting/thinking line while it ran={seen_active}; "
        f"fetch lines={len(fetch_rows)}; order: {order_note or 'only one request'}; reply took {round(time.time() - t0, 1)}s; "
        f"if the agent did not fetch this time the >=2 requests rule is not applied; shots={mid_shots + done_shots}")}


checks = [
    {"name": "Context ring label hidden on a brand-new empty chat", "fn": check_ctx_ring_empty_chat},
    {"name": "One settled request line per model request, in stream order after the fetch lines", "fn": check_request_lines},
]
