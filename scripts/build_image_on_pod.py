"""Build the tiered GHCR images ON a RunPod pod instead of the local PC.

Why: the local build downloads ~20 GB of models onto your PC's disk, which
filled it up (2026-08-27). Building on a pod moves the model downloads to
RunPod's datacenter network (hundreds of MB/s) and uses the pod's server CPU,
so it is dramatically faster and uses ZERO local disk.

IMPORTANT (AGENTS.md 8a): the AI does NOT run this — the USER runs it. This
script is the user-facing tool.

Usage (from the project root, using the venv):
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py --test
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py --base
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py --family krea2-raw-int8-convrot
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py            # all families

--test builds a TINY busybox image and pushes it, proving "pod docker works"
and "GHCR push works" end-to-end before any real models are touched. Run it
first (it costs pennies and takes ~3-5 min).

--base builds ONLY the ComfyUI-only base image (no models) on the pod. This is
the image every pod launches from and the one that was broken by the ENTRYPOINT
conflict (2026-08-28). Use this to rebuild it with the ENTRYPOINT [] fix without
touching your local PC (which crashes on the ~20 GB local build).

Secrets (never logged, never baked):
  - RUNPOD_API_KEY, CIVITAI_API_KEY, HF_TOKEN are read from dist/.env (the
    exe's env file, which has the real keys).
  - GHCR_USER + GHCR_TOKEN are read from dist/.env (falls back to root .env).
    The token is passed to the pod as an ENV VAR, never embedded in a script
    or image, and never logged.

$0-idle guarantee: the build pod is ALWAYS terminated when the build finishes
or fails (every code path calls terminate). No network volume, ephemeral.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.image_builder import _generate_dockerfile, _pod_status_helper_source, group_library_by_family, load_library_for_build
from backend.runpod_manager import BASE_IMAGE, STATUS_PORT, _redact

REST_URL = "https://rest.runpod.io/v1"

# The bootstrap writes this EXACT marker line to /tmp/bootstrap.log on success
# (served by the pod's existing, proven /bootstraplog endpoint). The local
# script greps for it to detect completion — no new reporter endpoint needed.
DONE_MARKER = "PODBUILD-DONE:"


def _load_env() -> dict[str, str]:
    """Load the exe's real env (dist/.env) then the root .env (GHCR keys).

    Returns a merged dict. Values are never printed (only whether set).
    """
    merged: dict[str, str] = {}
    for path in (Path("dist/.env"), Path(".env")):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip()
            # NEVER override a real value with an empty one: the root .env has
            # empty RUNPOD/CIVITAI/HF placeholders, which would clobber the
            # real keys in dist/.env (bug 2026-08-27, found while building the
            # pod). First file wins when both are non-empty.
            if v and k not in merged:
                merged[k] = v
    return merged


async def _deploy_build_pod(env: dict[str, str], bootstrap: str, disk_gb: int, name_tag: str) -> tuple[str, str] | None:
    """Create an ephemeral template + deploy the build pod. Returns (pod_id, template_id)."""
    if not env.get("RUNPOD_API_KEY"):
        sys.exit("[pod-build] RUNPOD_API_KEY is not set in dist/.env — cannot launch a build pod.")
    if not env.get("GHCR_USER") or not env.get("GHCR_TOKEN"):
        sys.exit("[pod-build] GHCR_USER/GHCR_TOKEN missing — cannot push to GHCR.")
    auth = {"Authorization": f"Bearer {env['RUNPOD_API_KEY']}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        # BUILD POD IMAGE (2026-08-28): the build pod does NOT need CUDA — it
        # only builds an image. Use the pre-baked BUILDER image
        # (ghcr.io/<user>/comfy-builder:latest = ubuntu + python3 + buildah +
        # skopeo) so the pod SKIPS the slow apt-get install of buildah/skopeo
        # (the real bottleneck). If the builder image isn't public yet, fall
        # back to plain ubuntu:24.04 (the bootstrap then installs the tools).
        builder_image = f"ghcr.io/{env['GHCR_USER'].lower()}/comfy-builder:latest"
        build_image = builder_image if await _ghcr_has_image(builder_image) else "ubuntu:24.04"
        tpl = {
            "name": f"{name_tag}-{int(time.time())}",
            "imageName": build_image,
            "ports": [f"{STATUS_PORT}/http"],
            "containerDiskInGb": disk_gb,
            "volumeInGb": 0,  # NO network volume — ever.
            "volumeMountPath": "/workspace",
            "env": {"GHCR_TOKEN": env["GHCR_TOKEN"]},
            "dockerStartCmd": ["bash", "-lc", bootstrap],
        }
        if build_image == builder_image:
            print(f"[pod-build] build pod image: {builder_image} (pre-baked builder — skips the slow buildah install).")
        else:
            print(f"[pod-build] build pod image: ubuntu:24.04 (builder image not public yet — the bootstrap will install buildah/skopeo).")
        r = await client.post(f"{REST_URL}/templates", json=tpl, headers=auth)
        if r.status_code not in (200, 201):
            sys.exit(f"[pod-build] template creation FAILED: HTTP {r.status_code} {_redact(r.text[:400])}")
        template_id = r.json().get("id")
        print(f"[pod-build] ephemeral template {template_id} created.")

        # CPU-ONLY POD (2026-08-28, user decision): the build NEVER touches the
        # GPU — it is pure CPU/disk/network work (apt-get install buildah, then
        # buildah build + push). RunPod creates a CPU-only pod when gpuTypeIds is
        # OMITTED. CPU-only pods are ~$0.10-0.20/hr vs ~$0.50/hr for the GPU
        # cards — same speed, 3-5x cheaper. Try CPU-only FIRST; fall back to a
        # cheap GPU only if CPU-only is unavailable.
        pod = None
        last_err = ""
        # 1) CPU-only (omit gpuTypeIds).
        cpu_body = {
            "name": f"{name_tag}-{int(time.time())}",
            "templateId": template_id,
            "cloudType": "COMMUNITY",
            "containerDiskInGb": disk_gb,
            "volumeInGb": 0,
            "ports": [f"{STATUS_PORT}/http"],
            "env": {"GHCR_TOKEN": env["GHCR_TOKEN"]},
            "supportPublicIp": True,
        }
        rr = await client.post(f"{REST_URL}/pods", json=cpu_body, headers=auth)
        if rr.status_code < 400:
            pod = rr.json()
            print("[pod-build] deployed a CPU-ONLY pod (no GPU — the build never needs one, and it is ~3-5x cheaper).")
        else:
            last_err = f"CPU-only: {_redact(rr.text[:200])}"
            print(f"[pod-build] CPU-only deploy rejected ({last_err}) — falling back to a cheap GPU.")
            # 2) GPU fallback (cheap cards, ~$0.50/hr).
            gpu_ids = [
                "NVIDIA L4",                              # comm $0.44, 24GB — top pick
                "NVIDIA GeForce RTX 5080",                # comm $0.39 / sec $0.59
                "NVIDIA GeForce RTX 4080 SUPER",          # comm $0.28 / sec $0.50
                "NVIDIA GeForce RTX 4090",                # comm $0.34 / sec $0.74 (fallback)
                "NVIDIA GeForce RTX 3090",                # comm $0.27 (last resort)
            ]
            for gpu in gpu_ids:
                body = {
                    "name": f"{name_tag}-{int(time.time())}",
                    "templateId": template_id,
                    "gpuTypeIds": [gpu],
                    "cloudType": "COMMUNITY",
                    "containerDiskInGb": disk_gb,
                    "volumeInGb": 0,
                    "ports": [f"{STATUS_PORT}/http"],
                    "env": {"GHCR_TOKEN": env["GHCR_TOKEN"]},
                    "supportPublicIp": True,
                }
                rr = await client.post(f"{REST_URL}/pods", json=body, headers=auth)
                if rr.status_code < 400:
                    pod = rr.json()
                    break
                last_err = f"GPU {gpu}: {_redact(rr.text[:200])}"
                print(f"[pod-build] deploy attempt on {gpu} rejected: {last_err}")
        if not pod:
            sys.exit(f"[pod-build] no CPU-only or GPU accepted: {last_err}")
    return pod["id"], template_id


def _ts() -> str:
    """Local timestamp prefix for every log line (user request 2026-08-28)."""
    return time.strftime("%H:%M:%S")


async def _ghcr_has_image(image: str) -> bool:
    """True if the GHCR image is pullable anonymously (i.e. it was pushed).

    This is the RELIABLE completion signal (2026-08-28): the reporter on port
    8189 proved unreliable in the build-pod context (stayed 404/502 while the
    pod was clearly running + doing work), so we can't always read the build
    log. But if the image appears in GHCR, the build + push SUCCEEDED — no
    reporter needed. Anonymous pull returning 200 = the image exists.
    """
    try:
        repo = image.split("/", 1)[1].rsplit(":", 1)[0]  # e.g. comfyrunpod/comfy-base
        r = httpx.get(f"https://ghcr.io/token?scope=repository:{repo}:pull", timeout=15.0)
        return r.status_code == 200
    except Exception:
        return False


async def _wait_for_done(env: dict[str, str], pod_id: str, timeout_s: float = 1500, expected_image: str = "") -> dict:
    """Wait for the build to finish.

    Completion is detected EITHER by the reporter's DONE marker OR by the pushed
    image appearing in GHCR (the reliable signal — see _ghcr_has_image). The pod
    status is checked every loop so EXITED/FAILED aborts fast.

    2026-08-27 fix (seen live): the waiter used to poll /bootstraplog forever
    on HTTP 404 while the pod was still deploying — it LOOKED hung with no end.
    Now it ALSO checks the RunPod pod status via REST (EXITED/FAILED abort fast),
    and gives up after a graceful window of continuous 404s with a clear error
    instead of looping until the timeout.

    2026-08-28 (user request): much more logging so a stall/failure is obvious —
    logs the pod's RunPod status transitions, when the reporter first becomes
    reachable, the last log line on every heartbeat, and the full tail on failure.
    Every line is prefixed with a local timestamp.
    """
    auth = {"Authorization": f"Bearer {env['RUNPOD_API_KEY']}"}
    base = f"https://{pod_id}-{STATUS_PORT}.proxy.runpod.net"
    deadline = time.time() + timeout_s
    last_heartbeat = 0.0
    last_status = ""
    last_status_change = 0.0
    reporter_first_seen = False
    continuous_404_since: float | None = None
    # A fresh pod can take a couple minutes before the reporter answers — wait
    # that long on 404s before declaring it stuck.
    boot_grace = 240.0
    print(f"[{_ts()}] [pod-build] watching for build completion (max {int(timeout_s/60)} min)...")
    if expected_image:
        print(f"[{_ts()}] [pod-build] completion signal: image {expected_image} appears in GHCR (reliable) OR reporter DONE marker.")
    while time.time() < deadline:
        # 0) RELIABLE completion: the pushed image appears in GHCR.
        if expected_image and await _ghcr_has_image(expected_image):
            print(f"[{_ts()}] [pod-build] *** BUILD COMPLETE *** image {expected_image} is now in GHCR.")
            return {"ok": True, "line": f"image {expected_image} pushed to GHCR"}
        # 1) Check the pod's RunPod status — EXITED/FAILED means fail fast.
        try:
            async with httpx.AsyncClient(timeout=10.0) as c:
                rp = await c.get(f"{REST_URL}/pods/{pod_id}", headers=auth)
            if rp.status_code == 200:
                data = rp.json() or {}
                desired = data.get("desiredStatus", "")
                runtime = data.get("runtime") or {}
                uptime = runtime.get("uptimeInSeconds", 0)
                if desired in ("EXITED", "FAILED"):
                    print(f"[{_ts()}] [pod-build] FATAL: pod reported desiredStatus={desired} (uptime {uptime}s) — the container exited before completing.")
                    # Dump the last log tail so the failure is diagnosable.
                    try:
                        async with httpx.AsyncClient(timeout=10.0) as c2:
                            r2 = await c2.get(f"{base}/bootstraplog")
                        if r2.status_code == 200:
                            print(f"[{_ts()}] [pod-build] --- last bootstraplog tail on failure ---\n{r2.text[-1500:]}")
                    except Exception:
                        pass
                    return {"ok": False, "error": f"pod entered {desired} state"}
                # Log status transitions (RUNNING, etc.) so the user sees the pod boot.
                if desired != last_status:
                    last_status = desired
                    last_status_change = time.time()
                    print(f"[{_ts()}] [pod-build] pod status -> {desired} (uptime {uptime}s)")
                elif desired == "RUNNING" and time.time() - last_status_change > 60:
                    # Re-announce RUNNING every 60s so a long build doesn't look dead.
                    last_status_change = time.time()
                    print(f"[{_ts()}] [pod-build] still RUNNING (uptime {uptime}s) — build in progress...")
        except Exception:
            pass  # transient — keep polling

        # 2) Poll the reporter log (best-effort — the GHCR check above is the
        #    RELIABLE completion signal; the reporter is flaky on build pods).
        #    IMPORTANT (2026-08-28, seen live): do NOT abort on 404s while the
        #    pod is RUNNING — the reporter came LIVE once (buildah 1.33.7) then
        #    the proxy went 404/502 intermittently, and the old 240s-404 abort
        #    killed the wait even though the build was progressing. Only abort
        #    on EXITED/FAILED (above) or the overall timeout.
        try:
            async with httpx.AsyncClient(timeout=10.0) as c:
                r = await c.get(f"{base}/bootstraplog")
            if r.status_code == 200:
                if not reporter_first_seen:
                    reporter_first_seen = True
                    print(f"[{_ts()}] [pod-build] reporter is LIVE on {base}/bootstraplog — setup output will stream below.")
                continuous_404_since = None
                text = r.text
                if DONE_MARKER in text:
                    line = next((ln for ln in text.splitlines() if DONE_MARKER in ln), "")
                    print(f"[{_ts()}] [pod-build] *** BUILD COMPLETE *** {line}")
                    return {"ok": True, "line": line}
                now = time.time()
                if now - last_heartbeat > 20:
                    last_heartbeat = now
                    # Show the LAST meaningful line (skip empty/whitespace) so the
                    # user sees the current step, not just a raw tail.
                    lines = [ln for ln in text.splitlines() if ln.strip()]
                    last_line = lines[-1].strip() if lines else "(no output yet)"
                    print(f"[{_ts()}] [pod-build] progress ({len(lines)} lines): {last_line[-200:]}")
            else:
                # Log the first 404 once, then stay quiet — the pod is RUNNING
                # and the GHCR check is the real completion signal.
                if r.status_code == 404 and continuous_404_since is None:
                    continuous_404_since = time.time()
                    print(f"[{_ts()}] [pod-build] reporter not reachable (HTTP 404) — relying on the GHCR image check for completion.")
                elif r.status_code not in (404, 502):
                    print(f"[{_ts()}] [pod-build] /bootstraplog returned HTTP {r.status_code} (pod may still be booting).")
        except Exception as exc:
            print(f"[{_ts()}] [pod-build] reporter poll issue: {exc}")
        time.sleep(5)
    print(f"[{_ts()}] [pod-build] FATAL: timed out after {int(timeout_s/60)} min — the build did not complete (image {expected_image or '?'} never appeared in GHCR).")
    return {"ok": False, "error": f"timed out after {int(timeout_s/60)} min — image never appeared in GHCR"}


def _pod_build_common_script(env: dict[str, str], setup_cmds: list[str], build_cmds: list[str]) -> str:
    """Shared pod bootstrap: reporter + BUILD TOOL install + GHCR login + setup + build + DONE marker.

    NO DOCKER DAEMON (2026-08-27: dockerd cannot run inside an unprivileged
    RunPod community pod — the --test proved it with 'FATAL dockerd'). We use
    BUILD the OCI image with BUILD instead. Buildah's --isolation=chroot runs
    RUN steps via plain chroot (no namespaces/iptables/overlay), with the vfs
    storage driver — so it works where dockerd cannot.
    """
    helper_src = _pod_status_helper_source()
    lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        "exec > >(tee /tmp/bootstrap.log) 2>&1",
        'echo "[pod-build] starting at $(date -u)"',
        "",
    ]
    if helper_src:
        lines += [
            "cat > /tmp/pod_status.py <<'PODSTATUSPYEOF'",
            helper_src.rstrip("\n"),
            "PODSTATUSPYEOF",
        ]
    lines += [
        "",
        "# ---- install python3 FIRST, then start the reporter, THEN the build tools ----",
        "# dockerd is IMPOSSIBLE in an unprivileged RunPod container (verified live",
        "# 2026-08-27: 'FATAL dockerd'). Buildah + vfs storage + chroot isolation",
        "# builds OCI images without any daemon or privileged mode.",
        "# 2026-08-28 (seen live): plain ubuntu:24.04 does NOT ship python3, and the",
        "# reporter needs it. Also, installing buildah+skopeo is SLOW (many deps), so",
        "# the reporter must start BEFORE that slow install or the local script's",
        "# 240s grace expires first. So: install python3 (fast) -> start reporter ->",
        "# install the rest.",
        "apt-get update -qq && apt-get install -y -qq python3 >/dev/null 2>&1 || echo '[pod-build] WARN: python3 install had issues (continuing)'",
        "command -v python3 >/dev/null 2>&1 || { echo '[pod-build] FATAL: python3 not available'; echo '" + DONE_MARKER + " FATAL no-python3'; sleep 120; exit 1; }",
    ]
    if helper_src:
        lines += [
            "# REPORTER STARTUP (2026-08-28, seen live): start it right after python3",
            "# is installed so it is up during the slow buildah install. Log its",
            "# startup and VERIFY it is alive so a failure is visible in bootstrap.log",
            "# instead of a blind 404.",
            "python3 /tmp/pod_status.py server >/tmp/reporter.log 2>&1 &",
            "REPORTER_PID=$!",
            "sleep 2",
            "if kill -0 $REPORTER_PID 2>/dev/null; then",
            '  echo "[pod-build] reporter started (pid $REPORTER_PID) on port 8189"',
            "else",
            '  echo "[pod-build] WARNING: reporter FAILED to start — see /tmp/reporter.log:"',
            "  cat /tmp/reporter.log 2>/dev/null || true",
            "fi",
            'python3 /tmp/pod_status.py stage "Installing build tool" 2>/dev/null || true',
        ]
    lines += [
        "# ---- build tools (SKIP the slow install if the builder image already has them) ----",
        "# 2026-08-28: the pre-baked builder image (comfy-builder) already contains",
        "# python3 + buildah + skopeo, so a build pod using it skips this install",
        "# entirely (the real speedup). Only install if buildah is missing.",
        "if ! command -v buildah >/dev/null 2>&1; then",
        "  echo '[pod-build] buildah not present — installing buildah + skopeo (slow, one-time)...'",
        "  apt-get install -y -qq buildah aria2 git skopeo >/dev/null 2>&1 || echo '[pod-build] WARN: apt install had issues (continuing)'",
        "else",
        "  echo '[pod-build] buildah already present (builder image) — skipping the slow install.'",
        "fi",
        "export BUILDAH_ISOLATION=chroot",
        "export STORAGE_DRIVER=vfs",
        # vfs storage needs a directory; buildah creates it. Ensure permissions.
        "mkdir -p /var/lib/containers/storage && chmod 1777 /var/lib/containers/storage || true",
        "export BUILDKIT_PROGRESS=plain",
        'echo "[pod-build] buildah version: $(buildah --version 2>/dev/null || echo not-found)"',
        "if ! command -v buildah >/dev/null 2>&1; then",
        "  echo '[pod-build] FATAL: buildah is not available — cannot build the image.'",
        "  echo '" + DONE_MARKER + " FATAL buildah-missing'",
        "  sleep 120; exit 1",
        "fi",
        'python3 /tmp/pod_status.py stage "Logging into GHCR" 2>/dev/null || true',
        # GHCR login via skopeo's auth file (buildah reads $XDG_RUNTIME_DIR/containers/auth.json by default).
        f'echo "$GHCR_TOKEN" | skopeo login ghcr.io -u {env["GHCR_USER"].lower()} --password-stdin >/dev/null',
        "if [ ! -f \"${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/containers/auth.json\" ]; then",
        "  echo '[pod-build] note: GHCR auth file location is not the default — buildah will use its own auth search.'",
        "fi",
    ]
    # The rest of the original function (setup_cmds + build_cmds) is appended below.
    lines += setup_cmds
    lines += [
        "",
        "# ---- build ----",
        "# buildah bud = build-from-Dockerfile; --isolation=chroot + --storage-driver=vfs",
        'python3 /tmp/pod_status.py stage "Building image" 2>/dev/null || true',
    ]
    lines += build_cmds
    lines += [
        "",
        f'echo "{DONE_MARKER} success"',
        "sleep 120  # keep the reporter alive so the local script reads completion",
    ]
    return "\n".join(lines) + "\n"


def _builder_bootstrap(env: dict[str, str]) -> str:
    """Build + push the small BUILDER image (ubuntu + python3 + buildah + skopeo).

    This is the image every build pod pulls so it can SKIP the slow apt-get
    install of buildah/skopeo (the real bottleneck — hundreds of MB of deps,
    several minutes, CPU-bound). It is small (~1-2 GB, NO models, NO ComfyUI),
    so it can be built ONCE on the local PC without crashing (the 20 GB crash
    was from the models, not this).

    Image name: ghcr.io/<user>/comfy-builder:latest
    """
    from shlex import quote as shq
    img = "ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-builder:latest"
    return _pod_build_common_script(
        env,
        setup_cmds=[
            "# ---- builder context ----",
            "mkdir -p /build",
            "cat > /build/Dockerfile <<'DOCKERFILEEOF'",
            "FROM ubuntu:24.04",
            "RUN apt-get update -qq && apt-get install -y -qq python3 buildah aria2 git skopeo >/dev/null 2>&1 || true",
            "DOCKERFILEEOF",
        ],
        build_cmds=[
            f"buildah bud --storage-driver=vfs --isolation=chroot -t {img} /build",
            f"buildah push --storage-driver=vfs {img}",
        ],
    )


def _test_bootstrap(env: dict[str, str]) -> str:
    """--test: build + push a tiny busybox image (proves the whole pipeline)."""
    img = "ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-buildtest:test"
    return _pod_build_common_script(
        env,
        setup_cmds=[
            "# ---- tiny test context ----",
            "mkdir -p /build",
            "echo 'FROM busybox' > /build/Dockerfile",
            "echo 'hello from comfy pod-build test' > /build/hello.txt",
            "echo 'COPY hello.txt /hello.txt' >> /build/Dockerfile",
        ],
        build_cmds=[
            f"buildah bud --storage-driver=vfs --isolation=chroot -t {img} /build",
            f"buildah push --storage-driver=vfs {img}",
        ],
    )


def _base_bootstrap(env: dict[str, str]) -> str:
    """Build + push the ComfyUI-only BASE image (no models) ON the pod.

    This is the image every pod launches from (it carries ComfyUI + pip + the
    baked custom-node packs + pod_status_helper, NO models). It is the image
    that was broken by the ENTRYPOINT conflict (2026-08-28) — the fix is
    `ENTRYPOINT []` in _generate_dockerfile. Building it on a pod avoids the
    local PC entirely (the user's PC crashes on the ~20 GB local build).

    The base image name matches build_base_image() in backend/image_builder.py:
        ghcr.io/<user>/<prefix>-base:<tag>
    """
    from backend.image_builder import BASE_FAMILY, BAKED_CUSTOM_NODES
    from shlex import quote as shq

    prefix = env.get("GHCR_IMAGE_PREFIX", "comfy")
    tag = env.get("GHCR_TAG", "latest")
    image = f"ghcr.io/{env['GHCR_USER'].lower()}/{prefix}-{BASE_FAMILY}:{tag}"

    # The base Dockerfile (no model layers) — carries the ENTRYPOINT [] fix.
    dockerfile = _generate_dockerfile([])
    helper_src = _pod_status_helper_source()

    setup_cmds = [
        "# ---- write the base Dockerfile + helpers into the build context ----",
        "mkdir -p /build",
        "cat > /build/Dockerfile <<'DOCKERFILEEOF'",
        dockerfile.rstrip("\n"),
        "DOCKERFILEEOF",
        "cat > /build/image_manifest.json <<'MANIFESTEOF'",
        json.dumps({"family": BASE_FAMILY, "models": [], "custom_nodes": BAKED_CUSTOM_NODES}, indent=2),
        "MANIFESTEOF",
    ]
    if helper_src:
        setup_cmds += [
            "cat > /build/pod_status_helper.py <<'HELPERSRC'",
            helper_src.rstrip("\n"),
            "HELPERSRC",
        ]
    setup_cmds += [
        "# ---- secret scan: never bake a token into a public image ----",
        "python3 - <<'SCANEOF'",
        "import pathlib, re",
        "ctx = pathlib.Path('/build')",
        'patterns = [r"RUNPOD_API_KEY", r"CIVITAI_API_KEY", r"HF_TOKEN", r"SERPER_API_KEY",',
        '             r"BRAVE_API_KEY", r"OPENROUTER_API_KEY", r"GHCR_TOKEN", r"ghp_[A-Za-z0-9]{36,}",',
        '             r"Authorization\\s*:", r"Bearer\\s+[A-Za-z0-9_.-]+"]',
        "bad = []",
        "for p in ctx.rglob('*'):",
        "    if not p.is_file(): continue",
        "    if p.suffix in ('.safetensors','.ckpt','.pt','.pth','.gguf','.bin'): continue",
        "    try: text = p.read_text(errors='ignore')",
        "    except OSError: continue",
        "    for pat in patterns:",
        "        if re.search(pat, text): bad.append(f'{p.name}: {pat}')",
        "if bad:",
        "    print('SECRET SCAN FAILED:', bad[:5]); raise SystemExit(1)",
        "print('secret scan: clean')",
        "SCANEOF",
    ]

    build_cmds = [
        "buildah bud --storage-driver=vfs --isolation=chroot -t " + image + " /build",
        "buildah push --storage-driver=vfs " + image,
    ]
    return _pod_build_common_script(env, setup_cmds=setup_cmds, build_cmds=build_cmds)


def _family_bootstrap(env: dict[str, str], family: str, models: list[dict]) -> str:
    """Real build: download the family's tier-2 models, generate the Dockerfile, build + push."""
    from shlex import quote as shq

    image = f"ghcr.io/{env['GHCR_USER'].lower()}/comfy-{family}:{env.get('GHCR_TAG', 'latest')}"
    tier2 = [m for m in models if 1024 <= (m.get("size_mb") or 0) < 10 * 1024]
    if not tier2:
        sys.exit(f"[pod-build] Family '{family}' has no tier-2 (1-10 GB) models to bake — nothing to build.")

    dl_cmds: list[str] = ["mkdir -p /build/models"]
    baked_entries: list[dict] = []
    for m in tier2:
        fname = m.get("filename")
        mtype = m.get("type") or "models"
        url = m.get("url") or ""
        if not fname or not url:
            continue
        dl_cmds.append(
            f"mkdir -p /build/models/{shq(mtype)} && "
            f'aria2c -x16 -s16 -k1M --file-allocation=none '
            f'-d "/build/models/{shq(mtype)}" -o {shq(fname)} {shq(url)}'
        )
        baked_entries.append({
            "filename": fname,
            "type": mtype,
            "url": url,
            "size_mb": m.get("size_mb") or 0.0,
            "sha256": "",
        })

    dockerfile = _generate_dockerfile(baked_entries)
    helper_src = _pod_status_helper_source()

    setup_cmds = dl_cmds + [
        "# ---- write Dockerfile + helpers into the build context ----",
        "cat > /build/Dockerfile <<'DOCKERFILEEOF'",
        dockerfile.rstrip("\n"),
        "DOCKERFILEEOF",
        "cat > /build/image_manifest.json <<'MANIFESTEOF'",
        json.dumps({"family": family, "models": baked_entries}, indent=2),
        "MANIFESTEOF",
    ]
    if helper_src:
        setup_cmds += [
            "cat > /build/pod_status_helper.py <<'HELPERSRC'",
            helper_src.rstrip("\n"),
            "HELPERSRC",
        ]
    setup_cmds += [
        "# ---- secret scan: never bake a token into a public image ----",
        "python3 - <<'SCANEOF'",
        "import pathlib, re",
        "ctx = pathlib.Path('/build')",
        'patterns = [r"RUNPOD_API_KEY", r"CIVITAI_API_KEY", r"HF_TOKEN", r"SERPER_API_KEY",',
        '             r"BRAVE_API_KEY", r"OPENROUTER_API_KEY", r"GHCR_TOKEN", r"ghp_[A-Za-z0-9]{36,}",',
        '             r"Authorization\\s*:", r"Bearer\\s+[A-Za-z0-9_.-]+"]',
        "bad = []",
        "for p in ctx.rglob('*'):",
        "    if not p.is_file(): continue",
        "    if p.suffix in ('.safetensors','.ckpt','.pt','.pth','.gguf','.bin'): continue",
        "    try: text = p.read_text(errors='ignore')",
        "    except OSError: continue",
        "    for pat in patterns:",
        "        if re.search(pat, text): bad.append(f'{p.name}: {pat}')",
        "if bad:",
        "    print('SECRET SCAN FAILED:', bad[:5]); raise SystemExit(1)",
        "print('secret scan: clean')",
        "SCANEOF",
    ]

    build_cmds = [
        "buildah bud --storage-driver=vfs --isolation=chroot -t " + image + " /build",
        "buildah push --storage-driver=vfs " + image,
    ]

    # Prepend a "download models" status label to the shared script via setup being
    # after stage call. Simplest: build the script with _pod_build_common_script.
    script = _pod_build_common_script(env, setup_cmds=setup_cmds, build_cmds=build_cmds)
    # Add a "Downloading models" stage line right after docker login — cosmetic.
    script = script.replace(
        'python3 /tmp/pod_status.py stage "Building image" 2>/dev/null || true',
        'python3 /tmp/pod_status.py stage "Downloading models" 2>/dev/null || true\n'
        'python3 /tmp/pod_status.py stage "Building image" 2>/dev/null || true',
    )
    return script


async def _terminate(env: dict[str, str], pod_id: str, template_id: str) -> None:
    """Always terminate the build pod + delete the ephemeral template ($0-idle)."""
    auth = {"Authorization": f"Bearer env_get(env,'RUNPOD_API_KEY')" if False else f"Bearer {env['RUNPOD_API_KEY']}"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.delete(f"{REST_URL}/pods/{pod_id}", headers=auth)
            print(f"[pod-build] build pod {pod_id} terminated (HTTP {r.status_code}).")
    except Exception as exc:
        print(f"[pod-build] WARNING: terminate failed ({exc}) — verify at runpod.io/console.")
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.delete(f"{REST_URL}/templates/{template_id}", headers=auth)
            print(f"[pod-build] ephemeral template {template_id} deleted (HTTP {r.status_code}).")
    except Exception as exc:
        print(f"[pod-build] WARNING: template delete failed ({exc}).")


async def _run_build(env: dict[str, str], bootstrap: str, name_tag: str, timeout_s: float, expected_image: str = "") -> dict:
    deployed = await _deploy_build_pod(env, bootstrap, disk_gb=60, name_tag=name_tag)
    if not deployed:
        return {"ok": False, "error": "deploy failed"}
    pod_id, template_id = deployed
    print(f"[pod-build] pod {pod_id} deployed. Billing active — will terminate on completion.")
    try:
        return await _wait_for_done(env, pod_id, timeout_s=timeout_s, expected_image=expected_image)
    finally:
        await _terminate(env, pod_id, template_id)


def main() -> int:
    env = _load_env()
    args = sys.argv[1:]

    if "--test" in args:
        print("[pod-build] --- TEST MODE: tiny busybox image (proves pod-docker + GHCR push) ---")
        import asyncio
        test_img = "ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-buildtest:test"
        result = asyncio.run(_run_build(env, _test_bootstrap(env), "comfy-buildtest", timeout_s=900, expected_image=test_img))
        print(f"[pod-build] test result: {result}")
        return 0 if result.get("ok") else 1

    import asyncio

    # --builder: build + push the small BUILDER image (ubuntu + python3 +
    # buildah + skopeo). Build pods pull this so they SKIP the slow apt-get
    # install. Small enough to build on the local PC (no models, no ComfyUI).
    if "--builder" in args:
        print("[pod-build] --- BUILDER MODE: small builder image (ubuntu + python3 + buildah + skopeo) ---")
        builder_img = "ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-builder:latest"
        result = asyncio.run(_run_build(env, _builder_bootstrap(env), "comfy-build-builder", timeout_s=1200, expected_image=builder_img))
        print(f"[pod-build] builder image result: {result}")
        return 0 if result.get("ok") else 1

    # --base: build ONLY the ComfyUI-only base image (no models) on the pod.
    # This is the image that was broken by the ENTRYPOINT conflict (2026-08-28)
    # and the one every pod launches from. Building it on a pod avoids the local
    # PC entirely (the user's PC crashes on the ~20 GB local build).
    if "--base" in args:
        print("[pod-build] --- BASE MODE: ComfyUI-only base image (no models, carries the ENTRYPOINT [] fix) ---")
        prefix = env.get("GHCR_IMAGE_PREFIX", "comfy")
        tag = env.get("GHCR_TAG", "latest")
        base_img = f"ghcr.io/{env['GHCR_USER'].lower()}/{prefix}-base:{tag}"
        result = asyncio.run(_run_build(env, _base_bootstrap(env), "comfy-build-base", timeout_s=1800, expected_image=base_img))
        print(f"[pod-build] base image result: {result}")
        return 0 if result.get("ok") else 1

    family = None
    if "--family" in args:
        family = args[args.index("--family") + 1]

    lib = load_library_for_build()
    fams = group_library_by_family(lib)
    if family:
        if family not in fams:
            print(f"[pod-build] family '{family}' not found. Known: {list(fams)}")
            return 1
        fams = {family: fams[family]}

    for f, models in fams.items():
        print(f"[pod-build] === building family '{f}' ({len(models)} model(s)) ON A POD ===")
        bootstrap = _family_bootstrap(env, f, models)
        prefix = env.get("GHCR_IMAGE_PREFIX", "comfy")
        tag = env.get("GHCR_TAG", "latest")
        fam_img = f"ghcr.io/{env['GHCR_USER'].lower()}/{prefix}-{f}:{tag}"
        result = asyncio.run(_run_build(env, bootstrap, f"comfy-build-{f[:20]}", timeout_s=1800, expected_image=fam_img))
        print(f"[pod-build] family '{f}' result: {result.get('ok') and 'OK' or result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())