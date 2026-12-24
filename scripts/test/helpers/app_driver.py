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
  switch_view(name)                         → switch the center view via the icon rail
  open_drawer(id)                           → open launch-drawer | manual-drawer
  screenshot(name)                          → save a full-window PNG (the AI coder's eyes)
  close()                                   → disconnect / close the browser
"""
from __future__ import annotations

import asyncio
import time

try:
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover
    async_playwright = None


# ---- ACTOR TAGGING (2026-12-24) ------------------------------------------------
# Wrap every Playwright action method so the page flag is 'harness' only while the
# harness acts. Applies to ALL callers (driver, helpers, cases), since it patches
# the Playwright classes themselves.
_ACTOR_STATE: dict = {"page": None, "depth": 0, "patched": False}
_ORIG_EVAL = None
_ACTOR_GRACE_S = 0.25


def _install_actor_patch(log) -> None:
    global _ORIG_EVAL
    if _ACTOR_STATE["patched"] or async_playwright is None:
        return
    import functools
    from playwright import async_api as _pw
    _ORIG_EVAL = _pw.Page.evaluate
    _targets = {
        "Page": ["click", "dblclick", "fill", "press", "type", "check", "uncheck", "select_option", "set_input_files",
                 "dispatch_event", "hover", "tap", "evaluate", "evaluate_handle", "drag_and_drop", "set_checked", "goto", "reload"],
        "Frame": ["click", "dblclick", "fill", "press", "type", "check", "uncheck", "select_option", "set_input_files",
                  "dispatch_event", "hover", "tap", "evaluate", "evaluate_handle", "drag_and_drop", "set_checked"],
        "Locator": ["click", "dblclick", "fill", "press", "type", "press_sequentially", "check", "uncheck", "select_option",
                    "set_input_files", "dispatch_event", "hover", "tap", "evaluate", "evaluate_all", "evaluate_handle", "drag_to",
                    "set_checked", "clear"],
        "ElementHandle": ["click", "dblclick", "fill", "press", "type", "check", "uncheck", "select_option", "set_input_files",
                          "dispatch_event", "hover", "tap", "evaluate", "evaluate_handle", "set_checked"],
        "Mouse": ["click", "dblclick", "down", "up", "move", "wheel"],
        "Keyboard": ["press", "type", "down", "up", "insert_text"],
    }

    def _wrap(orig, passive_grace):
        @functools.wraps(orig)
        async def wrapper(*a, **k):
            pg = _ACTOR_STATE["page"]
            if pg is None:
                return await orig(*a, **k)
            _ACTOR_STATE["depth"] += 1
            first = _ACTOR_STATE["depth"] == 1
            try:
                if first:
                    try:
                        await _ORIG_EVAL(pg, "() => { window.__crdActor = 'harness'; }")
                    except Exception:
                        pass
                return await orig(*a, **k)
            finally:
                _ACTOR_STATE["depth"] -= 1
                if _ACTOR_STATE["depth"] == 0:
                    try:
                        if passive_grace:
                            await asyncio.sleep(_ACTOR_GRACE_S)
                        if _ACTOR_STATE["depth"] == 0 and _ACTOR_STATE["page"] is not None:
                            await _ORIG_EVAL(_ACTOR_STATE["page"], "() => { window.__crdActor = 'user'; }")
                    except Exception:
                        pass
        return wrapper

    n = 0
    for cls_name, names in _targets.items():
        cls = getattr(_pw, cls_name, None)
        if cls is None:
            continue
        for nm in names:
            fn = cls.__dict__.get(nm)
            if fn is None or getattr(fn, "_crd_actor_wrapped", False):
                continue
            w = _wrap(fn, passive_grace=True)
            w._crd_actor_wrapped = True
            setattr(cls, nm, w)
            n += 1
    _ACTOR_STATE["patched"] = True
    log(f"AppDriver: actor tagging installed on {n} Playwright action methods.")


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

    async def _js_click(self, label: str, selector: str, timeout_s: float = 10.0) -> bool:
        """Dispatch a click on an element via JavaScript.

        WHY: the assistant panel is `position: fixed` and slides in/out via the
        `.open` class. When CLOSED it sits OFF-SCREEN (right: -940px) but still
        has `display: flex`, so Playwright's click fails with "element is outside
        of the viewport" even though the element exists and is interactive
        (verified live 2026-09-20: the tab button at x=1876-1912 on a 1920px
        viewport, the send button at x=2762). A JS-dispatched click bypasses the
        viewport check entirely and the app's click handlers fire normally.
        """
        ok = await self._bounded(
            label,
            self.page.evaluate(f"() => {{ const el = document.querySelector({selector!r}); if (!el) return false; el.click(); return true; }}"),
            timeout_s,
        )
        if not ok:
            raise TimeoutError(f"AppDriver: {label}: element {selector} not found in the DOM.")
        return True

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
                            await self._mark_harness(pg)
                            self.log(f"AppDriver: attached to the ACTUAL app window (WebView2 CDP) — {pg.url}")
                            # REAL WINDOW SIZES (2026-12-18): set_viewport_size only emulated a size, so the
                            # window showed a white strip and screenshots showed a layout the user never sees.
                            # On the real window it now resizes the actual window (helpers/real_window.py).
                            from helpers.real_window import size_real_window
                            _log = self.log

                            async def _real_size(size, _pg=pg):
                                return await size_real_window(_pg, size, _log)
                            pg.set_viewport_size = _real_size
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
        await self._mark_harness(self.page)
        self.log(f"AppDriver: attached via Chromium browser at {self.app_url}")

    # -- UI actions ----------------------------------------------------------
    async def open_assistant(self, timeout_s: float = 20.0) -> bool:
        """Make the AI Assistant panel visible. Idempotent.

        CRITICAL (2026-09-20, found by the harness): the panel is
        `position: fixed` and slides in/out via the `.open` class — when CLOSED
        it sits OFF-SCREEN at `right: calc(-900px - 40px)` but still has
        `display: flex`, so Playwright's `is_visible()` returns TRUE even though
        it is not on screen. Checking `is_visible()` made the harness think the
        panel was open, skip the tab click, and then every click failed with
        "element is outside of the viewport" (no prompt was ever sent). Check
        for the `.open` class instead.
        """
        try:
            if await self.page.locator("#assistant-panel.open").count() > 0:
                self.log("AppDriver: AI Assistant panel is already open (.open class present).")
                return True
        except Exception:
            pass
        # JS-dispatched click: the tab button sits at the viewport edge and
        # Playwright's click fails with "element is outside of the viewport".
        await self._js_click("open_assistant", "#assistant-tab", timeout_s=10.0)
        # Wait for the .open class to actually appear (the slide-in transition).
        await self._bounded(
            "open_assistant.wait",
            self.page.wait_for_selector("#assistant-panel.open", state="attached", timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        await asyncio.sleep(0.5)
        self.log("AppDriver: AI Assistant panel opened (#assistant-tab JS-clicked, .open class present).")
        return True

    async def set_baked_image_toggle(self, on: bool = True, timeout_s: float = 10.0) -> bool:
        """Turn the "Use pre-built ComfyUI image" toggle ON/OFF.

        The toggle is a checkbox (`#use-baked-image`) whose state the app persists
        in localStorage (key `useBakedImage`, "1"/"0") and sends with EVERY agent
        run as `use_baked_image` (frontend/app.js). Set BOTH the checkbox and
        localStorage, then dispatch a `change` event so the app's own handler runs
        (it saves the value and logs the change) — otherwise the app's in-memory
        state and the persisted value can disagree.
        """
        script = (
            "() => {"
            f"  const on = {str(bool(on)).lower()};"
            "  try { localStorage.setItem('useBakedImage', on ? '1' : '0'); } catch (e) {}"
            "  const el = document.querySelector('#use-baked-image');"
            "  if (!el) return false;"
            "  el.checked = on;"
            "  el.dispatchEvent(new Event('change', { bubbles: true }));"
            "  return true;"
            "}"
        )
        ok = await self._bounded("set_baked_image_toggle", self.page.evaluate(script), timeout_s)
        if not ok:
            raise TimeoutError("AppDriver: set_baked_image_toggle: #use-baked-image not found in the DOM.")
        self.log(f"AppDriver: 'Use pre-built ComfyUI image' toggle set to {'ON' if on else 'OFF'}.")
        return True

    async def set_gpu(self, label_contains: str, timeout_s: float = 10.0) -> str:
        """Pick a GPU in the #gpu-select dropdown by matching its LABEL text.

        The frontend sends the selected option's VALUE (the RunPod gpu id) with
        every agent run as `user_gpu_id`, so a harness-set selection pins the
        pod's GPU exactly like a user picking from the dropdown. Matches on a
        SUBSTRING of the label (e.g. "RTX A5000") and dispatches a change event
        so the app's own handler runs. Returns the matched option's full label.
        """
        script = (
            "() => {"
            f"  const want = {label_contains!r}.toLowerCase();"
            "  const sel = document.querySelector('#gpu-select');"
            "  if (!sel) return null;"
            "  const opt = [...sel.options].find(o => (o.textContent || '').toLowerCase().includes(want));"
            "  if (!opt) return null;"
            "  sel.value = opt.value;"
            "  sel.dispatchEvent(new Event('change', { bubbles: true }));"
            "  return opt.textContent;"
            "}"
        )
        label = await self._bounded("set_gpu", self.page.evaluate(script), timeout_s)
        if label is None:
            raise TimeoutError(f"AppDriver: set_gpu: no #gpu-select option matching '{label_contains}'.")
        self.log(f"AppDriver: GPU pinned to '{label}' (was auto).")
        return label

    async def send_prompt(self, text: str, timeout_s: float = 20.0) -> bool:
        """Type the prompt into the chat box and click Send (Enter also works)."""
        await self._bounded("send_prompt.fill", self.page.fill("#assistant-input", text, timeout=timeout_s * 1000), timeout_s + 5)
        # JS-dispatched click: the send button can be outside Playwright's
        # viewport when the panel is in a transitional state.
        await self._js_click("send_prompt.click", "#assistant-send", timeout_s=10.0)
        self.log(f"AppDriver: prompt sent to the AI agent ({len(text)} chars).")
        return True

    async def trigger_experiment(self, focus: str = "", timeout_s: float = 20.0) -> bool:
        """Trigger an experiment the way a real user does.

        UI refinement (2026-09-26): the 🧪 Experiment header button was REMOVED
        from the UI, so this helper now replicates its behavior directly — it
        types the experiment request into the chat input and clicks Send (the
        exact message the old button produced). Blank focus = the default
        behavior (the AI picks from the guidelines' open questions)."""
        prompt = ("Run an experiment session. Focus for this batch: " + focus) if focus else "Run an experiment session."
        await self._bounded(
            "trigger_experiment.fill",
            self.page.fill("#assistant-input", prompt, timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        await self._js_click("trigger_experiment.send", "#assistant-send", timeout_s=10.0)
        self.log(f"AppDriver: experiment triggered via the chat input (focus: {focus or '(blank — default behavior)'}).")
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
        """Click the 'Approve Plan' button on the SERVER approval card.

        CRITICAL: the agent-readonly plan card (renderPlanCard) ALSO contains an
        'Approve Plan' button. Its `hidden` attribute is OVERRIDDEN by the CSS
        rule `.action-buttons { display: flex }` (style.css), so it is VISIBLE
        and Playwright's `button:visible` would click the WRONG one — triggering
        the legacy client-side plan executor instead of approving the server
        AgentLoop's plan (seen live 2026-09-20: the run stayed 'awaiting_approval'
        while the legacy executor created the pod). The real approval card from
        handleAgentApproval has class "action-card" WITHOUT "agent-readonly", so
        we target that specifically.
        """
        await self._bounded(
            "click_approve_plan",
            self.page.locator(".action-card:not(.agent-readonly) button:has-text('Approve Plan')").first.click(timeout=timeout_s * 1000),
            timeout_s + 5,
        )
        self.log("AppDriver: clicked 'Approve Plan' (server approval card).")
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
        """Click the first VISIBLE + ENABLED 'Approve Step' button.

        BUG FIX (2026-09-20, seen live in the harness run): the old code
        clicked `.first` on the "Approve Step" locator. After a card is
        approved, its button stays in the DOM but becomes DISABLED (still
        visible), so `.first` returned the stale disabled button and
        Playwright's click timed out — the NEXT card's approval was never
        clicked. Now we find the first button that is BOTH visible and enabled
        and click it via JS dispatch (the messages box is scrollable, so a
        plain Playwright click can fail with "element is outside of the
        viewport").
        """
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            clicked = await self._bounded(
                "click_approve_step.find",
                self.page.evaluate(
                    """() => {
                        const btns = [...document.querySelectorAll('button')]
                            .filter(b => b.textContent.includes('Approve Step'));
                        const target = btns.find(b =>
                            !b.disabled &&
                            b.offsetWidth > 0 && b.offsetHeight > 0 &&
                            getComputedStyle(b).visibility !== 'hidden');
                        if (!target) return false;
                        target.click();
                        return true;
                    }"""
                ),
                5.0,
            )
            if clicked:
                self.log("AppDriver: clicked 'Approve Step' (first visible+enabled).")
                return True
            await asyncio.sleep(0.5)
        raise TimeoutError(
            f"AppDriver: click_approve_step: no visible+enabled 'Approve Step' button within {timeout_s}s."
        )

    async def set_model_via_ui(self, model_id: str, timeout_s: float = 10.0) -> bool:
        """Set the AI model through the app's own hamburger-menu dropdown.

        UI change (2026-09-27): the model selector moved INSIDE the hamburger
        menu (the ⚙ gear button was removed). This is BEST-EFFORT — the caller
        always does the authoritative server-side set (POST /api/assistant/model).

        USER FEEDBACK 2026-09-28: the menu MUST be closed again after the model
        is set — leaving it open covered the AI panel in the verification
        screenshots. The `.open` class is removed in a `finally` so the menu
        always closes, even if the select failed.
        """
        try:
            # Open the menu (it opens on hover; add the .open class to force it).
            await self.page.evaluate(
                "() => { const m = document.getElementById('assistant-menu'); if (m) m.classList.add('open'); }"
            )
            await asyncio.sleep(0.3)
            await self._bounded(
                "set_model_via_ui.select",
                self.page.wait_for_selector("#assistant-model-select", state="visible", timeout=timeout_s * 1000),
                timeout_s + 3,
            )
            await self._bounded(
                "set_model_via_ui.choose",
                self.page.select_option("#assistant-model-select", model_id, timeout=timeout_s * 1000),
                timeout_s + 3,
            )
            self.log(f"AppDriver: AI model set via the UI dropdown to {model_id}.")
            return True
        except Exception as e:  # noqa: BLE001
            self.log(f"AppDriver: UI model dropdown unavailable ({e}) — relying on the server-side set.")
            return False
        finally:
            # Close the menu so it never covers the AI panel (user feedback).
            try:
                await self.page.evaluate(
                    "() => { const m = document.getElementById('assistant-menu'); if (m) m.classList.remove('open'); }"
                )
                await asyncio.sleep(0.2)
            except Exception:  # noqa: BLE001
                pass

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

    # -- UI-overhaul helpers (2026-09-26) ------------------------------------
    async def switch_view(self, view: str, timeout_s: float = 10.0) -> bool:
        """Switch the center view via the icon rail (chat|gallery|queue|library|system)."""
        await self._js_click(f"switch_view:{view}", f'.rail-btn[data-view="{view}"]', timeout_s)
        await asyncio.sleep(0.4)  # let the cross-fade finish before a screenshot
        self.log(f"AppDriver: switched to the '{view}' view.")
        return True

    async def open_drawer(self, drawer_id: str, timeout_s: float = 10.0) -> bool:
        """Open a drawer.

        UI refinement (2026-09-26): the rail ▲ (Launch settings) button was
        REMOVED and its contents MOVED into the System view; the ⚙ (Manual mode)
        button was also REMOVED. So 'launch-drawer' now switches to the System
        view, and 'manual-drawer' is opened directly via JS (the drawer element
        still exists)."""
        if drawer_id == "launch-drawer":
            await self.switch_view("system", timeout_s)
            self.log("AppDriver: 'launch-drawer' → switched to the System view (Launch settings card).")
            return True
        await self._bounded(
            f"open_drawer:{drawer_id}",
            self.page.evaluate(
                """() => {
                    const d = document.getElementById('manual-drawer');
                    if (!d) return false;
                    d.hidden = false;
                    requestAnimationFrame(() => d.classList.add('open'));
                    return true;
                }"""
            ),
            timeout_s + 3,
        )
        await asyncio.sleep(0.5)  # let the slide-in finish before a screenshot
        self.log(f"AppDriver: opened the '{drawer_id}' drawer directly.")
        return True

    async def close_drawer(self, drawer_id: str, timeout_s: float = 10.0) -> bool:
        """Close a drawer via its ✕ button (the launch drawer no longer exists)."""
        if drawer_id == "launch-drawer":
            return True
        await self._js_click(f"close_drawer:{drawer_id}", "#manual-drawer-close", timeout_s)
        await asyncio.sleep(0.5)
        return True

    async def open_diagnostics(self, tab: str = "app", timeout_s: float = 10.0) -> bool:
        """Open the Diagnostics window (app log or pod log tab)."""
        await self._js_click("open_diagnostics", "#btn-open-logs", timeout_s)
        await asyncio.sleep(0.4)
        if tab == "pod":
            await self._js_click("open_diagnostics.pod", "#diag-tab-pod", timeout_s)
            await asyncio.sleep(0.3)
        self.log(f"AppDriver: opened the Diagnostics window ({tab} tab).")
        return True

    async def has_selector(self, selector: str, timeout_s: float = 5.0) -> bool:
        """True when at least one element matches the CSS selector (never raises).

        Used by the UI-verification screenshots (2026-09-28) to decide whether a
        thinking block / fetch card is present before trying to expand it.
        """
        try:
            n = await self._bounded("has_selector", self.page.locator(selector).count(), timeout_s)
            return int(n) > 0
        except Exception:  # noqa: BLE001
            return False

    async def click_selector(self, selector: str, last: bool = False, timeout_s: float = 10.0) -> bool:
        """JS-dispatch a click on the FIRST (or LAST) element matching a selector.

        WHY JS: the assistant panel is `position: fixed` and its interactive
        elements can sit outside Playwright's viewport (see _js_click). A
        JS-dispatched click bypasses the viewport check and the app's handlers
        fire normally. `last=True` targets the most recent match (e.g. the
        newest thinking block in a multi-turn conversation).
        """
        idx = "els.length - 1" if last else "0"
        script = (
            "() => {"
            f"  const els = document.querySelectorAll({selector!r});"
            "  if (!els.length) return false;"
            f"  const el = els[{idx}];"
            "  el.click(); return true;"
            "}"
        )
        ok = await self._bounded("click_selector", self.page.evaluate(script), timeout_s)
        self.log(f"AppDriver: JS-clicked {selector}{' (last)' if last else ''} -> {ok}.")
        return bool(ok)

    # -- reference pictures (user request 2026-10-02) -------------------------
    # The reference-image feature could NOT be tested before these helpers
    # existed: no case could attach a photo to the chat box. They drive the REAL
    # UI — the 🖼 button, the picker overlay, the hidden <input type=file>, and
    # the mode button that cycles start / face / pose / person.

    async def set_reference_mode(self, mode: str, timeout_s: float = 10.0) -> bool:
        """Cycle the chip's mode button until the app is in `mode`.

        The chip cycles start -> face -> pose -> person -> start, so this clicks
        at most 4 times. Reads state.referenceMode back out of the page, so it
        verifies the result instead of assuming the click landed.
        """
        want = str(mode or "start")
        for _ in range(5):
            got = await self.get_app_state("referenceMode")
            if got == want:
                self.log(f"AppDriver: reference mode is '{got}'.")
                return True
            await self._js_click("set_reference_mode", "#assistant-reference-mode", timeout_s)
            await asyncio.sleep(0.35)
        got = await self.get_app_state("referenceMode")
        self.log(f"AppDriver: FAILED to reach reference mode '{want}' (still '{got}').")
        return False

    async def get_app_state(self, field: str) -> Any:
        """Read ONE field off the app's `state` object.

        WHY THIS EXISTS: app.js declares `const state = {...}` at the top level
        of a classic script, so `state` is a global LEXICAL binding — it is NOT
        on `window`. Reading `window.state` alone returns undefined and reading
        a bare `state` throws a ReferenceError, so this uses a typeof guard and
        returns the sentinel string UNREADABLE when it cannot find it. A silent
        empty result would make a case PASS for the wrong reason.
        """
        try:
            return await self._bounded(
                "get_app_state",
                self.page.evaluate(
                    """(field) => {
                        const s = (typeof state !== 'undefined') ? state
                                  : ((typeof window !== 'undefined' && window.state) ? window.state : null);
                        if (!s) return 'UNREADABLE';
                        const v = s[field];
                        return (v === undefined || v === null) ? '' : v;
                    }""",
                    field,
                ),
                10.0,
            )
        except Exception as exc:  # noqa: BLE001
            self.log(f"AppDriver: get_app_state('{field}') FAILED: {exc}")
            return "UNREADABLE"

    async def open_reference_picker(self, timeout_s: float = 10.0) -> bool:
        """Open the 🖼 reference picker the way a user does."""
        ok = await self._js_click("open_reference_picker", "#attach-add-image", timeout_s)
        await asyncio.sleep(0.6)
        shown = await self.has_selector("#reference-overlay:not([hidden])", 5.0)
        self.log(f"AppDriver: reference picker click={ok} visible={shown}.")
        return bool(shown)

    async def upload_reference_files(self, paths: list[str], timeout_s: float = 60.0) -> bool:
        """Upload local picture files through the picker's own file input.

        `paths` are absolute file paths on disk. The app base64s each file and
        POSTs it to /api/reference-images, exactly as the user does. Bounded
        because a large upload over the pod's proxy can be slow.
        """
        existing = [str(p) for p in (paths or [])]
        if not existing:
            return False
        await self.open_reference_picker()
        before = await self._reference_filenames()
        try:
            await self._bounded(
                "upload_reference_files",
                self.page.set_input_files("#reference-file", existing),
                timeout_s,
            )
        except Exception as exc:  # noqa: BLE001
            self.log(f"AppDriver: upload FAILED for {len(existing)} file(s): {exc}")
            return False
        # The app uploads asynchronously; wait for the store to grow.
        deadline = time.time() + timeout_s
        after = before
        while time.time() < deadline:
            await asyncio.sleep(1.0)
            after = await self._reference_filenames()
            if len(after) >= len(before) + len(existing):
                break
        added = [f for f in after if f not in before]
        self.log(f"AppDriver: uploaded {len(added)} new reference picture(s): {added}")
        return len(added) > 0

    async def _reference_filenames(self) -> list[str]:
        """The stored reference-picture filenames the app currently knows about.

        Same typeof guard as get_app_state: referenceImagesCache is a top-level
        `let`, so it is NOT on window.
        """
        try:
            return await self._bounded(
                "reference_filenames",
                self.page.evaluate(
                    """() => {
                        const c = (typeof referenceImagesCache !== 'undefined') ? referenceImagesCache : [];
                        return (c || []).map(i => i.filename);
                    }"""
                ),
                10.0,
            ) or []
        except Exception as exc:  # noqa: BLE001
            self.log(f"AppDriver: reading referenceImagesCache FAILED: {exc}")
            return []

    async def pick_reference_tiles(self, filenames: list[str], timeout_s: float = 15.0) -> bool:
        """Click the picker tiles whose title matches each filename, IN ORDER.

        The order matters: it is the face-slot order, so the tile click order is
        what decides which attached person lands on which face. Clicks by
        matching tile.title (the filename) rather than by index, because the
        grid is re-rendered on every pick and the indices shift.
        """
        wanted = [str(f) for f in (filenames or []) if str(f or "").strip()]
        if not wanted:
            return False
        await self.open_reference_picker()
        ok = True
        for name in wanted:
            clicked = await self._bounded(
                "pick_reference_tile",
                self.page.evaluate(
                    """(name) => {
                        // Match on data-filename (stable), NOT the title: the app
                        // rewrites the title of a CHOSEN tile ("This person is face
                        // 1 ..."), so a title match could never find — and so never
                        // deselect — an already-picked photo (seen live 2026-10-02).
                        const tiles = Array.from(document.querySelectorAll('#reference-grid .reference-tile'));
                        const t = tiles.find(el => el.dataset && el.dataset.filename === name)
                               || tiles.find(el => el.title === name)
                               || tiles.find(el => (el.title || '').startsWith(name));
                        if (!t) return false;
                        t.click();
                        return true;
                    }""",
                    name,
                ),
                timeout_s,
            )
            self.log(f"AppDriver: picked tile '{name}' -> {clicked}")
            ok = bool(clicked) and ok
            await asyncio.sleep(0.4)
        return ok

    async def reference_identities(self) -> list[str]:
        """The ORDERED people list the app will send with the next run."""
        got = await self.get_app_state("referenceIdentities")
        if got == "UNREADABLE":
            return []
        return list(got or [])

    async def reference_chip_text(self) -> str:
        """The chip's visible label — proves the UI actually shows the people."""
        try:
            return await self._bounded(
                "reference_chip_text",
                self.page.evaluate("() => { const el = document.getElementById('assistant-reference-name'); return el ? el.textContent.trim() : ''; }"),
                10.0,
            ) or ""
        except Exception:  # noqa: BLE001
            return ""

    async def close_reference_picker(self) -> bool:
        ok = await self._js_click("close_reference_picker", "#reference-close", 10.0)
        await asyncio.sleep(0.3)
        return bool(ok)
        if not ok:
            raise TimeoutError(f"AppDriver: click_selector: no element matching {selector}.")
        return True

    async def scroll_into_view(self, selector: str, last: bool = False, timeout_s: float = 5.0) -> bool:
        """Scroll the FIRST (or LAST) matching element into the viewport center.

        The messages pane auto-scrolls to the bottom, so a thinking block or
        fetch card near the top of a turn can be off-screen when a full-window
        screenshot is taken. This brings it back into view first.
        """
        idx = "els.length - 1" if last else "0"
        script = (
            "() => {"
            f"  const els = document.querySelectorAll({selector!r});"
            "  if (!els.length) return false;"
            f"  const el = els[{idx}];"
            "  el.scrollIntoView({block: 'center'}); return true;"
            "}"
        )
        try:
            return bool(await self._bounded("scroll_into_view", self.page.evaluate(script), timeout_s))
        except Exception:  # noqa: BLE001
            return False

    async def screenshot(self, name: str, timeout_s: float = 20.0) -> str:
        """Capture a full-window PNG of the app and return its path.

        WHY THIS EXISTS (UI overhaul 2026-09-26): this is how the AI CODER can
        SEE the app exactly as the user does. Playwright screenshots the real
        page over the same CDP connection the driver already uses, so the
        pixels are the actual app window. Files land in
        scripts/test/results/screenshots/ and can be opened directly.
        """
        import os
        out_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "screenshots"
        )
        os.makedirs(out_dir, exist_ok=True)
        safe = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(name)) or "shot"
        path = os.path.join(out_dir, f"{safe}.png")
        await self._bounded("screenshot", self.page.screenshot(path=path, full_page=False), timeout_s)
        self.log(f"AppDriver: screenshot saved — {path}")
        return path

    async def screenshot_element(self, selector: str, name: str, timeout_s: float = 20.0) -> str:
        """Capture ONE element (e.g. the assistant panel) as its own PNG.

        WHY: on a 4K window a full-window screenshot makes a small chip or a
        numbered badge impossible to judge (2026-10-02, harness refimg_store —
        the chip tray was off to the right and unreadable). Returns '' when the
        element is not there; never raises.
        """
        import os
        out_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "screenshots"
        )
        os.makedirs(out_dir, exist_ok=True)
        safe = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(name)) or "shot"
        path = os.path.join(out_dir, f"{safe}.png")
        try:
            loc = self.page.locator(selector).first
            if await self._bounded("element_visible", loc.is_visible(), 10.0) is not True:
                return ""
            await self._bounded("screenshot_element", loc.screenshot(path=path), timeout_s)
            self.log(f"AppDriver: element screenshot saved — {path}")
            return path
        except Exception as exc:  # noqa: BLE001
            self.log(f"AppDriver: element screenshot for '{selector}' failed (non-fatal): {exc}")
            return ""

    async def _mark_harness(self, pg) -> None:
        """ACTOR TAGGING (2026-12-24): the window is NOT tagged for the whole run. Instead every
        Playwright action (click, fill, press, evaluate, mouse, keyboard...) is wrapped so the page
        flag window.__crdActor is 'harness' only while that action runs (plus a short grace so the
        click handler's request is still tagged); real user clicks in between stay 'user'."""
        _ACTOR_STATE["page"] = pg
        _install_actor_patch(self.log)
        try:
            await _ORIG_EVAL(pg, "() => { window.__crdActor = 'user'; }")
            self.log("AppDriver: harness actions are tagged per action (window.__crdActor='harness' only while the harness acts); the user's own clicks stay 'user'.")
        except Exception as e:  # noqa: BLE001
            self.log(f"AppDriver: could not initialise actor tagging ({e}); actions will show as 'user' in the app log.")

    async def close(self) -> None:
        try:
            if self.page and self.mode == "webview2":
                _ACTOR_STATE["page"] = None
                await _ORIG_EVAL(self.page, "() => { window.__crdActor = 'user'; }")
                self.log("AppDriver: actor tagging stopped; the window stays 'user'.")
        except Exception:
            pass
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

# live timing: wrap every public helper action (scripts/test/live.py)
try:
    import live as _live
    _live.instrument(__name__)
except Exception:  # noqa: BLE001
    pass
