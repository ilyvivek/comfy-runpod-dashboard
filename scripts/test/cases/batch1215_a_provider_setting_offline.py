"""CASES: batch1215_a_provider_setting_offline

OFFLINE and free (no pod, no network, no money). The "Where to generate" setting
(compute providers: runpod_pod / runpod_serverless / modal / vast), tested with the REAL
backend modules:

  A  registry list / get / set round-trip on a TEMP data folder (dist\\ is never written)
  B  every provider module imports and configured() returns (bool, str)
  C  PodState.to_dict carries provider + provider_label and never a header value
  D  status_base() / auth_headers(): classic RunPod proxy URL vs the provider's own URL
  E  ComfyClient takes the session's auth headers ONLY for the session's own URL
  F  the boot_via_live branch exists (PodState flag, set for serverless, live-download kick, boot probe)

The runpod_manager singleton lives only inside THIS test process (its state is restored after
each check); the running app is never touched. Nothing here can create a machine.

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1215_a_provider_setting_offline
"""
from __future__ import annotations

import contextlib
import importlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT  # noqa: E402

name = "batch1215_a_provider_setting_offline"
needs_app = False  # pure-Python case: never touches the running app

KEYS = ["runpod_pod", "runpod_serverless", "modal", "vast"]
SECRET = "Bearer SUPER-SECRET-TOKEN-123"


@contextlib.contextmanager
def _temp_data_dir():
    """Point backend.data_paths at a temp folder so app_settings.json is never the live one."""
    import backend.data_paths as dp
    old = dp.data_dir
    with tempfile.TemporaryDirectory(prefix="crd_provider_test_") as td:
        dp.data_dir = lambda: Path(td)
        try:
            yield Path(td)
        finally:
            dp.data_dir = old


async def _check_registry_round_trip(harness: dict) -> dict:
    from backend.providers import registry
    with _temp_data_dir() as td:
        first = registry.get_selected()
        if first != "runpod_pod":
            return {"ok": False, "evidence": f"with no settings file the default should be runpod_pod, found {first!r}"}
        lst = registry.list_providers()
        keys = [p["key"] for p in lst]
        if keys != KEYS:
            return {"ok": False, "evidence": f"list_providers keys expected {KEYS}, found {keys}"}
        missing = [p["key"] for p in lst if not {"label", "configured", "reason", "selected"} <= set(p)]
        if missing:
            return {"ok": False, "evidence": f"entries lack label/configured/reason/selected: {missing}"}
        if [p["key"] for p in lst if p["selected"]] != ["runpod_pod"]:
            return {"ok": False, "evidence": "exactly runpod_pod should be marked selected by default"}
        seen = []
        for k in KEYS[::-1] + ["runpod_pod"]:
            registry.set_selected(k)
            got = registry.get_selected()
            sel = [p["key"] for p in registry.list_providers() if p["selected"]]
            if got != k or sel != [k]:
                return {"ok": False, "evidence": f"set_selected({k!r}) then get_selected()={got!r}, selected in list={sel}"}
            seen.append(k)
        try:
            registry.set_selected("nonsense")
            return {"ok": False, "evidence": "set_selected('nonsense') should raise ValueError but did not"}
        except ValueError:
            pass
        f = td / "app_settings.json"
        saved = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if saved.get("compute_provider") != "runpod_pod":
            return {"ok": False, "evidence": f"the temp app_settings.json should hold compute_provider=runpod_pod, found {saved}"}
        # an unknown saved value falls back to the default instead of crashing
        f.write_text(json.dumps({"compute_provider": "bogus"}), encoding="utf-8")
        fb = registry.get_selected()
        if fb != "runpod_pod":
            return {"ok": False, "evidence": f"an unknown saved provider should fall back to runpod_pod, got {fb!r}"}
    return {"ok": True, "evidence": f"default runpod_pod; round-trip OK for {seen}; unknown key refused; bad saved value falls back; all in a temp folder"}


