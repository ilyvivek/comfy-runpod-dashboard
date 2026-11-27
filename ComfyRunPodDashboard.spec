# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['desktop_app.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/epicv/Documents/comfy-runpod-dashboard/frontend', 'frontend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/assistant_knowledge.md', 'backend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/assistant_guidelines.md', 'backend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/open_questions.json', 'backend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/custom_node_registry.json', 'backend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/pod_status_helper.py', 'backend'), ('C:/Users/epicv/Documents/comfy-runpod-dashboard/backend/face_detection_yunet_2023mar.onnx', 'backend')],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.http.h11_impl', 'uvicorn.protocols.websockets.auto', 'uvicorn.protocols.websockets.wsproto_impl', 'uvicorn.lifespan.on', 'backend.agent_loop', 'backend.agent_listeners', 'backend.hf_upload', 'backend.model_hosting', 'backend.pod_logs_archive', 'backend.url_repair', 'backend.civarchive', 'backend.generation_queue', 'backend.graph_validate', 'backend.experiments', 'backend.characters', 'backend.body_types', 'backend.memory_edit', 'backend.data_paths', 'backend.model_catalog', 'backend.assistant_usage', 'backend.context_fetchers', 'backend.face_crop', 'cv2', 'backend.open_questions', 'backend.gpu_preferences', 'backend.gpu_stats', 'backend.gpu_cooldowns', 'backend.gallery_favorites', 'backend.time_lock', 'backend.reference_images', 'backend.face_swap', 'backend.face_identity', 'backend.control_net', 'backend.lora_training', 'json_repair', 'boto3', 'botocore', 'boto3.s3.transfer'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ComfyRunPodDashboard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ComfyRunPodDashboard',
)
