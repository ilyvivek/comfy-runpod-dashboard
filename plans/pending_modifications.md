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

---

## 11. Model/Asset Tracking File (user request 2026-08-25)
- **Idea**: Keep a separate file (e.g. `model_tracking.json`) storing every model/LoRA/workflow tested, with user feedback and quality ratings.
- **Purpose**: The AI learns over time which models/settings produce the best images for THIS user.
- **Example entries**:
  - Model X → tested → user rated "excellent" → store it
  - Model Y → tested → user rated "terrible" → store it
  - Settings used, workflow used, prompt, seed, output file, user rating
- **Future enhancement**: Add a **weighting/temperature/exploration setting** that controls how much the AI deviates from the stored "known-good" models vs. exploring new ones.
  - Low exploration = stick to proven models
  - High exploration = try new/unproven models
- **Priority**: Medium (design first)
- **Added**: 2026-08-25

---

## 12. AI Agent: Select 3 Model Combinations (user request 2026-08-25)
- **Idea**: Instead of dumping a huge list of models for the user to pick from, the agent should select **3 curated combinations** (checkpoint + LoRA + settings) it believes will produce the best images.
- **Why**: The user doesn't know the model ecosystem well and can't choose from dozens of results.
- **Requirements**:
  - Agent browses APIs, then proposes 3 distinct "recipes" (model + LoRA + sampler + steps + CFG)
  - Each recipe shown as a pickable card
  - User picks one (or none), then the agent proceeds
- **Priority**: Medium
- **Added**: 2026-08-25

---

## 13. AI Agent: Stateful Waiting (CRITICAL — observed bug 2026-08-25)
- **Issue**: The agent plan executed `launch_pod` then `generate` immediately, but the model download (6.6 GB) hadn't finished. Generation failed with "Pod lists 0 checkpoints."
- **Fix**: The agent must be a **stateful watcher** that:
  - After `launch_pod`, WAITS for the pod to be RUNNING and ComfyUI ready
  - After models are queued, WAITS for the model probe to confirm checkpoints exist
  - Only then proceeds to `generate`
- **Requirements**:
  - Agent can poll `/api/pod/status` and `/api/debug/state` between steps
  - Plan steps can have a "wait for condition" phase
  - Timeout + error handling if a step never completes
- **Priority**: High (core agent reliability)
- **Added**: 2026-08-25

---

## 14. Default Model Handling (question 2026-08-25)
- **Idea**: Decide whether to keep or remove the pre-configured default model (RealVisXL V4.0).
- **Options**:
  - (a) Remove the default entirely — the agent always browses and picks a model
  - (b) Keep it as a fallback only when the user doesn't want to choose
  - (c) Let the agent override it with its chosen combination
- **Open question**: If the agent selects a combination, the default should be overridden. Should the default autofill be removed?
- **Priority**: Medium (needs user decision)
- **Added**: 2026-08-25

---

## 15. AI as Master Database Manager / Learning System (long-term vision 2026-08-25)
- **Idea**: The AI becomes a master database manager that:
  - Runs generations and tracks the exact settings used
  - Collects user feedback (liked/disliked images and videos)
  - Determines how to change settings/workflow to optimize output
  - Learns the user's preferences over time to produce the best images/videos
- **Requirements**:
  - Persistent tracking of every generation (settings, model, workflow, output, rating)
  - User feedback UI (thumbs up/down on gallery images)
  - Optimization loop: the AI proposes setting changes based on historical feedback
  - Workflow optimization over time
- **Priority**: Low (long-term, needs the tracking library from item 11 first)
- **Added**: 2026-08-25