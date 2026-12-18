"""Resize the REAL app window for harness screenshots (fix 2026-12-18).

Before this, cases called Playwright's page.set_viewport_size() on the attached WebView2 window.
That only EMULATES a viewport: the page was laid out at e.g. 1920x1080 while the real window kept
its own size, so the window showed a white strip and the screenshots showed a layout the user never
sees (the viewer "app visible around the image" problem was missed this way).

AppDriver now routes page.set_viewport_size() here when attached to the real window. Since the
user's follow-up the same day, NOTHING is resized: the window stays maximized (what the user sees)
and the emulation is cleared. _resize_sync is kept only for an explicit, user-requested size test.
"""
from __future__ import annotations

import asyncio
import ctypes
import os
from ctypes import wintypes

APP_WINDOW_TITLE = "Comfy RunPod Dashboard"
_SW_RESTORE, _SW_MAXIMIZE = 9, 3
_SWP_NOZORDER, _SWP_NOACTIVATE = 0x0004, 0x0010


def _user32():
    u = ctypes.windll.user32
    try:  # per-monitor DPI aware v2 for this thread, so every size below is in physical pixels
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:  # noqa: BLE001
        pass
    return u


def find_app_hwnd() -> int:
    u = _user32()
    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _l):
        if u.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, buf, 256)
            if buf.value == APP_WINDOW_TITLE:
                found.append(hwnd)
        return True

    u.EnumWindows(proto(cb), 0)
    return found[0] if found else 0


def _rects(u, hwnd):
    wr, cr = wintypes.RECT(), wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(wr))
    u.GetClientRect(hwnd, ctypes.byref(cr))
    return wr, cr


def _resize_sync(w_css: int, h_css: int, dpr: float) -> str:
    u = _user32()
    hwnd = find_app_hwnd()
    if not hwnd:
        return "app window not found"
    want_w, want_h = round(w_css * dpr), round(h_css * dpr)
    if u.IsZoomed(hwnd):
        u.ShowWindow(hwnd, _SW_RESTORE)
    wr, cr = _rects(u, hwnd)
    outer_w = (wr.right - wr.left) + (want_w - cr.right)
    outer_h = (wr.bottom - wr.top) + (want_h - cr.bottom)
    u.SetWindowPos(hwnd, None, 0, 0, outer_w, outer_h, _SWP_NOZORDER | _SWP_NOACTIVATE)
    _wr, cr2 = _rects(u, hwnd)
    return f"client {cr2.right}x{cr2.bottom} px (wanted {want_w}x{want_h})"


def _maximize_sync() -> None:
    u = _user32()
    hwnd = find_app_hwnd()
    if hwnd:
        u.ShowWindow(hwnd, _SW_MAXIMIZE)


_SESSIONS: dict = {}
SCREEN_SIZES = ((1920, 1080), (2560, 1440))   # the two screens the user wants every test run on (2026-12-18)


async def size_real_window(page, size: dict, log=print) -> dict:
    """Show the page as a MAXIMIZED app on a given SCREEN, never resizing the user's window.

    User mandates 2026-12-18: "Why is anything being resized at all?" and "run the tests at
    1920x1080 and 2560x1440". A size is read as a screen resolution:
      * 2560x1440 (or the old 2048x1152) = the user's own screen at 125%: the real maximized
        window, no emulation at all - exactly what the user sees.
      * 1920x1080 = a 1920x1080 screen at 100%: the page gets that screen size, a 1.0 pixel
        ratio and the page area a maximized window has there (screen height minus the same
        title-bar + taskbar space the real window loses). The window itself is not touched.
    Returns the page's real inner size and logs asked vs got."""
    w = int(size.get("width") or 0)
    h = int(size.get("height") or 0)
    # ONE long-lived CDP session per page: an emulation override is dropped when the session that set it
    # detaches, so the session is kept (and reused) for the whole case.
    cdp = _SESSIONS.get(id(page))
    if cdp is None:
        cdp = await page.context.new_cdp_session(page)
        _SESSIONS[id(page)] = cdp
    if True:
        await cdp.send("Emulation.clearDeviceMetricsOverride")
        if os.name == "nt":
            u = _user32()
            hwnd = find_app_hwnd()
            if hwnd and not u.IsZoomed(hwnd):
                await asyncio.to_thread(_maximize_sync)
                await asyncio.sleep(0.6)
        real = await page.evaluate("() => ({ w: innerWidth, h: innerHeight, sw: screen.width, sh: screen.height, dpr: devicePixelRatio })")
        if w >= 2048 or not w:
            got, how = real, "the real maximized window (no emulation)"
        else:
            chrome_h = max(0, real["sh"] - real["h"])          # title bar + taskbar, in CSS px
            vw, vh = w, max(200, h - chrome_h)
            await cdp.send("Emulation.setDeviceMetricsOverride", {
                "width": vw, "height": vh, "deviceScaleFactor": 1, "mobile": False,
                "screenWidth": w, "screenHeight": h, "positionX": 0, "positionY": 0,
            })
            await asyncio.sleep(0.5)
            got = await page.evaluate("() => ({ w: innerWidth, h: innerHeight, sw: screen.width, sh: screen.height, dpr: devicePixelRatio })")
            how = f"a maximized window on a {w}x{h} screen at 100% (page {vw}x{vh}; the real window is not resized)"
            if got["w"] != vw or got["h"] != vh:
                log(f"[RealWindow] WARNING: expected a {vw}x{vh} page, found {got['w']}x{got['h']}.")
    await asyncio.sleep(0.3)   # let resize handlers settle before a screenshot
    log(f"[RealWindow] Screen {w}x{h}: {how} -> page {got['w']}x{got['h']}, screen {got['sw']}x{got['sh']}, pixel ratio {got['dpr']}.")
    return got
