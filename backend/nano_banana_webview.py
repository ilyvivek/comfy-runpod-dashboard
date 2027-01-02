"""In-app WebView2 driver for Nano Banana (Gemini Web).

Runs each Gemini generation in its own hidden pywebview WebView2 child window
inside the dashboard process, sharing WEBVIEW_DATA_DIR cookies so Google
Sign-In persists across sessions without launching an external Chrome process.
"""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime
import json
import logging
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
import uuid

import webview

from backend.config import OUTPUT_DIR
from backend.data_paths import data_dir

logger = logging.getLogger("NanoBananaWebView")

GEMINI_URL = "https://gemini.google.com/app"

_STATUS_CACHE: dict[str, Any] | None = None
_STATUS_CACHE_TS: float = 0.0
_STATUS_CACHE_TTL_S = 120.0


def _models_cache_path() -> Path:
    return data_dir() / "nano_banana_models.json"


def get_cached_status() -> dict[str, Any] | None:
    """Return the most recent cached Gemini Web status, if any."""
    return _STATUS_CACHE


_NOISE_MODEL_LABELS = (
    "upload files",
    "add from drive",
    "share conversation",
    "unpin",
    "rename",
    "mark as unread",
    "add to notebook",
    "delete",
)


def _is_noise_model_label(label: str) -> bool:
    low = label.lower()
    return any(tok in low for tok in _NOISE_MODEL_LABELS)


def _normalize_cached_models(items: list[Any]) -> list[Any]:
    out: list[Any] = []
    for m in items:
        if isinstance(m, dict):
            label = str(m.get("label") or "").strip()
            if not label or _is_noise_model_label(label):
                continue
            children = [
                str(c).strip()
                for c in (m.get("children") or [])
                if str(c).strip() and not _is_noise_model_label(str(c).strip())
            ]
            entry: dict[str, Any] = {"label": label}
            if children:
                entry["children"] = children
            out.append(entry)
        else:
            s = str(m).strip()
            if s and not _is_noise_model_label(s):
                out.append(s)
    return out


def get_cached_models() -> list[Any]:
    """Return cached Gemini Web model names or structured menu groups."""
    if _STATUS_CACHE and isinstance(_STATUS_CACHE.get("available_models"), list):
        return _normalize_cached_models(_STATUS_CACHE["available_models"])
    p = _models_cache_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return _normalize_cached_models(data)
        except Exception:
            pass
    return []


def _embed_nano_banana_metadata(png_path: Path, meta: dict[str, Any]) -> None:
    """Embed nano_banana_meta JSON into a saved PNG while preserving existing chunks."""
    try:
        from PIL import Image, PngImagePlugin

        with Image.open(png_path) as img:
            meta.setdefault("width", img.width)
            meta.setdefault("height", img.height)
            try:
                meta.setdefault("file_size", png_path.stat().st_size)
            except OSError:
                pass
            pnginfo = PngImagePlugin.PngInfo()
            for k, v in (img.info or {}).items():
                if k == "nano_banana_meta":
                    continue
                if isinstance(v, str):
                    pnginfo.add_text(str(k), v)
            pnginfo.add_text("nano_banana_meta", json.dumps(meta, ensure_ascii=False))
            img.save(png_path, format="PNG", pnginfo=pnginfo)
        logger.info("[NanoBananaWebView] Embedded nano_banana_meta into %s", png_path.name)
    except Exception as exc:
        logger.warning("[NanoBananaWebView] Could not embed PNG metadata into %s: %s", png_path, exc)


_SIGNIN_WIN_LOCK = threading.Lock()
_MAX_CONCURRENT_WINDOWS = 3
_WINDOW_SEM = threading.Semaphore(_MAX_CONCURRENT_WINDOWS)
_CREATE_WINDOW_LOCK = threading.Lock()
_SIGNIN_WIN: Any = None


def _ensure_signin_window() -> Any:
    """Open or show the visible WebView2 window for Google Sign-In."""
    global _SIGNIN_WIN
    with _SIGNIN_WIN_LOCK:
        if _SIGNIN_WIN is not None:
            try:
                _SIGNIN_WIN.show()
                return _SIGNIN_WIN
            except Exception:
                _SIGNIN_WIN = None
        win = webview.create_window(
            "Gemini — Sign In",
            GEMINI_URL,
            width=1024,
            height=768,
            hidden=False,
        )

        def _on_closing() -> bool:
            global _SIGNIN_WIN
            with _SIGNIN_WIN_LOCK:
                _SIGNIN_WIN = None
            return True

        try:
            win.events.closing += _on_closing
        except Exception:
            pass
        _SIGNIN_WIN = win
        return win


async def open_browser() -> dict[str, Any]:
    """Open or bring to front the visible WebView2 Gemini window for sign-in."""
    try:
        _ensure_signin_window()
        return {"ok": True, "browser": "webview2", "url": GEMINI_URL}
    except Exception as exc:
        logger.warning("[NanoBananaWebView] open_browser failed: %s", exc)
        return {"ok": False, "browser": "webview2", "error": str(exc)}


async def close_browser() -> dict[str, Any]:
    """Close the visible sign-in WebView2 window and clear status cache."""
    global _SIGNIN_WIN, _STATUS_CACHE, _STATUS_CACHE_TS
    with _SIGNIN_WIN_LOCK:
        win = _SIGNIN_WIN
        _SIGNIN_WIN = None
    if win is not None:
        try:
            win.destroy()
        except Exception:
            pass
    _STATUS_CACHE = None
    _STATUS_CACHE_TS = 0.0
    return {"ok": True, "browser": "webview2"}


_JS_CHECK_STATE = r"""
(() => {
  const host = (location.hostname || '').toLowerCase();
  const isAuthHost = host.includes('accounts.google.com');
  const serviceLoginLink = document.querySelector('a[href*="accounts.google.com/ServiceLogin"]');
  const signInControls = Array.from(document.querySelectorAll('a, button'));
  const hasVisibleSignInControl = signInControls.some((el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const text = (el.innerText || el.textContent || '').trim();
    const aria = (el.getAttribute('aria-label') || '').trim();
    return /^sign\s*in$/i.test(text) || /^sign\s*in$/i.test(aria);
  });
  const isSignedOut = isAuthHost || Boolean(serviceLoginLink) || hasVisibleSignInControl;
  const editor = document.querySelector('div[contenteditable="true"], rich-textarea .ql-editor, textarea[aria-label*="prompt" i]');
  const signedIn = Boolean(editor) && !isSignedOut;
  const modelBtn = document.querySelector('button[data-test-id="bard-mode-menu-button"], button[aria-label*="model" i], [data-test-id="model-selector"]');
  const detectedModel = modelBtn ? (modelBtn.innerText || modelBtn.textContent || '').trim().split('\n')[0] : '';
  return {
    signed_in: signedIn,
    is_signed_out: isSignedOut,
    has_editor: Boolean(editor),
    url: location.href,
    detected_model: detectedModel,
  };
})()
"""

