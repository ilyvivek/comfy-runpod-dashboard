# Workflows

Place ComfyUI workflow JSON files here in **API format** (exported via
ComfyUI's "Save (API Format)" option — not the UI-format graph export).

The backend injects dynamic parameters (prompt, negative prompt, seed,
steps, sampler, LoRA triggers) into these templates before submitting them
to `POST /prompt` on the pod.