async def _check_modules_import(harness: dict) -> dict:
    mods = {
        "runpod_serverless": ("backend.providers.runpod_serverless", "RunPodServerlessProvider"),
        "modal": ("backend.providers.modal_provider", "ModalProvider"),
        "vast": ("backend.providers.vast_provider", "VastProvider"),
    }
    out = []
    from backend.providers import registry
    for key, (mod, cls) in mods.items():
        try:
            m = importlib.import_module(mod)
            inst = getattr(m, cls)()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "evidence": f"{mod}.{cls} could not be imported/created: {type(exc).__name__}: {exc}"}
        res = inst.configured()
        if not (isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], bool) and isinstance(res[1], str)):
            return {"ok": False, "evidence": f"{key}.configured() should return (bool, str), returned {res!r}"}
        if inst.key != key:
            return {"ok": False, "evidence": f"{cls}.key is {inst.key!r}, expected {key!r}"}
        for meth in ("deploy", "status", "terminate", "terminate_all"):
            if not callable(getattr(inst, meth, None)):
                return {"ok": False, "evidence": f"{cls} has no {meth}()"}
        out.append(f"{key}: configured={res[0]}" + ("" if res[0] else f" ({res[1][:60]})"))
        if registry.get_provider(key) is None:
            return {"ok": False, "evidence": f"registry.get_provider({key!r}) returned None although the module imports"}
    return {"ok": True, "evidence": "; ".join(out)}


async def _check_pod_state_dict(harness: dict) -> dict:
    from backend.runpod_manager import PodState
    d0 = PodState(pod_id="abc").to_dict()
    if d0.get("provider") != "runpod_pod" or d0.get("provider_label") != "RunPod Pod" or d0.get("has_auth_headers") is not False:
        return {"ok": False, "evidence": f"classic pod dict wrong: provider={d0.get('provider')!r}, label={d0.get('provider_label')!r}, has_auth_headers={d0.get('has_auth_headers')!r}"}
    st = PodState(pod_id="ep1", provider="runpod_serverless", auth_headers={"Authorization": SECRET},
                  status_base_url="https://ep1.api.runpod.ai/__status", proxy_base_url="https://ep1.api.runpod.ai")
    d = st.to_dict()
    blob = json.dumps(d, default=str)
    if "SUPER-SECRET" in blob or "Authorization" in blob or "auth_headers" in d or "status_base_url" in d:
        return {"ok": False, "evidence": "to_dict() leaks the auth header (found the secret, 'Authorization', or an auth_headers / status_base_url key)"}
    if d.get("provider") != "runpod_serverless" or d.get("provider_label") != "RunPod Serverless" or d.get("has_auth_headers") is not True:
        return {"ok": False, "evidence": f"serverless dict wrong: provider={d.get('provider')!r}, label={d.get('provider_label')!r}, has_auth_headers={d.get('has_auth_headers')!r}"}
    for k, label in (("modal", "Modal"), ("vast", "Vast.ai")):
        dd = PodState(pod_id="x", provider=k).to_dict()
        if dd.get("provider_label") != label:
            return {"ok": False, "evidence": f"label for {k} expected {label!r}, found {dd.get('provider_label')!r}"}
    return {"ok": True, "evidence": "to_dict has provider + provider_label (RunPod Pod / RunPod Serverless / Modal / Vast.ai), has_auth_headers is only a yes/no, and the header value never appears"}


async def _check_status_base(harness: dict) -> dict:
    import backend.runpod_manager as rmod
    from backend.runpod_manager import PodState, RunPodManager
    mgr = RunPodManager()
    mgr.state = PodState(pod_id="pod123")
    classic = mgr.status_base()
    want = f"https://pod123-{rmod.STATUS_PORT}.proxy.runpod.net"
    if classic != want or mgr.auth_headers() != {}:
        return {"ok": False, "evidence": f"classic case: status_base expected {want!r}, found {classic!r}; auth_headers {mgr.auth_headers()!r} (expected {{}})"}
    mgr.state = PodState(pod_id="h1", provider="modal", status_base_url="https://modal.example/status/", auth_headers={"X-Key": "v"})
    got = mgr.status_base()
    if got != "https://modal.example/status":
        return {"ok": False, "evidence": f"provider case: status_base expected 'https://modal.example/status' (no trailing slash), found {got!r}"}
    hdr = mgr.auth_headers()
    hdr["X-Key"] = "changed"
    if mgr.state.auth_headers.get("X-Key") != "v":
        return {"ok": False, "evidence": "auth_headers() returned the live dict; editing the copy changed the session's headers"}
    return {"ok": True, "evidence": f"classic -> {classic}; provider -> {got}; auth_headers() returns a copy"}


