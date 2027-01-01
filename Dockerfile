# Lean, model-free GHCR boot-acceleration image (reference Dockerfile).
#
# This is the STATIC reference for a manual build. The app's automated builder
# (backend/image_builder.py) generates an equivalent lean model-free Dockerfile.
# Keep this file in sync with _generate_dockerfile() in backend/image_builder.py.
#
# Models always download at boot via aria2c; this lean image skips apt +
# ComfyUI + pip + core nodes at pod boot.
#
# PUBLIC image: NEVER bake secrets. Tokens are pod ENV VARS at runtime.
# GHCR is currently 100% free for public images (verified 2026-08-27).

FROM runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404

# Download & system tools (aria2 for boot-time model downloads, git, curl, uv).
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends aria2 git curl >/dev/null 2>&1 || true \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -q uv

# ---- ComfyUI itself (cloned + pip-installed so the pod skips this floor) ----
# The marker file /ComfyUI/requirements.txt.installed tells the bootstrap that
# pip is already done, so a baked pod skips the pip re-run (see
# runpod_manager.generate_bootstrap_script).
RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /ComfyUI \
    && rm -rf /ComfyUI/.git \
    && pip install --no-cache-dir -q -r /ComfyUI/requirements.txt \
    && (pip install --no-cache-dir -q sageattention==1.0.6 || true) \
    && rm -rf /root/.cache /tmp/* \
    && touch /ComfyUI/requirements.txt.installed

# ---- Core custom-node packs (lean set baked so the pod never clones them) ----
RUN git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite \
    && rm -rf /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/.git \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt ]; then pip install --no-cache-dir -q -r /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt; fi || true) \
    && git clone --depth 1 https://github.com/rgthree/rgthree-comfy /ComfyUI/custom_nodes/rgthree-comfy \
    && rm -rf /ComfyUI/custom_nodes/rgthree-comfy/.git \
    && (if [ -f /ComfyUI/custom_nodes/rgthree-comfy/requirements.txt ]; then pip install --no-cache-dir -q -r /ComfyUI/custom_nodes/rgthree-comfy/requirements.txt; fi || true) \
    && rm -rf /root/.cache /tmp/*

# ---- Pod status helper (baked to a known path) ----
COPY pod_status_helper.py /opt/pod_status_helper.py

# ---- Baked manifest (the boot-time verifier reads this) ----
COPY image_manifest.json /opt/image_manifest.json

ENTRYPOINT []

WORKDIR /ComfyUI