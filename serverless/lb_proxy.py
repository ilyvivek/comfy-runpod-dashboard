#!/usr/bin/env python3
"""Load-balancer front door for the RunPod Serverless worker.

Listens on $PORT (default 80) and forwards:
  GET /ping            -> 200 when ComfyUI answers /system_stats, else 204 (still starting)
  /__status/<path>     -> http://127.0.0.1:8189/<path>   (pod_status_helper.py)
  everything else      -> http://127.0.0.1:8188 (ComfyUI), HTTP and WebSocket (/ws)
Responses are streamed (never buffered), so large videos pass straight through.
"""
import asyncio
import os
import sys
import time

import aiohttp
from aiohttp import web

COMFY = "http://127.0.0.1:8188"
STATUS = "http://127.0.0.1:8189"
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
       "trailers", "transfer-encoding", "upgrade", "host", "content-length"}
_state = {"ready": False}


def log(msg):
    print(f"[lb_proxy] {time.strftime('%H:%M:%S')} {msg}", flush=True)


async def ping(request):
    try:
        async with request.app["client"].get(COMFY + "/system_stats", timeout=aiohttp.ClientTimeout(total=3)) as r:
            ok = r.status == 200
    except Exception:
        ok = False
    if ok and not _state["ready"]:
        _state["ready"] = True
        log("ComfyUI answered /system_stats - reporting healthy (200) to the load balancer")
    return web.Response(status=200 if ok else 204, text="ok" if ok else "")


def _fwd_headers(request):
    return {k: v for k, v in request.headers.items() if k.lower() not in HOP and k.lower() != "authorization"}


async def ws_proxy(request, target):
    ws_server = web.WebSocketResponse(max_msg_size=0)
    await ws_server.prepare(request)
    url = target.replace("http://", "ws://", 1)
    try:
        async with request.app["client"].ws_connect(url, max_msg_size=0, heartbeat=30) as ws_client:
            async def c2s():
                async for m in ws_client:
                    if m.type == aiohttp.WSMsgType.TEXT:
                        await ws_server.send_str(m.data)
                    elif m.type == aiohttp.WSMsgType.BINARY:
                        await ws_server.send_bytes(m.data)
                    else:
                        break
            async def s2c():
                async for m in ws_server:
                    if m.type == aiohttp.WSMsgType.TEXT:
                        await ws_client.send_str(m.data)
                    elif m.type == aiohttp.WSMsgType.BINARY:
                        await ws_client.send_bytes(m.data)
                    else:
                        break
            done, pending = await asyncio.wait([asyncio.ensure_future(c2s()), asyncio.ensure_future(s2c())],
                                               return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
    except Exception as exc:
        log(f"websocket proxy to {url} ended: {exc}")
    finally:
        await ws_server.close()
    return ws_server


async def proxy(request):
    if request.path == "/__status" or request.path.startswith("/__status/"):
        base, rest = STATUS, (request.path[len("/__status"):] or "/")
    else:
        base, rest = COMFY, request.raw_path.split("?", 1)[0]
    target = base + rest + (("?" + request.query_string) if request.query_string else "")
    if request.headers.get("Upgrade", "").lower() == "websocket":
        return await ws_proxy(request, target)
    try:
        body = request.content if request.can_read_body else None
        async with request.app["client"].request(request.method, target, headers=_fwd_headers(request),
                                                 data=body, allow_redirects=False) as up:
            resp = web.StreamResponse(status=up.status, reason=up.reason)
            for k, v in up.headers.items():
                if k.lower() not in HOP:
                    resp.headers[k] = v
            await resp.prepare(request)
            async for chunk in up.content.iter_chunked(1024 * 256):
                await resp.write(chunk)
            await resp.write_eof()
            return resp
    except Exception as exc:
        log(f"proxy {request.method} {target} failed: {exc}")
        return web.json_response({"error": f"worker backend not reachable: {exc}"}, status=502)


async def on_start(app):
    app["client"] = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
                                          auto_decompress=False)


async def on_stop(app):
    await app["client"].close()


def main():
    app = web.Application(client_max_size=0)
    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    app.router.add_get("/ping", ping)
    app.router.add_route("*", "/__status/{tail:.*}", proxy)
    app.router.add_route("*", "/{tail:.*}", proxy)
    port = int(os.environ.get("PORT", "80"))
    log(f"listening on 0.0.0.0:{port}")
    web.run_app(app, host="0.0.0.0", port=port, print=None, access_log=None)


if __name__ == "__main__":
    sys.exit(main())
