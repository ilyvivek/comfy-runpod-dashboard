"""Build the tiered GHCR images ON a RunPod pod instead of the local PC.

Why: the local build downloads ~20 GB of models onto your PC's disk, which
filled it up (2026-08-27). Building on a pod moves the model downloads to
RunPod's datacenter network (hundreds of MB/s) and uses the pod's server CPU,
so it is dramatically faster and uses ZERO local disk.

IMPORTANT (AGENTS.md 8a): the AI does NOT run this — the USER runs it. This
script is the user-facing tool.

Usage (from the project root, using the venv):
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py --test
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py --family krea2-raw-int8-convrot
  .\\venv\\Scripts\\python.exe scripts\\build_image_on_pod.py            # all families

--test builds a TINY busybox image and pushes it, proving "pod docker works"
and "GHCR push works" end-to-end before any real models are touched. Run it
first (it costs pennies and takes ~3-5 min).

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
        tpl = {
            "name": f"{name_tag}-{int(time.time())}",
            "imageName": BASE_IMAGE,
            "ports": [f"{STATUS_PORT}/http"],
            "containerDiskInGb": disk_gb,
            "volumeInGb": 0,  # NO network volume — ever.
            "volumeMountPath": "/workspace",
            "env": {"GHCR_TOKEN": env["GHCR_TOKEN"]},
            "dockerStartCmd": ["bash", "-lc", bootstrap],
        }
        r = await client.post(f"{REST_URL}/templates", json=tpl, headers=auth)
        if r.status_code not in (200, 201):
            sys.exit(f"[pod-build] template creation FAILED: HTTP {r.status_code} {_redact(r.text[:400])}")
        template_id = r.json().get("id")
        print(f"[pod-build] ephemeral template {template_id} created.")

        # Cheapest available GPU (the build needs NO GPU compute — any instance works).
        gpu_ids = ["NVIDIA GeForce RTX 3070", "NVIDIA GeForce RTX 3090", "NVIDIA RTX A4000"]
        pod = None
        last_err = ""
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
            sys.exit(f"[pod-build] no GPU accepted: {last_err}")
    return pod["id"], template_id


async def _wait_for_done(pod_id: str, timeout_s: float = 1500) -> dict:
    """Poll the pod's /bootstraplog for the DONE marker (no new endpoint needed)."""
    base = f"https://{pod_id}-{STATUS_PORT}.proxy.runpod.net"
    deadline = time.time() + timeout_s
    last_heartbeat = 0.0
    print(f"[pod-build] watching {base}/bootstraplog for '{DONE_MARKER}' (max {int(timeout_s/60)} min)...")
    while time.time() < deadline:
        try:
            async with httpx.AsyncClient(timeout=10.0) as c:
                r = await c.get(f"{base}/bootstraplog")
            if r.status_code == 200:
                text = r.text
                if DONE_MARKER in text:
                    line = next((ln for ln in text.splitlines() if DONE_MARKER in ln), "")
                    print(f"[pod-build] *** BUILD COMPLETE *** {line}")
                    return {"ok": True, "line": line}
                now = time.time()
                if now - last_heartbeat > 30:
                    last_heartbeat = now
                    tail = text[-300:].strip()
                    print(f"[pod-build] progress: {tail[-250:]}")
            else:
                print(f"[pod-build] /bootstraplog returned HTTP {r.status_code} (pod may still be booting).")
        except Exception as exc:
            print(f"[pod-build] reporter poll issue: {exc}")
        time.sleep(5)
    return {"ok": False, "error": f"timed out after {int(timeout_s/60)} min"}


