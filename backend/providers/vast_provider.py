"""Vast.ai compute provider (user-approved plan 2026-12-15: "Where to generate").

Rents one Vast.ai on-demand GPU instance, boots it with the SAME bash bootstrap
RunPod pods run, and presents it as comfy_url + status_url like every provider.

How the (large) bootstrap reaches the machine: Vast's `onstart` field is capped
at ~4 KB, the bootstrap is ~60 KB. So the bootstrap is uploaded to a PRIVATE
Cloudflare R2 object under a random key, a 30-minute presigned GET link is put
in a tiny onstart (curl it, run it), and the object is deleted once the boot
helper answers (or when the instance is terminated). Secrets (HF token etc.)
travel ONLY in the instance env string, never inside the uploaded script.

$0-idle: instances are always DESTROYED, never stopped (a stopped Vast
instance still bills disk storage).
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import hashlib
import hmac
import json
import logging
import re
import shlex
import time
import urllib.parse
import uuid
from typing import Any, Optional

import httpx

from backend import config as _cfg
from backend.providers.base import (
    LABEL_PREFIX,
    ComputeProvider,
    DeployRequest,
    DeployResult,
    ProviderUnavailable,
)

logger = logging.getLogger(__name__)

API = "https://console.vast.ai/api/v0"
# Vast's own PyTorch image: Vast hosts usually have it cached, so the pull is small.
# VERIFIED on Docker Hub 2026-12-15: tag "cuda-12.8.1-auto" exists (vastai/pytorch, 12.23 GB,
# Ubuntu 24.04, "latest PyTorch for CUDA 12.8.1"). Python lives in /venv/main (see _onstart).
# The runpod/pytorch image took >12 min to pull on 3 of 3 hosts in the 2026-12-15 smoke test.
IMAGE = "vastai/pytorch:cuda-12.8.1-auto"
COMFY_PORT = 8188
HELPER_PORT = 8189
MAX_OFFERS_TRIED = 6
# Waiting for a freshly rented machine to pull the image and reach "running".
# This is a deploy-START wait (nothing useful is running yet), not a stall rule.
RUNNING_WAIT_S = 720
PORTMAP_WAIT_S = 90
# After "running", the pod's status helper must answer from OUTSIDE within this time, else the
# host's public port forwarding is broken (seen live 2026-12-15 on host 38.34.175.110: helper bound on
# 0.0.0.0:8189 inside the container, connection from the PC failed for 20 min). Nothing useful runs
# before the helper answers, so the offer is dropped and the next one tried. Deploy-start check only.
HELPER_REACH_WAIT_S = 150
# A host whose ports could not be reached from outside is skipped for this long
# (one host machine only - never a GPU type or a model). Seen live 2026-12-15: the same
# cheap host (38.34.175.110) was picked again and again and failed every time.
BAD_HOST_SKIP_S = 24 * 3600
BAD_HOSTS_FILE = "provider_vast_bad_hosts.json"


def _bad_hosts_load() -> dict[str, dict[str, Any]]:
    try:
        from backend.data_paths import data_file
        raw = json.loads(data_file(BAD_HOSTS_FILE).read_text(encoding="utf-8"))
        now = time.time()
        return {k: v for k, v in (raw or {}).items() if isinstance(v, dict) and now - float(v.get("ts") or 0) < BAD_HOST_SKIP_S}
    except Exception:
        return {}


def _bad_hosts_add(key: str, why: str) -> None:
    if not key:
        return
    try:
        from backend.data_paths import data_file
        cur = _bad_hosts_load()
        cur[key] = {"ts": time.time(), "why": why[:200]}
        data_file(BAD_HOSTS_FILE).write_text(json.dumps(cur, indent=1), encoding="utf-8")
        logger.warning("[Vast] host %s remembered as unreachable - skipped for the next %d h (%s)", key, BAD_HOST_SKIP_S // 3600, why[:120])
    except Exception as exc:
        logger.warning("[Vast] could not record bad host %s: %s", key, exc)


def _host_keys(offer: dict[str, Any]) -> list[str]:
    keys = []
    if offer.get("machine_id"):
        keys.append(f"machine:{offer.get('machine_id')}")
    if offer.get("public_ipaddr"):
        keys.append(f"ip:{str(offer.get('public_ipaddr')).strip()}")
    return keys
# Secret patterns (same as backend/image_builder.py _SECRET_PATTERNS).
_SECRET_PATTERNS = [
    r"Bearer\s+[A-Za-z0-9_\-\.]{16,}",
    r"(hf_|rpa_|sk-or-|ghp_|gho_|github_pat_)[A-Za-z0-9_\-]+",
]
_DEAD_STATUSES = {"exited", "offline", "unknown", "error", "stopped"}


def _redact(text: str) -> str:
    text = re.sub(r"Bearer\s+[A-Za-z0-9_\-\.]+", "Bearer ***", str(text))
    text = re.sub(r"(api_key=)[^&\s]+", r"\1***", text)
    return text[:400]


def _r2_setting(name: str) -> str:
    return (_cfg.fresh_env_key(name) or getattr(_cfg, name, "") or "").strip()


# --------------------------------------------------------------------------- R2 presign (SigV4, no boto3)

def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def r2_presign(method: str, object_key: str, expires_s: int = 1800) -> str:
    """Presigned R2 URL (SigV4 query-string auth, region 'auto')."""
    acct = _r2_setting("R2_ACCOUNT_ID")
    ak = _r2_setting("R2_ACCESS_KEY_ID")
    sk = _r2_setting("R2_SECRET_ACCESS_KEY")
    bucket = _r2_setting("R2_BUCKET")
    host = f"{acct}.r2.cloudflarestorage.com"
    now = _dt.datetime.now(_dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date = now.strftime("%Y%m%d")
    scope = f"{date}/auto/s3/aws4_request"
    path = "/" + urllib.parse.quote(f"{bucket}/{object_key}", safe="/")
    params = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{ak}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(int(expires_s)),
        "X-Amz-SignedHeaders": "host",
    }
    qs = "&".join(
        f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(v, safe='')}"
        for k, v in sorted(params.items())
    )
    canonical = "\n".join([method, path, qs, f"host:{host}\n", "host", "UNSIGNED-PAYLOAD"])
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()]
    )
    k = _sign(("AWS4" + sk).encode(), date)
    k = _sign(k, "auto")
    k = _sign(k, "s3")
    k = _sign(k, "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"https://{host}{path}?{qs}&X-Amz-Signature={sig}"


def _parse_ports(inst: dict[str, Any]) -> dict[int, int]:
    """Map container port -> public host port. Defensive: the format is not
    documented consistently (dict of '8188/tcp' -> [{HostPort}] is the common one)."""
    out: dict[int, int] = {}
    ports = inst.get("ports")
    try:
        if isinstance(ports, dict):
            for k, v in ports.items():
                m = re.match(r"(\d+)", str(k))
                if not m:
                    continue
                entry = v[0] if isinstance(v, list) and v else v
                hp = entry.get("HostPort") if isinstance(entry, dict) else entry
                if hp is not None and str(hp).isdigit():
                    out[int(m.group(1))] = int(hp)
        elif isinstance(ports, list):
            for entry in ports:
                if not isinstance(entry, dict):
                    continue
                cp = entry.get("container_port") or entry.get("PrivatePort") or entry.get("private_port")
                hp = entry.get("host_port") or entry.get("HostPort") or entry.get("PublicPort")
                if cp is not None and hp is not None and str(hp).isdigit():
                    out[int(cp)] = int(hp)
    except Exception as exc:  # defensive parser must never raise
        logger.warning("[Vast] could not parse port mapping (%s): %r", exc, str(ports)[:300])
    return out


class VastProvider(ComputeProvider):
    key = "vast"
    label = "Vast.ai Pod"

    def __init__(self) -> None:
        self._boot_objects: dict[str, str] = {}  # handle -> R2 object key
        self._logged_raw_ports = False
        self.last_logs: dict[str, str] = {}      # handle -> container log captured before a destroy
        self.preferred_offer_ids: list[int] = []  # tried first when still on offer (test aid)

    # ------------------------------------------------------------------ plumbing

    def _api_key(self) -> str:
        return _cfg.fresh_env_key("VAST_API_KEY")

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key()}", "Accept": "application/json"}

    async def _call(self, method: str, path: str, body: Optional[dict] = None, timeout: float = 30.0):
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, f"{API}{path}", headers=self._headers(), json=body)
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text[:300]}
        return resp.status_code, data

    def configured(self) -> tuple[bool, str]:
        if not self._api_key():
            return False, "Add VAST_API_KEY to .env to use Vast.ai."
        missing = [n for n in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET") if not _r2_setting(n)]
        if missing:
            return False, "Vast.ai needs Cloudflare R2 to deliver the boot script - missing " + ", ".join(missing) + " in .env."
        return True, ""

    # ------------------------------------------------------------------ R2 boot-script hosting

    async def _upload_bootstrap(self, script: str) -> tuple[str, str]:
        """Upload script privately; return (object_key, presigned GET url)."""
        for pat in _SECRET_PATTERNS:
            m = re.search(pat, script)
            if m:
                raise RuntimeError(
                    "The boot script contains what looks like a literal secret (pattern %r) - refusing to upload it. "
                    "Secrets must travel only in the environment variables." % pat
                )
        obj = f"crd-boot/{uuid.uuid4().hex}.sh"
        put_url = r2_presign("PUT", obj, 300)
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.put(put_url, content=script.encode("utf-8"))
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"R2 upload of the boot script failed: HTTP {resp.status_code} {_redact(resp.text)}")
        logger.info("[Vast] boot script (%d bytes) uploaded to private R2 object %s", len(script), obj)
        return obj, r2_presign("GET", obj, 1800)

    async def _delete_bootstrap(self, obj: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.delete(r2_presign("DELETE", obj, 120))
            logger.info("[Vast] deleted R2 boot object %s (HTTP %s)", obj, resp.status_code)
        except Exception as exc:
            logger.warning("[Vast] could not delete R2 boot object %s (%s) - its link expires in 30 min anyway", obj, exc)

    # ------------------------------------------------------------------ offers

    async def _search_offers(self, min_vram_gb: float, disk_gb: int) -> list[dict[str, Any]]:
        vram_mb = int((min_vram_gb or 24) * 1024) - 512  # 24 GB cards report ~24564 MB; keep a small tolerance
        base = {
            "gpu_ram": {"gte": vram_mb},
            "num_gpus": {"eq": 1},
            "rentable": {"eq": True},
            "rented": {"eq": False},
            "verified": {"eq": True},
            "reliability": {"gte": 0.98},
            "inet_down": {"gte": 500},
            "disk_space": {"gte": disk_gb},
            "order": [["dph_total", "asc"]],
            "limit": 60,
            # VERIFIED LIVE 2026-12-15: offers carry "compute_cap" (P40=610, 3090=860, 4090=890,
            # A100=800, RTX 5090/PRO=1200). Ampere or newer only. Blackwell (>=1000) is excluded:
            # the bootstrap's own notes say CUDA-12.8 torch hangs there and it needs a CUDA-13 venv
            # that only the fast-boot path builds. cu128 torch also needs a host driver >= CUDA 12.8.
            "compute_cap": {"gte": 800, "lt": 1000},
            "cuda_max_good": {"gte": 12.8},
        }
        last = ""
        for typ in ("ondemand", "on-demand"):
            status, data = await self._call("POST", "/bundles/", {**base, "type": typ}, timeout=45.0)
            if status == 200 and isinstance(data, dict):
                offers = data.get("offers") or []
                # Belt and braces: re-apply the card filter client-side (cheapest first order is kept).
                kept = [o for o in offers if 800 <= float(o.get("compute_cap") or 0) < 1000 and float(o.get("cuda_max_good") or 0) >= 12.8]
                logger.info("[Vast] offer search (type=%s, >=%d MB VRAM, >=%d GB disk) returned %d offer(s); %d are Ampere/Ada/Hopper with CUDA>=12.8 (expected compute_cap 800-999, dropped %d)", typ, vram_mb, disk_gb, len(offers), len(kept), len(offers) - len(kept))
                return kept
            last = f"HTTP {status} {_redact(json.dumps(data)[:200])}"
            logger.warning("[Vast] offer search with type=%s rejected: %s", typ, last)
        raise ProviderUnavailable(f"Vast.ai offer search failed: {last}")

    # ------------------------------------------------------------------ deploy

    async def _get_instance(self, iid: str) -> Optional[dict[str, Any]]:
        status, data = await self._call("GET", f"/instances/{iid}/")
        if status == 404:
            return None
        if status != 200 or not isinstance(data, dict):
            raise RuntimeError(f"HTTP {status} {_redact(json.dumps(data)[:200])}")
        inst = data.get("instances")
        if isinstance(inst, list):
            inst = inst[0] if inst else None
        return inst if isinstance(inst, dict) else None

    def _onstart(self, url: str) -> str:
        # SELF-DIAGNOSING (2026-12-15): marker + env + python locations are written to
        # /root/crd_onstart.log AND to PID 1's stdout (= Vast's container log, readable through
        # request_logs) so "onstart never ran" / "helper crashed" / "port unreachable" can be told apart.
        # Smoke run 1 proved onstart DOES run here (as root, boot script fetched, 47218 bytes).
        L = "tee -a /root/crd_onstart.log /proc/1/fd/1 >/dev/null 2>&1"
        return (
            "( echo \"[crd-onstart] ran at $(date -u) as $(id -un)\"; env | grep -i -E 'port|vast|path'; "
            "echo \"[crd-onstart] python: $(which python python3 pip 2>&1 | tr '\\n' ' ')\" ) 2>&1 | tee -a /root/crd_onstart.log; "
            "set -a; . /etc/environment 2>/dev/null; set +a; "
            # The Vast image keeps python/pip/torch in /venv/main; the bootstrap calls bare pip/python/python3.
            "export PATH=/venv/main/bin:$PATH; "
            "mkdir -p /root; "
            f"for i in 1 2 3 4 5 6; do curl -fsSL {shlex.quote(url)} -o /root/crd_boot.sh && break; sleep 5; done; "
            f"echo \"[crd-onstart] boot script fetched: $(wc -c < /root/crd_boot.sh 2>&1) bytes; python3=$(which python3)\" | {L}; "
            # ROOT CAUSE 2 (smoke run 2, 2026-12-15): the Vast image's own boot runs apt at the same time,
            # so the bootstrap's quiet `apt-get install aria2` lost the dpkg lock and every model download died
            # with "aria2c: command not found". Install aria2 here first, WAITING for the lock.
            "nohup setsid bash -c '"
            "command -v aria2c >/dev/null || { apt-get -o DPkg::Lock::Timeout=240 update -qq; "
            "apt-get -o DPkg::Lock::Timeout=240 install -y -qq aria2; }; "
            "command -v aria2c >/dev/null && echo aria2c-ready || echo aria2c-MISSING-after-apt; "
            "bash /root/crd_boot.sh' > /root/crd_boot.log 2>&1 & "
            "nohup setsid bash -c '"
            "for t in 20 45 90 150; do sleep $((t-${p:-0})); p=$t; "
            "if python3 -c \"import socket;socket.create_connection((\\\"127.0.0.1\\\",8189),2)\" 2>/dev/null; then B=BOUND; else B=NOT-BOUND; fi; "
            f"{{ echo \"[crd-diag] t=${{t}}s 8189=$B\"; ss -ltn 2>&1 | grep -E \":(8188|8189) \"; pgrep -af pod_status | head -3; tail -n 12 /root/crd_boot.log; }} 2>&1 | {L}; "
            "done' >/dev/null 2>&1 &"
        )

    def _env_string(self, env: dict[str, str]) -> str:
        parts = [f"-p {COMFY_PORT}:{COMFY_PORT}", f"-p {HELPER_PORT}:{HELPER_PORT}"]
        for k, v in (env or {}).items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) or v is None or v == "":
                continue
            parts.append(f"-e {k}={shlex.quote(str(v))}")
        return " ".join(parts)

    async def _create(self, offer_id: int, body: dict[str, Any]) -> tuple[Optional[str], str]:
        """Returns (instance_id or None, rejection reason). Tries PUT then POST."""
        reason = ""
        for method in ("PUT", "POST"):
            status, data = await self._call(method, f"/asks/{offer_id}/", body, timeout=60.0)
            if status == 200 and isinstance(data, dict) and data.get("success") and data.get("new_contract"):
                logger.info("[Vast] create worked with %s /asks/%s/", method, offer_id)
                return str(data["new_contract"]), ""
            reason = f"{method} HTTP {status} {_redact(json.dumps(data)[:300])}"
            if status in (404, 410) or (isinstance(data, dict) and data.get("error") in ("no_such_ask", "invalid_args")):
                break  # offer gone / bad args: other verb won't help
            if status not in (405, 404):
                break
        return None, reason

    async def deploy(self, req: DeployRequest) -> DeployResult:
        ok, why = self.configured()
        if not ok:
            raise ProviderUnavailable(why)
        t0 = time.time()
        offers = await self._search_offers(req.min_vram_gb, req.container_disk_gb)
        if not offers:
            raise ProviderUnavailable("Vast.ai has no matching GPU offers right now.")
        if self.preferred_offer_ids:
            pref = [o for o in offers if (o.get("ask_contract_id") or o.get("id")) in self.preferred_offer_ids]
            offers = pref + [o for o in offers if o not in pref]
        bad = _bad_hosts_load()
        if bad:
            keep = [o for o in offers if not any(k in bad for k in _host_keys(o))]
            skipped = len(offers) - len(keep)
            if skipped:
                logger.info("[Vast] skipping %d offer(s) on %d host(s) that were unreachable in the last %d h", skipped, len(bad), BAD_HOST_SKIP_S // 3600)
            offers = keep or offers
        obj, url = await self._upload_bootstrap(req.bootstrap)
        label = f"{LABEL_PREFIX}{int(time.time())}-{uuid.uuid4().hex[:6]}"
        self.__dict__.setdefault("_labels", {}).setdefault(req.owner, set()).add(label)
        body = {
            "image": IMAGE,
            "disk": int(req.container_disk_gb),
            "label": label,
            "env": self._env_string(req.env),
            "onstart": self._onstart(url),
            "runtype": "ssh",
        }
        if len(body["onstart"]) > 4000:
            await self._delete_bootstrap(obj)
            raise RuntimeError("Vast onstart command is longer than Vast allows (4048 chars).")
        tried = 0
        session_bad: set[str] = set()
        try:
            for offer in offers:
                if tried >= MAX_OFFERS_TRIED:
                    break
                oid = offer.get("ask_contract_id") or offer.get("id")
                if session_bad and any(k in session_bad for k in _host_keys(offer)):
                    logger.info("[Vast] skipping offer %s on host already unreachable in this deploy", oid)
                    continue
                tried += 1
                gpu = str(offer.get("gpu_name") or "GPU")
                vram_gb = int(round(float(offer.get("gpu_ram") or 0) / 1024.0))
                logger.info("[Vast] trying offer %s: %s %d GB, compute_cap %s, inet_down %s Mb/s, reliability %s, $%.3f/hr", oid, gpu, vram_gb, offer.get("compute_cap"), round(float(offer.get("inet_down") or 0)), offer.get("reliability"), float(offer.get("dph_total") or 0))
                create = asyncio.ensure_future(self._create(int(oid), body))
                try:
                    iid, reason = await asyncio.shield(create)
                except asyncio.CancelledError:
                    # Terminate during the create call: wait for Vast's answer, then destroy that instance.
                    await asyncio.wait([create])
                    if not create.exception() and create.result()[0]:
                        late = create.result()[0]
                        self.record(req.owner, late)
                        await self.terminate(late, "deploy cancelled")
                    raise
                if not iid:
                    logger.warning("[Vast] offer %s rejected: %s", oid, reason)
                    continue
                self.record(req.owner, iid)
                self._boot_objects[iid] = obj
                if req.on_boot:
                    await req.on_boot(1, f"{gpu} on Vast.ai accepted - booting", "active")
                try:
                    result = await self._wait_running(iid, gpu, vram_gb, offer, label)
                except _OfferDead as dead:
                    logger.warning("[Vast] instance %s never became usable (expected running, found %s) - destroying and trying the next offer", iid, dead)
                    if "did not answer from outside" in str(dead) or "no usable port mapping" in str(dead):
                        keys = list(_host_keys(offer))
                        if dead.ip and f"ip:{dead.ip}" not in keys:
                            keys.append(f"ip:{dead.ip}")
                        for _k in keys:
                            _bad_hosts_add(_k, str(dead))
                            session_bad.add(_k)
                    self.last_logs[iid] = await self.fetch_logs(iid)
                    logger.warning("[Vast] container log tail of %s before destroy:\n%s", iid, self.last_logs[iid][-2500:])
                    # Pop before terminate so the shared R2 boot object stays available for the next offer;
                    # the outer cleanup deletes it if every offer fails.
                    self._boot_objects.pop(iid, None)
                    await self.terminate(iid, "offer never started")
                    continue
                except BaseException:
                    self._boot_objects.pop(iid, None)
                    await self.terminate(iid, "deploy aborted")
                    raise
                result.detail["boot_object"] = obj
                asyncio.ensure_future(self._cleanup_when_helper_up(result, obj))
                logger.info("[Vast] instance %s running in %.0f s: %s", iid, time.time() - t0, result.gpu_label)
                return result
        except BaseException:
            if not any(o == obj for o in self._boot_objects.values()):
                await self._delete_bootstrap(obj)
            raise
        if not any(o == obj for o in self._boot_objects.values()):
            await self._delete_bootstrap(obj)
        raise ProviderUnavailable(f"Vast.ai accepted none of the {tried} cheapest matching offers (see log).")

    async def _wait_running(self, iid: str, gpu: str, vram_gb: int, offer: dict, label: str) -> DeployResult:
        deadline = time.time() + RUNNING_WAIT_S
        last = None
        running_at = None
        while time.time() < deadline:
            inst = await self._get_instance(iid)
            if inst is None:
                # one empty answer can be an API hiccup: confirm 5 s later before giving up
                await asyncio.sleep(5)
                inst = await self._get_instance(iid)
                if inst is None:
                    raise _OfferDead("instance vanished (two lookups 5 s apart both empty)")
                logger.info("[Vast] instance %s: one empty lookup, found again 5 s later - continuing", iid)
            st = str(inst.get("actual_status") or "").lower()
            if st != last:
                logger.info("[Vast] instance %s status: %s (intended %s, msg %s)", iid, st or "none", inst.get("intended_status"), _redact(str(inst.get("status_msg") or ""))[:160])
                last = st
            if st in _DEAD_STATUSES:
                raise _OfferDead(st)
            if st == "running":
                running_at = running_at or time.time()
                if not self._logged_raw_ports:
                    self._logged_raw_ports = True
                    logger.info("[Vast] RAW port mapping from Vast (logged once): ports=%r public_ip=%r", str(inst.get("ports"))[:500], inst.get("public_ipaddr"))
                ports = _parse_ports(inst)
                ip = (inst.get("public_ipaddr") or "").strip()
                if ip and COMFY_PORT in ports and HELPER_PORT in ports:
                    cost = float(inst.get("dph_total") or offer.get("dph_total") or 0)
                    reach_url = f"http://{ip}:{ports[HELPER_PORT]}/progress.json"
                    reach_deadline = time.time() + HELPER_REACH_WAIT_S
                    reached = False
                    async with httpx.AsyncClient(timeout=6.0) as probe:
                        while time.time() < reach_deadline:
                            try:
                                if (await probe.get(reach_url)).status_code == 200:
                                    reached = True
                                    break
                            except Exception:
                                pass
                            await asyncio.sleep(4)
                    if not reached:
                        raise _OfferDead(f"running, but the status helper at {reach_url} did not answer from outside within {HELPER_REACH_WAIT_S} s (host port forwarding broken?)", ip=ip)
                    logger.info("[Vast] helper reachable from outside at %s", reach_url)
                    return DeployResult(
                        handle=iid,
                        comfy_url=f"http://{ip}:{ports[COMFY_PORT]}",
                        status_url=f"http://{ip}:{ports[HELPER_PORT]}",
                        headers={},
                        gpu_label=f"{gpu} · {vram_gb} GB VRAM",
                        gpu_id=gpu,
                        cost_per_hr=cost,
                        detail={"label": label, "offer_id": offer.get("id"), "ports": ports, "public_ip": ip},
                    )
                if time.time() - running_at > PORTMAP_WAIT_S:
                    raise _OfferDead(f"running but no usable port mapping (ip={ip!r}, ports={ports})", ip=ip)
            await asyncio.sleep(5)
        raise _OfferDead(f"{last or 'no status'} after {RUNNING_WAIT_S} s")

    async def _cleanup_when_helper_up(self, result: DeployResult, obj: str) -> None:
        """Delete the R2 boot object once the on-pod helper answers (the script has been fetched)."""
        deadline = time.time() + 600
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                while time.time() < deadline and result.handle in self._boot_objects:
                    try:
                        r = await client.get(result.status_url + "/progress.json")
                        if r.status_code == 200:
                            break
                    except Exception:
                        pass
                    await asyncio.sleep(5)
        finally:
            if self._boot_objects.pop(result.handle, None):
                await self._delete_bootstrap(obj)

    # ------------------------------------------------------------------ status / terminate

    async def status(self, handle: str) -> str:
        try:
            inst = await self._get_instance(handle)
        except Exception as exc:
            logger.warning("[Vast] status check for %s failed: %s", handle, exc)
            return "error"
        if inst is None:
            return "gone"
        st = str(inst.get("actual_status") or "").lower()
        if st == "running":
            return "running"
        if st in _DEAD_STATUSES:
            return "error"
        return "starting"

    async def terminate(self, handle: str, reason: str = "") -> bool:
        ok = False
        for attempt in range(3):
            try:
                status, data = await self._call("DELETE", f"/instances/{handle}/")
                if status in (200, 204, 404, 410):
                    ok = True
                    logger.info("[Vast] destroyed instance %s (%s) - HTTP %s", handle, reason or "no reason", status)
                    break
                logger.warning("[Vast] destroy of %s attempt %d: HTTP %s %s", handle, attempt + 1, status, _redact(json.dumps(data)[:200]))
            except Exception as exc:
                logger.warning("[Vast] destroy of %s attempt %d failed: %s", handle, attempt + 1, exc)
            await asyncio.sleep(2)
        if ok:
            self.forget(handle)
        obj = self._boot_objects.pop(handle, None)
        if obj:
            await self._delete_bootstrap(obj)
        return ok

    async def fetch_logs(self, handle: str, tail: int = 500) -> str:
        """Container log text of an instance. VERIFIED from docs.vast.ai (show logs):
        PUT /api/v0/instances/request_logs/{id} {"tail": "N"} -> {"result_url": <S3 url>}; GET it."""
        try:
            status, data = await self._call("PUT", f"/instances/request_logs/{handle}", {"tail": str(tail)}, timeout=45.0)
            url = data.get("result_url") if isinstance(data, dict) else None
            if status != 200 or not url:
                return f"(log request failed: HTTP {status} {_redact(json.dumps(data)[:200])})"
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                for _ in range(8):  # the file is uploaded asynchronously
                    r = await client.get(url)
                    if r.status_code == 200:
                        return r.text
                    await asyncio.sleep(3)
            return f"(log file not ready at {url})"
        except Exception as exc:
            return f"(log fetch error: {exc})"

    async def list_own(self) -> list[dict[str, Any]]:
        # VERIFIED LIVE 2026-12-15: /api/v0/instances/ answers 410 "deprecated" - use /api/v1/instances/.
        status, data = await self._call("GET", "/../v1/instances/")
        if status != 200:
            status, data = await self._call("GET", "/instances/")
        if status != 200 or not isinstance(data, (dict, list)):
            raise RuntimeError(f"Vast instance list failed: HTTP {status} {_redact(json.dumps(data)[:200])}")
        insts = data if isinstance(data, list) else (data.get("instances") or data.get("instances_found") or [])
        return [i for i in insts if isinstance(i, dict) and str(i.get("label") or "").startswith(LABEL_PREFIX)]

    async def terminate_owned(self, owner: str, reason: str = "") -> int:
        """This launch's instances: the ids we got, plus any carrying its label (id never reached us)."""
        labels = self.__dict__.get("_labels", {}).get(owner, set())
        if labels and self._api_key():
            for inst in await self.list_own():
                if str(inst.get("label") or "") in labels:
                    self.record(owner, str(inst.get("id")))
        return await super().terminate_owned(owner, reason)

    async def terminate_all(self, reason: str = "") -> int:
        if not self._api_key():
            return 0
        n = 0
        try:
            mine = await self.list_own()
        except Exception as exc:
            logger.warning("[Vast] terminate_all could not list instances: %s", exc)
            return 0
        for inst in mine:
            if await self.terminate(str(inst.get("id")), reason or "terminate_all"):
                n += 1
        logger.info("[Vast] terminate_all (%s): destroyed %d of %d crd- instance(s)", reason, n, len(mine))
        return n


class _OfferDead(Exception):
    def __init__(self, msg: str, ip: str = "") -> None:
        super().__init__(msg)
        self.ip = ip
