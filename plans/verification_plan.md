# Verification Plan — Comfy RunPod Dashboard

**Based on HANDOFF.md Section 3 (Pending Work)**

This plan covers all verification tasks that require a live run of the application. The user will execute these tests against the packaged EXE (`dist/ComfyRunPodDashboard.exe`).

---

## A. Verify New Fixes (User's Priority)

### A1: Clipboard Fix
**Test:** Ctrl+C/V in fields and assistant "⧉ Copy" button

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Launch the app (`dist/ComfyRunPodDashboard.exe`) | App opens, dashboard loads | App crashes or shows blank window |
| 2 | Click in the **Prompt** textarea, type "test prompt" | Text appears in the field | Nothing happens |
| 3 | Select "test prompt" with mouse, press **Ctrl+C** | Text copied to clipboard | No copy (clipboard unchanged) |
| 4 | Click in **Negative prompt** textarea, press **Ctrl+V** | "test prompt" pasted into negative prompt | Nothing pasted or wrong text |
| 5 | Open Assistant panel (✦ button), type a message, send it | Assistant replies | Assistant doesn't respond |
| 6 | Click **⧉ Copy** button in assistant header | Toast: "Chat transcript copied to the clipboard" | Toast: "Copy failed" or nothing happens |
| 7 | Paste into Notepad (Ctrl+V) | Full transcript appears with user/assistant messages and [Thinking] blocks | Empty or partial clipboard |

**Notes:** WebView2 blocks `navigator.clipboard` — the fix uses a pywebview `ClipboardApi` bridge (Windows clipboard via ctypes) with `execCommand` fallback.

---

### A2: AI Streaming Status
**Test:** Live "Thinking..." progress and error handling

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | In Assistant panel, type: "What GPU should I use for SDXL?" | "API Request..." appears immediately | Stays on "API Request..." forever |
| 2 | Wait for response | "Thinking" toggle appears, expands with live reasoning text (e.g., "attempt 2/3") | No "Thinking" toggle, or frozen wait |
| 3 | After reasoning completes, reply streams in real time | Reply appears character-by-character | Reply appears all at once after long delay |
| 4 | Disconnect internet, send another message | Clear error: "Could not reach the AI service..." | Silent hang, no error message |
| 5 | Reconnect internet, send message | Normal streaming works again | Still broken |

**Notes:** The streaming endpoint is `POST /api/assistant/chat/stream` (SSE). Reasoning models (deepseek) stream `delta.reasoning` / `delta.reasoning_content`.

---

### A3: Feedback Form Pre-fill on Re-open
**Test:** Rate an image, close form, click "★ Rate" again → form pre-fills

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Generate an image (need pod running) | Image appears in Gallery | Generation fails |
| 2 | In Gallery, click **★ Rate** on the new image | Feedback modal opens with sliders at default (5) | Modal doesn't open |
| 3 | Change **Realism** to 9, **Cinematic** to 8, add note "Great lighting" | Sliders and note update | Values don't stick |
| 4 | Click **Save feedback** | Toast: "Thanks! Your ratings teach the AI..." | Error toast |
| 5 | Close modal, click **★ Rate** on SAME image again | Modal opens with Realism=9, Cinematic=8, note="Great lighting" | Sliders reset to 5, note empty |
| 6 | Change Realism to 7, click **Save feedback** | New values saved | Old values persist |

**Notes:** Feedback is stored in BOTH `model_tracking.json` AND the PNG's `feedback` tEXt chunk. The gallery passes `item.feedback` to `openFeedbackModal`.

---

### A4: collect_feedback Image URL Resolution
**Test:** AI opens rating form for generated image → image displays (dated URL resolved)

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Generate an image (note the filename, e.g., `140500_abc.png`) | Image saved to `outputs/YYYY-MM-DD/` | No image generated |
| 2 | In Assistant, type: "Please collect feedback on 140500_abc.png" | Assistant proposes `collect_feedback` action | Assistant doesn't propose action |
| 3 | Approve the action | Feedback modal opens with the CORRECT image displayed | Broken image icon or wrong image |
| 4 | Verify image URL in browser dev tools (F12 → Network) | URL format: `/outputs/2026-08-25/140500_abc.png?v=...` | URL missing date folder or wrong filename |

