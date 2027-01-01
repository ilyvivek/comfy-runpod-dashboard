"""Two (then ten) sessions that each have a pod (with the session menu and delete question), against a mock server. Companion of page_parallel_sessions.py."""
import json, mimetypes, re, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import sync_playwright

FE = "f:/Stash/comfy-runpod-dashboard/frontend/"
TEN = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
sessions, active = {}, ["A"]
PODS, JOBS = {}, []
patches, posts, gets = [], [], []   # (sid, body) / (path, id in query, body) / (path, id)
GONE, BROKEN, deletes = set(), set(), []   # deleted ids / ids whose delete answers 502 / (id, confirmed)
for s in TEN:
    sessions[s] = {"id": s, "title": "Ses " + s, "outputs": [], "history": [], "chat_html": "", "messages": [], "experiment_state": {}, "messages_count": 0}
T0 = time.time()

def pod(sid, status="running", ready=True, cost=0.11, rate=0.4):
    return {"pod_id": "pod" + sid, "status": status, "comfy_ready": ready, "gpu_label": "GPU%s%s%s x" % (sid, sid, sid), "gpu_id": "g" + sid,
            "cloud_type": "SECURE", "provider": "runpod_pod", "cost_per_hr": rate, "estimated_cost": cost, "billing_started_at": T0 - 600,
            "launch_started_at": T0 - 700, "server_now": time.time(), "runtime_seconds": 600, "runtime_minutes": 10, "error": None, "comfy_url": None}

def job(sid, status):
    return {"job_id": "j" + sid, "session_id": sid, "status": status, "params": {"prompt": "jobprompt-" + sid}, "source": "user", "models": [], "created_at": time.time(), "prompt_id": "p" + sid, "run_id": "r" + sid, "finished_at": 0}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def send(self, obj, code=200, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try: return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except Exception: return {}
    def parts(self):
        u = urlsplit(self.path)
        return u.path, parse_qs(u.query).get("session_id", [""])[0]
    def do_GET(self):
        p, sid = self.parts()
        if p == "/": return self.send(open(FE + "index.html", "rb").read(), ctype="text/html; charset=utf-8")
        if p.startswith("/static/"):
            try: data = open(FE + p[8:], "rb").read()
            except Exception: return self.send({}, 404)
            return self.send(data, ctype=mimetypes.guess_type(p)[0] or "application/octet-stream")
        if p == "/api/sessions": return self.send({"sessions": [sessions[i] for i in TEN if i not in GONE], "groups": [], "active_id": active[0]})
        if p.startswith("/api/sessions/"): return self.send({"session": sessions.get(p.split("/")[3], {})})
        if p == "/api/pod/status":
            gets.append((p, sid))
            if sid and sid not in sessions: return self.send({"detail": "unknown"}, 404)
            return self.send(PODS.get(sid or active[0], {"status": "offline", "comfy_ready": False, "pod_id": None, "cost_per_hr": 0, "estimated_cost": 0}))
        if p == "/api/pod/live":
            live = [dict(v, session_id=k) for k, v in PODS.items()]
            return self.send({"count": len(live), "pods": live})
        if p == "/api/queue": return self.send({"ok": True, "jobs": [j for j in JOBS if not sid or j["session_id"] == sid]})
        return self.send({})
    def do_DELETE(self):
        p, _ = self.parts(); sid = p.split("/")[3]
        yes = parse_qs(urlsplit(self.path).query).get("confirm", [""])[0] == "1"
        deletes.append((sid, yes))
        pd = PODS.get(sid); n = sum(1 for j in JOBS if j["session_id"] == sid and j["status"] in ("pending", "preparing", "generating"))
        if (pd or n) and not yes:
            return self.send({"detail": {"code": "session_busy", "pod": pd and {"status": pd["status"], "gpu": pd["gpu_label"], "cost_per_hr": pd["cost_per_hr"]}, "jobs": n}}, 409)
        if sid in BROKEN: return self.send({"detail": "The pod of this session could not be stopped."}, 502)
        GONE.add(sid); PODS.pop(sid, None); JOBS[:] = [j for j in JOBS if j["session_id"] != sid]
        if active[0] == sid: active[0] = next(i for i in TEN if i not in GONE)
        self.send({"ok": True, "active_id": active[0]})
    def do_PATCH(self):
        b = self.body(); sid = self.path.split("/")[3]
        patches.append((sid, json.loads(json.dumps(b)))); sessions[sid].update(b); self.send({"session": sessions[sid]})
    def do_POST(self):
        p, sid = self.parts(); b = self.body(); posts.append((p, sid, b))
        if p == "/api/sessions":   # the app opens on a new session; the pause lets app.js finish starting, as a real server does
            time.sleep(0.7); return self.send({"session": sessions[active[0]], "reused": True})
        if p.endswith("/activate"):
            active[0] = p.split("/")[3]; return self.send({"session": sessions[active[0]]})
        if p.endswith("/save"):
            patches.append((p.split("/")[3], b)); return self.send({})
        return self.send({"ok": True})

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % srv.server_address[1]

fails = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else "  -> " + str(detail)[:400]), flush=True)
    if not cond: fails.append(name)