def _pod_build_common_script(env: dict[str, str], setup_cmds: list[str], build_cmds: list[str]) -> str:
    """Shared pod bootstrap: reporter + docker install + GHCR login + setup + build + DONE marker."""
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
            "setsid nohup python3 /tmp/pod_status.py server >/dev/null 2>&1 &",
            'python3 /tmp/pod_status.py stage "Installing Docker" 2>/dev/null || true',
        ]
    lines += [
        "",
        "# ---- install docker + tools ----",
        "# A failure here must NOT make the bootstrap exit under `set -e` — that",
        "# made RunPod restart the container in an infinite loop (seen live",
        "# 2026-08-27: 'starting at' repeated every ~2.5 min while dockerd failed).",
        "apt-get update -qq && apt-get install -y -qq docker.io aria2 git >/dev/null 2>&1 || echo '[pod-build] WARN: apt install had issues (continuing)'",
        "rm -f /tmp/dockerd.log",
        "nohup dockerd --storage-driver=vfs --host=unix:///var/run/docker.sock >/tmp/dockerd.log 2>&1 &",
        "DOCKER_OK=0",
        "for i in $(seq 1 90); do docker info >/dev/null 2>&1 && DOCKER_OK=1 && break; sleep 2; done",
        'if [ "$DOCKER_OK" != "1" ]; then',
        "  echo '[pod-build] FATAL: dockerd never became ready.'",
        "  echo '[pod-build] --- dockerd log (last 40 lines) ---'",
        "  tail -n 40 /tmp/dockerd.log 2>/dev/null || true",
        "  echo '[pod-build] --- end dockerd log ---'",
        "  echo '" + DONE_MARKER + " FATAL dockerd'",
        "  sleep 120; exit 1",
        "fi",
        "echo \"[pod-build] dockerd ready (docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown))\"",
        "python3 /tmp/pod_status.py stage \"Logging into GHCR\" 2>/dev/null || true",
        f'echo "$GHCR_TOKEN" | docker login ghcr.io -u {env["GHCR_USER"].lower()} --password-stdin >/dev/null',
        "if ! docker info >/dev/null 2>&1; then",
        "  echo '[pod-build] FATAL: docker daemon not healthy after login — cannot proceed.'",
        "  echo '" + DONE_MARKER + " FATAL docker-daemon-not-healthy'",
        "  sleep 120; exit 1",
        "fi",
    ]
    lines += setup_cmds
    lines += [
        "",
        "# ---- build ----",
        'python3 /tmp/pod_status.py stage "Building image" 2>/dev/null || true',
    ]
    lines += build_cmds
    lines += [
        "",
        f'echo "{DONE_MARKER} success"',
        "sleep 120  # keep the reporter alive so the local script reads completion",
    ]
    return "\n".join(lines)


def _test_bootstrap(env: dict[str, str]) -> str:
    """--test: build + push a tiny busybox image (proves the whole pipeline)."""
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
            "docker build -t ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-buildtest:test /build",
            "docker push ghcr.io/" + env["GHCR_USER"].lower() + "/comfy-buildtest:test",
        ],
    )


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
        "docker build -t " + image + " /build",
        "docker push " + image,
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


async def _run_build(env: dict[str, str], bootstrap: str, name_tag: str, timeout_s: float) -> dict:
    deployed = await _deploy_build_pod(env, bootstrap, disk_gb=60, name_tag=name_tag)
    if not deployed:
        return {"ok": False, "error": "deploy failed"}
    pod_id, template_id = deployed
    print(f"[pod-build] pod {pod_id} deployed. Billing active — will terminate on completion.")
    try:
        return await _wait_for_done(pod_id, timeout_s=timeout_s)
    finally:
        await _terminate(env, pod_id, template_id)


def main() -> int:
    env = _load_env()
    args = sys.argv[1:]

    if "--test" in args:
        print("[pod-build] --- TEST MODE: tiny busybox image (proves pod-docker + GHCR push) ---")
        import asyncio
        result = asyncio.run(_run_build(env, _test_bootstrap(env), "comfy-buildtest", timeout_s=900))
        print(f"[pod-build] test result: {result}")
        return 0 if result.get("ok") else 1

    import asyncio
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
        result = asyncio.run(_run_build(env, bootstrap, f"comfy-build-{f[:20]}", timeout_s=1800))
        print(f"[pod-build] family '{f}' result: {result.get('ok') and 'OK' or result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())