**Notes:** The AI only knows the filename. `resolveOutputUrl` queries `/api/outputs` to find the dated subfolder.

---

### A5: Correlation Visibility in Assistant Responses
**Test:** After rating, ask assistant "what do you know about what I like?" → references recipe→feedback correlations

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Rate at least 2 images with different models/GPUs (one liked, one disliked) | Feedback recorded in tracking | Feedback not saved |
| 2 | In Assistant, type: "What do you know about what I like based on my ratings?" | Assistant references specific correlations (e.g., "RealVis on RTX 4090 scored 9/10 realism, but Juggernaut on RTX 3070 scored 4/10") | Generic answer, no specific correlations |
| 3 | Check assistant's reasoning (Thinking toggle) | Reasoning shows it read the `correlations` array from tracking summary | No mention of correlations in reasoning |

**Notes:** The tracking summary includes `correlations` array joining each rated generation's recipe (model, GPU, workflow, LoRA, steps, CFG, sampler) with feedback outcome.

---

## B. Still-Unverified Features (Need Live Run)

### B1: Post-Launch Downloads
**Test:** `POST /api/models/download` → `download_models_live` → pod helper `/download`

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Launch a pod (any GPU) | Pod status: RUNNING, ComfyUI ready | Pod fails to start |
| 2 | In Assistant, type: "Add a LoRA for skin detail to the running pod" | Assistant proposes `add_model` with type=loras | No action proposed |
| 3 | Approve the action | Toast: "Downloading [filename] on the pod..." | Error toast |
| 4 | Watch Live Progress bar | Progress bar shows download percent, speed, ETA | Progress bar stays at 0% |
| 5 | Wait for download to complete | Toast: "Added [filename]" and model appears in ComfyUI | Model not available for generation |
| 6 | Generate an image using the new LoRA | Generation succeeds with LoRA applied | Generation fails or LoRA not applied |

**Notes:** This feature was NEVER exercised against a real pod. The pod's status server (port 8189) accepts `/download?type=...&name=...&url=...`.

---

### B2: Prereq Gates
**Test:** Approve plan without GPU → stops at launch listing missing items; generate without prompt → blocked

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | In Assistant, type: "Create an image of a cat" (no GPU selected) | Assistant proposes a plan with `set_prompt`, `browse_models`, `add_model`, `set_gpu`, `launch_pod`, `generate` | Plan missing steps |
| 2 | Approve the plan | Plan pauses at `launch_pod` step with error: "No GPU is selected" | Plan continues without GPU |
| 3 | Select a GPU in dropdown, click **Approve All** again | Plan continues, launches pod | Plan still blocked |
| 4 | After pod ready, clear Prompt box, type "generate" in Assistant | Assistant proposes plan with `generate` step | No plan proposed |
| 5 | Approve plan | Plan stops at `generate` with error: "The prompt box is empty" | Generation proceeds with empty prompt |

**Notes:** Prereq gates are in `directPrereqs()` in `app.js`:
- `launch_pod` → needs GPU selected + at least one model queued
- `generate` → needs non-empty prompt + at least one model queued
- `browse_models` → needs user request (not vague "generate an image")

---

### B3: Auto-Recovery on Generation Error
**Test:** Force a generation error → assistant panel auto-posts diagnosis + fix plan

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Launch pod with a model | Pod running, ComfyUI ready | Pod not ready |
| 2 | In Assistant, type: "Generate an image" (with valid prompt) | Generation starts | No generation |
| 3 | **Force error:** Terminate pod mid-generation (click Terminate) | Generation fails, error broadcast via WebSocket | No error event |
| 4 | Watch Assistant panel | Red error message appears: "⚠ Generation failed: ... Ask the assistant to fix it" | No error message in assistant |
| 5 | Assistant should auto-send a follow-up message | Assistant diagnoses root cause and proposes fix plan (e.g., re-launch pod) | No auto-recovery message |