_JS_ADAPTIVE_SETUP_AND_SUBMIT = r"""
(async (opts) => {
  const waitFor = (checkFn, timeoutMs = 3000) =>
    new Promise((resolve) => {
      try {
        const first = checkFn();
        if (first) return resolve(first);
      } catch (_) {}
      let settled = false;
      let timer = null;
      let rafId = null;
      const done = (val) => {
        if (settled) return;
        settled = true;
        if (rafId !== null) cancelAnimationFrame(rafId);
        try { observer.disconnect(); } catch (_) {}
        if (timer) clearTimeout(timer);
        resolve(val);
      };
      const scheduleCheck = () => {
        if (rafId !== null || settled) return;
        rafId = requestAnimationFrame(() => {
          rafId = null;
          if (settled) return;
          try {
            const res = checkFn();
            if (res) done(res);
          } catch (_) {}
        });
      };
      const observer = new MutationObserver(scheduleCheck);
      try {
        observer.observe(document.body || document.documentElement, {
          childList: true,
          subtree: true,
          attributes: true,
        });
      } catch (_) {}
      timer = setTimeout(() => {
        try { done(checkFn() || null); } catch (_) { done(null); }
      }, timeoutMs);
    });
  const waitForMutation = (timeoutMs = 200) =>
    new Promise((resolve) => {
      let settled = false;
      let timer = null;
      const done = () => {
        if (settled) return;
        settled = true;
        try { observer.disconnect(); } catch (_) {}
        if (timer) clearTimeout(timer);
        resolve();
      };
      const observer = new MutationObserver(() => done());
      try {
        observer.observe(document.body || document.documentElement, {
          childList: true,
          subtree: true,
          attributes: true,
        });
      } catch (_) {}
      timer = setTimeout(done, timeoutMs);
    });
  const optsObj = opts || {};
  let tempChatDone = !optsObj.newChat;
  let sidebarClosed = false;
  let imageModeDone = false;
  let modelDone = false;
  let modelSkipped = false;
  let lastEditorFocusTs = 0;
  let readyWithoutModelTs = 0;
  let modelDiagButtons = [];
  let promptTyped = false;
  let busy = false;
  const startTs = Date.now();
  const maxWaitMs = 25000;
  const timings = {
    prompt_ms: 0,
    temp_ms: 0,
    sidebar_ms: 0,
    model_ms: 0,
    model_find_ms: 0,
    model_pick_ms: 0,
    model_think_ms: 0,
    model_btn_text: '',
    img_ms: 0,
    send_ms: 0,
    total_ms: 0,
  };

  const findEditor = () =>
    document.querySelector('div[contenteditable="true"], rich-textarea .ql-editor, textarea[aria-label*="prompt" i]');

  const getEditorLen = () => {
    const ed = findEditor();
    return ed ? (ed.innerText || ed.value || '').trim().length : 0;
  };

  const setEditorPrompt = (editor, text) => {
    if (!editor) return;
    const val = text || '';
    if (editor.tagName === 'TEXTAREA' || editor.tagName === 'INPUT') {
      editor.value = '';
      editor.dispatchEvent(new Event('input', { bubbles: true }));
      editor.value = val;
      editor.dispatchEvent(new Event('input', { bubbles: true }));
    } else {
      editor.replaceChildren();
      editor.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward', data: '' }));
      editor.textContent = val;
      editor.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: val }));
    }
  };

  const sendEscape = () => {
    try {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
    } catch (e) {}
  };

  const dismissOverlayIfOpen = async () => {
    if (document.querySelector('.cdk-overlay-backdrop-showing, .cdk-overlay-pane [role="menu"]')) {
      sendEscape();
      await waitFor(() => !document.querySelector('.cdk-overlay-backdrop-showing, .cdk-overlay-pane [role="menu"]'), 1000);
    }
  };

  while (Date.now() - startTs < maxWaitMs) {
    if (!busy) {
      busy = true;
      try {
        // 1. Prompt typing (can run in any order as soon as editor is present)
        if (!promptTyped) {
          const t0 = Date.now();
          const editor = findEditor();
          if (editor) {
            if (optsObj.refBase64 && optsObj.refName) {
              try {
                const bin = atob(optsObj.refBase64);
                const bytes = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                const file = new File([bytes], optsObj.refName, { type: optsObj.refMime || 'image/png' });
                const dt = new DataTransfer();
                dt.items.add(file);
                const fileInput = document.querySelector('input[type="file"]');
                if (fileInput) {
                  fileInput.files = dt.files;
                  fileInput.dispatchEvent(new Event('change', { bubbles: true }));
                  await waitFor(() => document.querySelector('img[src^="blob:"], img[src^="data:"], [data-test-id*="image-preview"], .image-preview, mat-chip, [aria-label*="Remove" i]'), 2500);
                } else {
                  editor.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }));
                  await waitFor(() => document.querySelector('img[src^="blob:"], img[src^="data:"], [data-test-id*="image-preview"], .image-preview, mat-chip, [aria-label*="Remove" i]'), 2500);
                }
              } catch (e) {}
            }
            setEditorPrompt(editor, optsObj.prompt || '');
            promptTyped = true;
            timings.prompt_ms += Date.now() - t0;
          }
        }

        // 2. Temporary chat (can run in any order)
        if (!tempChatDone) {
          const t0 = Date.now();
          if (document.querySelector('button[aria-label="Turn off temporary chat" i]')) {
            tempChatDone = true;
          } else {
            let tempBtn = document.querySelector('button[aria-label*="Temporary chat" i], button[data-test-id="temp-chat-button"], [aria-label*="Temporary chat" i]');
            if (!tempBtn) {
              const menuBtn = document.querySelector('button[aria-label*="Main menu" i], button[data-test-id="side-nav-menu-button"]');
              if (menuBtn) {
                menuBtn.click();
                tempBtn = await waitFor(() => document.querySelector('button[aria-label*="Temporary chat" i], button[data-test-id="temp-chat-button"], [aria-label*="Temporary chat" i]'), 2500);
              }
            }
            if (tempBtn) {
              tempBtn.click();
              await waitFor(() => document.querySelector('button[aria-label="Turn off temporary chat" i]'), 2500);
              tempChatDone = true;
            }
          }
          timings.temp_ms += Date.now() - t0;
        }

        // 2b. Auto-close left sidebar (past chats) once tempChatDone is true
        if (tempChatDone && !sidebarClosed) {
          const t0 = Date.now();
          const expandedNav = document.querySelector('.sidenav-with-history-container.expanded');
          if (expandedNav) {
            const closeBtn = document.querySelector('button[aria-label*="Close sidebar" i], button[aria-label*="Main menu" i], button[data-test-id="side-nav-menu-button"]');
            if (closeBtn) {
              closeBtn.click();
              await waitFor(() => !document.querySelector('.sidenav-with-history-container.expanded') || Boolean(document.querySelector('button[aria-label="Open sidebar"]')), 2000);
            }
            const stillExpanded = document.querySelector('.sidenav-with-history-container.expanded');
            const openBtn = document.querySelector('button[aria-label="Open sidebar"]');
            if (!stillExpanded || openBtn) {
              sidebarClosed = true;
            }
          } else {
            sidebarClosed = true;
          }
          timings.sidebar_ms += Date.now() - t0;
        }

        // 3. Model selector (only when modelMode or thinkingLevel is explicitly requested)
        if (!modelDone) {
          const t0 = Date.now();
          if (!optsObj.modelMode && !optsObj.thinkingLevel) {
            modelDone = true;
          } else {
            const findModelBtn = () => {
              const primary = Array.from(document.querySelectorAll('button[data-test-id="bard-mode-switcher"], button[data-test-id="bard-mode-menu-button"], button[aria-label*="mode picker" i], [data-test-id="model-selector"]')).find((el) => !el.closest('bard-sidenav, nav'));
              if (primary) return primary;
              const excludeRe = /send|stop|create image|upload|tools|microphone/i;
              const containers = document.querySelectorAll('input-container, .input-area-container, rich-textarea');
              for (const c of containers) {
                const btns = Array.from(c.querySelectorAll('button, [role="button"]'));
                for (const b of btns) {
                  if (b.offsetParent === null) continue;
                  const txt = (b.innerText || '').trim();
                  const aria = (b.getAttribute('aria-label') || '').trim();
                  const combined = `${txt} ${aria}`.trim();
                  if (!combined || excludeRe.test(combined)) continue;
                  if (/fast|thinking|pro|helium|flash|model/i.test(combined)) return b;
                }
              }
              return null;
            };
            const tFind0 = Date.now();
            let modelBtn = findModelBtn();
            if (!modelBtn && (Date.now() - lastEditorFocusTs >= 1200)) {
              lastEditorFocusTs = Date.now();
              const ed = findEditor();
              if (ed) {
                try { ed.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); } catch (_) {}
                try { ed.dispatchEvent(new MouseEvent('mouseup', { bubbles: true })); } catch (_) {}
                ed.click();
                ed.focus();
                try { ed.dispatchEvent(new Event('focus', { bubbles: true })); } catch (_) {}
                modelBtn = await waitFor(() => findModelBtn(), 1200);
              }
            }
            timings.model_find_ms += Date.now() - tFind0;
            if (modelBtn) {
              const getBtnText = (b) =>
                (b ? `${b.getAttribute('aria-label') || ''} ${b.innerText || ''}` : '').trim().toLowerCase();
              timings.model_btn_text = (modelBtn.innerText || modelBtn.getAttribute('aria-label') || '').trim().split('\n')[0];
              const modeLower = String(optsObj.modelMode || '').trim().toLowerCase();
              const thinkingLower = String(optsObj.thinkingLevel || '').trim().toLowerCase();
              if (!modeLower && !thinkingLower) {
                modelDone = true;
              } else {
                const parenMatch = modeLower.match(/\(([^)]+)\)/);
                const subToken = parenMatch ? parenMatch[1].trim() : '';
                const baseToken = modeLower.split('(')[0].trim();
                const matchesRequestedModel = (ariaStr) => {
                  const a = String(ariaStr || '').toLowerCase();
                  return (
                    !a ||
                    !modeLower ||
                    a.includes(modeLower) ||
                    (subToken && a.includes(subToken)) ||
                    (baseToken && a.includes(baseToken))
                  );
                };
                const initialAria = getBtnText(modelBtn);
                const alreadySelected = Boolean(modeLower && initialAria && matchesRequestedModel(initialAria));
                if (alreadySelected && !thinkingLower) {
                  modelDone = true;
                } else {
                  const noiseRe = /upload files|add from drive|share conversation|unpin|rename|mark as unread|add to notebook|delete/i;
                  const extractLabel = (el) => {
                    const lblEl = el.querySelector('.label');
                    const subEl = el.querySelector('.sublabel');
                    if (lblEl) {
                      const l = (lblEl.innerText || '').trim();
                      const s = subEl ? (subEl.innerText || '').trim() : '';
                      return s ? `${l} (${s})` : l;
                    }
                    return (el.innerText || el.getAttribute('aria-label') || '').trim().split('\n')[0].trim();
                  };
                  const getMenuItems = () =>
                    Array.from(document.querySelectorAll('.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], gem-menu[role="menu"] [role="menuitemradio"], gem-menu[role="menu"] [role="menuitem"], .cdk-overlay-pane [role="option"], .cdk-overlay-pane mat-option')).filter((el) => el.offsetParent !== null);

                  if (!alreadySelected && modeLower) {
                    const tPick0 = Date.now();
                    modelBtn.click();
                    let items = await waitFor(() => {
                      const arr = getMenuItems();
                      return arr.length ? arr : null;
                    }, 2500) || [];
                    if (!items.length) {
                      items = Array.from(document.querySelectorAll('[role="menuitemradio"], [role="menuitem"], [role="option"], mat-option, button[data-test-id*="mode"]'));
                    }
                    let matchedModelItem = null;
                    for (const el of items) {
                      const label = extractLabel(el);
                      if (!label || noiseRe.test(label)) continue;
                      const isThinkingMenu =
                        (el.getAttribute('role') === 'menuitem' && Boolean(el.querySelector('mat-icon[fonticon="arrow_right"], mat-icon[fonticon*="arrow"], mat-icon[fonticon*="chevron"]'))) ||
                        /thinking level/i.test(label);
                      if (!isThinkingMenu && label.toLowerCase().includes(modeLower)) {
                        matchedModelItem = el;
                        break;
                      }
                    }
                    if (matchedModelItem) {
                      if (matchedModelItem.getAttribute('aria-checked') !== 'true') {
                        matchedModelItem.click();
                        await waitFor(() => {
                          const b = findModelBtn();
                          const a = getBtnText(b);
                          return matchesRequestedModel(a);
                        }, 2000);
                      }
                    }
                    timings.model_pick_ms += Date.now() - tPick0;
                  }

                  if (thinkingLower) {
                    const tThink0 = Date.now();
                    let menuOpen = Boolean(document.querySelector('.cdk-overlay-pane [role="menu"], gem-menu[role="menu"]'));
                    if (!menuOpen) {
                      const reopenBtn = findModelBtn();
                      if (reopenBtn) {
                        reopenBtn.click();
                      }
                    }
                    const tMenu = await waitFor(() => {
                      const menuItems = getMenuItems();
                      return menuItems.find((el) => {
                        const lbl = extractLabel(el);
                        return (
                          /thinking level/i.test(lbl) ||
                          (el.getAttribute('role') === 'menuitem' && Boolean(el.querySelector('mat-icon[fonticon="arrow_right"], mat-icon[fonticon*="arrow"], mat-icon[fonticon*="chevron"]')))
                        );
                      }) || null;
                    }, 2500);
                    if (tMenu) {
                      tMenu.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }));
                      tMenu.click();
                      const matchedThinkingItem = await waitFor(() => {
                        const subItems = Array.from(document.querySelectorAll('.submenu-container [role="menuitemradio"], .cdk-overlay-pane [role="menuitemradio"], .submenu-container [role="menuitem"], .cdk-overlay-pane [role="option"]')).filter((sub) => sub.offsetParent !== null);
                        return subItems.find((sub) => {
                          const subLabel = extractLabel(sub);
                          return subLabel && !noiseRe.test(subLabel) && subLabel.toLowerCase().includes(thinkingLower);
                        }) || null;
                      }, 2000);
                      if (matchedThinkingItem && matchedThinkingItem.getAttribute('aria-checked') !== 'true') {
                        matchedThinkingItem.click();
                        await waitFor(() => !document.querySelector('.cdk-overlay-pane [role="menu"], .submenu-container [role="menuitemradio"]'), 1500);
                      }
                    }
                    timings.model_think_ms += Date.now() - tThink0;
                  }

                  await dismissOverlayIfOpen();
                  modelDone = true;
                }
              }
            }
          }
          timings.model_ms += Date.now() - t0;
        }

        // 4. Create Image mode (ONLY after tempChatDone === true)
        if (tempChatDone && !imageModeDone) {
          const t0 = Date.now();
          const isCreateImageActive = () =>
            Boolean(
              document.querySelector('button[aria-label="Deselect Images" i]') ||
              Array.from(document.querySelectorAll('button[aria-pressed="true"], [role="button"][aria-pressed="true"]')).find((el) =>
                /create image/i.test(el.innerText || el.getAttribute('aria-label') || '')
              )
            );
          if (isCreateImageActive()) {
            imageModeDone = true;
          } else {
            const directChip = Array.from(document.querySelectorAll('button, [role="button"]')).find((el) =>
              /create image/i.test(el.innerText || el.getAttribute('aria-label') || '')
            );
            if (directChip) {
              directChip.click();
              await waitFor(() => isCreateImageActive(), 2000);
              imageModeDone = true;
            } else {
              const toolsBtn = document.querySelector('button[aria-label="Upload & tools"], button[aria-label*="tools" i]');
              if (toolsBtn) {
                toolsBtn.click();
                const findCreateImageItem = () =>
                  Array.from(document.querySelectorAll('gem-menu-item[role="menuitemcheckbox"], [role="menuitemcheckbox"], .gem-menu-item-label, [role="menuitem"]')).find((el) =>
                    /create image/i.test(el.innerText || el.getAttribute('aria-label') || '')
                  ) || document.querySelector('mat-icon[data-mat-icon-name="image_create"]')?.closest('button, [role="menuitem"], [role="menuitemcheckbox"]');
                const createImgItem = await waitFor(() => findCreateImageItem(), 2000);
                if (createImgItem) {
                  createImgItem.click();
                  await waitFor(() => isCreateImageActive(), 1500);
                }
                await dismissOverlayIfOpen();
                imageModeDone = true;
              }
            }
          }
          timings.img_ms += Date.now() - t0;
        }
      } finally {
        busy = false;
      }
    }

    const allDone = tempChatDone && imageModeDone && modelDone && promptTyped;
    if (allDone) {
      if (getEditorLen() === 0) {
        promptTyped = false;
        await waitForMutation(200);
        continue;
      }
      const tSend0 = Date.now();
      await dismissOverlayIfOpen();
      const ed = findEditor();
      let curText = ed ? (ed.innerText || ed.value || '').trim() : '';
      const expectedPrefix = String(optsObj.prompt || '').trim().slice(0, 40);
      if (ed && expectedPrefix && !curText.startsWith(expectedPrefix)) {
        setEditorPrompt(ed, optsObj.prompt || '');
        await waitFor(() => {
          const t = (ed.innerText || ed.value || '').trim();
          return t.startsWith(expectedPrefix);
        }, 1000);
        curText = (ed.innerText || ed.value || '').trim();
      }
      const sentPreview = curText.slice(0, 60);
      let lastMethod = 'none';
      let lastSendLabel = '';
      let lastSendDisabled = false;
      for (let attempt = 0; attempt < 4; attempt++) {
        const sendBtn = document.querySelector('button.send-button, button[aria-label="Send message" i], button[data-test-id="send-button"]');
        lastSendLabel = sendBtn ? (sendBtn.getAttribute('aria-label') || sendBtn.innerText || '').trim() : '';
        lastSendDisabled = Boolean(sendBtn && sendBtn.disabled);
        if (sendBtn && !sendBtn.disabled) {
          sendBtn.click();
          lastMethod = 'click';
          await waitFor(() => getEditorLen() === 0 || Boolean(document.querySelector('button[aria-label*="Stop" i], button[data-test-id="stop-button"]')), 2000);
          if (getEditorLen() > 0) {
            const editor = findEditor();
            if (editor) {
              editor.focus();
              ['keydown', 'keypress', 'keyup'].forEach((evType) => {
                editor.dispatchEvent(new KeyboardEvent(evType, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true }));
              });
            }
            lastMethod = 'click+enter';
            await waitFor(() => getEditorLen() === 0 || Boolean(document.querySelector('button[aria-label*="Stop" i], button[data-test-id="stop-button"]')), 2000);
          }
        } else {
          const editor = findEditor();
          if (editor) {
            editor.focus();
            ['keydown', 'keypress', 'keyup'].forEach((evType) => {
              editor.dispatchEvent(new KeyboardEvent(evType, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true }));
            });
          }
          lastMethod = 'enter';
          await waitFor(() => getEditorLen() === 0 || Boolean(document.querySelector('button[aria-label*="Stop" i], button[data-test-id="stop-button"]')), 2000);
        }
        const stopBtn = document.querySelector('button[aria-label*="Stop" i], button[data-test-id="stop-button"]');
        if (getEditorLen() === 0 || Boolean(stopBtn)) {
          timings.send_ms = Date.now() - tSend0;
          timings.total_ms = Date.now() - startTs;
          return {
            ok: true,
            submitted: true,
            method: lastMethod,
            editor_len: getEditorLen(),
            send_label: lastSendLabel,
            send_disabled: lastSendDisabled,
            timings,
            tempChatDone,
            sidebarClosed,
            imageModeDone,
            modelDone,
            modelSkipped,
            model_diag: modelDiagButtons,
            promptTyped,
            sent_preview: sentPreview,
          };
        }
      }
      timings.send_ms = Date.now() - tSend0;
      timings.total_ms = Date.now() - startTs;
      return {
        ok: true,
        submitted: false,
        method: lastMethod,
        editor_len: getEditorLen(),
        send_label: lastSendLabel,
        send_disabled: lastSendDisabled,
        timings,
        tempChatDone,
        sidebarClosed,
        imageModeDone,
        modelDone,
        modelSkipped,
        model_diag: modelDiagButtons,
        sent_preview: sentPreview,
        promptTyped,
      };
    }
    await waitForMutation(200);
  }

  return {
    ok: false,
    error: promptTyped ? 'Timed out waiting for setup controls' : 'Prompt editor not found',
    tempChatDone,
    sidebarClosed,
    imageModeDone,
    modelDone,
    modelSkipped,
    model_diag: modelDiagButtons,
    promptTyped,
    editor_len: getEditorLen(),
  };
})
"""

