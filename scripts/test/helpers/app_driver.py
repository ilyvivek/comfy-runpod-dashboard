"""Comfy RunPod Dashboard — Playwright App Driver (ASYNC API).

WHY THIS EXISTS: the harness needs to drive the app's UI EXACTLY like a real
user (open the AI Assistant panel, type the prompt, click Send, click Approve
on the plan + every guarded step) instead of only watching logs. Two modes:

  Mode A — webview2 (the ACTUAL app window): the harness launches the app with
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<port>, which
  makes the app's own WebView2 window expose a CDP endpoint. Playwright
  attaches via chromium.connect_over_endpoint — no separate browser, and the
  window on screen IS the real app.

  Mode B — browser (fallback): a Playwright Chromium browser pointed at the
  app's real URL (http://127.0.0.1:8777/). The frontend is plain HTML/JS/CSS
  served by the same FastAPI backend, so this renders the exact same UI the
  exe serves. Used automatically when the WebView2 CDP endpoint is not
  reachable.

The ASYNC API is used because the harness runs cases inside an asyncio event
loop (Playwright's sync API raises "Sync API inside the asyncio loop").

Contract (all methods are async):
  connect({ cdp_port, app_url, headless })  → attach (webview2 first, browser fallback)
  open_assistant()                          → click #assistant-tab
  send_prompt(text)                         → fill #assistant-input + click #assistant-send
  wait_for_plan_card(timeout_s)             → wait for the agent-readonly plan card
  click_approve_plan(timeout_s)             → click the visible "Approve Plan" button
  wait_for_approve_step(timeout_s)          → wait for a visible "Approve Step" button
  click_approve_step()                      → click the visible "Approve Step" button
  read_messages()                           → dump the assistant messages text
  close()                                   → disconnect / close the browser
"""
from __future__ import annotations

import asyncio
import time

try:
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover
    async_playwright = None