**Notes:** The `generation_error` WebSocket handler calls `window.__assistantError()` which auto-fills the assistant input and calls `sendAssistantMessage()`.

---

### B4: Duplicate-Model-Row Skip Logging
**Test:** Add same model twice → log shows "Skipped duplicate model row"

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | In Pod Control, click **+ Add model** | Empty model row added | No row added |
| 2 | Paste a Civitai URL in the URL field, click **Resolve** | Model row filled with type, URL, filename | Resolve fails |
| 3 | Click **+ Add model** again | Second empty row added | No row added |
| 4 | Paste THE SAME Civitai URL, click **Resolve** | Log shows: "Skipped duplicate model row: [filename]" (warn level) | Second row added (duplicate) |
| 5 | Check dashboard.log | Line: `[Dashboard HH:MM:SS] Skipped duplicate model row: [filename]` | No such log line |

**Notes:** The duplicate check in `addModelRow()` compares `dataset.filename` or URL input value.

---

## C. Carried-Over Watch Items

### C1: Assistant JSON Validity
**Monitor:** deepseek/deepseek-v4-flash-0731 still emits invalid-JSON plans

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | Use the assistant extensively for 30+ minutes | All plans/actions parse correctly | Log shows: "Actions block was invalid JSON" |
| 2 | Check dashboard.log for JSON repair messages | Zero or very few "Actions JSON REPAIRED" lines | Frequent repairs needed |
| 3 | If invalid JSON recurs | Consider paid fallback model or stronger JSON repair | N/A |

**Notes:** The backend has a one-retry repair mechanism (`_repair_actions_json` + polite retry prompt).

---

### C2: Rotate dist/dashboard.log
**Action:** At confirmed-good milestone, rotate the log file

| Step | Action | Expected Result | Failure Looks Like |
|------|--------|-----------------|-------------------|
| 1 | After all A/B tests pass | Rename `dist/dashboard.log` → `dist/dashboard.log.old` | Log not rotated |
| 2 | Restart app | New `dashboard.log` created, starts fresh | Old log continues growing |

**Notes:** The log can grow large. Rotate at a confirmed-good milestone (after all verifications pass).

---

## Test Execution Order

1. **Start with A1–A5** (user's priority — new fixes)
2. **Then B1–B4** (unverified features from previous handoff)
3. **Monitor C1** throughout
4. **Do C2** at the end if all tests pass

## Prerequisites

- `.env` file configured with: `RUNPOD_API_KEY`, `OPENROUTER_API_KEY`, `CIVITAI_API_KEY` (optional), `HF_TOKEN` (optional)
- RunPod account with balance
- Internet connection
- Windows 10/11

## Running the App

```cmd
cd dist
ComfyRunPodDashboard.exe
```

Or from source (for debugging):
```cmd
.\venv\Scripts\python.exe desktop_app.py
```

## Reporting Results

For each test, record:
- ✅ PASS / ❌ FAIL
- Actual behavior if different from expected
- Any error messages from dashboard.log or browser console
- Screenshots if helpful

---

## Mermaid Diagram: Verification Flow

```mermaid
flowchart TD
    A[Start App] --> B{A1: Clipboard}
    B -->|Pass| C{A2: AI Streaming}
    C -->|Pass| D{A3: Feedback Pre-fill}
    D -->|Pass| E{A4: collect_feedback URL}
    E -->|Pass| F{A5: Correlations}
    F -->|Pass| G{B1: Post-Launch Download}
    G -->|Pass| H{B2: Prereq Gates}
    H -->|Pass| I{B3: Auto-Recovery}
    I -->|Pass| J{B4: Duplicate Skip}
    J -->|Pass| K[C1: Monitor JSON Validity]
    K --> L[All Pass?]
    L -->|Yes| M[C2: Rotate Log]
    L -->|No| N[Debug & Fix]
    N --> A
```

---

**Next Steps:** Run through A1–A5 first (highest priority). Report any failures with log excerpts for diagnosis.