PODS["A"] = pod("A")
with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 1600, "height": 950})
    errs = []
    cons = []
    pg.on("console", lambda m: cons.append(m.text))
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: d.accept())
    ws = []
    pg.route_web_socket("**/api/ws/**", lambda w: ws.append(w))
    pg.goto(url, wait_until="domcontentloaded", timeout=20000)
    pg.wait_for_function("!!window.__chatState && !!window.__ahGetActiveSessionId && !!window.__ahGetActiveSessionId() && !!window.crdPollNow", timeout=15000)
    pg.wait_for_timeout(2500)
    def poll(ms=600):
        pg.evaluate("window.crdPollNow()"); pg.wait_for_timeout(ms)
    def go(sid):
        pg.click("#ah-ses-list .ah-ses-row[data-ses-id='%s']" % sid, force=True, timeout=5000)
        pg.wait_for_function("s => window.__ahGetActiveSessionId()===s", arg=sid, timeout=5000)
        pg.wait_for_timeout(1200); poll()
    def ev(t, d, ms=350): ws[-1].send(json.dumps({"type": t, "data": d})); pg.wait_for_timeout(ms)
    text = lambda sel: pg.evaluate("s => [...document.querySelectorAll(s)].map(e => e.innerText).join(' | ')", sel)
    def view():
        v = {"pill": text("#ah-pod-text") + " / " + text("#status-text"), "card": text("#ah-pod-card"), "queue": text("#queue-list"),
             "progress": text("#chat-gen-list .gen-progress-card"), "cost": text("#cost-session") + " " + text("#cost-rate"),
             "gen": str(pg.evaluate("document.querySelectorAll('#chat-gen-list .msg-image').length"))}
        # clocks tick by themselves
        return {k: re.sub(r"\d+:\d\d|\b\d+\s?(?:s|sec|m|min)\b", "T", x) for k, x in v.items()}
    tags = lambda: pg.evaluate("Object.fromEntries([...document.querySelectorAll('#ah-ses-list [data-ses-tag]')].filter(e=>!e.hidden).map(e=>[e.dataset.sesTag, e.innerText.trim()]))")
    def only(v, sid):
        other = "B" if sid == "A" else "A"
        s = " ".join(v.values())
        cost = {"A": ("2.22", "2.00"), "B": ("0.11", "0.40")}[sid]
        return [m for m in ("GPU" + other * 3, "jobprompt-" + other, "$" + cost[0], "$" + cost[1]) if m in s]
    def diff(a, b): return {k: (a[k][:150], b[k][:150]) for k in a if a[k] != b[k]}

    # ---- check 1: A open, B's events change only B's tag ----
    JOBS[:] = [job("A", "generating")]
    ev("pod_launch_started", {"session_id": "A", "source": "ai"})
    ev("boot_stage", {"session_id": "A", "stage": 2, "status": "done", "label": "Pod is running A"})
    ev("queue_updated", {"jobs": JOBS}); poll(2500)
    a0 = view()
    print("A view:", {k: v[:110].replace("\n", " ") for k, v in a0.items()})
    check("1 A open shows A's pod card, queue, progress card and cost", "GPUAAA" in a0["card"] and "jobprompt-A" in a0["queue"] and a0["progress"] and "0.11" in " ".join(a0.values()), a0)
    ta = tags().get("A")
    PODS["B"] = pod("B", "starting", False, 2.22, 2.0)
    JOBS.append(job("B", "pending"))
    seq = [("pod_launch_started", {"session_id": "B", "source": "ai"}),
           ("queue_updated", {"jobs": JOBS}),
           ("boot_stage", {"session_id": "B", "stage": 2, "status": "done", "label": "B-LAUNCH-LABEL"}),
           ("boot_progress", {"session_id": "B", "stage": "B-DOWNLOADING", "total_mb": 100})]
    def foreign(seq):
        for t, d in seq:
            ev(t, d); poll()
            now = view(); tg = tags()
            check("1 B's %s leaves A's screen unchanged" % t, not diff(a0, now) and not only(now, "A") and "B-LAUNCH" not in str(now) and "B-DOWN" not in str(now), diff(a0, now) or only(now, "A"))
            check("1 B's %s: B has a tag, A's tag kept" % t, "B" in tg and tg.get("A", "").split(" · ")[0] == (ta or "").split(" · ")[0], tg)
    foreign(seq)
    PODS["B"] = pod("B", "running", True, 2.22, 2.0)
    JOBS[1] = job("B", "generating")
    foreign([("pod_ready", {"session_id": "B", "ready": True}),
             ("queue_updated", {"jobs": JOBS}),
             ("progress", {"prompt_id": "pB", "value": 5, "max": 10})])
    print("tags while B generates:", tags())
    JOBS[1] = job("B", "done")
    foreign([("generation_done", {"session_id": "B", "prompt_id": "pB", "files": ["C:/x/outputs/2027-01-01/b1.png"]}),
             ("queue_drained", {"session_id": "B", "jobs": [JOBS[1]]})])
    print("tags after B finished:", tags())

    # ---- check 2: switching ----
    JOBS[1] = job("B", "generating")
    ev("queue_updated", {"jobs": JOBS})
    for i in (1, 2):
        go("B"); b = view()
        check("2.%d B shows its own card, queue, cost; nothing of A" % i, "GPUBBB" in b["card"] and "jobprompt-B" in b["queue"] and "2.22" in " ".join(b.values()) and not only(b, "B"), only(b, "B") or b)
        go("A"); a = view()
        check("2.%d back on A: its own card, queue, cost; nothing of B" % i, "GPUAAA" in a["card"] and "jobprompt-A" in a["queue"] and "0.11" in " ".join(a.values()) and not only(a, "A"), only(a, "A") or a)
    pg.wait_for_timeout(2200)

    def bad_patches():
        out = []
        for sid, body in patches:
            if sid not in ("A", "B"): continue
            other = "B" if sid == "A" else "A"
            s = json.dumps(body)
            for m in ('pod' + other + '"', "GPU" + other * 3, "jobprompt-" + other, "b1.png" if sid == "A" else "never"):
                if m in s: out.append((sid, m))
            c = body.get("cost_usd")
            if c is not None and abs(c - (0.11 if sid == "A" else 2.22)) > 0.001: out.append((sid, "cost_usd", c))
        return out
    costs = {s: sorted({b["cost_usd"] for i, b in patches if i == s and "cost_usd" in b}) for s in ("A", "B")}
    print("saved costs:", costs)
    check("2 each session saved its own cost", costs == {"A": [0.11], "B": [2.22]}, costs)
    check("2 nothing of A saved into B or the reverse", not bad_patches(), bad_patches())

    # ---- check 3: Stop / Park / Cancel carry the open session's id ----
    for sid in ("A", "B"):
        go(sid)
        for label, sel, path in (("header Stop", "#ah-btn-stop", "/api/pod/terminate"), ("Terminate button", "#btn-terminate", "/api/pod/terminate"),
                                 ("header Park", "#ah-btn-park", "/api/pod/park"), ("queue Cancel all", "#btn-queue-cancel-all", "/api/queue/cancel-all"),
                                 ("pod card Cancel all", "#ah-pod-card [data-ah-pod-act='queue-cancel-all']", "/api/queue/cancel-all")):
            poll()
            pg.evaluate("() => { const h = document.querySelector('#ah-pod-card [data-ah-pod-act=toggle-queue][aria-expanded=false]'); if (h) h.click(); }")
            pg.wait_for_timeout(300)
            n = len(posts)
            found = pg.evaluate("s => { const b = document.querySelector(s); if (!b || b.disabled || b.hidden) return false; b.click(); return true }", sel)
            pg.wait_for_timeout(700)
            sent = [i for p, i, _ in posts[n:] if p == path]
            check("3 %s: %s sends id %s" % (sid, label, sid), found and sent == [sid], "button not usable" if not found else "POST %s ids=%r" % (path, sent))
    every = [(p, i) for p, i, _ in posts if p in ("/api/pod/terminate", "/api/queue/cancel-all")]
    check("3 no terminate or cancel-all ever without an id", all(i for _, i in every), every)
    cc = [b for p, _, b in posts if p.endswith("clear-context")]
    check("3 switching and buttons never cleared a context", not cc, cc)

    # ---- check 4: ten live pods ----
    go("A")
    for k, s in enumerate(TEN[2:]):
        PODS[s] = pod(s, "starting" if k % 3 == 0 else "running", k % 3 != 0, 0.5 + k / 100)
    PODS["B"] = pod("B", "running", True, 2.22, 2.0); JOBS.clear()
    ev("queue_updated", {"jobs": []}); poll(2500)
    t = tags(); print("ten tags:", t)
    want = {s: ("Pod setting up" if PODS[s]["status"] == "starting" else "Pod active") for s in TEN}
    wrong = {s: (t.get(s), want[s]) for s in TEN if not (t.get(s) or "").startswith(want[s]) and not (s in ("A", "B") and t.get(s) == "New results")}
    check("4 ten sessions with pods have the right tags", not wrong, wrong)
    v = view()
    check("4 A's card still only A's", "GPUAAA" in v["card"] and not re.search(r"GPU([B-J])\1\1", " ".join(v.values())), v["card"])
    check("4 no page error", not errs, errs[:5])
    for s in TEN[2:]: PODS.pop(s)
    poll()

    # ---- check 5: B's pod leaves the live list while A is open ----
    go("B"); pg.wait_for_timeout(2000); go("A")
    PODS["B"] = dict(PODS["B"], estimated_cost=3.33); poll(1200)
    pg.wait_for_timeout(1800)
    n, m = len(patches), len(posts)
    del PODS["B"]; poll(1500); poll(2000)
    got = patches[n:]
    check("5 B's cost is saved alone when its pod leaves the list", [(s, b) for s, b in got if s == "B"] == [("B", {"cost_usd": 3.33})], got)
    check("5 no other session got B's cost", not [1 for s, b in got if s != "B" and b.get("cost_usd") not in (None, 0.11)], got)
    cc = [b.get("session_id") for p, _, b in posts[m:] if p.endswith("clear-context")]
    check("5 the pod-ended reset is sent for B only", cc == ["B"], cc)
    v = view()
    check("5 A's screen still A's", "GPUAAA" in v["card"] and not only(v, "A"), v)
    n = len(patches)
    go("B"); pg.wait_for_timeout(2500)
    v = view()
    check("5 B opens with its pod closed", "No pod running" in v["card"], v["card"])
    recs = [r for r in sessions["B"]["outputs"] if r.get("kind") == "pod"]
    check("5 B's saved pod card is closed, cost kept", recs and not any(r.get("open") for r in recs) and abs(sessions["B"].get("cost_usd", 0) - 3.33) < 0.001,
          (sessions["B"].get("cost_usd"), [(r.get("pod_id"), r.get("open"), r.get("cost")) for r in recs]))
    go("A")
    check("5 A's saved cost untouched", abs(sessions["A"].get("cost_usd", 0) - 0.11) < 0.001, sessions["A"].get("cost_usd"))
    # ---- check 6: the session menu acts on its own session, without opening it ----
    go("A")
    PODS["A"] = pod("A"); PODS["B"] = pod("B", "running", True, 2.22, 2.0)
    JOBS[:] = [job("B", "generating")]
    ev("queue_updated", {"jobs": JOBS}); poll(1500)
    row = lambda sid: "#ah-ses-list .ah-ses-row[data-ses-id='%s']" % sid
    def menu(sid):
        pg.keyboard.press("Escape")
        pg.click(row(sid), button="right", force=True, timeout=5000)
        return pg.evaluate("[...document.querySelectorAll('#ah-ses-ctx [data-ctx]')].map(b => b.dataset.ctx)")
    def pick(ctx):
        n = len(posts)
        pg.click("#ah-ses-ctx [data-ctx='%s']" % ctx, timeout=5000); pg.wait_for_timeout(900)
        return [(p, i) for p, i, _ in posts[n:] if p.startswith(("/api/pod/", "/api/queue/"))]
    got = menu("B")
    check("6 background B with pod and job: its entries", got == ["rename", "pin", "archive", "duplicate", "same-setup", "details", "cancel-jobs", "park-pod", "stop-pod", "delete"], got)
    inside = pg.evaluate("() => { const r = document.getElementById('ah-ses-ctx').getBoundingClientRect(); return r.bottom <= innerHeight && r.right <= innerWidth }")
    check("6 the menu is inside the window", inside)
    mark = pg.evaluate("window.__manualPodStopAt || 0")
    for ctx, path in (("cancel-jobs", "/api/queue/cancel-all"), ("park-pod", "/api/pod/park"), ("stop-pod", "/api/pod/terminate")):
        menu("B"); sent = pick(ctx)
        check("6 B %s sends B's id only" % ctx, sent == [(path, "B")], sent)
    check("6 B's Stop never marked the open session as stopped by hand", (pg.evaluate("window.__manualPodStopAt || 0")) == mark)
    check("6 the open session stayed A", pg.evaluate("window.__ahGetActiveSessionId()") == "A")
    got = menu("D")
    check("6 idle D: no running entries", got == ["rename", "pin", "archive", "duplicate", "same-setup", "details", "delete"], got)
    # a reply running in the background (app.js's stop is stubbed)
    pg.evaluate("() => { const c = window.__chatState; window.__stopped = []; window.__wasBusy = c.isSessionBusy; window.__hadStop = c.stopReply; c.isSessionBusy = id => id === 'D'; delete c.stopReply; }")
    got = menu("D")
    check("6 no background Stop reply without app.js's stopReply", got == ["rename", "pin", "archive", "duplicate", "same-setup", "copy-text", "save-file", "details", "clear-chat", "delete"], got)
    pg.evaluate("() => { window.__chatState.stopReply = id => window.__stopped.push(id); }")
    got = menu("D"); pick("stop-reply") if "stop-reply" in got else None
    check("6 Stop the reply stops D's only", pg.evaluate("window.__stopped") == ["D"], (got, pg.evaluate("window.__stopped")))
    pg.evaluate("() => { const c = window.__chatState; c.isSessionBusy = window.__wasBusy; if (window.__hadStop) c.stopReply = window.__hadStop; else delete c.stopReply; }")
    menu("A"); sent = pick("stop-pod")
    check("6 the open session's Stop its pod sends A", sent == [("/api/pod/terminate", "A")], sent)
    every = [(p, i) for p, i, _ in posts if p in ("/api/pod/terminate", "/api/pod/park", "/api/queue/cancel-all")]
    check("6 still no stop call without an id", all(i for _, i in every), every)

    # ---- check 7: deleting a session asks only when it is busy ----
    PODS["A"] = pod("A"); PODS["B"] = pod("B", "running", True, 2.22, 2.0); PODS.pop("C", None)
    JOBS[:] = [job("B", "generating")]
    ev("queue_updated", {"jobs": JOBS}); poll(1500)
    asks = lambda: pg.evaluate("[...document.querySelectorAll('.ah-ask:not(.ah-fade-out)')].map(e => e.innerText)")
    def x(sid, times=1):
        n = len(deletes)
        menu(sid)
        pg.evaluate("n => { for (let i = 0; i < n; i++) document.querySelector('#ah-ses-ctx [data-ctx=delete]').click(); }", times)
        pg.wait_for_timeout(900)
        return deletes[n:]
    sent = x("B", 2); q = asks()
    check("7 a busy session asks once, even when clicked twice", len(q) == 1 and sent == [], (q, sent))
    check("7 the question names the GPU, price, job and buttons", q and all(m in q[0] for m in ("GPUBBB", "$2.00", "1 job", "parks the pod", "Keep it", "Delete session")), q)
    n = len(deletes)
    pg.click(".ah-ask .ah-ask-cancel"); pg.wait_for_timeout(900)
    check("7 Keep it: no confirmed delete, row stays", not deletes[n:] and pg.query_selector(row("B")) and not pg.query_selector(row("B") + ".leaving"), deletes[n:])
    BROKEN.add("B"); x("B"); pg.click(".ah-ask .ah-ask-ok"); pg.wait_for_timeout(1200)
    body = pg.inner_text("body")
    check("7 502 keeps the row and shows the message", pg.query_selector(row("B")) and not pg.query_selector(row("B") + ".leaving") and "could not be stopped" in body, deletes[-2:])
    BROKEN.clear(); n, m = len(deletes), len(posts)
    x("B"); pg.click(".ah-ask .ah-ask-ok"); pg.wait_for_timeout(1500)
    check("7 Yes sends confirm=1 and the row goes", deletes[n:] == [("B", False), ("B", True)] and not pg.query_selector(row("B")), deletes[n:])
    check("7 A's pod untouched", "A" in PODS and not [p for p, _, _ in posts[m:] if p in ("/api/pod/terminate", "/api/pod/park")], posts[m:])
    sent = x("C")
    q, n = asks(), len(deletes)
    pg.click(".ah-ask .ah-ask-ok"); pg.wait_for_timeout(1500)
    check("7 an idle used session asks once, then goes", sent == [] and len(q) == 1 and deletes[n:] == [("C", False)] and not pg.query_selector(row("C")), (sent, q, deletes[n:]))
    x("A"); pg.click(".ah-ask .ah-ask-ok"); pg.wait_for_timeout(2000)
    now = pg.evaluate("window.__ahGetActiveSessionId()")
    check("7 deleting the open session opens another one", now == active[0] != "A" and not pg.query_selector(row("A")), now)
    check("no page error in the whole run", not errs, errs[:5])
    br.close()
srv.shutdown()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
