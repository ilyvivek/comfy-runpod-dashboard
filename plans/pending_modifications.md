# Pending Modifications — Future Ideas

This file stores all ideas for future implementation so they are not lost.
Add new items here whenever you have an idea but want to implement it later.

---

## 1. Video Generation (from HANDOFF.md item F)
- **Idea**: Add video generation support (SVD, AnimateDiff, LTX-Video, etc.)
- **Requirements**: 
  - Workflow templates for video models
  - Video output handling in gallery (already supports .mp4/.webm)
  - Longer generation timeouts
  - VRAM considerations (video models need more VRAM)
- **Priority**: Low (future work)
- **Added**: 2026-08-25

---

## 2. Custom Workflow Import via UI (HANDOFF.md item A)
- **Idea**: Let users import ComfyUI API-format JSON into `workflows/` via the UI
- **Requirements**:
  - File upload or paste JSON in dashboard
  - Validate it's valid ComfyUI API format
  - Save to `workflows/` folder
  - Refresh workflow dropdown
- **Priority**: Medium
- **Added**: 2026-08-25 (from HANDOFF.md)

---

## 3. LoRA/Checkpoint Training ("Vibe Creating") (HANDOFF.md item A)
- **Idea**: Assistant-driven creation of workflows and LoRA/checkpoint training
- **Requirements**:
  - Long-running GPU sessions (hours, real cost)
  - Training tooling (kohya-ss, etc.)
  - Dataset preparation UI
  - Training parameter configuration
  - Cost estimation and warnings
- **Priority**: Low (design needed first)
- **Added**: 2026-08-25 (from HANDOFF.md)

---

## 4. OpenRouter Paid Fallback Model (HANDOFF.md item B)
- **Idea**: Free OpenRouter model occasionally misbehaves; discuss paid fallback with user
- **Details**: Current model `nvidia/nemotron-3-ultra-550b-a55b:free` has upstream overload errors
- **Options**: 
  - `google/gemini-2.0-flash-001` (was default before)
  - `anthropic/claude-3.5-sonnet` (paid, reliable)
  - `openai/gpt-4o-mini` (paid, fast)
- **Priority**: Medium
- **Added**: 2026-08-25 (from HANDOFF.md)

---

## 5. Log Rotation (HANDOFF.md item B)
- **Idea**: `dist/dashboard.log` is long again; rotate at next confirmed-good milestone
- **Requirements**:
  - Archive old logs with timestamp
  - Keep last N lines or last N days
  - Configurable max size
- **Priority**: Low (maintenance)
- **Added**: 2026-08-25 (from HANDOFF.md)

---

## 6. Fix Approve Button Confirmation Display
- **Issue**: Clicking "Approve" grays buttons but doesn't show "✓ Approved and applied" status
- **Observed**: Knowledge edit WAS applied (log shows "Knowledge edit APPLIED") but UI didn't confirm
- **Suspected**: Frontend `renderActionCard` or `applyAction` not calling `markStatus` correctly
- **Priority**: High (UX bug)
- **Added**: 2026-08-25 (user reported)

---

## 7. Civitai Model Download Reliability
- **Issue**: "Pod lists 0 checkpoints — the queued model download likely FAILED" for Civitai model
- **Details**: Pony Realism model from Civitai (https://civitai.com/api/download/models/914390) didn't download
- **Possible causes**: 
  - Civitai download URL requires auth but pod env var not working
  - aria2c failing on 307 redirect to Cloudflare R2
  - File size too large (6.7 GB) for timeout
- **Priority**: High (core feature)
- **Added**: 2026-08-25 (from logs)

---

## 8. Assistant Model URL Verification for Civitai Links
- **Idea**: When assistant proposes `add_model` with a Civitai URL, verify it resolves correctly
- **Current**: URL verification only runs for `add_model` actions, not for `search_civitai` results
- **Fix**: Ensure "Add" button on Civitai result cards also triggers verification
- **Priority**: Medium
- **Added**: 2026-08-25

---

## 9. Persistent Assistant Panel Width
- **Idea**: Save assistant panel width to localStorage so it persists across restarts
- **Current**: Double-click resets to 510px, but manual resize is lost on restart
- **Priority**: Low (polish)
- **Added**: 2026-08-25

---

## 10. Generation Queue / Batch Generation
- **Idea**: Queue multiple generations instead of one at a time
- **Requirements**:
  - Queue UI in Generation panel
  - Sequential processing
  - Progress tracking per item
- **Priority**: Low
- **Added**: 2026-08-25