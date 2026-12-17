"""CASES: batch1217_e_ai_engines_offline

OFFLINE and free (no pod, no live AI spend, temp data folder only).
Tests the AI Engines & Configurations backend:

  A  store.py: seed configs, CRUD, active switching, fallback cleanup, persistence
  B  discovery.py: find_claude / find_agy and status dict shapes
  C  limits.py: Claude stream-json rate_limit_event + agy usage parser + state cache
  D  router.py: make_client, pick_role (thinking vs looking), no-tools isolation flags & DispatchClient routing
  E  ai_config_api.py + main.py + index.html: FastAPI TestClient endpoints & frontend hookup

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1217_e_ai_engines_offline
"""
from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, noop  # noqa: E402

name = "batch1217_e_ai_engines_offline"
needs_app = False


@contextlib.contextmanager
def _temp_data_dir():
    import backend.data_paths as dp
    import backend.ai_engines.limits as lim
    import backend.ai_engines.store as st

    old_dp = dp.data_dir
    old_st = st.data_file
    old_lim = lim.data_file
    with tempfile.TemporaryDirectory(prefix="crd_ai_engines_test_") as td:
        p = Path(td)
        dp.data_dir = lambda: p
        st.data_file = lambda fn: p / fn
        lim.data_file = lambda fn: p / fn
        try:
            yield p
        finally:
            dp.data_dir = old_dp
            st.data_file = old_st
            lim.data_file = old_lim


async def _check_store_crud(harness: dict) -> dict:
    from backend.ai_engines import store

    with _temp_data_dir() as td:
        # Avoid spawning agy during seed if unavailable/slow
        with mock.patch.object(store, "_default_gemini_model", return_value="gemini-4-neon-medium"):
            data = store.load()
        ids = [c["id"] for c in data["configs"]]
        expected = ["everyday", "claude-sonnet", "deep-thinker", "gemini"]
        if ids != expected:
            return {"ok": False, "evidence": f"expected seed ids {expected}, got {ids}"}
        if data.get("active") != "everyday":
            return {"ok": False, "evidence": f"expected initial active 'everyday', got {data.get('active')!r}"}

        # Upsert new configuration
        created = store.upsert({
            "name": "Custom Test Mix",
            "thinking": {"engine": "claude_cli", "model": "opus", "effort": "high"},
            "looking": {"engine": "antigravity_cli", "model": "gemini-4-neon-medium", "effort": "medium"},
            "fallback": {"mode": "config", "config_id": "claude-sonnet"},
        })
        cid = created["id"]
        if not store.get(cid):
            return {"ok": False, "evidence": f"upsert created {cid!r} but get() returned None"}

        # Activate + persistence check
        store.set_active(cid)
        reloaded = store.load()
        if reloaded.get("active") != cid:
            return {"ok": False, "evidence": f"active did not persist across load(): {reloaded.get('active')!r}"}

        # Deleting a referenced fallback resets fallback to stop
        store.delete("claude-sonnet")
        after_del = store.get(cid)
        if not after_del or (after_del.get("fallback") or {}).get("mode") != "stop":
            return {"ok": False, "evidence": f"deleting fallback target did not reset fallback: {after_del}"}

        # Deleting active switches back to first remaining
        store.delete(cid)
        if store.active()["id"] not in ("everyday", "deep-thinker", "gemini"):
            return {"ok": False, "evidence": f"unexpected active after delete: {store.active()}"}

        # Cannot delete last remaining config
        for rem in [c["id"] for c in store.load()["configs"][1:]]:
            store.delete(rem)
        try:
            store.delete(store.load()["configs"][0]["id"])
            return {"ok": False, "evidence": "deleting the last remaining configuration should raise ValueError"}
        except ValueError:
            pass

        if not (td / "ai_configurations.json").exists():
            return {"ok": False, "evidence": "ai_configurations.json was not written to temp dir"}

    return {"ok": True, "evidence": "seed (4 configs), upsert, set_active, persistence, fallback cleanup, and last-config guard OK"}


