"""Offline: the things that froze the server loop (shared TLS setup, node-pack list, VRAM read).

Temp data folder, faked downloads, no internet, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_server_freezes.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import ssl
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_freeze_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

import httpx                                                     # noqa: E402
import websockets                                                # noqa: E402
from backend import main, shared_tls, generation_queue           # noqa: E402
from backend import custom_node_registry as reg                  # noqa: E402
from backend import gpu_stats, recipe_library                    # noqa: E402
from backend.comfy_client import ComfyClient                     # noqa: E402

assert reg._registry_path().parent == TMP, "not the temp data folder"
assert recipe_library._library_path().parent == TMP, "not the temp data folder"
logging.getLogger().setLevel(logging.CRITICAL)

FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


async def longest_freeze(work) -> float:
    """Run `work` and return the longest time the loop could not run a 10 ms ticker."""
    worst, done = [0.0], False

    async def tick():
        last = time.perf_counter()
        while not done:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            worst[0] = max(worst[0], now - last)
            last = now

    ticker = asyncio.create_task(tick())
    await asyncio.sleep(0.02)
    await work()
    done = True
    await ticker
    return worst[0]


def ctx_of(client) -> ssl.SSLContext:
    return client._transport._pool._ssl_context


async def tls_checks() -> None:
    shared = shared_tls.context()
    check(shared_tls.install() is True and shared_tls.context() is shared, "install() twice keeps one context")
    a, b, c = httpx.AsyncClient(), httpx.AsyncClient(timeout=5), httpx.Client()
    check(ctx_of(a) is shared and ctx_of(b) is shared, "AsyncClients reuse the shared context")
    check(ctx_of(c) is shared, "Client reuses the shared context")
    check(shared.verify_mode == ssl.CERT_REQUIRED and shared.check_hostname is True, "certificate and host name checked")
    off = httpx.AsyncClient(verify=False)
    check(ctx_of(off) is not shared and ctx_of(off).verify_mode == ssl.CERT_NONE, "verify=False gets its own unchecked context")
    check(shared.verify_mode == ssl.CERT_REQUIRED and shared.check_hostname is True, "verify=False left the shared one alone")

    async def many():
        async def one():
            async with httpx.AsyncClient():
                await asyncio.sleep(0)
        await asyncio.gather(*(one() for _ in range(10)))

    gap = await longest_freeze(many)
    check(gap < 0.2, f"10 AsyncClients froze the loop {gap:.3f} s (limit 0.2)")

    seen: list[dict] = []

    class Socket:
        async def close(self):
            pass

    async def fake_connect(url, **kw):
        seen.append(kw)
        return Socket()

    real, websockets.connect = websockets.connect, fake_connect
    try:
        for headers in ({}, {"Authorization": "x"}):
            fake = SimpleNamespace(_headers=headers)
            for url in ("wss://pod.invalid/ws", "ws://127.0.0.1/ws"):
                async with ComfyClient._progress_ws(fake, url):
                    pass
    finally:
        websockets.connect = real
    secure, plain = seen[0::2], seen[1::2]
    ws_ctx = shared_tls.websocket_context()
    check(all(k.get("ssl") is ws_ctx for k in secure), "wss:// gets the shared websocket context")
    check(all("ssl" not in k for k in plain), "ws:// gets no ssl argument")
    check(ws_ctx is not shared and ws_ctx.verify_mode == ssl.CERT_REQUIRED and ws_ctx.check_hostname is True,
          "websocket context is its own and checks certificates")


class Reply:
    def __init__(self, code: int):
        self.status_code = code

    def json(self):
        return {"custom_nodes": [{"id": "demo-pack", "reference": "https://github.com/demo/demo-pack",
                                  "nodename_pattern": "^DemoNode"}]}


DOWNLOADS: list[int] = []
MODE = {"code": 200, "sleep": 0.0}


def fake_get(url, **kw):
    DOWNLOADS.append(1)
    time.sleep(MODE["sleep"])
    return Reply(MODE["code"])


def forget() -> None:
    reg._manager_cache, reg._class_cache, reg._manager_failed_at = None, None, None
    DOWNLOADS.clear()


async def registry_checks() -> None:
    real_get, real_time = httpx.get, reg.time
    clock = [1000.0]
    httpx.get, reg.time = fake_get, SimpleNamespace(monotonic=lambda: clock[0])
    try:
        forget()
        MODE.update(code=200, sleep=0.3)
        got: list[dict] = []
        threads = [threading.Thread(target=lambda: got.append(reg._fetch_manager_registry())) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        check(len(DOWNLOADS) == 1, f"8 callers at once downloaded {len(DOWNLOADS)} times")
        check(len(got) == 8 and all("demopack" in g for g in got), "every caller got the list")
        check(reg.resolve_class_node_map(["DemoNodeX"]) == {"DemoNodeX": "https://github.com/demo/demo-pack"}, "class resolves")

        forget()
        MODE.update(code=500, sleep=0.0)
        check(reg._fetch_manager_registry() == {} and reg._manager_cache is None, "a failure is not cached for good")
        clock[0] += 299
        check(reg._fetch_manager_registry() == {} and len(DOWNLOADS) == 1, "no second try inside 5 minutes")
        check(reg.resolve_custom_nodes(["zzz-unknown"])["missing"] == ["zzz-unknown"], "lookups cope with no list")
        clock[0] += 2
        MODE.update(code=200)
        check("demopack" in reg._fetch_manager_registry() and len(DOWNLOADS) == 2, "tries again after 5 minutes")

        recipe_library.save_library({"models": {}, "workflows": {"w": {"graph": {"1": {"class_type": "DemoNodeX", "inputs": {}}}}},
                                     "recipes": {"r": {"workflow_id": "w", "custom_nodes": ["demo-pack"]}}})
        forget()
        MODE.update(code=200, sleep=1.0)
        out: dict = {}

        async def listing():
            # two at once, as two screens asking together would
            out["a"], out["b"] = await asyncio.gather(main.recipes_list(), main.recipes_list())

        gap = await longest_freeze(listing)
        check(gap < 0.2, f"recipes_list froze the loop {gap:.3f} s during a 1 s download")
        check(len(DOWNLOADS) == 1, "two recipe lists, one download")
        check(out["a"]["recipes"]["r"]["custom_node_urls"] == ["https://github.com/demo/demo-pack"], "resolved URL unchanged")
    finally:
        httpx.get, reg.time = real_get, real_time
        forget()


async def vram_checks() -> None:
    class Body:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"devices": [{"vram_total": 48 * 1024 ** 3, "vram_free": 8 * 1024 ** 3}]}).encode()

    asked: list[tuple] = []
    recorded: list[tuple] = []

    def fake_open(url, timeout=None):
        asked.append((url, timeout))
        time.sleep(0.5)
        return Body()

    real_open, real_record = urllib.request.urlopen, gpu_stats.record_video_vram_sample
    urllib.request.urlopen, gpu_stats.record_video_vram_sample = fake_open, lambda *a: recorded.append(a)
    try:
        gap = await longest_freeze(lambda: generation_queue._sample_video_vram(
            "http://pod.invalid", [{"filename": "wan2.2_x.safetensors"}], 81, 640, 360))
    finally:
        urllib.request.urlopen, gpu_stats.record_video_vram_sample = real_open, real_record
    check(gap < 0.2, f"video memory read froze the loop {gap:.3f} s")
    check(asked == [("http://pod.invalid/system_stats", 3.0)], "same address and 3 s timeout")
    check(len(recorded) == 1 and recorded[0][0] == "wan22" and recorded[0][1] == 40.0 and recorded[0][3:] == (81, 640, 360),
          f"same sample recorded, got {recorded}")


async def small_pause_checks() -> None:
    from backend import agent_listeners, appearance, assistant
    real_fav, real_state = appearance._favorites_album, assistant.build_debug_state

    def slow_fav():
        time.sleep(0.4)
        return {"id": "fav", "name": "Favorites", "images": [], "builtin": True}

    replies: list = []

    async def albums():
        replies.append(json.loads((await appearance.list_albums()).body))

    appearance._favorites_album = slow_fav
    try:
        gap = await longest_freeze(albums)
    finally:
        appearance._favorites_album = real_fav
    check(gap < 0.2, f"album list froze the loop {gap:.3f} s")
    check([a["id"] for a in replies[0]["albums"]][:1] == ["fav"], "album list still starts with Favorites")

    built: list[int] = []
    ran: list[str] = []

    async def fake_run(listener, event):
        ran.append(listener["id"])

    real_run, main._run_listener = main._run_listener, fake_run
    assistant.build_debug_state = lambda *a, **k: built.append(1) or {}
    try:
        main._fire_listeners_for_event({"type": "generation_done"})
        check(not built, "no listener: app snapshot not built")
        lst = agent_listeners.add_listener({"event": "generation_done"}, "x")
        main._fire_listeners_for_event({"type": "pod_ready"})
        check(not built, "listener for another event: app snapshot not built")
        main._fire_listeners_for_event({"type": "generation_done"})
        await asyncio.sleep(0.01)
        check(built == [1] and ran == [lst["id"]], "matching listener still fires")
        agent_listeners.set_enabled(lst["id"], False)
        main._fire_listeners_for_event({"type": "generation_done"})
        await asyncio.sleep(0.01)
        check(built == [1] and len(ran) == 1, "switched-off listener stays quiet")
    finally:
        main._run_listener, assistant.build_debug_state = real_run, real_state


async def run() -> None:
    await tls_checks()
    await registry_checks()
    await vram_checks()
    await small_pause_checks()


try:
    asyncio.run(run())
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)