class AppDriver:
    def __init__(self, cdp_port: int, app_url: str, headless: bool = True, log=lambda msg: None):
        if async_playwright is None:
            raise RuntimeError(
                "playwright is not installed. Run: .\\venv\\Scripts\\python.exe -m pip install playwright "
                "&& .\\venv\\Scripts\\python.exe -m playwright install chromium"
            )
        self.cdp_port = cdp_port
        self.app_url = app_url
        self.headless = headless
        self.log = log
        self._pw = None
        self.browser = None
        self.page = None
        self.mode = None  # 'webview2' | 'browser'

    # -- internal ------------------------------------------------------------
    async def _bounded(self, label: str, coro, timeout_s: float):
        """Run a coroutine with a hard wall-clock bound (Playwright calls can hang)."""
        try:
            return await asyncio.wait_for(coro, timeout_s)
        except asyncio.TimeoutError:
            raise TimeoutError(f"AppDriver: {label} exceeded {timeout_s}s — the page or the app is stuck.")

    # -- connect -------------------------------------------------------------
    async def connect(self, timeout_s: float = 60.0) -> "AppDriver":
        """Attach to the app. Tries the real WebView2 window (CDP) first, then
        falls back to a Chromium browser at the app's URL."""
        if await self._try_connect_webview2(timeout_s):
            return self
        self.log("AppDriver: WebView2 CDP not reachable — falling back to a Chromium browser at " + self.app_url)
        await self._connect_browser()
        return self

    async def _try_connect_webview2(self, timeout_s: float) -> bool:
        endpoint = f"http://127.0.0.1:{self.cdp_port}"
        started = time.time()
        last_err = None
        while time.time() - started < timeout_s:
            try:
                self._pw = await async_playwright().start()
                self.browser = await self._pw.chromium.connect_over_cdp(endpoint, timeout=5000)
                for ctx in self.browser.contexts:
                    for pg in ctx.pages:
                        if pg.url and "127.0.0.1" in pg.url:
                            self.page = pg
                            self.mode = "webview2"
                            self.log(f"AppDriver: attached to the ACTUAL app window (WebView2 CDP) — {pg.url}")
                            return True
                # Connected but no page yet — the window may still be opening.
                await self.browser.close()
                await self._pw.stop()
                self.browser = None
                self._pw = None
            except Exception as e:  # noqa: BLE001
                last_err = e
                try:
                    if self.browser:
                        await self.browser.close()
                except Exception:
                    pass
                try:
                    if self._pw:
                        await self._pw.stop()
                except Exception:
                    pass
                self.browser = None
                self._pw = None
            await asyncio.sleep(1.0)
        self.log(f"AppDriver: WebView2 CDP attach failed ({last_err}) — using browser fallback.")
        return False

    async def _connect_browser(self) -> None:
        self._pw = await async_playwright().start()
        self.browser = await self._pw.chromium.launch(headless=self.headless)
        self.page = await self.browser.new_page()
        await self.page.goto(self.app_url, wait_until="networkidle", timeout=45000)
        self.mode = "browser"
        self.log(f"AppDriver: attached via Chromium browser at {self.app_url}")

    # -- UI actions ----------------------------------------------------------
    async def open_assistant(self, timeout_s: float = 20.0) -> bool:
        """Click the AI Assistant tab so the chat panel is visible."""
        await self._bounded("open_assistant", self.page.click("#assistant-tab", timeout=timeout_s * 1000), timeout_s + 5)
        await asyncio.sleep(0.5)
        self.log("AppDriver: AI Assistant panel opened (#assistant-tab clicked).")
        return True

    async def send_prompt(self, text: str, timeout_s: float = 20.0) -> bool:
        """Type the prompt into the chat box and click Send (Enter also works)."""
        await self._bounded("send_prompt.fill", self.page.fill("#assistant-input", text, timeout=timeout_s * 1000), timeout_s + 5)
        await self._bounded("send_prompt.click", self.page.click("#assistant-send", timeout=timeout_s * 1000), timeout_s + 5)
        self.log(f"AppDriver: prompt sent to the AI agent ({len(text)} chars).")
        return True

    async def wait_for_plan_card(self, timeout_s: float = 120.0) -> bool:
        """Wait for the agent-readonly plan card (the AI's proposed plan)."""
        await self._bounded(
            "wait_for_plan_card",
            self.page.wait_for_selector(".action-card.agent-readonly", timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        self.log("AppDriver: the AI's plan card appeared.")
        return True

    async def click_approve_plan(self, timeout_s: float = 30.0) -> bool:
        """Click the 'Approve Plan' button on the plan approval card.

        NOTE: the agent-readonly plan card ALSO contains a hidden 'Approve Plan'
        button (renderPlanCard hides its buttons), so we target only VISIBLE
        buttons — the real approval card from handleAgentApproval.
        """
        await self._bounded(
            "click_approve_plan",
            self.page.locator("button:visible", has_text="Approve Plan").first.click(timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        self.log("AppDriver: clicked 'Approve Plan'.")
        return True

    async def wait_for_approve_step(self, timeout_s: float = 30.0) -> bool:
        """Wait for a VISIBLE 'Approve Step' button (a guarded step card)."""
        await self._bounded(
            "wait_for_approve_step",
            self.page.locator("button:visible", has_text="Approve Step").first.wait_for(state="visible", timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        return True

    async def click_approve_step(self, timeout_s: float = 30.0) -> bool:
        """Click the first visible 'Approve Step' button (Playwright waits for
        it to be enabled before clicking)."""
        await self._bounded(
            "click_approve_step",
            self.page.locator("button:visible", has_text="Approve Step").first.click(timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        self.log("AppDriver: clicked 'Approve Step'.")
        return True

    async def read_messages(self) -> str:
        """Dump the assistant messages pane text (for evidence)."""
        try:
            return await self._bounded(
                "read_messages",
                self.page.eval_on_selector("#assistant-messages", "el => el.innerText"),
                10,
            ) or ""
        except Exception:
            return "(could not read the assistant messages pane)"

    async def close(self) -> None:
        try:
            if self.browser:
                await self.browser.close()
        except Exception:
            pass
        try:
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self.browser = None
        self.page = None
        self._pw = None