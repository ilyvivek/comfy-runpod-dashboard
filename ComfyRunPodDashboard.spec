# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['desktop_app.py'],
    pathex=[],
    binaries=[],
    datas=[('F:/Stash/comfy-runpod-dashboard/frontend', 'frontend'), ('F:/Stash/comfy-runpod-dashboard/assets/app_icons', 'assets/app_icons'), ('F:/Stash/comfy-runpod-dashboard/backend/assistant_knowledge.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/assistant_guidelines.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/nano_banana_guidelines.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/prompt_template.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/tier0_rules.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/tier0_creative_process.md', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/open_questions.json', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/custom_node_registry.json', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/pod_status_helper.py', 'backend'), ('F:/Stash/comfy-runpod-dashboard/backend/face_detection_yunet_2023mar.onnx', 'backend'), ('F:/Stash/comfy-runpod-dashboard/scripts/civitai_upload_driver.js', 'scripts')],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.http.h11_impl', 'uvicorn.protocols.websockets.auto', 'uvicorn.protocols.websockets.wsproto_impl', 'uvicorn.lifespan.on', 'backend.agent_loop', 'backend.app_icon', 'backend.shared_tls', 'backend.ah_gallery_api', 'pystray', 'pystray._win32', 'pystray._base', 'PIL.Image', 'backend.agent_listeners', 'backend.hf_upload', 'backend.model_hosting', 'backend.pod_logs_archive', 'backend.url_repair', 'backend.civarchive', 'backend.generation_queue', 'backend.graph_validate', 'backend.experiments', 'backend.characters', 'backend.body_types', 'backend.memory_edit', 'backend.prompt_template', 'backend.tier0_rules', 'backend.data_paths', 'backend.appearance', 'backend.sessions_api', 'backend.gpu_live_api', 'backend.spending_api', 'backend.model_catalog', 'backend.assistant_usage', 'backend.context_fetchers', 'backend.face_crop', 'cv2', 'backend.open_questions', 'backend.gpu_preferences', 'backend.gpu_stats', 'backend.gpu_cooldowns', 'backend.gallery_favorites', 'backend.time_lock', 'backend.reference_images', 'backend.face_swap', 'backend.face_identity', 'backend.control_net', 'backend.lora_training', 'backend.ai_config_api', 'backend.ai_engines', 'backend.ai_engines.base', 'backend.ai_engines.discovery', 'backend.ai_engines.limits', 'backend.ai_engines.claude_cli', 'backend.ai_engines.antigravity_cli', 'backend.ai_engines.openrouter', 'backend.ai_engines.store', 'backend.ai_engines.router', 'json_repair', 'boto3', 'botocore', 'boto3.s3.transfer'],
    hookspath=['F:/Stash/comfy-runpod-dashboard/scripts/pyinstaller_hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'unittest', 'pydoc', 'doctest', 'pytest'],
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
    upx=False,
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
    upx=False,
    upx_exclude=[],
    name='ComfyRunPodDashboard',
)
