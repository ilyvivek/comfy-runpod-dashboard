import json, threading, time, queue, mimetypes, sys, uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from playwright.sync_api import sync_playwright

FE = "f:/Stash/comfy-runpod-dashboard/frontend/"
sessions = {}   # id -> stored dict
order = []
active = ["A"]
patches = []    # (sid, body)
posts = []      # (path, body)
streams = {}    # message -> queue

def mk(sid, title):
    sessions[sid] = {"id": sid, "title": title, "outputs": [], "history": [], "chat_html": "", "messages": [], "experiment_state": {}, "messages_count": 0}
    order.append(sid)
mk("A", "Alpha"); mk("B", "Beta")

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def send(self, obj, code=200, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try: return json.loads(raw or b"{}")
        except Exception: return {}
    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/" : return self.send(open(FE + "index.html", "rb").read(), ctype="text/html; charset=utf-8")
        if p.startswith("/static/"):
            try: data = open(FE + p[8:], "rb").read()
            except Exception: return self.send({}, 404)
            return self.send(data, ctype=mimetypes.guess_type(p)[0] or "application/octet-stream")
        if p == "/api/sessions": return self.send({"sessions": [sessions[i] for i in order], "groups": [], "active_id": active[0]})
        if p.startswith("/api/sessions/"):
            sid = p.split("/")[3]
            return self.send({"session": sessions.get(sid, {})})
        if p == "/api/pod/status": return self.send({"status": "offline"})
        if p == "/api/agent/runs": return self.send({"runs": [{"run_id": "rA", "status": "running", "session_id": "A"}]})
        return self.send({})
    def do_DELETE(self):
        sid = self.path.split("/")[3]; order.remove(sid); sessions.pop(sid)
        self.send({"active_id": order[0]})
    def do_PATCH(self):
        b = self.body(); sid = self.path.split("/")[3]
        patches.append((sid, b)); posts.append(("PATCH " + sid, b)); sessions[sid].update(b); self.send({"session": sessions[sid]})
    def do_POST(self):
        p = self.path.split("?")[0]; b = self.body(); posts.append((p, b))
        if p == "/api/sessions":
            sid = "N%d" % len(order); mk(sid, "New session"); active[0] = sid; return self.send({"session": sessions[sid]})
        if p.endswith("/activate"):
            sid = p.split("/")[3]; active[0] = sid; return self.send({"session": sessions[sid]})
        if p.endswith("/save"):
            sid = p.split("/")[3]; patches.append((sid, b)); return self.send({})
        if p == "/api/assistant/chat/stream":
            q = streams.setdefault(b["message"], queue.Queue())
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            while True:
                try: ev = q.get(timeout=30)
                except queue.Empty: return
                try: self.wfile.write(("data: " + json.dumps(ev) + "\n\n").encode()); self.wfile.flush()
                except Exception: return
                if ev["type"] == "done": return
        if p.endswith("/approval"): return self.send({"ok": True})
        if p == "/api/agent/start": return self.send({"ok": True, "run_id": "rA"})
        return self.send({})

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % srv.server_address[1]

def push(msg, ev): streams.setdefault(msg, queue.Queue()).put(ev)
def delta(msg, text): push(msg, {"type": "content", "delta": text})
def done(msg, text, **kw): push(msg, dict({"type": "done", "reply": text, "raw_reply": text, "actions": [], "plan": []}, **kw))

fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond: fails.append(name)

with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 1500, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    ws = []
    pg.route_web_socket("**/api/ws/**", lambda w: ws.append(w))
    pg.goto(url, wait_until="domcontentloaded", timeout=20000)
    pg.wait_for_function("!!window.__chatState && !!window.__ahGetActiveSessionId && !!window.__ahGetActiveSessionId()", timeout=15000)
    pg.wait_for_timeout(2000)
    box = lambda: pg.evaluate("document.getElementById('assistant-messages').innerText")
    def send(t):
        pg.evaluate("t => { const i = document.getElementById('assistant-input'); i.value = t; document.getElementById('assistant-send').click(); }", t)
        pg.wait_for_timeout(300)
    def go(sid):
        pg.click("#ah-ses-list .ah-ses-row[data-ses-id='%s']" % sid, force=True, timeout=5000)
        pg.wait_for_function("s => window.__ahGetActiveSessionId()===s", arg=sid, timeout=5000)
        pg.wait_for_timeout(400)
    stop = lambda: pg.evaluate("document.getElementById('assistant-send').classList.contains('is-stop')")
    def saved(sid): return json.dumps(sessions[sid].get("history", []))

    go("A"); posts.clear()
    send("askA"); delta("askA", "alpha-one ")
    pg.wait_for_timeout(300)
    check("A streaming and busy", "alpha-one" in box() and stop())
    go("B")
    check("B shows nothing of A", "askA" not in box() and "alpha-one" not in box())
    check("send button free in B while A replies", not stop())
    send("askB"); delta("askB", "beta-one ")
    delta("askA", "alpha-two ")
    pg.wait_for_timeout(500)
    check("B streams its own", "beta-one" in box() and "alpha" not in box())
    go("A")
    check("A kept the full text", "alpha-one" in box() and "alpha-two" in box() and "beta" not in box())
    # switch several times
    for i in range(3):
        go("B"); delta("askA", "a%d " % i); go("A"); delta("askB", "b%d " % i)
    pg.wait_for_timeout(500)
    check("A has all deltas after switching", all(("a%d" % i) in box() for i in range(3)) and "b0" not in box())
    go("B")
    check("B has all deltas after switching", all(("b%d" % i) in box() for i in range(3)) and "a0" not in box())
    # A finishes while hidden
    done("askA", "alpha-one alpha-two a0 a1 a2 END-A")
    delta("askA", "x"); pg.wait_for_timeout(2000)
    check("A saved under A while hidden", "askA" in saved("A") and "a2" in saved("A"))
    check("nothing of A saved into B", "askA" not in json.dumps(sessions["B"]) and "alpha" not in json.dumps(sessions["B"]))
    done("askB", "beta-one b0 b1 b2"); pg.wait_for_timeout(2000)
    check("B saved under B", "askB" in saved("B") and "askB" not in json.dumps(sessions["A"]))
    cp = [b for p, b in posts if p == "/api/assistant/chat/stream"]
    check("chat requests carry session_id", [c.get("session_id") for c in cp] == ["A", "B"])
    check("switching never clears", not [1 for p, b in posts if p.endswith("clear-context")])
    go("A")
    # Stop in B leaves A running
    send("askA2"); delta("askA2", "A2live ")
    go("B"); send("askB2"); delta("askB2", "B2live ")
    pg.wait_for_timeout(400)
    pg.click("#assistant-send"); pg.wait_for_timeout(500)
    check("Stop in B stops B", not stop() and "stopped" in box().lower())
    go("A"); delta("askA2", "more-A2 "); pg.wait_for_timeout(400)
    check("Stop in B leaves A running", stop() and "more-A2" in box())
    # Clear in B
    go("B"); pg.evaluate("document.getElementById('assistant-clear').click()"); pg.wait_for_timeout(400)
    check("Clear empties B", "askB" not in box())
    cl = [b for p, b in posts if p.endswith("clear-context")]
    check("clear-context carries B", cl and cl[-1].get("session_id") == "B")
    go("A"); delta("askA2", "after-clear "); pg.wait_for_timeout(400)
    check("Clear in B leaves A running", stop() and "after-clear" in box() and "askA" in box())
    # approval card for A while B visible
    go("B")
    pg.wait_for_timeout(300)
    check("websocket connected", bool(ws))
    ws[-1].send(json.dumps({"type": "agent_approval_needed", "data": {"session_id": "A", "run_id": "r1", "approval_id": "ap1", "kind": "plan", "action": {}, "plan": []}}))
    pg.wait_for_timeout(600)
    n = lambda: pg.evaluate("[...document.querySelectorAll('.action-card[data-approval-id=ap1]')].filter(e=>e.isConnected).length")
    check("approval for A not shown in B", n() == 0)
    go("A")
    check("approval shows in A", n() == 1)
    go("B"); check("approval hidden again in B", n() == 0); go("A")
    pg.evaluate("document.querySelector('.action-card[data-approval-id=ap1] button.btn-primary').click()"); pg.wait_for_timeout(500)
    check("approve button works", any(p == "/api/agent/r1/approval" and b.get("approved") for p, b in posts))
    # New during a reply
    pg.evaluate("document.getElementById('ah-new-session')?.click()")
    if active[0] == "A":
        pg.click("text=New session", timeout=3000)
    pg.wait_for_timeout(1200)
    check("New opens an empty chat", active[0].startswith("N") and "askA" not in box() and not stop())
    delta("askA2", "while-new "); done("askA2", "A2live more-A2 after-clear while-new")
    pg.wait_for_timeout(2500)
    check("reply finished during New is saved to A", "askA2" in saved("A") and "while-new" in saved("A"))
    go("A"); print("ACTIVE", pg.evaluate("window.__ahGetActiveSessionId()"), stop(), repr(box()[-900:]).encode("ascii","replace")); check("A shows it", "while-new" in box() and not stop())
    # refused, no plan writer
    send("askR"); delta("askR", "I will not do that. "); done("askR", "I will not do that. ", refused=True, refusal_source="code")
    pg.wait_for_timeout(800)
    check("refusal is one line", pg.evaluate("(() => { const d=[...document.querySelectorAll('#assistant-messages details.pw-handoff')].pop(); return !!d && !d.open && d.querySelector('summary').textContent.includes('refused') })()")
          and pg.evaluate("[...document.querySelectorAll('#assistant-messages .msg-ai')].every(e=>!e.textContent.includes('I will not'))"))
    # delete a hidden session with a running reply
    send("askDel"); go("B")
    pg.evaluate("window.__chatState.drop('A')")
    check("drop stops that reply", not pg.evaluate("window.__chatState.isSessionBusy('A')"))

    # ---------------- part 2 ----------------
    pg.evaluate("window.__getActiveAiConfigId = () => 'cfg1'")
    go("A") if "A" in order else None
    if "A" not in sessions: mk("A", "Alpha")
    go("B")
    def ev(type, data): ws[-1].send(json.dumps({"type": type, "data": data})); pg.wait_for_timeout(250)
    val = lambda i: pg.evaluate("i => document.getElementById(i).value", i)
    def setv(i, v): pg.evaluate("([i, v]) => { document.getElementById(i).value = v }", [i, v])
    rows = lambda: pg.evaluate("[...document.querySelectorAll('#model-rows .model-row input')].map(e => e.value)")
    F = ["prompt-input", "negative-input", "steps-input", "seed-input", "cfg-input", "trigger-input", "lora-strength-input"]
    snap = lambda: ([val(i) for i in F], rows())
    def fill(run, sid, tag, n):
        for a in [{"type": "set_prompt", "value": tag + "-prompt"}, {"type": "set_negative_prompt", "value": tag + "-neg"}, {"type": "set_steps", "value": n},
                  {"type": "set_seed", "value": n * 11}, {"type": "set_cfg", "value": 3}, {"type": "set_lora_trigger", "value": tag + "-trig"},
                  {"type": "set_lora_strength", "value": 0.5}, {"type": "set_sampler", "value": tag + "-samp"}, {"type": "set_scheduler", "value": "s"}, {"type": "set_resolution", "value": "512x512"}]:
            ev("agent_form_update", {"session_id": sid, "run_id": run, "action": a})
        ev("agent_model_queue", {"session_id": sid, "models": [{"type": "loras", "url": "https://x/" + tag, "filename": tag + ".st", "size_mb": 5}]})
        pg.wait_for_timeout(500)
    acks = lambda run: [b for p, b in posts if p == "/api/agent/%s/form-result" % run]
    setv("prompt-input", "user typed in B")
    pg.evaluate("window.__ahControls.set({aspect: '9:16'})")
    before = snap()
    fill("rA", "A", "aa", 21)
    check("B form untouched by A's run", snap() == before)
    st = acks("rA")[-1]["form_state"]
    check("A acks carry A values", st["prompt"] == "aa-prompt" and st["steps"] == 21 and st["seed"] == 231 and st["sampler"] == "aa-samp" and st["negative_prompt"] == "aa-neg" and st["lora_strength"] == 0.5)
    check("A ack texts", len(acks("rA")) == 10 and acks("rA")[0]["result"] == "Prompt updated.")
    go("A")
    check("A shows its form", val("prompt-input") == "aa-prompt" and val("steps-input") == "21" and val("trigger-input") == "aa-trig" and rows() == ["https://x/aa"])
    check("A controls not B's", pg.evaluate("window.__ahControls.get().aspect") == "auto")
    pg.evaluate("window.__ahControls.set({aspect: '1:1'})"); setv("prompt-input", "user typed in A")
    beforeA = snap()
    fill("rB", "B", "bb", 7)
    check("A form untouched by B's run", snap() == beforeA)
    check("B acks carry B values", acks("rB")[-1]["form_state"]["prompt"] == "bb-prompt" and acks("rB")[-1]["form_state"]["seed"] == 77)
    go("B")
    check("B shows its form", val("prompt-input") == "bb-prompt" and rows() == ["https://x/bb"])
    check("B controls kept", pg.evaluate("window.__ahControls.get().aspect") == "9:16")
    for i in range(3):
        go("A"); ok1 = val("prompt-input") == "user typed in A" and val("steps-input") == "21" and rows() == ["https://x/aa"] and pg.evaluate("window.__ahControls.get().aspect") == "1:1"
        go("B"); ok2 = val("prompt-input") == "bb-prompt" and val("steps-input") == "7" and rows() == ["https://x/bb"]
        check("forms stable after switch round %d" % i, ok1 and ok2)
    # generation panel
    gl = lambda: pg.evaluate("[document.querySelectorAll('#chat-gen-list .gen-block').length, document.querySelectorAll('#chat-gen-list .gen-progress-card').length, document.querySelectorAll('#chat-gen-list .msg-image').length]")
    go("A"); posts.clear()
    pg.evaluate("window.__getActiveAiConfigId = () => 'cfg2'"); send("askPlan"); done("askPlan", "plan ready", plan=[{"note": "gen", "action": {"type": "enqueue_generation", "prompt": "p"}}]); pg.wait_for_timeout(1500)
    seq = [p for p, b in posts if p == "/api/assistant/chat/stream" or p.startswith("PATCH")]
    check("AI config saved before the chat request", "PATCH A" in seq and seq.index("PATCH A") < seq.index("/api/assistant/chat/stream") and [b for p, b in posts if p == "PATCH A"][0]["chat_meta"]["ai_config_id"] == "cfg2")
    print("SEQ", seq, [(p, b.get("chat_meta", {}).get("ai_config_id")) for p, b in posts if p.startswith("PATCH")][:3])
    check("A plan block in panel", gl()[0] == 1)
    go("B")
    check("A plan block not in B", gl() == [0, 0, 0])
    ev("pod_launch_started", {"source": "ai-agent"})
    ev("agent_step_start", {"session_id": "A", "run_id": "rA", "step_index": 0, "note": "step-of-A"})
    ev("generation_done", {"session_id": "A", "prompt_id": "p1", "files": ["C:/x/outputs/2027-01-01/a1.png"]})
    ev("default_models_proposal", None) if False else None
    ws[-1].send(json.dumps({"type": "default_models_proposal", "session_id": "A", "proposal": {"id": "dm1", "label": "DM-A", "proposed": []}})); pg.wait_for_timeout(500)
    check("A progress/result/proposal never in B", gl() == [0, 0, 0] and "step-of-A" not in box() and "DM-A" not in box())
    for i in range(3):
        go("A"); a = gl(); go("B"); b = gl(); print("PANEL", a, b)
        check("panel round %d" % i, a == [1, 1, 1] and b == [0, 0, 0])
    ev("generation_done", {"session_id": "B", "prompt_id": "p2", "files": ["C:/x/outputs/2027-01-01/b1.png"]})
    check("B result in B only", gl()[2] == 1 and "b1.png" in pg.evaluate("document.getElementById('chat-gen-list').innerHTML"))
    go("A")
    check("A keeps own result, not B's", "a1.png" in pg.evaluate("document.getElementById('chat-gen-list').innerHTML") and "b1.png" not in pg.evaluate("document.getElementById('chat-gen-list').innerHTML"))
    check("A shows step line and proposal", "step-of-A" in pg.evaluate("document.getElementById('chat-gen-list').textContent") and "DM-A" in box())
    # narrow window: results go to their own chat
    pg.set_viewport_size({"width": 800, "height": 900}); pg.wait_for_timeout(600)
    go("B") if pg.is_visible("#ah-ses-list .ah-ses-row[data-ses-id='B']") else None
    inb = pg.evaluate("window.__ahGetActiveSessionId()")
    ev("generation_done", {"session_id": "A", "prompt_id": "p3", "files": ["C:/x/outputs/2027-01-01/a2.png"]})
    html = pg.evaluate("document.getElementById('assistant-messages').innerHTML")
    check("narrow: A result not in B chat (active %s)" % inb, inb != "B" or "a2.png" not in html)
    if inb != "A": go("A")
    check("narrow: A result in A chat", "a2.png" in pg.evaluate("document.getElementById('assistant-messages').innerHTML"))
    pg.set_viewport_size({"width": 1500, "height": 900}); pg.wait_for_timeout(600)
    # New during a run
    print("NEW0", order, active[0], pg.evaluate("window.__ahGetActiveSessionId()"), snap()); posts.clear()
    go("A"); pg.evaluate("document.getElementById('ah-ses-new-btn').click()")
    pg.wait_for_timeout(1200)
    check("New works during a live run", active[0] != "A" and gl() == [0, 0, 0])
    print("NEW1", order, [p for p, b in posts][:12])
    print("NEW", snap(), pg.evaluate("window.__ahControls.get().aspect"), active[0])
    check("New keeps the form, controls reset", val("prompt-input") == "user typed in A" and pg.evaluate("window.__ahControls.get().aspect") == "auto")
    go("B"); check("switch works during a live run", pg.evaluate("window.__ahGetActiveSessionId()") == "B" and val("prompt-input") == "bb-prompt")
    check("no clear-context from switching/New", not [1 for p, b in posts if p.endswith("clear-context")])
    print("page errors:", [e for e in errs if "404" not in e][:12])
    br.close()
print("FAILS:", fails)
