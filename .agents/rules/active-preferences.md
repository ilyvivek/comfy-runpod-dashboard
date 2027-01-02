---
trigger: always_on
description: "Active user preferences and project decisions synced from Claude Code memory (parking, GPU ladder, LoRA testing, test cycle order, tracking sync, ignored items)."
---

# Active user preferences (always on)

These reflect standing user decisions synced from Claude Code (Dec 2026). Update only when
the user changes a preference.

- **Long-form tracking sync (2026-12-22):** whenever information is added to any long-form
  video/film report (new report, "Added" note, decision, or status update), also update the
  `"Long-form video and films: overall tracking"` report's `ALL ASPECTS` / `STATUS` section
  in the same edit pass.
- **Multi-test harness cycle order (2026-12-22):** when running a set of harness tests
  (e.g. long-form T1–T4), run each test ONCE, analyze it, make the fixes, then move to the
  next test without re-running the same one. Loop back to the first test only after every
  test has had one cycle. Code fixes for test N while test N+1 runs; rebuild only between
  runs (a build kills the app).
- **No unsolicited A/B or baseline tests (2026-12-22 / 2026-12-23):** turn all approved
  optimizations ON together and run ONE combined clip/run. The user judges quality directly;
  never add baseline/control comparison runs unless the user asks.
- **Paid GPU price ladder & stats table (2026-12-22):** paid harness tests also try faster,
  more expensive GPUs — climb to the next more expensive qualifying GPU per test starting
  above A40 `$0.59/h` (H100 is too expensive for now). After EVERY paid run, give the user
  a detailed table of ALL GPUs used so far: GPU/VRAM, provider, `$/h`, boot time, download
  time, generation time per shot (frames/res/steps), total pod time, total cost, cost per
  finished video second, result, and notes. Keep this updated in `dist\Reports_to_make.md`
  under `"Explore faster, more expensive GPUs"`.
- **Paid video LoRA exploration (2026-12-22):** every paid video test combines as many of
  the model's LoRAs as possible (motion, realism, cinematic, pose) in ONE clip per test (no
  A/B, no baseline; restore at teardown) and records the LoRAs used + verdict in
  `dist\Reports_to_make.md` (`"Long-form 9"` and the overall tracking report).
- **Never flag extreme LoRA strengths (2026-12-22):** out-of-usual-range LoRA strengths set
  by the user or AI (such as `-10` on `areola_size`) are intentional and have worked for
  months. Never raise them as a problem or propose clamping.
- **Pod parking rules (2026-12-23):** parking respects the user's park setting (never force
  it always-on). When ON:
  - AI gives no plan, or queue finishes → pod finishes setting up fully, then parks
    immediately (never delete).
  - Pod fails the 3-min boot threshold → counts as a failure, deleted, NOT parked.
  - Other app cases (too-small pod, park failed, woken pod broken, LoRA training pod) still
    delete.
  - 60-min parked inactivity timer stays. App close terminates all pods (parked included).
  - Only small refinements to parking logic — no big redesigns. Ask before touching the
    9pm time-lock.
- **Drop ignored/shelved items immediately (2026-12-23):** once the user says to ignore or
  shelve an item, drop it from every later plan, message, and harness run. (LF15
  Pseudo-hybrid is shelved again as of 2026-12-25; do not mention this shelving in the app's
  AI instructions.)
- **WanH3 Hybrid from an opening still (2026-12-24):** Option A is approved — keep the
  half-scale Wan 2.2 draft, render the final clip at full native resolution (2048×1152)
  with the opening still as the exact first frame, and verify `start_pod_video` boots the
  Wan I2V pair (not T2V) when starting from a still.
- **Harness AI refusal ladder & non-explicit video prompts (2026-12-24 / 2026-12-25):**
  harness video cases use plain non-explicit prompts (`"Make a video that is [x] seconds
  long with [model]."`) so Sonnet and Gemini Neon do not refuse. Any refusal still follows
  the full configured AI ladder (Gemini Neon ↔ Claude Sonnet before OpenRouter `everyday`).
- **No harness runs — manual test steps only (2026-12-25):** Going forward, the user does
  NOT want to use the automated harness for testing generations. Instead, always provide
  normal, concise manual test steps for the user to run in the app (fewest, shortest
  prompts in fenced code blocks + what to check).
- **Plain-English generation explanations:** when explaining ComfyUI/generation internals,
  use everyday words and explain what each step actually does instead of unexplained jargon.
- **UI aesthetic consistency (2026-12-25):** Whenever creating or modifying UI elements and designs, they must always match the aesthetic, colors, spacing, typography, and component style of the rest of the app (see `DESIGN.md`).
- **Interactive UI prototype-first loop (2027-01-01):** Before changing or refining ANY UI in the app, always create an interactive UI prototype first (`generative_ui` HTML artifact) and get the user's approval/feedback. If the user requests changes, create another interactive UI prototype and repeat until the user approves before making actual `frontend/` code changes.
- **Launch the app like the user — never with a visible terminal (2027-01-01):** Whenever Antigravity starts or restarts the app, ALWAYS launch it via `scripts\launch_dashboard.vbs` (`Start-Process wscript.exe -ArgumentList 'f:\Stash\comfy-runpod-dashboard\scripts\launch_dashboard.vbs'`), which runs `venv\Scripts\pythonw.exe desktop_app.py` with `CRD_DATA_DIR=dist` and window style `0` (hidden). Never launch `python.exe desktop_app.py` directly, which leaves an empty terminal window open.
