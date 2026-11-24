"""Minimal Civitai MCP client used to publish a generated image as a post.

CIVITAI PUBLISHING (user decision 2026-11-24): Civitai's legacy image API is
dead and its create_post takes no model set — but its ingestion parser reads
the file's own metadata. A verified live test published a PNG carrying the
A1111 "parameters" chunk and Civitai attached every resource with its weight,
plus the prompt and settings. So publishing is: upload the bytes, then create
and publish a post with a title. The metadata comes from the image, not from
the API call.

The server is reached over MCP (JSON-RPC over HTTP). This client speaks only
what is needed: initialize, upload_image, create_post. The API key is read from
the app's config and NEVER logged.

All log messages are prefixed with [CivitaiMCP] and written in plain English.
"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx

from backend.config import CIVITAI_API_KEY

logger = logging.getLogger("CivitaiMCP")

MCP_URL = "https://mcp.civitai.com/mcp"
_PROTOCOL_VERSION = "2024-11-05"


class CivitaiMCPError(RuntimeError):
    """A Civitai MCP call failed; the message is the server's own words."""


def _parse_rpc(resp: httpx.Response) -> dict[str, Any]:
    """Read one JSON-RPC reply (plain JSON or an SSE stream)."""
    text = resp.text or ""
    if resp.headers.get("content-type", "").startswith("text/event-stream") or "data:" in text[:200]:
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload:
                continue
            try:
                return json.loads(payload)
            except ValueError:
                continue
    try:
        return json.loads(text)
    except ValueError as exc:
        raise CivitaiMCPError(f"The Civitai server answered something that is not JSON (HTTP {resp.status_code}).") from exc


def _error_text(reply: dict[str, Any]) -> str:
    """The server's human-readable failure text from one reply."""
    err = reply.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err)
    result = reply.get("result") or {}
    texts = [c.get("text") for c in (result.get("content") or []) if isinstance(c, dict)]
    return " ".join(t for t in texts if t).strip()


async def _call(client: httpx.AsyncClient, name: str, arguments: dict[str, Any], rid: int) -> dict[str, Any]:
    """One tools/call; returns {"structured": {...}, "text": "..."} or raises."""
    resp = await client.post(MCP_URL, json={
        "jsonrpc": "2.0", "id": rid, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    })
    reply = _parse_rpc(resp)
    result = reply.get("result") or {}
    text = _error_text(reply) if not result else " ".join(
        str(c.get("text") or "") for c in (result.get("content") or []) if isinstance(c, dict)
    ).strip()
    if reply.get("error") or result.get("isError"):
        raise CivitaiMCPError(f"{name} failed: {text or 'the server gave no reason'}")
    if resp.status_code >= 400:
        raise CivitaiMCPError(f"{name} failed: HTTP {resp.status_code} {text[:200]}")
    structured = result.get("structuredContent")
    return {"structured": structured if isinstance(structured, dict) else {}, "text": text}


async def publish_post(
    image_bytes: bytes,
    content_type: str,
    title: str,
    detail: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Upload one image and publish it as a Civitai post. Returns the post facts.

    The image's own metadata supplies the models and settings; this call only
    supplies the title (and an optional description/tags). Raises
    CivitaiMCPError with the server's own words when the post cannot be made.
    """
    if not CIVITAI_API_KEY:
        raise CivitaiMCPError("No Civitai API key is configured (dist/.env has no CIVITAI_API_KEY).")
    if not image_bytes:
        raise CivitaiMCPError("The image file is empty — nothing to upload.")

    headers = {
        "Authorization": f"Bearer {CIVITAI_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "comfy-runpod-dashboard/1.0",
    }
    async with httpx.AsyncClient(timeout=180.0, headers=headers) as client:
        init = await client.post(MCP_URL, json={
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "comfy-runpod-dashboard", "version": "1.0"},
            },
        })
        if init.status_code >= 400:
            raise CivitaiMCPError(f"Civitai refused the connection (HTTP {init.status_code}).")

        logger.info("[CivitaiMCP] Uploading %d KB of image data to Civitai.", max(1, len(image_bytes) // 1024))
        uploaded = await _call(client, "upload_image", {
            "data": base64.b64encode(image_bytes).decode("ascii"),
            "contentType": content_type or "image/png",
        }, 1)
        uuid = str(uploaded["structured"].get("uuid") or "")
        if not uuid:
            raise CivitaiMCPError(f"upload_image returned no image id: {uploaded['text'][:200] or '(no text)'}")
        width = uploaded["structured"].get("width")
        height = uploaded["structured"].get("height")
        logger.info("[CivitaiMCP] Image uploaded (id %s, %sx%s). Creating the post…", uuid, width, height)

        image: dict[str, Any] = {"uuid": uuid, "type": "image"}
        if isinstance(width, int) and isinstance(height, int):
            image["width"] = width
            image["height"] = height
        arguments: dict[str, Any] = {
            "title": title or "",
            "images": [image],
            "publish": True,
        }
        if detail:
            arguments["detail"] = detail
        if tags:
            arguments["tags"] = tags
        created = await _call(client, "create_post", arguments, 2)

    facts = dict(created["structured"])
    facts["text"] = created["text"]
    url = str(facts.get("url") or "")
    logger.info(
        "[CivitaiMCP] Post published: %s (post %s, image ids %s).",
        url or "(no link returned)", facts.get("id") or "?", facts.get("imageIds") or "?",
    )
    return facts