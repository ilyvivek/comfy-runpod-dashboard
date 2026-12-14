"""CASES: batch1214_c_studio_mcp_pod_paid

PAID (1 real ephemeral pod, 1 fast image generation through the Comfy Studio MCP server).
Split into 3 sequential checks so each phase stays comfortably inside harness.py's
360 s per-check cap:
  1. MCP enqueue_generation (default stack) + MCP launch_pod + reuse check + live screenshot
  2. Wait for the pod to finish downloading models & booting ComfyUI
  3. MCP wait_for_queue_done -> verify PNG on disk -> verify $0-idle auto-terminate (0 pods)
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers import agent_flow as aflow  # noqa: E402
from helpers.b1213 import app_base, blog, post_json  # noqa: E402

name = "batch1214_c_studio_mcp_pod_paid"
LABEL = "batch1214_c"
PLUGIN_SERVER = Path.home() / ".gemini" / "config" / "plugins" / "comfy-studio" / "server.mjs"
SHOTS_DIR = Path(__file__).resolve().parent.parent / "results" / "screenshots"


def _mcp_call(tool_name: str, tool_args: dict, timeout_s: float = 120.0) -> dict:
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "harness-paid", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": tool_args}},
    ]
    proc = subprocess.Popen(
        ["node", str(PLUGIN_SERVER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for r in reqs:
            proc.stdin.write(json.dumps(r) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        out, err = proc.communicate(timeout=timeout_s)
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if msg.get("id") == 2:
                    return msg
            except Exception:
                pass
        raise RuntimeError(f"no MCP response for {tool_name}; stderr={err[:300]}")
    finally:
        if proc.poll() is None:
            proc.kill()


def _parse_mcp_json(msg: dict, label: str) -> dict:
    if "error" in msg:
        raise RuntimeError(f"MCP error ({label}): {msg['error']}")
    res = msg.get("result") or {}
    txt = ((res.get("content") or [{}])[0]).get("text", "")
    if res.get("isError"):
        raise RuntimeError(f"MCP tool returned isError ({label}): {txt}")
    return json.loads(txt)


async def setup(harness: dict) -> None:
    await aflow.standard_setup(harness, LABEL)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    orig = harness["http_get"]("/api/settings/agent-mode", timeout=10.0) or {}
    harness["c1214_orig_agent_mode"] = bool(orig.get("use_vscode_agent", False))
    harness["c1214_state"] = {}
    base = app_base(harness)
    post_json(base, "/api/queue/cancel-all", {}, timeout=10.0)
    post_json(base, "/api/queue/clear", {}, timeout=10.0)
    post_json(base, "/api/queue/auto-terminate", {"enabled": True}, timeout=10.0)
    post_json(base, "/api/settings/agent-mode", {"use_vscode_agent": True}, timeout=10.0)


async def teardown(harness: dict) -> None:
    base = app_base(harness)
    try:
        post_json(base, "/api/settings/agent-mode", {"use_vscode_agent": bool(harness.get("c1214_orig_agent_mode", False))}, timeout=10.0)
    except Exception:
        pass
    await aflow.standard_teardown(harness, LABEL)


async def _check_1_enqueue_launch_reuse(harness: dict) -> dict:
    page = harness["driver"].page
    st = harness.setdefault("c1214_state", {})
    await page.evaluate("() => { const b = document.getElementById('rail-chat'); if (b) b.click(); }")
    await asyncio.sleep(0.6)

    blog(LABEL, "Calling MCP enqueue_generation (use_default_models=True)...")
    q_msg = await asyncio.to_thread(
        _mcp_call,
        "enqueue_generation",
        {
            "use_default_models": True,
            "prompt": "Warm golden-hour editorial portrait photograph on 35mm Kodak Portra film, a smiling young woman standing on a sunlit terracotta balcony overlooking the sea, soft sea breeze in her hair, crisp natural skin texture, shallow depth of field.",
            "negative_prompt": "watermark, text, cartoon, illustration, 3d render, deformed hands, extra fingers",
            "steps": 12,
            "cfg": 1.0,
            "width": 768,
            "height": 1024,
            "post_title": "MCP Studio Smoke Test",
            "intent": "Verify Comfy Studio MCP enqueue + pod launch + wait + auto-terminate",
        },
        30.0,
    )
    q_data = _parse_mcp_json(q_msg, "enqueue_generation")
    if not q_data.get("ok") or not q_data.get("job_id"):
        return {"ok": False, "evidence": f"enqueue_generation failed: {q_data}"}
    st["job_id"] = q_data["job_id"]
    blog(LABEL, f"Queued job {st['job_id']} with {q_data.get('model_count')} default models.")

    blog(LABEL, "Calling MCP launch_pod...")
    l1_msg = await asyncio.to_thread(_mcp_call, "launch_pod", {"container_disk_gb": 30}, 120.0)
    l1_data = _parse_mcp_json(l1_msg, "launch_pod #1")
    pod_id = (l1_data.get("pod") or {}).get("pod_id")
    gpu_lbl = (l1_data.get("pod") or {}).get("gpu_label") or ""
    if not l1_data.get("ok") or not pod_id:
        return {"ok": False, "evidence": f"launch_pod #1 failed: {l1_data}"}
    st["pod_id"] = pod_id
    blog(LABEL, f"Pod launched: {pod_id} ({gpu_lbl})")

    l2_msg = await asyncio.to_thread(_mcp_call, "launch_pod", {"container_disk_gb": 30}, 30.0)
    l2_data = _parse_mcp_json(l2_msg, "launch_pod #2 reuse")
    if not (l2_data.get("ok") and l2_data.get("reused") is True and (l2_data.get("pod") or {}).get("pod_id") == pod_id):
        return {"ok": False, "evidence": f"launch_pod #2 did not reuse pod {pod_id}: {l2_data}"}
    blog(LABEL, f"launch_pod #2 cleanly reused pod {pod_id}.")

    await asyncio.sleep(2.0)
    shot_live = SHOTS_DIR / "batch1214_c_01_live_run_external_agent.png"
    await page.screenshot(path=str(shot_live))
    blog(LABEL, f"Saved live-run screenshot: {shot_live}")
    return {"ok": True, "evidence": f"Queued {st['job_id']} ({q_data.get('model_count')} models), launched {pod_id} ({gpu_lbl}), reuse verified"}


async def _check_2_wait_comfy_ready(harness: dict) -> dict:
    st = harness.get("c1214_state") or {}
    if not st.get("pod_id"):
        return {"ok": False, "evidence": "no pod launched in step 1"}
    deadline = time.time() + 340.0
    t0 = time.time()
    last = {}
    while time.time() < deadline:
        last = harness["http_get"]("/api/pod/status", timeout=10.0) or {}
        if last.get("comfy_ready"):
            return {"ok": True, "evidence": f"ComfyUI ready on {st['pod_id']} in {time.time() - t0:.0f}s ({last.get('gpu_label')})"}
        # If the job already finished AND auto-terminated before we polled, treat as ready!
        q = harness["http_get"]("/api/queue", timeout=10.0) or {}
        job = next((j for j in (q.get("jobs") or []) if j.get("job_id") == st.get("job_id")), None)
        if job and job.get("status") == "done":
            return {"ok": True, "evidence": f"Job {st['job_id']} already completed in {time.time() - t0:.0f}s"}
        if last.get("status") in ("error", "offline") and (not job or job.get("status") != "done"):
            return {"ok": False, "evidence": f"Pod ended before ComfyUI ready: status={last.get('status')}, error={last.get('error')}"}
        await asyncio.sleep(4.0)
    return {"ok": False, "evidence": f"ComfyUI did not become ready within 340s (last status={last.get('status')})"}


async def _check_3_wait_output_and_autoterminate(harness: dict) -> dict:
    st = harness.get("c1214_state") or {}
    job_id = st.get("job_id")
    if not job_id:
        return {"ok": False, "evidence": "no job_id from step 1"}

    blog(LABEL, "Calling MCP wait_for_queue_done...")
    w_msg = await asyncio.to_thread(_mcp_call, "wait_for_queue_done", {"timeout_seconds": 300, "poll_interval_seconds": 4}, 320.0)
    w_data = _parse_mcp_json(w_msg, "wait_for_queue_done")
    if not w_data.get("done"):
        return {"ok": False, "evidence": f"wait_for_queue_done did not finish cleanly: {w_data}"}

    jobs = w_data.get("jobs") or []
    job = next((j for j in jobs if j.get("job_id") == job_id), None)
    if not job or job.get("status") != "done" or not job.get("output_files"):
        return {"ok": False, "evidence": f"queued job did not produce output: {job}"}

    out_file = Path(job["output_files"][0])
    if not out_file.exists():
        return {"ok": False, "evidence": f"output file reported but missing on disk: {out_file}"}
    blog(LABEL, f"Generated image confirmed on disk: {out_file} ({out_file.stat().st_size // 1024} KB)")

    # Confirm queue-drain auto-terminate stopped the pod automatically
    deadline = time.time() + 30.0
    pod_st = {}
    while time.time() < deadline:
        pod_st = harness["http_get"]("/api/pod/status", timeout=10.0) or {}
        if pod_st.get("status") == "offline":
            break
        await asyncio.sleep(2.0)
    if pod_st.get("status") != "offline":
        return {"ok": False, "evidence": f"pod did not auto-terminate after queue drained: {pod_st}"}

    rp = harness["http_get"]("/api/runpod/pods", timeout=20.0) or {}
    running = [p for p in (rp.get("pods") or []) if p and p.get("desiredStatus") == "RUNNING"]
    if running:
        return {"ok": False, "evidence": f"RunPod still reports running pod(s) after auto-terminate: {running}"}

    return {
        "ok": True,
        "evidence": f"MCP wait_for_queue_done saved {out_file.name} ({out_file.stat().st_size // 1024} KB) and auto-terminated pod to offline (0 running pods on RunPod)",
    }


checks = [
    {"name": "MCP enqueue_generation + launch_pod + reuse + live UI screenshot", "fn": _check_1_enqueue_launch_reuse},
    {"name": "Pod model download & ComfyUI ready", "fn": _check_2_wait_comfy_ready},
    {"name": "MCP wait_for_queue_done + PNG on disk + $0-idle auto-terminate", "fn": _check_3_wait_output_and_autoterminate},
]