async def _check_discovery(harness: dict) -> dict:
    from backend.ai_engines import discovery

    c_path = discovery.find_claude()
    a_path = discovery.find_agy()
    with mock.patch.object(discovery, "_run", return_value=(0, '{"loggedIn": true, "authMethod": "claude.ai"}', "")):
        c_stat = discovery.claude_status(force=True)
    with mock.patch.object(discovery, "_run", return_value=(0, "Signed in as test@example.com\n", "")):
        a_stat = discovery.agy_status(force=True)

    for st_obj, eng in ((c_stat, "claude_cli"), (a_stat, "antigravity_cli")):
        if st_obj.get("engine") != eng:
            return {"ok": False, "evidence": f"status engine mismatch: {st_obj}"}
        for key in ("installed", "signed_in", "path", "version", "account"):
            if key not in st_obj:
                return {"ok": False, "evidence": f"{eng} status missing key {key!r}: {st_obj}"}
    return {
        "ok": True,
        "evidence": f"find_claude={bool(c_path)}, find_agy={bool(a_path)}, status dict shapes verified",
    }


async def _check_limits(harness: dict) -> dict:
    from backend.ai_engines import limits

    with _temp_data_dir():
        claude_ev = {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "allowed_warning",
                "unifiedWindows": {
                    "five_hour": {"utilization": 0.38, "resetsAt": 1797550800, "status": "allowed"},
                    "seven_day": {"utilization": 0.21, "resetsAt": 1797900000, "status": "allowed"},
                },
            },
        }
        parsed_c = limits.parse_claude_limits(claude_ev)
        if parsed_c.get("five_hour", {}).get("used_pct") != 38.0 or parsed_c.get("seven_day", {}).get("used_pct") != 21.0:
            return {"ok": False, "evidence": f"unexpected Claude limits parse: {parsed_c}"}

        agy_out = (
            "Gemini Models\tWeekly Limit Remaining\t39%\t2026-12-20T19:28:06Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t84%\t2026-12-17T23:04:49Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t84%\t2026-12-22T15:04:37Z\n"
            "Claude and GPT models\tFive Hour Limit Remaining\t100%\t2026-12-18T03:03:18Z\n"
        )
        parsed_a = limits.parse_agy_usage(agy_out)
        if parsed_a.get("gemini", {}).get("five_hour", {}).get("used_pct") != 16.0:
            return {"ok": False, "evidence": f"unexpected agy gemini five_hour parse: {parsed_a}"}
        if parsed_a.get("gemini", {}).get("weekly", {}).get("used_pct") != 61.0:
            return {"ok": False, "evidence": f"unexpected agy gemini weekly parse: {parsed_a}"}
        if parsed_a.get("claude_gpt", {}).get("weekly", {}).get("used_pct") != 16.0:
            return {"ok": False, "evidence": f"unexpected agy claude_gpt weekly parse: {parsed_a}"}

        limits.remember_context_window("sonnet", 200000)
        if limits.known_context_window("sonnet") != 200000:
            return {"ok": False, "evidence": "context_window cache round-trip failed"}
        limits.remember_limits("claude_cli", parsed_c)
        if limits.last_limits("claude_cli").get("five_hour", {}).get("used_pct") != 38.0:
            return {"ok": False, "evidence": "last_limits round-trip failed"}
        sent = limits.limit_sentence(parsed_c)
        if "38% used" not in sent:
            return {"ok": False, "evidence": f"unexpected limit_sentence: {sent!r}"}

    return {"ok": True, "evidence": f"Claude & agy usage parsers, context window & limit cache verified ({sent})"}