_JS_POLL_GENERATION = r"""
(() => {
  const stopBtn = document.querySelector('button[aria-label*="Stop" i], button[data-test-id="stop-button"]');
  const imgs = Array.from(document.querySelectorAll('img')).filter((img) => {
    const src = img.src || '';
    const w = img.naturalWidth || img.width || 0;
    const h = img.naturalHeight || img.height || 0;
    if (w < 200 || h < 200) return false;
    return src.includes('googleusercontent.com') || src.startsWith('data:image/') || src.startsWith('blob:');
  });
  const lastImg = imgs.length ? imgs[imgs.length - 1] : null;
  const responses = Array.from(document.querySelectorAll('model-response, .model-response-text, message-content'));
  const lastText = responses.length ? (responses[responses.length - 1].innerText || '').trim() : '';
  const refused = /can't generate|cannot generate|unable to create|against.*policy|violates/i.test(lastText) && !lastImg;
  const editorEl = document.querySelector('div[contenteditable="true"], rich-textarea .ql-editor, textarea[aria-label*="prompt" i]');
  const editorLen = (editorEl?.innerText || editorEl?.value || '').trim().length;
  return {
    generating: Boolean(stopBtn),
    has_image: Boolean(lastImg),
    image_src: lastImg ? lastImg.src : '',
    refused,
    text: lastText.slice(0, 500),
    url: location.href,
    editor_len: editorLen,
  };
})()
"""

