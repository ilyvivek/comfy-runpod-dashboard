# Tiered GHCR boot-acceleration image (reference Dockerfile).
#
# This is the STATIC reference for a manual build. The app's automated builder
# (backend/image_builder.py) generates an equivalent Dockerfile per family with
# the tier-2 model COPY layers added dynamically. Keep this file in sync with
# _generate_dockerfile() in backend/image_builder.py.
#
# PUBLIC image: NEVER bake secrets. Tokens are pod ENV VARS at runtime.
# GHCR is currently 100% free for public images (verified 2026-08-27).
# Hard limits: 10 GB per layer; 10-minute push timeout.

FROM runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404

# Download tools (aria2 for boot-time model downloads, git for ComfyUI clone).
RUN apt-get update -qq && apt-get install -y -qq aria2 git >/dev/null 2>&1 || true

# ---- ComfyUI itself (cloned + pip-installed so the pod skips this floor) ----
# The marker file /ComfyUI/requirements.txt.installed tells the bootstrap that
# pip is already done, so a baked pod skips the pip re-run (see
# runpod_manager.generate_bootstrap_script).
RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /ComfyUI \
    && pip install -q -r /ComfyUI/requirements.txt \
    && touch /ComfyUI/requirements.txt.installed

# ---- Custom-node packs (baked so the pod never clones them) ----
RUN git clone --depth 1 https://github.com/rgthree/rgthree-comfy /ComfyUI/custom_nodes/rgthree-comfy \
    && (if [ -f /ComfyUI/custom_nodes/rgthree-comfy/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/rgthree-comfy/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/ltdrdata/ComfyUI-Manager /ComfyUI/custom_nodes/ComfyUI-Manager \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-Manager/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-Manager/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/ltdrdata/ComfyUI-Impact-Pack /ComfyUI/custom_nodes/ComfyUI-Impact-Pack \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-Impact-Pack/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-Impact-Pack/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/Suzie1/ComfyUI_Comfyroll_CustomNodes /ComfyUI/custom_nodes/ComfyUI_Comfyroll_CustomNodes \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI_Comfyroll_CustomNodes/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI_Comfyroll_CustomNodes/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/WASasquatch/was-node-suite-comfyui /ComfyUI/custom_nodes/ComfyUI-WasNodeSuite \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-WasNodeSuite/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-WasNodeSuite/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/ssitu/ComfyUI_UltimateSDUpscale /ComfyUI/custom_nodes/ComfyUI_UltimateSDUpscale \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI_UltimateSDUpscale/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI_UltimateSDUpscale/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/cubiq/ComfyUI_essentials /ComfyUI/custom_nodes/ComfyUI_essentials \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI_essentials/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI_essentials/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-Advanced-ControlNet /ComfyUI/custom_nodes/ComfyUI-Advanced-ControlNet \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-Advanced-ControlNet/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-Advanced-ControlNet/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-AnimateDiff-Evolved /ComfyUI/custom_nodes/ComfyUI-AnimateDiff-Evolved \
    && (if [ -f /ComfyUI/custom_nodes/ComfyUI-AnimateDiff-Evolved/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/ComfyUI-AnimateDiff-Evolved/requirements.txt; fi || true)
RUN git clone --depth 1 https://github.com/jamesWalker55/comfyui-various /ComfyUI/custom_nodes/comfyui-various \
    && (if [ -f /ComfyUI/custom_nodes/comfyui-various/requirements.txt ]; then pip install -q -r /ComfyUI/custom_nodes/comfyui-various/requirements.txt; fi || true)

# ---- Pod status helper (baked to a known path) ----
COPY pod_status_helper.py /opt/pod_status_helper.py

# ---- Tier-2 model layers (one per model, each < 10 GB) ----
# The automated builder appends one COPY per baked model here, e.g.:
#   COPY models/diffusion_models/krea2_raw.safetensors /ComfyUI/models/diffusion_models/krea2_raw.safetensors

# ---- Baked manifest (the boot-time verifier reads this) ----
COPY image_manifest.json /opt/image_manifest.json

WORKDIR /ComfyUI