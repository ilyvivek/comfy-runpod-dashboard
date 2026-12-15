#!/bin/bash
# Serverless worker start-up: status helper (8189) + ComfyUI (8188, local only) + LB proxy ($PORT).
# The proxy answers /ping 204 until ComfyUI is up, so RunPod only routes once it is ready.
mkdir -p /tmp/comfy-output
# The helper's live-download code calls /tmp/pod_status.py by that name (same as on pods).
cp /opt/pod_status_helper.py /tmp/pod_status.py
python3 /tmp/pod_status.py stage "Launching ComfyUI" 2>/dev/null || true
setsid nohup python3 /tmp/pod_status.py server >/tmp/pod_status_server.log 2>&1 &
( while true; do python3 /tmp/pod_status.py heartbeat >/dev/null 2>&1; sleep 5; done ) &
echo "[serverless-start] $(date -u +%FT%TZ) starting ComfyUI on 127.0.0.1:8188 and the proxy on port ${PORT:-80}"
( cd /ComfyUI && python3 main.py --listen 127.0.0.1 --port 8188 --disable-smart-memory \
    --output-directory /tmp/comfy-output 2>&1 | tee /tmp/comfyui.log ) &
exec python3 /opt/lb_proxy.py