_JS_CLICK_DOWNLOAD = r"""
(async () => {
  const waitFor = (checkFn, timeoutMs = 3000) =>
    new Promise((resolve) => {
      try {
        const first = checkFn();
        if (first) return resolve(first);
      } catch (_) {}
      let settled = false;
      let timer = null;
      let rafId = null;
      const done = (val) => {
        if (settled) return;
        settled = true;
        if (rafId !== null) cancelAnimationFrame(rafId);
        try { observer.disconnect(); } catch (_) {}
        if (timer) clearTimeout(timer);
        resolve(val);
      };
      const scheduleCheck = () => {
        if (rafId !== null || settled) return;
        rafId = requestAnimationFrame(() => {
          rafId = null;
          if (settled) return;
          try {
            const res = checkFn();
            if (res) done(res);
          } catch (_) {}
        });
      };
      const observer = new MutationObserver(scheduleCheck);
      try {
        observer.observe(document.body || document.documentElement, {
          childList: true,
          subtree: true,
          attributes: true,
        });
      } catch (_) {}
      timer = setTimeout(() => {
        try { done(checkFn() || null); } catch (_) { done(null); }
      }, timeoutMs);
    });
  const isActionable = (el) => {
    if (!el || el.disabled) return false;
    const style = window.getComputedStyle(el);
    return style.display !== 'none';
  };

  // Find latest generated image (same criteria as _JS_POLL_GENERATION) and hover it
  // so Gemini renders/reveals its native overlay Download button even in hidden windows.
  const genImgs = Array.from(document.querySelectorAll('img')).filter((img) => {
    const src = img.currentSrc || img.src || '';
    const w = img.naturalWidth || img.width || 0;
    const h = img.naturalHeight || img.height || 0;
    return w >= 200 && h >= 200 && (
      src.includes('googleusercontent.com') ||
      src.startsWith('data:image/') ||
      src.startsWith('blob:')
    );
  });
  const latestImg = genImgs.length ? genImgs[genImgs.length - 1] : null;
  const directSelectors = [
    'button[aria-label*="Download" i]',
    '[data-test-id*="download" i]',
    'button[mattooltip*="Download" i]',
  ];
  const findDirectBtn = () => {
    for (const sel of directSelectors) {
      const btns = Array.from(document.querySelectorAll(sel)).filter(isActionable);
      if (btns.length) return btns[btns.length - 1];
    }
    return null;
  };
  if (latestImg) {
    const hoverTargets = [latestImg, latestImg.parentElement, latestImg.parentElement && latestImg.parentElement.parentElement].filter(Boolean);
    for (const target of hoverTargets) {
      ['pointerenter', 'mouseenter', 'mouseover'].forEach((evType) => {
        target.dispatchEvent(new MouseEvent(evType, { bubbles: true, cancelable: true, view: window }));
      });
    }
    await waitFor(() => findDirectBtn(), 1500);
  }

  // 1. Try Gemini's native Download button on the generated image
  const directBtn = findDirectBtn();
  if (directBtn) {
    directBtn.click();
    return { ok: true, method: 'direct_button' };
  }

  // 2a. Fallback: overflow menu -> "Download image"
  const moreBtns = Array.from(
    document.querySelectorAll('button[aria-label*="More" i], button[aria-label*="options" i]')
  ).filter(isActionable);
  if (moreBtns.length) {
    moreBtns[moreBtns.length - 1].click();
    const dlItem = await waitFor(() => {
      const menuItems = Array.from(
        document.querySelectorAll('[role="gem-menu-item-content"], [role="menuitem"]')
      ).filter(isActionable);
      return menuItems.find((el) => /download image/i.test(el.innerText || el.getAttribute('aria-label') || '')) || null;
    }, 1500);
    if (dlItem) {
      dlItem.click();
      return { ok: true, method: 'overflow_menu' };
    }
  }

  // 2b. Fallback: lightbox -> "Download"
  if (latestImg) {
    latestImg.click();
    const lbDl = await waitFor(() => {
      const dialog = document.querySelector('[role="expansion-dialog"], .cdk-overlay-pane');
      const scope = dialog || document;
      const lbItems = Array.from(scope.querySelectorAll('[role="menuitem"], button')).filter(isActionable);
      return lbItems.find((el) => /\bdownload\b/i.test(el.innerText || el.getAttribute('aria-label') || '')) || null;
    }, 2000);
    if (lbDl) {
      lbDl.click();
      return { ok: true, method: 'lightbox' };
    }
  }

  return { ok: false, error: 'No native Gemini download button or menu found' };
})
"""


