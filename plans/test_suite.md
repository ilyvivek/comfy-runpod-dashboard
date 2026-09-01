# Diagnostic Test Suite — Comfy RunPod Dashboard (2026-09-01, session 63)

The dashboard has been through many changes today and the user reports regressions:
pod launches stall at "Downloading ComfyUI itself", AI workflows sometimes aren't
accepted, model downloads stall at low speed, and the stall popup doesn't always
fire. These tests are DESIGNED TO ISOLATE each component so the next chat can
diagnose with evidence instead of guessing.

## How to use

- Run each test SEPARATELY, one at a time, in the actual app.
- After EACH test, **paste the relevant part of `dist\dashboard.log`** into the
  chat (or save it) so the next session has the evidence.
- Mark the result as ✅ worked / ❌ failed / ⏸ hung.
- Do NOT skip tests. Each isolates one component.
- Time each test: note when you clicked the button and what you saw.

---

## TEST 1 — Pod launches and ComfyUI downloads (base image, NO baked image)

**Goal:** Is the pod + ComfyUI download itself healthy, independent of the AI?

1. → Open the app fresh.
2. → Turn the "Baked image" toggle OFF (default).
3. → Queue exactly ONE small model (a LoRA, not the 15 GB checkpoint) manually
   in the Pod Control panel.
4. → Click **Launch Pod** (do NOT use the AI for this test).
5. → Watch the boot progress steps:
   - "Downloading ComfyUI itself" → expect it to reach "Downloading models"
     within ~3 minutes.
   - "Downloading models" → expect the LoRA to finish.
   - "ComfyUI is online" + "Models ready".
6. → Note: did the stall popup appear at any point? Yellow banner? Nothing?

**Evidence to capture:** the log lines from pod start → ComfyUI online.
**Isolates:** base image pull, git clone, pip install, bootstrap script.

---

## TEST 2 — ComfyUI accepts a hand-built workflow

**Goal:** Does ComfyUI itself accept a workflow (independent of the AI graph)?

1. → With the pod from TEST 1 still running (ComfyUI online), click **Generate**
   manually (the standalone Generate button, with the prompt box filled).
2. → Note: does the log show "Workflow submitted" + a prompt_id? Or a hang, 400,
   or "not in []"?

**Evidence:** the log from "Submitting generation" → "Workflow submitted" or error.
**Isolates:** ComfyUI's /prompt acceptance, the base generate path.

---

## TEST 3 — AI agent proposes a plan (no pod)

**Goal:** Does the AI agent produce a COMPLETE model set in the first plan?

1. → Fresh app, no pod, no models queued.
2. → Ask the AI: "Create an image of [your usual prompt]."
3. → Inspect the proposed plan (see if it stops at the model cards or carries
   all the way to generate).
4. → Note: does the plan include a text encoder + vae when it picks a Krea-2
   checkpoint? Are any duplicate models listed?

**Evidence:** the "Reply proposes" line + the plan's add_model steps.
**Isolates:** AI knowledge, building-blocks snapshot, plan completeness.

---

## TEST 4 — AI agent plan executes end-to-end (base image)

**Goal:** The full autonomous flow works.

1. → Fresh app. Ask the AI to create an image (complete plan).
2. → Approve the plan.
3. → Watch from launch → boot → generate → image saved.
4. → Note EVERY stage: pod launch, ComfyUI download, model download, generate,
   image download. Which stage (if any) failed or hung?

**Evidence:** the whole run's log.
**Isolates:** the full stack + AgentLoop action execution.

---

## TEST 5 — Baked image toggle ON

**Goal:** Does the baked (pre-built) ComfyUI image path work?

1. → Turn "Baked image" ON.
2. → Queue models + Launch Pod.
3. → Watch the boot (should SKIP "Downloading ComfyUI itself" and go straight
   to model downloads or ComfyUI online).
4. → Note: does the boot hang? Does "Downloading ComfyUI itself" still show?

**Evidence:** log from launch → ready.
**Isolates:** image_builder selection, GHCR image pull, the bake path.

---

## TEST 6 — Recipe "Use" button while pod is running

**Goal:** Recipes that worked before still work.

1. → Start a pod (base image), wait for ComfyUI online.
2. → Click **Use** on a recipe you have used before with good results.
3. → Click Generate.
4. → Note: does it submit immediately (no 5-min hang)? Is the graph accepted?

**Evidence:** log from "Use" → "Workflow submitted" or error.
**Isolates:** recipe graph, queue sync, pre-submission checks.

---

## TEST 7 — Add a model to a RUNNING pod (live download)

**Goal:** Live downloads work (progress shown, no silent hang).

1. → With a pod running, add a NEW small model via the Pod Control panel.
2. → Note: does the log show "Live download: X — Y/Z MB at W MB/s"?
3. → Note: does the generate WAIT for it (no "not in []")?

**Evidence:** log after add_model → generate.
**Isolates:** download_models_live, the live-download watcher, pre-submission wait.

---

## TEST 8 — GPU catalog correctness

**Goal:** Every GPU the app offers can actually deploy.

1. → Open the GPU dropdown.
2. → Note: are "RTX PRO 4500 SE", "PRO 6000 MIG 24GB", "PRO 6000 MIG 48GB"
   listed? (They MUST NOT be — the REST API rejects their ids.)

**Evidence:** the dropdown contents.
**Isolates:** the REST-invalid GPU filter.

---

## TEST 9 — Network speed sanity (RunPod side)

**Goal:** Is the pod's download speed pathological, or an app issue?

1. → Start a pod with a large model (e.g. the Krea-2 checkpoint).
2. → Watch the model-download MB/s in the progress panel.

**Evidence:** the MB/s numbers during download.
**Isolates:** RunPod datacenter network vs. app logic.

---

## TEST 10 — Log health after each test

**Goal:** Is the log capturing enough to diagnose?

1. → After a failed/hung test, check `dist\dashboard.log`:
   - Are there `[AgentLoop]`, `[PodManager]`, `[ComfyClient]` lines?
   - Is any "Object of type function", `_server_selected_recipe`,
     UnboundLocalError, or 400/500 present?

**Evidence:** paste the tail of the log around the failure.

---

## Summary sheet — copy and paste after all tests

| Test | Result (✅/❌/⏸) | Key log lines / error |
|------|----------------|----------------------|
| 1. Pod + ComfyUI download | | |
| 2. Hand-built workflow accepted | | |
| 3. AI plan complete set | | |
| 4. AI plan full run | | |
| 5. Baked image | | |
| 6. Recipe Use | | |
| 7. Live download | | |
| 8. GPU catalog | | |
| 9. Download speed | | |
| 10. Log health | | |