async def _check_router_and_isolation(harness: dict) -> dict:
    from backend.ai_engines import antigravity_cli, claude_cli, router, store
    from backend.ai_engines.base import EngineRequest, EngineResult, make_usage

    with _temp_data_dir():
        with mock.patch.object(store, "_default_gemini_model", return_value="gemini-4-neon-medium"):
            store.load()

        # 1) OpenRouter active -> plain httpx.AsyncClient
        async with router.make_client(30.0) as c1:
            if not isinstance(c1, httpx.AsyncClient):
                return {"ok": False, "evidence": f"expected httpx.AsyncClient for everyday, got {type(c1)}"}

        # 2) Subscription active -> DispatchClient
        store.set_active("claude-sonnet")
        async with router.make_client(30.0) as c2:
            if not isinstance(c2, router.DispatchClient):
                return {"ok": False, "evidence": f"expected DispatchClient for claude-sonnet, got {type(c2)}"}

        # 3) pick_role chooses thinking vs looking
        cfg = {
            "thinking": {"engine": "claude_cli", "model": "opus"},
            "looking": {"engine": "antigravity_cli", "model": "gemini-4-neon-medium"},
        }
        r_txt, _ = router.pick_role([{"role": "user", "content": "hi"}], cfg)
        r_img, _ = router.pick_role([{"role": "user", "content": [{"type": "text", "text": "see"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}], cfg)
        if r_txt != "thinking" or r_img != "looking":
            return {"ok": False, "evidence": f"pick_role returned ({r_txt}, {r_img}), expected (thinking, looking)"}

        # 4) Validate Claude no-tools isolation flags via mocked ProcRun
        captured_claude_cmds = []

        class FakeClaudeProc:
            def __init__(self, cmd, cwd, env, stdin_text):
                captured_claude_cmds.append((cmd, env))
                self.returncode = 0
                self.stderr_buf = []

            @property
            def stderr_text(self):
                return ""

            async def lines(self, timeout):
                yield json.dumps({"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "skills": [], "slash_commands": [], "apiKeySource": "none", "model": "claude-sonnet-5-5"})
                yield json.dumps({"type": "result", "is_error": False, "result": "OK", "usage": {"input_tokens": 12, "output_tokens": 2}, "modelUsage": {"claude-sonnet-5-5": {"contextWindow": 200000}}})

        with mock.patch.object(claude_cli, "find_claude", return_value="C:\\fake\\claude.exe"), \
             mock.patch.object(claude_cli, "ProcRun", FakeClaudeProc):
            evs = [ev async for ev in claude_cli.run(EngineRequest(system="sys", messages=[{"role": "user", "content": "hi"}], model="sonnet", effort="medium"), stream=False)]
        if not evs or evs[-1]["type"] != "done" or evs[-1]["result"].text != "OK":
            return {"ok": False, "evidence": f"claude_cli mocked run failed: {evs}"}
        ccmd, cenv = captured_claude_cmds[0]
        for flag in ("--tools", "--strict-mcp-config", "--setting-sources", "--disable-slash-commands", "--no-session-persistence", "--system-prompt-file", "--exclude-dynamic-system-prompt-sections"):
            if flag not in ccmd:
                return {"ok": False, "evidence": f"Claude isolation flag missing: {flag} in {ccmd}"}
        if ccmd[ccmd.index("--tools") + 1] != "":
            return {"ok": False, "evidence": f"--tools must be empty string in {ccmd}"}

        # 5) Validate Antigravity isolation agent markdown + flags
        captured_agy = []

        class FakeAgyProc:
            def __init__(self, cmd, cwd, env, stdin_text):
                agent_files = list((Path(cwd) / ".agents" / "agents").glob("*.md"))
                md = agent_files[0].read_text(encoding="utf-8") if agent_files else ""
                captured_agy.append((cmd, md))
                self.returncode = 0
                self.stderr_buf = []

            @property
            def stderr_text(self):
                return ""

            async def lines(self, timeout):
                yield json.dumps({"event": "init", "init": {"agent": "crd_test", "model": "gemini-4-neon-medium", "cwd": "x"}})
                yield json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "OK", "usage": {"input_tokens": 10, "output_tokens": 2}}})

        with mock.patch.object(antigravity_cli, "find_agy", return_value="C:\\fake\\agy.exe"), \
             mock.patch.object(antigravity_cli, "ProcRun", FakeAgyProc), \
             mock.patch.object(antigravity_cli.limits_mod, "agy_limits", return_value={}):
            evs_a = [ev async for ev in antigravity_cli.run(EngineRequest(system="sys", messages=[{"role": "user", "content": "hi"}], model="gemini-4-neon-medium"), stream=False)]
        if not evs_a or evs_a[-1]["type"] != "done" or evs_a[-1]["result"].text != "OK":
            return {"ok": False, "evidence": f"antigravity_cli mocked run failed: {evs_a}"}
        acmd, amd = captured_agy[0]
        if "--no-server" not in acmd or "--disable-slash-commands" not in acmd:
            return {"ok": False, "evidence": f"Antigravity isolation flags missing: {acmd}"}
        if "excludeDefaultComponents: true" not in amd or "tools: []" not in amd:
            return {"ok": False, "evidence": f"Antigravity agent file not isolated: {amd}"}

        # 6) DispatchClient routes post() and stream() to run_engine
        async def fake_run_engine(engine, req, stream, on_event=None):
            if on_event is not None:
                await on_event({"type": "text", "delta": "Hello"})
            return EngineResult(text="Hello", usage=make_usage(engine, req.model, input_tokens=5, output_tokens=1, context_window=200000))

        with mock.patch.object(router, "run_engine", side_effect=fake_run_engine):
            async with router.DispatchClient(15.0) as dc:
                resp = await dc.post("https://openrouter.ai/api/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
                body = resp.json()
                if body["choices"][0]["message"]["content"] != "Hello":
                    return {"ok": False, "evidence": f"DispatchClient.post bad reply: {body}"}
                async with dc.stream("POST", "https://openrouter.ai/api/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]}) as sresp:
                    lines = [ln async for ln in sresp.aiter_lines()]
                if not any("Hello" in ln for ln in lines) or lines[-1] != "data: [DONE]":
                    return {"ok": False, "evidence": f"DispatchClient.stream unexpected lines: {lines}"}

    return {"ok": True, "evidence": "make_client, pick_role, Claude/Antigravity no-tools isolation flags, and DispatchClient post+stream verified"}


async def _check_api_and_wiring(harness: dict) -> dict:
    from fastapi.testclient import TestClient
    from backend import main as main_mod
    from backend.ai_engines import limits, router, store
    from backend.ai_engines.base import EngineResult, make_usage

    # Verify main.py mounted /api/ai/* routes
    paths = set((main_mod.app.openapi().get("paths") or {}).keys())
    for req_path in ("/api/ai/configs", "/api/ai/engines", "/api/ai/catalog", "/api/ai/test", "/api/ai/live"):
        if req_path not in paths:
            return {"ok": False, "evidence": f"route {req_path} missing on backend.main.app"}

    # Verify index.html includes ai_config.css and ai_config.js
    idx = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    if "ah/ai_config.css" not in idx or "ah/ai_config.js" not in idx:
        return {"ok": False, "evidence": "frontend/index.html does not include ah/ai_config.css or ah/ai_config.js"}

    with _temp_data_dir():
        with mock.patch.object(store, "_default_gemini_model", return_value="gemini-4-neon-medium"), \
             mock.patch.object(limits, "agy_limits", return_value={"five_hour": {"used_pct": 16.0, "resets_at": "2026-12-17T23:04:49Z"}}):
            client = TestClient(main_mod.app)
            r_list = client.get("/api/ai/configs")
            if r_list.status_code != 200 or len(r_list.json().get("configs") or []) != 4:
                return {"ok": False, "evidence": f"GET /api/ai/configs failed: {r_list.status_code} {r_list.text}"}

            r_save = client.post("/api/ai/configs", json={
                "name": "API Test Config",
                "thinking": {"engine": "claude_cli", "model": "sonnet", "effort": "medium"},
                "looking": {"engine": "claude_cli", "model": "haiku", "effort": "low"},
                "fallback": {"mode": "config", "config_id": "everyday"},
            })
            if r_save.status_code != 200 or not r_save.json().get("config", {}).get("id"):
                return {"ok": False, "evidence": f"POST /api/ai/configs failed: {r_save.status_code} {r_save.text}"}
            cid = r_save.json()["config"]["id"]

            r_act = client.post(f"/api/ai/configs/{cid}/activate")
            if r_act.status_code != 200 or r_act.json().get("active") != cid:
                return {"ok": False, "evidence": f"POST /activate failed: {r_act.status_code} {r_act.text}"}

            r_live = client.get("/api/ai/live")
            if r_live.status_code != 200 or r_live.json().get("active", {}).get("id") != cid:
                return {"ok": False, "evidence": f"GET /api/ai/live failed: {r_live.status_code} {r_live.text}"}

            async def fake_run(engine, req, stream, on_event=None):
                return EngineResult(text="OK", usage=make_usage(engine, req.model))

            with mock.patch.object(router, "run_engine", side_effect=fake_run):
                r_test = client.post("/api/ai/test", json={"config_id": cid})
            if r_test.status_code != 200 or not r_test.json().get("ok"):
                return {"ok": False, "evidence": f"POST /api/ai/test failed: {r_test.status_code} {r_test.text}"}

            r_del = client.delete(f"/api/ai/configs/{cid}")
            if r_del.status_code != 200:
                return {"ok": False, "evidence": f"DELETE /api/ai/configs/{cid} failed: {r_del.status_code} {r_del.text}"}

    return {"ok": True, "evidence": "main.py routes mounted, index.html wired, TestClient configs CRUD + activate + live + mocked test + delete OK"}


setup = noop
teardown = noop
checks = [
    {"name": "store.py seed, CRUD, persistence, fallback cleanup", "fn": _check_store_crud},
    {"name": "discovery.py find_claude, find_agy, status shapes", "fn": _check_discovery},
    {"name": "limits.py Claude & agy usage parsers + state cache", "fn": _check_limits},
    {"name": "router.py routing, pick_role, and CLI no-tools isolation flags", "fn": _check_router_and_isolation},
    {"name": "ai_config_api.py TestClient + main.py + index.html wiring", "fn": _check_api_and_wiring},
]