def _wait_window_loaded(win: Any, timeout: float = 30.0) -> bool:
    ev = threading.Event()

    def _on_loaded() -> None:
        ev.set()

    try:
        win.events.loaded += _on_loaded
    except Exception:
        time.sleep(2.5)
        return True
    return ev.wait(timeout=timeout)


async def get_status(force: bool = False) -> dict[str, Any]:
    """Check Gemini Web sign-in state and detected model."""
    global _STATUS_CACHE, _STATUS_CACHE_TS
    if not force and _STATUS_CACHE is not None and (time.monotonic() - _STATUS_CACHE_TS) < _STATUS_CACHE_TTL_S:
        return _STATUS_CACHE
    res: dict[str, Any] = {
        "ok": True,
        "signed_in": False,
        "detected_model": "",
        "available_models": get_cached_models(),
        "browser": "webview2",
        "error": None,
    }
    _STATUS_CACHE = res
    _STATUS_CACHE_TS = time.monotonic()
    return res


async def prepare_session(
    model_mode: str | None = None,
    new_chat: bool = False,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """Warm/check session status for Gemini Web."""
    return await get_status(force=True)


_JS_SCRAPE_MODELS = r"""
(async () => {
  const waitFor = (checkFn, timeoutMs = 4000) =>
    new Promise((resolve) => {
      try {
        const first = checkFn();
        if (first) return resolve(first);
      } catch (_) {}
      let settled = false;
      let timer = null;
      let rafId = null;
      const done = (val) => {
        if (settled) return;
        settled = true;
        if (rafId !== null) cancelAnimationFrame(rafId);
        try { observer.disconnect(); } catch (_) {}
        if (timer) clearTimeout(timer);
        resolve(val);
      };
      const scheduleCheck = () => {
        if (rafId !== null || settled) return;
        rafId = requestAnimationFrame(() => {
          rafId = null;
          if (settled) return;
          try {
            const res = checkFn();
            if (res) done(res);
          } catch (_) {}
        });
      };
      const observer = new MutationObserver(scheduleCheck);
      try {
        observer.observe(document.body || document.documentElement, {
          childList: true,
          subtree: true,
          attributes: true,
        });
      } catch (_) {}
      timer = setTimeout(() => {
        try { done(checkFn() || null); } catch (_) { done(null); }
      }, timeoutMs);
    });

  const findEditor = () =>
    document.querySelector('div[contenteditable="true"], rich-textarea .ql-editor, textarea[aria-label*="prompt" i]');

  const editor = await waitFor(() => findEditor(), 12000);
  if (!editor) {
    const signInBtn = document.querySelector('a[href*="accounts.google.com/ServiceLogin"], a[href*="ServiceLogin"]');
    return { ok: false, signedIn: false, error: signInBtn ? 'Not signed in to Gemini.' : 'Gemini editor did not load.' };
  }

  const findModelBtn = () => {
    const primary = Array.from(document.querySelectorAll('button[data-test-id="bard-mode-switcher"], button[data-test-id="bard-mode-menu-button"], button[aria-label*="mode picker" i], [data-test-id="model-selector"]')).find((el) => !el.closest('bard-sidenav, nav'));
    if (primary) return primary;
    const excludeRe = /send|stop|create image|upload|tools|microphone/i;
    const containers = document.querySelectorAll('input-container, .input-area-container, rich-textarea');
    for (const c of containers) {
      for (const b of c.querySelectorAll('button, [role="button"]')) {
        if (b.offsetParent === null) continue;
        const combined = `${(b.innerText || '').trim()} ${(b.getAttribute('aria-label') || '').trim()}`.trim();
        if (!combined || excludeRe.test(combined)) continue;
        if (/fast|thinking|pro|helium|flash|model/i.test(combined)) return b;
      }
    }
    return null;
  };

  let modelBtn = findModelBtn();
  if (!modelBtn) {
    editor.click();
    editor.focus();
    modelBtn = await waitFor(() => findModelBtn(), 2500);
  }
  if (!modelBtn) {
    return { ok: false, signedIn: true, error: 'Model picker button not found on Gemini.' };
  }

  modelBtn.click();
  const noiseRe = /upload files|add from drive|share conversation|unpin|rename|mark as unread|add to notebook|delete/i;
  let items = await waitFor(() => {
    const arr = Array.from(document.querySelectorAll('.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], gem-menu[role="menu"] [role="menuitemradio"], gem-menu[role="menu"] [role="menuitem"], .cdk-overlay-pane [role="option"], .cdk-overlay-pane mat-option')).filter((el) => el.offsetParent !== null);
    return arr.length ? arr : null;
  }, 3000) || [];
  if (!items.length) {
    items = Array.from(document.querySelectorAll('[role="menuitemradio"], [role="menuitem"], [role="option"], mat-option, button[data-test-id*="mode"]'));
  }

  const extractLabel = (el) => {
    const lblEl = el.querySelector('.label');
    const subEl = el.querySelector('.sublabel');
    if (lblEl) {
      const l = (lblEl.innerText || '').trim();
      const s = subEl ? (subEl.innerText || '').trim() : '';
      return s ? `${l} (${s})` : l;
    }
    return (el.innerText || el.getAttribute('aria-label') || '').trim().split('\n')[0].trim();
  };

  const seen = new Set();
  const scraped = [];
  for (const el of items) {
    const label = extractLabel(el);
    if (!label || seen.has(label) || noiseRe.test(label)) continue;
    seen.add(label);
    const isThinkingMenu =
      (el.getAttribute('role') === 'menuitem' && Boolean(el.querySelector('mat-icon[fonticon="arrow_right"], mat-icon[fonticon*="arrow"], mat-icon[fonticon*="chevron"]'))) ||
      /thinking level/i.test(label);
    const entry = { label: isThinkingMenu ? 'Thinking level' : label };
    if (isThinkingMenu) {
      el.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }));
      el.click();
      const subItems = await waitFor(() => {
        const arr = Array.from(document.querySelectorAll('.submenu-container [role="menuitemradio"], .cdk-overlay-pane [role="menuitemradio"], .submenu-container [role="menuitem"], .cdk-overlay-pane [role="option"]')).filter((sub) => sub.offsetParent !== null);
        return arr.length ? arr : null;
      }, 2000) || [];
      const children = [];
      for (const sub of subItems) {
        const subLabel = extractLabel(sub);
        if (!subLabel || seen.has(subLabel) || noiseRe.test(subLabel)) continue;
        seen.add(subLabel);
        children.push(subLabel);
      }
      if (children.length) entry.children = children;
    }
    scraped.push(entry);
  }
  return { ok: true, signedIn: true, models: scraped };
})
"""


def _eval_async_js_win(win: Any, async_fn_src: str, arg_obj: Any, timeout: float = 30.0) -> Any:
    """Execute an async JS function in WebView2 and poll until its Promise settles."""
    k = f"__nb_res_{uuid.uuid4().hex[:8]}"
    wrapper = (
        f"(function(){{window[{json.dumps(k)}]=({{done:false}});"
        f"Promise.resolve(({async_fn_src})({json.dumps(arg_obj)}))"
        f".then(function(v){{window[{json.dumps(k)}]=({{done:true,ok:true,value:v}});}})"
        f".catch(function(e){{window[{json.dumps(k)}]=({{done:true,ok:false,error:String(e&&e.message||e)}});}});}})()"
    )
    win.evaluate_js(wrapper)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            res = win.evaluate_js(f"window[{json.dumps(k)}]")
            if isinstance(res, dict) and res.get("done"):
                if not res.get("ok"):
                    raise RuntimeError(str(res.get("error") or "Async JS error"))
                return res.get("value")
            time.sleep(0.4)
        raise RuntimeError(f"Async JS timed out after {timeout:.0f}s")
    finally:
        try:
            win.evaluate_js(f"delete window[{json.dumps(k)}]")
        except Exception:
            pass


async def scrape_models() -> dict[str, Any]:
    """Open a hidden WebView2 window to Gemini, scrape available models + thinking levels, and cache them."""
    def _scrape_sync() -> dict[str, Any]:
        global _STATUS_CACHE, _STATUS_CACHE_TS
        import webview  # type: ignore

        _WINDOW_SEM.acquire()
        win = None
        try:
            loaded_ev = threading.Event()
            win = webview.create_window(
                "Gemini Model Scrape",
                GEMINI_URL,
                width=1100,
                height=860,
                x=-32000,
                y=-32000,
                hidden=True,
            )
            win.events.loaded += lambda: loaded_ev.set()
            loaded_ev.wait(timeout=20.0)
            res = _eval_async_js_win(win, _JS_SCRAPE_MODELS, {}, timeout=25.0) or {}
            if not res.get("ok"):
                err = str(res.get("error") or "Not signed in to Gemini. Open Gemini in Nano Banana settings to sign in.")
                return {"ok": False, "error": err}
            raw_models = res.get("models") or []
            norm_scraped = _normalize_cached_models(raw_models) if isinstance(raw_models, list) else []
            if norm_scraped:
                try:
                    p_cache = _models_cache_path()
                    p_cache.parent.mkdir(parents=True, exist_ok=True)
                    p_cache.write_text(json.dumps(norm_scraped, indent=2, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
                if isinstance(_STATUS_CACHE, dict):
                    _STATUS_CACHE["available_models"] = norm_scraped
                    _STATUS_CACHE_TS = time.monotonic()
            logger.info("[NanoBananaWebView] Scraped %d Gemini model option(s) on demand.", len(norm_scraped))
            return {"ok": True, "models": norm_scraped}
        except Exception as exc:
            logger.warning("[NanoBananaWebView] scrape_models failed: %s", exc)
            return {"ok": False, "error": str(exc)}
        finally:
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
            _WINDOW_SEM.release()

    return await asyncio.to_thread(_scrape_sync)


class NanoBananaWebViewSubagent:
    """Manages per-job hidden WebView2 worker windows for Nano Banana."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._counter = 0

    def show_job_window(self, job_id: str) -> dict[str, Any]:
        """Show the live WebView2 window for an active Nano Banana job."""
        with self._lock:
            job = self._jobs.get(job_id)
            win = job.get("window") if job else None
        if win is None:
            return {"ok": False, "error": "Job window is no longer active."}
        try:
            try:
                win.restore()
            except Exception:
                pass
            try:
                win.move(80, 60)
            except Exception:
                pass
            try:
                win.maximize()
            except Exception:
                pass
            win.show()
            return {"ok": True, "job_id": job_id}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _eval_async_js(self, win: Any, async_fn_src: str, arg_obj: Any, timeout: float = 30.0) -> Any:
        """Execute an async JS function in WebView2 and poll until its Promise settles."""
        return _eval_async_js_win(win, async_fn_src, arg_obj, timeout=timeout)

    def enqueue(
        self,
        prompt: str,
        user_request: str = "",
        aspect_ratio: str = "",
        model: str = "",
        thinking_level: str = "",
        reference_image: str | None = None,
        new_chat: bool = True,
        plan_index: int | None = None,
        output_dir: str | None = None,
        on_image_done: Callable[[dict[str, Any]], None] | None = None,
        on_job_failed: Callable[[dict[str, Any]], None] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Enqueue a Nano Banana generation in its own hidden WebView2 window."""
        now = datetime.now()
        day_dir = Path(output_dir) if output_dir else (data_dir() / "outputs" / now.strftime("%Y-%m-%d"))
        day_dir.mkdir(parents=True, exist_ok=True)
        job_id = f"nb_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        prefix = (
            f"{now.strftime('%H%M%S')}_nb_{plan_index + 1}"
            if plan_index is not None
            else f"{now.strftime('%H%M%S')}_nano_banana"
        )
        with self._lock:
            self._counter += 1
            job_num = self._counter
            self._jobs[job_id] = {
                "job_id": job_id,
                "job_num": job_num,
                "prompt": prompt,
                "model": model,
                "finished": False,
                "window": None,
            }

        t = threading.Thread(
            target=self._run_job_thread,
            kwargs={
                "job_id": job_id,
                "job_num": job_num,
                "prompt": prompt,
                "user_request": user_request,
                "aspect_ratio": aspect_ratio,
                "model": model,
                "thinking_level": thinking_level,
                "reference_image": reference_image,
                "new_chat": new_chat,
                "day_dir": day_dir,
                "prefix": prefix,
                "on_image_done": on_image_done,
                "on_job_failed": on_job_failed,
                "on_status": on_status,
            },
            daemon=True,
            name=f"NBWebView-{job_num}",
        )
        t.start()
        logger.info("[NanoBananaWebView] Enqueued job %s (#%d, model=%s)", job_id, job_num, model or "default")
        return job_id

    def _emit_status(self, cb: Callable[[dict[str, Any]], None] | None, job_id: str, stage: str, signed_in: bool = True) -> None:
        if cb is None:
            return
        try:
            cb({"job_id": job_id, "stage": stage, "signed_in": signed_in})
        except Exception:
            pass

    def _run_job_thread(
        self,
        *,
        job_id: str,
        job_num: int,
        prompt: str,
        user_request: str,
        aspect_ratio: str,
        model: str,
        thinking_level: str = "",
        reference_image: str | None,
        new_chat: bool,
        day_dir: Path,
        prefix: str,
        on_image_done: Callable[[dict[str, Any]], None] | None,
        on_job_failed: Callable[[dict[str, Any]], None] | None,
        on_status: Callable[[dict[str, Any]], None] | None,
    ) -> None:
        global _STATUS_CACHE, _STATUS_CACHE_TS
        win = None
        self._emit_status(on_status, job_id, "Waiting for open Gemini slot...")
        _WINDOW_SEM.acquire()
        try:
            from backend.nano_banana_settings import load_nano_banana_settings
            hide_gemini_window = bool(load_nano_banana_settings().get("hide_gemini_window", True))
            self._emit_status(on_status, job_id, "Opening Gemini...")
            if job_num > 1:
                time.sleep(0.5 * ((job_num - 1) % 4))
            with _CREATE_WINDOW_LOCK:
                if hide_gemini_window:
                    win = webview.create_window(
                        f"Gemini — Job #{job_num}",
                        GEMINI_URL,
                        width=1280,
                        height=900,
                        x=-32000,
                        y=-32000,
                        hidden=False,
                    )
                else:
                    win = webview.create_window(
                        f"Gemini — Job #{job_num}",
                        GEMINI_URL,
                        width=1280,
                        height=900,
                        hidden=False,
                        maximized=True,
                    )

            def _log_window_diag(stage: str) -> None:
                native_form = getattr(win, "native", None)
                native_ready = native_form is not None
                vis = None
                taskbar = None
                wstate = None
                loc = None
                opacity = None
                if native_form is not None:
                    try:
                        vis = getattr(native_form, "Visible", None)
                        taskbar = getattr(native_form, "ShowInTaskbar", None)
                        wstate = str(getattr(native_form, "WindowState", None))
                        loc = str(getattr(native_form, "Location", None))
                        opacity = getattr(native_form, "Opacity", None)
                    except Exception:
                        pass
                logger.info(
                    "[NanoBananaWebView] WindowDiag job_id=%s stage=%s hide_gemini_window=%s native_ready=%s Visible=%s ShowInTaskbar=%s WindowState=%s Location=%s Opacity=%s",
                    job_id,
                    stage,
                    hide_gemini_window,
                    native_ready,
                    vis,
                    taskbar,
                    wstate,
                    loc,
                    opacity,
                )

            _log_window_diag("create_window")

            if hide_gemini_window:
                try:
                    native_form = getattr(win, "native", None)

                    def _apply_toolwindow():
                        try:
                            handle = getattr(native_form, "Handle", None) if native_form is not None else None
                            if handle is not None:
                                hwnd = int(handle.ToInt64())
                                if hwnd:
                                    import ctypes
                                    GWL_EXSTYLE = -20
                                    WS_EX_TOOLWINDOW = 0x00000080
                                    WS_EX_APPWINDOW = 0x00040000
                                    ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                                    new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
                                    ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
                        except Exception:
                            pass

                    if native_form is not None and getattr(native_form, "InvokeRequired", False):
                        from System import Action
                        native_form.BeginInvoke(Action(_apply_toolwindow))
                    else:
                        _apply_toolwindow()
                except Exception:
                    pass

            def _on_shown_diag():
                _log_window_diag("events.shown")

            try:
                win.events.shown += _on_shown_diag
                win.events.loaded += lambda: _log_window_diag("events.loaded")
            except Exception:
                pass

            def _on_closing() -> bool:
                with self._lock:
                    j = self._jobs.get(job_id)
                    still_running = bool(j and not j.get("finished"))
                if still_running:
                    try:
                        win.hide()
                    except Exception:
                        pass
                    return False
                return True

            try:
                win.events.closing += _on_closing
            except Exception:
                pass

            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id]["window"] = win

            _wait_window_loaded(win, timeout=30.0)

            state = {}
            for _ in range(8):
                state = win.evaluate_js(_JS_CHECK_STATE) or {}
                if state.get("signed_in") or state.get("is_signed_out"):
                    break
                time.sleep(1.0)

            logger.info(
                "[NanoBananaWebView] Sign-in check: signed_in=%s has_editor=%s is_signed_out=%s detected_model=%r url=%s",
                state.get("signed_in"),
                state.get("has_editor"),
                state.get("is_signed_out"),
                state.get("detected_model"),
                state.get("url"),
            )
            if not state.get("signed_in"):
                _STATUS_CACHE = {"ok": True, "signed_in": False, "browser": "webview2"}
                _STATUS_CACHE_TS = time.monotonic()
                self._emit_status(on_status, job_id, "Sign-in required", signed_in=False)
                err = "Not signed in to Gemini. Click 'Sign in to Gemini' to sign in."
                if on_job_failed:
                    on_job_failed({"job_id": job_id, "error": err, "signed_in": False})
                return

            detected_model = str(state.get("detected_model") or "")
            _STATUS_CACHE = {"ok": True, "signed_in": True, "detected_model": detected_model, "browser": "webview2"}
            _STATUS_CACHE_TS = time.monotonic()

            self._emit_status(on_status, job_id, "Setting up & submitting...")
            ref_b64 = ""
            ref_name = ""
            if reference_image and Path(reference_image).is_file():
                ref_p = Path(reference_image)
                ref_b64 = base64.b64encode(ref_p.read_bytes()).decode("ascii")
                ref_name = ref_p.name

            full_prompt = prompt
            if aspect_ratio:
                full_prompt = f"{prompt} (aspect ratio {aspect_ratio})"

            retried = False
            while True:
                sub_res = self._eval_async_js(
                    win,
                    _JS_ADAPTIVE_SETUP_AND_SUBMIT,
                    {
                        "newChat": bool(new_chat),
                        "modelMode": model or "",
                        "thinkingLevel": thinking_level or "",
                        "prompt": full_prompt,
                        "refBase64": ref_b64,
                        "refName": ref_name,
                        "refMime": "image/png",
                    },
                    timeout=35.0,
                ) or {}
                logger.info(
                    "[NanoBananaWebView] Job %s: adaptive setup+submit done (temp=%s, sidebar_closed=%s, img=%s, model=%s, model_skipped=%s, prompt=%s, timings=%s, method=%s, submitted=%s, editor_len=%s, send_label=%r, send_disabled=%s, sent_preview=%r, model_diag=%s)",
                    job_id,
                    sub_res.get("tempChatDone"),
                    sub_res.get("sidebarClosed"),
                    sub_res.get("imageModeDone"),
                    sub_res.get("modelDone"),
                    sub_res.get("modelSkipped"),
                    sub_res.get("promptTyped"),
                    sub_res.get("timings"),
                    sub_res.get("method"),
                    sub_res.get("submitted"),
                    sub_res.get("editor_len"),
                    sub_res.get("send_label"),
                    sub_res.get("send_disabled"),
                    sub_res.get("sent_preview"),
                    sub_res.get("model_diag") if sub_res.get("modelSkipped") else None,
                )
                if not sub_res.get("ok"):
                    raise RuntimeError(str(sub_res.get("error") or "Failed to submit prompt"))

                is_submitted = bool(sub_res.get("submitted"))
                if not sub_res.get("submitted") and int(sub_res.get("editor_len") or 0) > 0:
                    logger.info(
                        "[NanoBananaWebView] Job %s: prompt still in editor (len=%s) after initial submit — retrying submit",
                        job_id,
                        sub_res.get("editor_len"),
                    )
                    for _retry_idx in range(2):
                        time.sleep(2.0)
                        retry_res = self._eval_async_js(
                            win,
                            _JS_ADAPTIVE_SETUP_AND_SUBMIT,
                            {
                                "newChat": False,
                                "modelMode": "",
                                "prompt": full_prompt,
                                "refBase64": ref_b64,
                                "refName": ref_name,
                                "refMime": "image/png",
                            },
                            timeout=30.0,
                        ) or {}
                        logger.info(
                            "[NanoBananaWebView] Job %s: quick submit retry #%d (submitted=%s, editor_len=%s, method=%s)",
                            job_id,
                            _retry_idx + 1,
                            retry_res.get("submitted"),
                            retry_res.get("editor_len"),
                            retry_res.get("method"),
                        )
                        if retry_res.get("submitted") or int(retry_res.get("editor_len") or 0) == 0:
                            is_submitted = True
                            break

                if is_submitted:
                    self._emit_status(on_status, job_id, "Generating image...")
                else:
                    self._emit_status(on_status, job_id, "Waiting for Gemini to send...")
                saw_stop = False
                image_src = ""
                refused = False
                refusal_text = ""
                poll_start = time.monotonic()
                poll_deadline = poll_start + 60.0
                last_heartbeat = poll_start
                resubmitted_idle = False

                # AutoMIG-style Stop-button watcher: poll gently every 1.5s until Stop disappears or image appears
                while True:
                    if time.monotonic() > poll_deadline:
                        raise RuntimeError("Timed out waiting for Gemini to generate the image (60s). Click Retry.")
                    time.sleep(1.5)
                    poll = win.evaluate_js(_JS_POLL_GENERATION) or {}
                    if poll.get("generating"):
                        if not saw_stop:
                            logger.info("[NanoBananaWebView] Job %s: generation started (Stop button visible)", job_id)
                            if not is_submitted:
                                is_submitted = True
                                self._emit_status(on_status, job_id, "Generating image...")
                        saw_stop = True
                    if poll.get("has_image") and poll.get("image_src"):
                        if not is_submitted:
                            is_submitted = True
                            self._emit_status(on_status, job_id, "Generating image...")
                        image_src = str(poll["image_src"])
                        break
                    if poll.get("refused"):
                        refused = True
                        refusal_text = str(poll.get("text") or "Policy refusal")
                        break
                    if not saw_stop and not image_src and not refused and (time.monotonic() - poll_start) >= 6.0 and not resubmitted_idle:
                        logger.info("[NanoBananaWebView] Job %s: no generation started after 6s — re-submitting prompt once", job_id)
                        resubmitted_idle = True
                        self._eval_async_js(
                            win,
                            _JS_ADAPTIVE_SETUP_AND_SUBMIT,
                            {
                                "newChat": False,
                                "modelMode": "",
                                "prompt": full_prompt,
                                "refBase64": ref_b64,
                                "refName": ref_name,
                                "refMime": "image/png",
                            },
                            timeout=30.0,
                        )
                    if time.monotonic() - last_heartbeat >= 15.0:
                        last_heartbeat = time.monotonic()
                        logger.info(
                            "[NanoBananaWebView] Job %s: still waiting (saw_stop=%s, generating=%s, has_image=%s, editor_len=%s, url=%s)",
                            job_id,
                            saw_stop,
                            bool(poll.get("generating")),
                            bool(poll.get("has_image")),
                            poll.get("editor_len"),
                            poll.get("url"),
                        )
                    if saw_stop and not poll.get("generating"):
                        # Stop button disappeared; give DOM a moment to settle and re-check
                        time.sleep(1.0)
                        poll2 = win.evaluate_js(_JS_POLL_GENERATION) or {}
                        if poll2.get("has_image") and poll2.get("image_src"):
                            image_src = str(poll2["image_src"])
                        elif poll2.get("refused"):
                            refused = True
                            refusal_text = str(poll2.get("text") or "Policy refusal")
                        else:
                            txt_norm = re.sub(r"\s+", " ", str(poll2.get("text") or "")).strip().lower()
                            if txt_norm in ("", "gemini said") and time.monotonic() < poll_deadline:
                                saw_stop = False
                                continue
                        break

                if refused and not retried:
                    retried = True
                    self._emit_status(on_status, job_id, "Retrying generation...")
                    continue
                if refused:
                    raise RuntimeError(refusal_text or "Gemini refused to generate this image.")
                if not image_src:
                    try:
                        resp_text = str(win.evaluate_js("""
                            (() => {
                              const sels = ['model-response', '.model-response-text', 'message-content', '[data-message-author-role="model"]'];
                              for (const s of sels) {
                                const els = document.querySelectorAll(s);
                                if (els && els.length) {
                                  const txt = (els[els.length - 1].innerText || els[els.length - 1].textContent || '').trim();
                                  if (txt) return txt;
                                }
                              }
                              const main = document.querySelector('main') || document.body;
                              return main ? (main.innerText || '').trim().slice(-2000) : '';
                            })()
                        """) or "").strip()
                        logger.warning("[NanoBananaWebView] Job %s Gemini response (no image): %s", job_id, resp_text)
                    except Exception as log_exc:
                        logger.warning("[NanoBananaWebView] Job %s failed to read Gemini response on no-image: %s", job_id, log_exc)
                    raise RuntimeError("Generation finished without an image.")
                break

            self._emit_status(on_status, job_id, "Saving image...")
            out_path = day_dir / f"{prefix}.png"
            dl_done = threading.Event()
            dl_error: list[str] = []

            def _attach_download_handler() -> tuple[bool, bool, str]:
                native_form = getattr(win, "native", None)
                if native_form is None:
                    return False, False, "native_form is None"

                result = {"attached": False, "detached_default": False, "reason": "not_run"}

                def _do_attach() -> None:
                    try:
                        edge = getattr(native_form, "browser", None)
                        wv2 = getattr(native_form, "webview", None)
                        if wv2 is None and edge is not None:
                            wv2 = getattr(edge, "webview", None)
                        if wv2 is None:
                            for ctrl in native_form.Controls:
                                if getattr(ctrl, "CoreWebView2", None) is not None:
                                    wv2 = ctrl
                                    break
                        if wv2 is None or getattr(wv2, "CoreWebView2", None) is None:
                            result["reason"] = "CoreWebView2 is None"
                            return
                        core = wv2.CoreWebView2
                        detached_default = False
                        if edge is not None and hasattr(edge, "on_download_starting"):
                            core.DownloadStarting -= edge.on_download_starting
                            detached_default = True
                        else:
                            result["reason"] = "edge.on_download_starting not found"
                            return

                        def _on_download_starting(sender: Any, args: Any) -> None:
                            try:
                                args.ResultFilePath = str(out_path)
                                args.Handled = True
                                op = args.DownloadOperation

                                def _on_state_changed(op_sender: Any, _ev: Any) -> None:
                                    try:
                                        state_str = str(op_sender.State)
                                        if "Completed" in state_str:
                                            dl_done.set()
                                        elif "Interrupted" in state_str:
                                            dl_error.append(f"Download interrupted: {getattr(op_sender, 'InterruptReason', 'unknown')}")
                                            dl_done.set()
                                    except Exception:
                                        dl_done.set()

                                op.StateChanged += _on_state_changed
                            except Exception as exc:
                                dl_error.append(str(exc))
                                dl_done.set()

                        core.DownloadStarting += _on_download_starting
                        result["attached"] = True
                        result["detached_default"] = detached_default
                        result["reason"] = "ok"
                    except Exception as exc:
                        result["reason"] = f"exception: {exc}"

                try:
                    if getattr(native_form, "InvokeRequired", False):
                        from System import Action
                        native_form.Invoke(Action(_do_attach))
                    else:
                        _do_attach()
                except Exception as exc:
                    result["reason"] = f"invoke_exception: {exc}"

                return result["attached"], result["detached_default"], result["reason"]

            attached, detached_default, hook_reason = _attach_download_handler()
            logger.info(
                "[NanoBananaWebView] Job %s: DownloadStarting hook attached=%s detached_default=%s reason=%s",
                job_id,
                attached,
                detached_default,
                hook_reason,
            )
            if not attached or not detached_default:
                raise RuntimeError(
                    f"DownloadStarting hook failed (attached={attached}, detached_default={detached_default}, reason={hook_reason})"
                )
            dl_res = self._eval_async_js(win, _JS_CLICK_DOWNLOAD, {}, timeout=15.0)
            if not (isinstance(dl_res, dict) and dl_res.get("ok")):
                err_msg = (dl_res or {}).get("error") if isinstance(dl_res, dict) else "Download button click failed"
                raise RuntimeError(str(err_msg))
            if not dl_done.wait(timeout=45.0):
                raise RuntimeError("Timed out waiting for Gemini native download to complete.")
            if dl_error:
                raise RuntimeError(dl_error[0])
            if not out_path.exists() or out_path.stat().st_size <= 0:
                raise RuntimeError("Downloaded image file is missing or empty.")
            logger.info("[NanoBananaWebView] Job %s: downloaded image via native %s", job_id, dl_res.get("method"))
            _embed_nano_banana_metadata(
                out_path,
                {
                    "prompt": prompt,
                    "user_request": user_request,
                    "model": detected_model or model or "gemini_web",
                    "source": "nano_banana_webview2",
                },
            )
            if on_image_done:
                on_image_done(
                    {
                        "job_id": job_id,
                        "files": [str(out_path)],
                        "path": str(out_path),
                        "detected_model": detected_model,
                    }
                )
        except Exception as exc:
            logger.warning("[NanoBananaWebView] Job %s failed: %s", job_id, exc)
            if on_job_failed:
                on_job_failed({"job_id": job_id, "error": str(exc)})
        finally:
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id]["finished"] = True
                    self._jobs[job_id]["window"] = None
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
            _WINDOW_SEM.release()

    def shutdown(self) -> None:
        """Destroy any active worker windows on app exit."""
        with self._lock:
            wins = [j.get("window") for j in self._jobs.values() if j.get("window") is not None]
            for j in self._jobs.values():
                j["finished"] = True
                j["window"] = None
        for w in wins:
            try:
                w.destroy()
            except Exception:
                pass


