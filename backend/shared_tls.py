"""One shared TLS (secure connection) setup for the whole app.

Every new httpx client builds its own TLS context, which takes about 200 ms and
freezes the server while it happens. install() makes httpx reuse ONE context
for ordinary (certificate-checked) connections. The context is built by httpx's
own function, so which certificates are trusted and the certificate + host name
checks are unchanged.

Websockets get a second shared context: their default trusts the Windows
certificate store, not the certificate bundle httpx uses.
"""
from __future__ import annotations

import inspect
import logging
import ssl
import threading
import time

logger = logging.getLogger("Net")

_lock = threading.Lock()
_context: ssl.SSLContext | None = None
_websocket_context: ssl.SSLContext | None = None
_original = None  # httpx's own create_ssl_context, set once install() succeeded


def context() -> ssl.SSLContext:
    """The shared context for httpx, built on first use."""
    global _context
    if _context is None:
        with _lock:
            if _context is None:
                build = _original
                if build is None:
                    from httpx._config import create_ssl_context as build
                _context = build(verify=True, cert=None, trust_env=True)
    return _context


def websocket_context() -> ssl.SSLContext:
    """The shared context for wss:// websockets (same as their own default)."""
    global _websocket_context
    if _websocket_context is None:
        with _lock:
            if _websocket_context is None:
                _websocket_context = ssl.create_default_context()
    return _websocket_context


def _create_ssl_context(verify=True, cert=None, trust_env=True):
    if verify is True and cert is None and trust_env:
        return context()
    return _original(verify=verify, cert=cert, trust_env=trust_env)


def install() -> bool:
    """Make httpx reuse the shared context. Safe to call more than once."""
    global _original
    if _original is not None:
        return True
    started = time.perf_counter()
    try:
        from httpx._transports import default as transports

        found = transports.create_ssl_context
        params = set(inspect.signature(found).parameters)
        if not {"verify", "cert", "trust_env"} <= params:
            raise RuntimeError(f"expected parameters verify, cert, trust_env; found {sorted(params)}")
        _original = found
        context()
        websocket_context()
        transports.create_ssl_context = _create_ssl_context
    except Exception as exc:  # noqa: BLE001 - never stop the app over a speed-up
        _original = None
        logger.warning("[Net] Could not share one secure-connection setup (%s: %s) — httpx is left as it was.", type(exc).__name__, exc)
        return False
    logger.info("[Net] Shared secure-connection setup ready in %.0f ms; certificate checking is on.", (time.perf_counter() - started) * 1000.0)
    return True
