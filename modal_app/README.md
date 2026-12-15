# Modal compute provider (app "crd-comfy")

Runs ComfyUI on a Modal GPU for the dashboard's "Where to generate -> Modal" option.

1. One-time: the Modal CLI is in the venv and logged in (`.\venv\Scripts\python.exe -m modal setup`).
2. One-time: create the shared secret: `modal secret create crd-control CRD_CONTROL_SECRET=<random>`.
   Keep the same value in `provider_modal.json` (next to `app_settings.json`) as `"secret"`.
3. Deploy / update: `.\venv\Scripts\python.exe -m modal deploy modal_app/comfy_session.py`
   (set `PYTHONUTF8=1` on Windows). The image builds in Modal's cloud, not on this PC.
4. Copy the four endpoint URLs it prints (start, status, stop, stop_all) into `provider_modal.json`
   as `start_url`, `status_url`, `stop_url`, `stop_all_url`.
5. Models live on the Modal Volume `crd-models` (mounted at `/ComfyUI/models`): downloaded once, kept.
6. Emergency stop: `modal app stop crd-comfy` or call the `stop_all` endpoint.