_SUBAGENT_LOCK = threading.Lock()
_SUBAGENT: NanoBananaWebViewSubagent | None = None


def get_nano_banana_subagent() -> NanoBananaWebViewSubagent:
    """Return the process-wide NanoBananaWebViewSubagent singleton."""
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        if _SUBAGENT is None:
            _SUBAGENT = NanoBananaWebViewSubagent()
        return _SUBAGENT


def show_job_window(job_id: str) -> dict[str, Any]:
    """Show the live WebView2 window for an active Nano Banana job."""
    return get_nano_banana_subagent().show_job_window(job_id)


def close_nano_banana_browser() -> None:
    """Close all Nano Banana WebView2 windows on app exit."""
    global _SUBAGENT
    with _SUBAGENT_LOCK:
        sub = _SUBAGENT
        _SUBAGENT = None
    if sub is not None:
        sub.shutdown()
    with _SIGNIN_WIN_LOCK:
        w = _SIGNIN_WIN
    if w is not None:
        try:
            w.destroy()
        except Exception:
            pass


async def generate_image(
    prompt: str,
    reference_image: str | None = None,
    model_mode: str | None = None,
    new_chat: bool = True,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """Single-shot image generation via in-app WebView2."""
    loop = asyncio.get_running_loop()
    done_ev = asyncio.Event()
    result: dict[str, Any] = {"ok": False, "text": "", "files": [], "path": None, "detected_model": None, "error": None}

    def _on_done(ev: dict[str, Any]) -> None:
        result["ok"] = True
        result["files"] = list(ev.get("files") or [])
        result["path"] = ev.get("path")
        result["detected_model"] = ev.get("detected_model")
        loop.call_soon_threadsafe(done_ev.set)

    def _on_fail(ev: dict[str, Any]) -> None:
        result["ok"] = False
        result["error"] = ev.get("error") or "Generation failed"
        loop.call_soon_threadsafe(done_ev.set)

    get_nano_banana_subagent().enqueue(
        prompt=prompt,
        reference_image=reference_image,
        model=model_mode or "",
        thinking_level=thinking_level or "",
        new_chat=new_chat,
        on_image_done=_on_done,
        on_job_failed=_on_fail,
    )
    await done_ev.wait()
    return result
