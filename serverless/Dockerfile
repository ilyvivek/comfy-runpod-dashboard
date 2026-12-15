# RunPod Serverless (load-balancing) worker image for the Comfy RunPod Dashboard.
# Built by RunPod's GitHub integration from the REPO ROOT (build context = repo root).
# Dockerfile path in the console: serverless/Dockerfile
# PUBLIC-SAFE: no secrets are baked. Tokens arrive as endpoint env vars at runtime.
# Keep in step with backend/image_builder.py (BASE_IMAGE, BAKED_CUSTOM_NODES).
FROM runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404

# The base image ships an ENTRYPOINT wrapper that conflicts with our own start script.
ENTRYPOINT []

RUN apt-get update -qq && apt-get install -y -qq aria2 git curl >/dev/null 2>&1 || true

# ---- ComfyUI itself ----
RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /ComfyUI \
    && pip install -q -r /ComfyUI/requirements.txt \
    && touch /ComfyUI/requirements.txt.installed

# ---- Custom nodes: the app's BAKED_CUSTOM_NODES (backend/image_builder.py) ----
RUN set -e; cd /ComfyUI/custom_nodes; \
    for url in \
      https://github.com/rgthree/rgthree-comfy \
      https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite \
      https://github.com/ltdrdata/ComfyUI-Manager \
      https://github.com/ltdrdata/ComfyUI-Impact-Pack \
      https://github.com/Suzie1/ComfyUI_Comfyroll_CustomNodes \
      https://github.com/WASasquatch/was-node-suite-comfyui \
      https://github.com/ssitu/ComfyUI_UltimateSDUpscale \
      https://github.com/cubiq/ComfyUI_essentials \
      https://github.com/Kosinkadink/ComfyUI-Advanced-ControlNet \
      https://github.com/Kosinkadink/ComfyUI-AnimateDiff-Evolved \
      https://github.com/jamesWalker55/comfyui-various ; do \
        n=$(basename "$url"); \
        git clone --depth 1 "$url" "$n"; \
        if [ -f "$n/requirements.txt" ]; then pip install -q -r "$n/requirements.txt" || true; fi; \
    done

# ---- Model folders (same set the pod bootstrap creates) ----
RUN mkdir -p /ComfyUI/models/checkpoints /ComfyUI/models/diffusion_models /ComfyUI/models/text_encoders \
    /ComfyUI/models/vae /ComfyUI/models/loras /ComfyUI/models/upscale_models /ComfyUI/models/controlnet \
    /ComfyUI/models/clip /ComfyUI/models/clip_vision /ComfyUI/models/embeddings /ComfyUI/models/insightface \
    /ComfyUI/models/reswapper /ComfyUI/models/facerestore_models

# ---- Baked models (token-free downloads only; see serverless/models.txt) ----
COPY serverless/models.txt /tmp/models.txt
RUN set -e; grep -v '^#' /tmp/models.txt | while read -r sub name url; do \
        [ -n "$name" ] || continue; \
        echo "baking $sub/$name"; \
        aria2c -x16 -s16 -k1M --file-allocation=none --console-log-level=warn --summary-interval=0 \
            -d "/ComfyUI/models/$sub" -o "$name" "$url"; \
        test -s "/ComfyUI/models/$sub/$name"; \
    done; \
    ls -la /ComfyUI/models/diffusion_models /ComfyUI/models/text_encoders /ComfyUI/models/vae /ComfyUI/models/loras; \
    rm -f /tmp/models.txt
# (no "| head" here: under pipefail, head closing the pipe early makes ls die of
#  SIGPIPE and fails the whole build with exit 141 - seen in build 30859e7b)

# ---- App helpers ----
COPY backend/pod_status_helper.py /opt/pod_status_helper.py
COPY serverless/lb_proxy.py /opt/lb_proxy.py
COPY serverless/start.sh /opt/start.sh
RUN chmod +x /opt/start.sh

ENV PORT=80 PORT_HEALTH=80 COMFYUI_DIR=/ComfyUI
EXPOSE 80
WORKDIR /ComfyUI
CMD ["/opt/start.sh"]