async def _check_comfy_client_headers(harness: dict) -> dict:
    from backend.comfy_client import ComfyClient
    from backend.runpod_manager import runpod_manager as rm
    old = (rm.state.proxy_base_url, rm.state.auth_headers, rm.state.provider)
    clients = []
    try:
        rm.state.proxy_base_url = "https://session.example.test"
        rm.state.auth_headers = {"Authorization": SECRET}
        rm.state.provider = "runpod_serverless"
        a = ComfyClient("https://session.example.test/")
        b = ComfyClient("https://other.example.test")
        c = ComfyClient("https://session.example.test", headers={})
        d = ComfyClient("https://other.example.test", headers={"X-Own": "1"})
        clients = [a, b, c, d]
        if a._headers != {"Authorization": SECRET}:
            return {"ok": False, "evidence": "a client for the session's own URL did not pick up the session headers"}
        if b._headers != {}:
            return {"ok": False, "evidence": f"a client for a DIFFERENT URL got headers (would leak the key): {sorted(b._headers)}"}
        if c._headers != {}:
            return {"ok": False, "evidence": "explicit headers={} should win over the session's headers (the race tool relies on this)"}
        if d._headers != {"X-Own": "1"}:
            return {"ok": False, "evidence": f"explicit headers not kept: {d._headers!r}"}
        return {"ok": True, "evidence": "same-URL client gets the session headers; other-URL client gets none; explicit headers (even {}) always win"}
    finally:
        rm.state.proxy_base_url, rm.state.auth_headers, rm.state.provider = old
        for cl in clients:
            try:
                await cl.close()
            except Exception:  # noqa: BLE001
                pass


async def _check_boot_via_live(harness: dict) -> dict:
    from backend.runpod_manager import PodState
    if PodState().boot_via_live is not False:
        return {"ok": False, "evidence": "PodState.boot_via_live must default to False (classic pods keep the boot abort)"}
    src = (ROOT / "backend" / "runpod_manager.py").read_text(encoding="utf-8", errors="ignore")
    needles = {
        "flag set for serverless / runs_bootstrap False": 'boot_via_live=(provider_key == "runpod_serverless" or (res.detail or {}).get("runs_bootstrap") is False)',
        "live downloads started for the boot set": "if self.state.boot_via_live and models:",
        "boot probe does not abort a pre-built-image session": "elif models_expected and self.state.boot_via_live:",
    }
    missing = [k for k, n in needles.items() if n not in src]
    if missing:
        return {"ok": False, "evidence": f"boot_via_live wiring missing in runpod_manager.py: {missing}"}
    return {"ok": True, "evidence": "default False; set for serverless; boot set live-downloads; boot probe skips the zero-model abort for it"}


checks = [
    {"name": "A: provider setting list/get/set round-trip on a temp folder", "fn": _check_registry_round_trip},
    {"name": "B: every provider module imports; configured() returns (bool, str)", "fn": _check_modules_import},
    {"name": "C: PodState.to_dict has provider + label and never a header value", "fn": _check_pod_state_dict},
    {"name": "D: status_base() classic vs provider URL; auth_headers() is a copy", "fn": _check_status_base},
    {"name": "E: ComfyClient uses session headers only for the session URL", "fn": _check_comfy_client_headers},
    {"name": "F: boot_via_live branch exists and defaults off", "fn": _check_boot_via_live},
]
