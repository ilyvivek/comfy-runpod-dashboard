# HANDOFF — Comfy RunPod Dashboard

Written 2026-08-25 (second handoff of the day) at user request to start a new
chat. Next chat: read `AGENTS.md` (auto-loaded) plus this file, then plan and
implement Section 3.

## 1. Project summary

Native Windows desktop app (pywebview + FastAPI backend on port 8777) that
rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and
saves outputs locally. Core guarantee: $0.00 idle cost. Full rules in
`AGENTS.md` — do not duplicate them here.

## 2. Current state (all verified working)

- Latest commit: `c88555c` (pushed). Exe in `dist/` REBUILT from it (rebuild
  rule is now standing in AGENTS.md Section 4 — always rebuild after changes).
- Everything from the previous handoff is DONE and user-verified: boot staged
  progress checklist, resize-lag fix + dblclick reset, assistant live-state
  awareness (+ `GET /api/debug/state`), JSON repair/retry, generation detail
  logging, sampler progress fix (`value`/`max`, not `step`/`max_step`),
  unique output filenames `<HHMMSS>_<original>.png`, gallery cache-busting,
  PNG embedded-metadata reader (`backend/image_metadata.py`,
  `GET /api/outputs/metadata`, last ~5 recipes in assistant snapshot),
  checkpoint substitution before submit (fixes "ckpt_name not in []"),
  whitespace-tolerant knowledge-edit matching, persistent approve/deny stamps
  on proposal cards, Approve locked until model-URL verification passes.
- User CONFIRMED the assistant reads PNG metadata accurately (quoted exact
  prompts/settings from real files).
- Known unrecoverable loss: the 21:59 image from 2026-08-24 was overwritten
  by the old filename-collision bug (fixed since).

## 3. Pending work — the next chat implements THIS

### A. Custom workflows + training own LoRAs/checkpoints ("vibe creating")
User wants assistant-driven creation of workflows and LoRA/checkpoint training.
Training requires a long-running GPU session (hours, real cost) and tooling
(kohya-ss etc.) — design needed before committing. Custom workflow builder:
let users import ComfyUI API-format JSON into `workflows/` via the UI.
(Noted in plans/plan.md Future work.)

### B. Carried-over watch items
- Free OpenRouter model still occasionally misbehaves; if bad URLs persist
  discuss a paid fallback model with the user (their OpenRouter key).
- `dist/dashboard.log` is long again; rotate at the next confirmed-good
  milestone.
- Video generation feature (old item F) remains future work.
   number of model rows, each with its own type/folder); LoRA trigger words
   already inject into the prompt. Verify LoRA loader nodes get added to the
   workflow when a LoRA is queued — today's workflows have NO LoRA loader
   node, so queued LoRAs silently do nothing. This needs a workflow-template
   change (conditional LoRA loader chain) — investigate and fix as part of A.
5. **Knowledge/manual updates** (AGENTS.md Section 11 mandate): Civitai is
   now the PRIORITY source; document the resolve/search endpoints and remove
   the "only propose URLs the user provided" restriction (replaced by the
   resolver, which cannot hallucinate).

### B. Carried-over watch items
- Free OpenRouter model still occasionally misbehaves; if bad URLs persist
  discuss a paid fallback model with the user (their OpenRouter key).
- `dist/dashboard.log` is long again; rotate at the next confirmed-good
  milestone after A ships.
- Video generation feature (old item F) remains future work after A.

## 4. Verified facts to keep (do not re-diagnose)

- RunPod deploy MUST use REST (`https://rest.runpod.io/v1/pods`); GraphQL
  mutation is broken (bogus SUPPLY_CONSTRAINT). Details in AGENTS.md 18.
- ComfyUI progress frames use `value`/`max`; NOT `step`/`max_step`.
- ComfyUI embeds the full prompt graph inside every saved PNG ("prompt"
  tEXt chunk) — parsed by `backend/image_metadata.py`.
- Every fresh pod restarts ComfyUI output numbering at _00001_ — hence the
  time-prefixed local filenames.
- RealVisXL V4.0 HF URL is VERIFIED working; Juggernaut-XL v9 URLs the
  assistant guessed were both 404 (repo has v1–v8 + `Juggernaut-XL.safetensors`).
- Workflow templates hardcode ckpt_name; `main.py` now substitutes whatever
  checkpoint the pod actually lists before submitting.

## 5. Transfer sentence (for the user)

Read HANDOFF.md and AGENTS.md in the project root, then continue with the
pending modifications in HANDOFF.md section 3.
