# Setting up the RunPod Serverless endpoint (one time)

What this makes: a RunPod "worker" that already has ComfyUI, the custom nodes and the free-to-download
default models inside it, so it starts quickly. It costs nothing while idle (0 workers). The app starts
one worker when you generate and shuts it down again.

Before you start: the project must be pushed to GitHub (Claude does this) and your GitHub account must be
linked in RunPod (you did this).

## Click by click (RunPod console, runpod.io/console)
1. Left menu -> **Serverless** -> **New Endpoint**.
2. Choose **Import Git Repository**.
3. Pick the repository **comfy-runpod-dashboard**, branch **main**.
4. **Dockerfile path:** `serverless/Dockerfile`. If there is a "build context" box, leave it at the
   repository root (the top folder).
5. **Endpoint type:** **Load Balancer** (NOT "Queue").
6. **GPU selection:** tick the **24 GB** group (RTX 4090 / L4 / A5000 / 3090) first, and also tick the
   **48 GB** group (A6000 / A40 / L40 / L40S) as the fallback. Do NOT tick 32 GB (5090) or the 16 GB groups.
7. **Max workers:** `1`. **Active (min) workers:** `0`.
8. **Idle timeout:** `900` seconds (= 15 minutes, the same as the app's idle auto-stop).
9. **Expose HTTP port:** `80`. (Health check path stays `/ping`.)
10. **Container disk:** `60` GB (the image is about 25 GB; the rest is room for generated files and downloads).
11. **Environment variables (optional but recommended):** add `CIVITAI_API_KEY` and `HF_TOKEN` with your
    own keys. (The app also passes them itself each time it starts a worker.)
12. Click **Deploy**. RunPod now builds the image from GitHub in its cloud. Watch the **Builds** tab:
    it can take 10-25 minutes the first time. It must finish within 30 minutes.
13. When the build shows **Completed**, open the endpoint and copy its **Endpoint ID** (a short code
    like `abc123xyz`). Paste it to Claude.

## Notes
- The first worker start can take a couple of minutes (the image is large). Later starts are faster.
- Not baked (need a login key, so they download when the worker starts): the Krea 2 Turbo model and the
  seven standing LoRAs from Civitai. The Qwen text encoder and the VAE are baked.
- If you change anything in the `serverless/` folder or the dashboard helper, RunPod rebuilds from GitHub.
