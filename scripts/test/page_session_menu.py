"""The session list menu (three dots), renaming, pin / archive, delete questions and the start-up wait for New, against a mock server."""
import json, mimetypes, os, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import sync_playwright

FE = "f:/Stash/comfy-runpod-dashboard/frontend/"
SHOT = os.environ.get("SHOT_DIR", "")
_kill = threading.Timer(240, lambda: (print("HARD TIMEOUT", flush=True), os._exit(2))); _kill.daemon = True; _kill.start()
T0 = time.time()
XSS = "<script>window.__pwned=1</script>"
sessions, active = {}, ["A"]
calls = []          # (method, path, query, body)
FAIL = set()        # ("PATCH"|"AUTONAME", id)
PODS, JOBS = {}, []
LOOK = {}           # saved appearance (only for the pictures)

def mk(sid, title, age=0, **kw):
    s = {"id": sid, "title": title, "first_message": "", "named_by_ai": False, "created_at": T0 - age, "updated_at": T0 - age,
         "is_experiment": False, "pinned": False, "archived": False, "thumbs": [], "added_thumbs": [], "image_count": 0, "video_count": 0,
         "cost_usd": 0, "messages_count": 0, "outputs_count": 0, "empty": False, "owned_keys": [], "outputs": [], "history": [],
         "chat_html": "", "messages": [], "experiment_state": {}}
    s.update(kw); sessions[sid] = s

def reset():
    sessions.clear(); PODS.clear(); JOBS.clear(); FAIL.clear(); active[0] = "A"
    mk("A", "Alpha", 10, messages_count=2, first_message="first words of alpha")
    mk("B", "Beta", 20, messages_count=1, first_message="first words of beta")
    mk("C", "New session", 30, messages_count=1, first_message="a lighthouse")
    mk("D", "Delta", 40, messages_count=1, first_message="delta words")
    mk("E", "New session", 50, empty=True)
def chat(word):
    return ('<div class="msg msg-user"><span class="msg-user-text">ask %s</span></div>'
            '<div class="msg msg-ai"><p>answer %s</p>```app-plan\n{"secret": 1}\n``` [[DECLINED]]<button>Btn</button></div>') % (word, word)
reset()
CFG = ["cfg1"]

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
    def do_GET(self):
        u = urlsplit(self.path); p = u.path; sid = parse_qs(u.query).get("session_id", [""])[0]
        if p == "/": return self.send(open(FE + "index.html", "rb").read(), ctype="text/html; charset=utf-8")
        if p.startswith("/static/"):
            try: data = open(FE + p[8:], "rb").read()
            except Exception: return self.send({}, 404)
            return self.send(data, ctype=mimetypes.guess_type(p)[0] or "application/octet-stream")
        if p == "/api/ai/configs": return self.send({"configs": [{"id": "cfg1", "name": "Setup One", "thinking": {}}, {"id": "cfg2", "name": "Setup Two", "thinking": {}}], "active": CFG[0]})
        if p == "/api/appearance": return self.send({"settings": LOOK})
        if p == "/api/sessions":
            rows = sorted(sessions.values(), key=lambda s: -s["created_at"])
            return self.send({"ok": True, "sessions": rows, "groups": [{"label": "Tonight", "sessions": rows}], "active_id": active[0]})
        if p.startswith("/api/sessions/"): return self.send({"ok": True, "session": sessions.get(p.split("/")[3], {})})
        if p == "/api/pod/status": return self.send(PODS.get(sid or active[0], {"status": "offline", "comfy_ready": False, "pod_id": None, "cost_per_hr": 0, "estimated_cost": 0}))
        if p == "/api/pod/live": return self.send({"count": len(PODS), "pods": [dict(v, session_id=k) for k, v in PODS.items()]})
        if p == "/api/queue": return self.send({"ok": True, "jobs": [j for j in JOBS if not sid or j["session_id"] == sid]})
        return self.send({})
    def do_PATCH(self):
        sid = self.path.split("/")[3]; b = self.body(); calls.append(("PATCH", sid, "", b))
        if ("PATCH", sid) in FAIL: return self.send({"detail": "disk is full"}, 500)
        s = sessions[sid]; s.update(b)
        if b.get("pinned"): s["archived"] = False
        if b.get("archived"): s["pinned"] = False
        if b.get("pinned") or b.get("archived"): s["empty"] = False
        self.send({"ok": True, "session": s})
    def do_DELETE(self):
        u = urlsplit(self.path); sid = u.path.split("/")[3]; yes = "confirm=1" in u.query
        calls.append(("DELETE", sid, u.query, {}))
        pod = PODS.get(sid); n = sum(1 for j in JOBS if j["session_id"] == sid)
        if (pod or n) and not yes:
            return self.send({"detail": {"code": "session_busy", "pod": {"gpu": pod["gpu_label"], "cost_per_hr": pod["cost_per_hr"]} if pod else None, "jobs": n}}, 409)
        sessions.pop(sid); PODS.pop(sid, None); JOBS[:] = [j for j in JOBS if j["session_id"] != sid]
        left = [s for s in sorted(sessions.values(), key=lambda s: -s["created_at"]) if not s["archived"]]
        if active[0] == sid: active[0] = left[0]["id"]
        self.send({"ok": True, "active_id": active[0]})
    def do_POST(self):
        p = urlsplit(self.path).path; b = self.body(); calls.append(("POST", p, "", b))
        if p.startswith("/api/ai/configs/") and p.endswith("/activate"):
            CFG[0] = p.split("/")[4]; return self.send({"ok": True, "active": CFG[0]})
        if p.endswith("/duplicate"):
            sid = p.split("/")[3]; new = json.loads(json.dumps(sessions[sid])); nid = "Dup" + sid
            new.update(id=nid, title=new["title"] + " (copy)", created_at=time.time(), updated_at=time.time(), cost_usd=0, pinned=False, archived=False)
            sessions[nid] = new; return self.send({"ok": True, "session": new})
        if p.endswith("/clear-chat"):
            sid = p.split("/")[3]
            if ("CLEAR", sid) in FAIL: return self.send({"detail": "disk is full"}, 500)
            sessions[sid].update(messages=[], messages_count=0, history=[], transcript=[], chat_html="", first_message="")
            return self.send({"ok": True, "session": sessions[sid]})
        if p == "/api/sessions":
            meta = dict(sessions[b["like"]].get("chat_meta") or {}) if b.get("like") else None
            free = next((s for s in sessions.values() if s["empty"] and not s["archived"] and not s["pinned"]), None)
            if free:   # like the server: an unused session is handed out again
                active[0] = free["id"]
                if meta is not None: free["chat_meta"] = meta
                return self.send({"ok": True, "active_id": free["id"], "session": free, "reused": True})
            sid = "N%d" % len(calls); mk(sid, "New session", -len(calls), empty=True); active[0] = sid
            if meta is not None: sessions[sid]["chat_meta"] = meta
            return self.send({"ok": True, "active_id": sid, "session": sessions[sid], "reused": False})
        if p.endswith("/activate"):
            sid = p.split("/")[3]; active[0] = sid; return self.send({"ok": True, "active_id": sid, "session": sessions[sid]})
        if p.endswith("/autoname"):
            sid = p.split("/")[3]; s = sessions[sid]
            if ("AUTONAME", sid) in FAIL: return self.send({"detail": "the naming service is down"}, 500)
            time.sleep(0.6)
            if s["named_by_ai"] or s["title"] in ("New session", "New experiment", ""): s["title"], s["named_by_ai"] = "Named " + sid, True
            return self.send({"ok": True, "title": s["title"], "source": "ai", "session": s})
        return self.send({})

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
srv.handle_error = lambda *a: None   # the page drops connections on reload
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % srv.server_address[1]

fails = []
def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + ascii(extra)[:300]), flush=True)
    if not cond: fails.append(name)

with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 1500, "height": 900})
    errs, ws = [], []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route_web_socket("**/api/ws/**", lambda w: ws.append(w))
    def load(open_row="A"):
        pg.goto(url, wait_until="domcontentloaded", timeout=20000)
        pg.wait_for_function("!!window.__chatState && !!window.__ahGetActiveSessionId && !!window.__ahGetActiveSessionId() && !!window.crdPollNow", timeout=15000)
        pg.wait_for_timeout(2000)   # a launch always opens an unused session first
        if open_row:
            pg.click("#ah-ses-list .ah-ses-row[data-ses-id='%s']" % open_row, timeout=5000)
            pg.wait_for_function("s => window.__ahGetActiveSessionId() === s", arg=open_row, timeout=5000)
            pg.wait_for_timeout(700)
    load()
    wait = pg.wait_for_timeout
    row = lambda s: "#ah-ses-list .ah-ses-row[data-ses-id='%s']" % s
    dots = lambda s: "#ah-ses-list [data-ses-more='%s']" % s
    keys = lambda: pg.evaluate("document.getElementById('ah-ses-ctx').hidden ? [] : [...document.querySelectorAll('#ah-ses-ctx [data-ctx]')].map(b => b.dataset.ctx)")
    def menu(s):
        pg.keyboard.press("Escape"); pg.hover(row(s)); pg.click(dots(s)); wait(120); return keys()
    def pick(s, k, ms=900):
        menu(s); pg.click("#ah-ses-ctx [data-ctx='%s']" % k); wait(ms)
    act = lambda: pg.evaluate("window.__ahGetActiveSessionId()")
    focused = lambda: pg.evaluate("(() => { const a = document.activeElement; return a ? (a.dataset.ctx || a.dataset.sesMore || a.className) : '' })()")
    layout = lambda: pg.evaluate("[...document.querySelector('#ah-ses-list').children].map(e => e.classList.contains('ah-ses-wrap') ? e.querySelector('[data-ses-id]').dataset.sesId : e.textContent.trim())")
    asks = lambda: pg.evaluate("[...document.querySelectorAll('.ah-ask:not(.ah-fade-out)')].map(e => e.innerText)")
    names = lambda s: pg.inner_text(row(s) + " .ah-ses-name")
    sent = lambda m, n: [c for c in calls[n:] if c[0] == m]
    redraw = lambda: pg.evaluate("window.dispatchEvent(new CustomEvent('ah-agent-busy-changed'))")
    opacity = lambda s: float(pg.evaluate("s => getComputedStyle(document.querySelector(s)).opacity", dots(s)))

    # ---- the dots and the menu ----
    check("no x buttons, dots on every listed row", pg.evaluate("document.querySelectorAll('[data-ses-del]').length") == 0 and all(pg.query_selector(dots(s)) for s in "ABCD"))
    check("empty session still hidden", not pg.query_selector(row("E")))
    pg.mouse.move(900, 500); wait(300)
    check("dots shown on the open row, hidden on others", opacity("A") > .5 and opacity("B") == 0, (opacity("A"), opacity("B")))
    w = lambda: pg.evaluate("s => document.querySelector(s).getBoundingClientRect().width", row("B") + " .ah-ses-name")
    w0 = w(); pg.hover(row("B")); wait(300)
    check("hover shows dots without moving the name", opacity("B") > .5 and w() == w0, (opacity("B"), w0, w()))
    check("dots are not inside the row button", pg.evaluate("!document.querySelector('#ah-ses-list button button, #ah-ses-list button [role=button]')"))
    pg.mouse.move(900, 500); pg.focus(row("B")); pg.keyboard.press("Tab"); wait(300)
    check("Tab from a row reaches its dots", focused() == "B" and opacity("B") > .5, focused())
    pg.keyboard.press("Enter"); wait(200)
    got = keys()
    base = ["rename", "suggest", "pin", "archive", "duplicate", "same-setup", "copy-text", "save-file", "details", "clear-chat", "delete"]
    check("Enter opens the menu, idle entries", got == base, got)
    check("opening did not switch session", act() == "A")
    check("first entry focused", focused() == "rename", focused())
    pg.keyboard.press("ArrowDown"); a = focused(); pg.keyboard.press("ArrowUp"); b = focused(); pg.keyboard.press("ArrowUp"); c = focused()
    check("arrow keys move and wrap", (a, b, c) == ("suggest", "rename", "delete"), (a, b, c))
    check("three groups have two separators", pg.evaluate("document.querySelectorAll('#ah-ses-ctx [role=separator]').length") == 2)
    pg.keyboard.press("Escape")
    check("Escape closes and returns focus to the dots", keys() == [] and focused() == "B", focused())
    menu("B"); pg.mouse.click(900, 500)
    check("outside click closes", keys() == [])
    menu("B"); pg.evaluate("document.getElementById('ah-ses-list').dispatchEvent(new Event('scroll'))")
    check("list scroll closes", keys() == [])
    menu("B"); pg.click(dots("B"))
    check("dots toggle the menu off", keys() == [])
    pg.click(row("B"), button="right"); wait(150)
    check("right-click shows the same menu", keys() == base, keys())
    pg.keyboard.press("Escape")
    box = pg.query_selector(row("B")).bounding_box()
    pg.evaluate("s => { const e = document.querySelector(s); const r = e.getBoundingClientRect(); e.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'touch', clientX: r.x + 20, clientY: r.y + 10})) }", row("B"))
    wait(800)
    check("long press shows the same menu", keys() == base, keys())
    pg.evaluate("s => { const e = document.querySelector(s); e.dispatchEvent(new PointerEvent('pointerup', {bubbles: true, pointerType: 'touch'})); e.click() }", row("B"))
    wait(300)
    check("the click after a long press does not switch", act() == "A")
    pg.keyboard.press("Escape")
    pg.set_viewport_size({"width": 1500, "height": 300}); wait(300)
    pg.click(row("A"), button="right", position={"x": 30, "y": 30}); wait(150)
    check("menu stays inside a low window", pg.evaluate("(() => { const r = document.getElementById('ah-ses-ctx').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth })()"))
    pg.keyboard.press("Escape"); pg.set_viewport_size({"width": 1500, "height": 900}); wait(400)

    # ---- rename in the row ----
    inp = "#ah-ses-list .ah-ses-rename-input"
    pick("B", "rename", 200)
    check("rename edits in the row without opening it", pg.query_selector(inp) and act() == "A" and pg.input_value(inp) == "Beta")
    pg.fill(inp, "Half typed"); sessions["D"]["title"] = "Delta two"
    redraw(); wait(100); redraw(); wait(100)
    check("a list refresh keeps the edit", pg.query_selector(inp) and pg.input_value(inp) == "Half typed" and focused() == "ah-ses-rename-input", focused())
    n = len(calls); pg.keyboard.press("Enter"); wait(900)
    p = sent("PATCH", n)
    check("Enter saves", [(c[1], c[3]) for c in p] == [("B", {"title": "Half typed", "named_by_ai": False})] and names("B") == "Half typed", p)
    check("the held-back refresh is drawn afterwards", names("D") == "Delta two")
    pick("B", "rename", 200); pg.fill(inp, "nope"); n = len(calls); pg.keyboard.press("Escape"); wait(500)
    check("Escape cancels", not sent("PATCH", n) and names("B") == "Half typed" and focused() == "B")
    pick("B", "rename", 200); pg.fill(inp, "By blur"); n = len(calls); pg.mouse.click(900, 500); wait(900)
    check("blur saves", [c[3]["title"] for c in sent("PATCH", n)] == ["By blur"] and names("B") == "By blur")
    pick("B", "rename", 200); pg.fill(inp, "Then click"); pg.click(row("D")); wait(1500)
    check("clicking another row saves and opens it at once", names("B") == "Then click" and act() == "D", (names("B"), act()))
    pick("D", "rename", 200); pg.fill(inp, "Open title"); pg.keyboard.press("Enter"); wait(900)
    check("renaming the open session updates the header", pg.inner_text("#ah-session-title") == "Open title", pg.inner_text("#ah-session-title"))
    FAIL.add(("PATCH", "B")); pick("B", "rename", 200); pg.fill(inp, "Refused"); pg.keyboard.press("Enter"); wait(900)
    check("a refused rename restores the title and says why", names("B") == "Then click" and "Could not rename the session: disk is full" in pg.inner_text("body"), names("B"))
    FAIL.clear()
    pick("B", "rename", 200); pg.fill(inp, XSS); pg.keyboard.press("Enter"); wait(900); redraw(); redraw()
    check("a script tag in a title is only text", names("B") == XSS and not pg.evaluate("!!window.__pwned") and pg.evaluate("document.querySelectorAll('#ah-ses-list script').length") == 0, names("B"))

    # ---- suggest a new name ----
    n = len(calls); pick("C", "suggest", 150)
    check("progress is shown while naming", "Suggesting a name" in names("C"), names("C"))
    wait(1500)
    check("a default name is replaced", names("C") == "Named C" and [c[3] for c in sent("POST", n) if c[1].endswith("/autoname")] == [{"prompt": "a lighthouse"}] and not sent("PATCH", n), (names("C"), sent("PATCH", n)))
    n = len(calls); pick("B", "suggest", 2000)
    check("a typed name is handed back first, then replaced", names("B") == "Named B" and [c[3] for c in sent("PATCH", n)] == [{"named_by_ai": True}], (names("B"), sent("PATCH", n)))
    FAIL.add(("AUTONAME", "A")); n = len(calls); pick("A", "suggest", 1200)
    check("a failed suggestion restores and explains", names("A") == "Alpha" and sessions["A"]["named_by_ai"] is False and "Could not suggest a new name: the naming service is down" in pg.inner_text("body"), (names("A"), sent("PATCH", n)))
    FAIL.clear()

    # ---- pin and archive ----
    pick("C", "pin")
    got = layout()
    check("pinned group sits on top", got[:3] == ["Pinned", "C", "Tonight"] and got.count("C") == 1, got)
    check("pinned row offers Unpin", menu("C")[2] == "unpin", keys()); pg.keyboard.press("Escape")
    pick("C", "unpin"); check("unpin puts it back", "Pinned" not in layout(), layout())
    FAIL.add(("PATCH", "C")); pick("C", "pin"); FAIL.clear()
    check("a refused pin is put back", "Pinned" not in layout() and "Could not pin the session" in pg.inner_text("body"), layout())
    slim = lambda: pg.evaluate("[...document.querySelectorAll('#ah-ses-slim-dots [data-ses-id]')].map(e => e.dataset.sesId)")
    pick("B", "archive")
    got = layout()
    check("archived leaves the list, line at the bottom, closed", got[-1].startswith("Archived (1)") and "B" not in got and "B" not in slim(), (got, slim()))
    check("archiving another session does not switch", act() == "D")
    pg.click("[data-ses-arch]"); wait(200)
    check("the line opens the archive", layout()[-1] == "B" and menu("B")[2:4] == ["pin", "unarchive"], (layout(), keys()))
    pg.keyboard.press("Escape"); redraw(); redraw()
    check("stays open over refreshes", layout()[-1] == "B")
    pg.click("[data-ses-arch]"); wait(200); check("and closes again", "B" not in layout())
    pg.evaluate("() => { const i = document.getElementById('ah-ses-search-input'); i.value = 'named b'; i.dispatchEvent(new Event('input', {bubbles: true})) }"); wait(300)
    check("search finds archived ones", "B" in layout(), layout())
    pg.evaluate("() => { const i = document.getElementById('ah-ses-search-input'); i.value = ''; i.dispatchEvent(new Event('input', {bubbles: true})) }"); wait(300)
    # an archived session that is still working stays in the normal list
    JOBS.append({"job_id": "jB", "session_id": "B", "status": "generating", "params": {"prompt": "x"}, "source": "user", "models": [], "created_at": time.time(), "prompt_id": "pB", "run_id": "rB", "finished_at": 0})
    ws[-1].send(json.dumps({"type": "queue_updated", "data": {"jobs": JOBS}})); pg.evaluate("window.crdPollNow()"); wait(900)
    got = layout()
    check("archived with a job stays listed", "B" in got and got.index("B") < len(got) and not any(x.startswith("Archived") for x in got) and "B" in slim(), got)
    check("its running entries are there", "cancel-jobs" in menu("B"), keys()); pg.keyboard.press("Escape")
    JOBS.clear(); ws[-1].send(json.dumps({"type": "queue_updated", "data": {"jobs": []}})); pg.evaluate("window.crdPollNow()"); wait(900)
    check("and is filed when the job ends", "B" not in layout() and layout()[-1].startswith("Archived (1)"), layout())
    n = len(calls); pick("D", "archive", 1800)
    check("archiving the open session opens another visible one", act() == "A" and "D" not in layout(), (act(), layout()))
    active[0] = "D"; load(None)
    check("a relaunch never opens an archived session", act() == active[0] and not sessions[act()]["archived"] and "D" not in layout(), (act(), active, layout()))
    load()

    # ---- delete ----
    pick("C", "delete")
    q = asks()
    check("an idle used session asks, nothing sent yet", len(q) == 1 and not [c for c in calls if c[0] == "DELETE"] and "Pictures and videos stay on disk" in q[0], q)
    pg.click(".ah-ask .ah-ask-cancel"); wait(500)
    check("Keep it keeps it", pg.query_selector(row("C")) and not [c for c in calls if c[0] == "DELETE"])
    pg.evaluate("() => { const c = window.__chatState; window.__busy = c.isSessionBusy; c.isSessionBusy = id => id === 'C' }")
    pick("C", "delete"); q = asks()
    check("a running reply is mentioned", len(q) == 1 and "A reply is still being written" in q[0] and "stops the reply" in q[0], q)
    n = len(calls); pg.click(".ah-ask .ah-ask-ok"); wait(1200)
    check("Yes deletes it", [(c[1], c[2]) for c in sent("DELETE", n)] == [("C", "")] and not pg.query_selector(row("C")), sent("DELETE", n))
    pg.evaluate("window.__chatState.isSessionBusy = window.__busy")
    mk("X", XSS, 5, messages_count=1); mk("F", "New session", 60, empty=True); load()
    pick("X", "delete"); q = asks()
    check("a script tag stays text in the question", q and XSS in q[0] and not pg.evaluate("!!window.__pwned"), q)
    pg.click(".ah-ask .ah-ask-cancel"); wait(400)
    pg.click(row("A")); wait(900)
    n = len(calls); pick("X", "delete"); PODS["X"] = {"pod_id": "podX", "status": "running", "comfy_ready": True, "gpu_label": "GPUXXX", "cost_per_hr": 2.0, "estimated_cost": 1}
    pg.click(".ah-ask .ah-ask-ok"); wait(900); q = asks()
    check("a pod the page did not know of is asked about", q and "GPUXXX" in q[0] and "$2.00" in q[0] and [c[2] for c in sent("DELETE", n)] == [""], (q, sent("DELETE", n)))
    pg.click(".ah-ask .ah-ask-ok"); wait(1200)
    check("then confirmed", [c[2] for c in sent("DELETE", n)] == ["", "confirm=1"] and not pg.query_selector(row("X")), sent("DELETE", n))
    # an empty session goes at once
    pg.evaluate("window.__busy = window.__chatState.isSessionBusy; window.__chatState.isSessionBusy = id => id === 'F'"); redraw()
    pg.evaluate("window.__chatState.isSessionBusy = window.__busy")
    n = len(calls)
    if not pg.query_selector(row("F")): redraw()
    wait(300)
    pick("F", "delete", 1200)
    check("an empty session goes at once", not asks() and [(c[1], c[2]) for c in sent("DELETE", n)] == [("F", "")], (asks(), sent("DELETE", n), layout()))

    # ---- archiving the last visible session makes a new one ----
    reset(); [sessions.pop(s) for s in "BCDE"]; load()
    n = len(calls); pick("A", "archive", 2000)
    made = [c for c in sent("POST", n) if c[1] == "/api/sessions"]
    check("archiving the last one asks for a new session", len(made) == 1 and act() != "A" and not sessions[act()]["archived"] and layout()[-1].startswith("Archived (1)"), (made, act(), layout()))

    # ---- New before the chat is ready ----
    pg.evaluate("window.__cs = window.__chatState; window.__chatState = undefined")
    n = len(calls); pg.click("#ah-ses-new-btn"); pg.click("#ah-ses-new-btn"); wait(900)
    check("New waits for the chat", not [c for c in sent("POST", n) if c[1] == "/api/sessions"])
    pg.evaluate("window.__chatState = window.__cs; window.dispatchEvent(new CustomEvent('ah-chat-state-ready'))"); wait(1500)
    made = [c for c in sent("POST", n) if c[1] == "/api/sessions"]
    check("then makes exactly one session", len(made) == 1 and act() == active[0], (len(made), act(), active))

    # ---- duplicate, same AI setup, pictures, copy, save, details, clear ----
    def fresh():
        reset(); CFG[0] = "cfg1"; calls.clear()
        for s, w in (("A", "alpha"), ("B", "beta"), ("D", "delta")):
            sessions[s].update(chat_html=chat(w), history=[{"role": "user", "content": "ask " + w}], owned_keys=["job:j" + s],
                               chat_meta={"ai_config_id": "cfg2" if s == "B" else "cfg1"})
        sessions["D"].update(title='Del<ta>: "x"/?', image_count=3, video_count=1, cost_usd=1.5, thumbs=["/t/1.png"], added_thumbs=["/t/2.png"])
        load()
    pg.route("**/static/ah/ah_create.js*", lambda r: r.fulfill(content_type="application/javascript", body=open(FE + "ah/ah_create.js", encoding="utf-8").read().replace("function rebuildOwnerMap() {", "window.__owner = () => S.owner; function rebuildOwnerMap() {", 1)))
    box = lambda: pg.inner_text("#assistant-messages")
    old_saves = lambda s, word, n: [c for c in calls[n:] if c[0] == "PATCH" and c[1] == s and word in json.dumps(c[3])]
    fresh()
    check("no pictures entry without pictures, one with", "pictures" not in menu("B") and "pictures" in menu("D"), keys())
    n = len(calls); pick("A", "duplicate", 1500)
    got = [c[1] for c in sent("POST", n)]
    check("duplicate lists the copy, does not open it, says so", "/api/sessions/A/duplicate" in got and pg.query_selector(row("DupA")) and act() == "A" and "was added to the list" in pg.inner_text("body"), (got, act()))
    check("the open session keeps its results after a duplicate", pg.evaluate("window.__owner()['job:jA']") == "A", pg.evaluate("window.__owner()['job:jA']"))
    pg.click(row("DupA")); wait(1200)
    check("opening the copy gives the copy the shared results", pg.evaluate("window.__owner()['job:jA']") == "DupA", pg.evaluate("window.__owner()['job:jA']"))

    fresh()
    n = len(calls); pick("B", "same-setup", 2500)
    made = [c[3] for c in sent("POST", n) if c[1] == "/api/sessions"]
    check("same AI setup sends like", len(made) == 1 and made[0].get("like") == "B", made)
    check("and shows that configuration (reused spare)", act() == "E" and pg.inner_text("#ai-cfg-pill-name") == "Setup Two" and CFG[0] == "cfg2", (act(), pg.inner_text("#ai-cfg-pill-name"), CFG))
    pick("A", "same-setup", 2500)
    check("reused session already open also takes the configuration", pg.inner_text("#ai-cfg-pill-name") == "Setup One", (act(), pg.inner_text("#ai-cfg-pill-name")))

    fresh()
    pg.evaluate("() => { window.__shown = null; window.crdGalleryShowSession = (o) => { window.__shown = o } }")
    pick("D", "pictures")
    got = pg.evaluate("window.__shown")
    check("pictures go to the Gallery filtered", got == {"id": "D", "title": 'Del<ta>: "x"/?', "keys": ["job:jD"], "thumbs": ["/t/1.png", "/t/2.png"]}, got)
    pg.evaluate("() => { window.copyToClipboard = async (t) => { window.__clip = t; return true } }")
    clean = lambda t, w: t and "ask " + w in t and "answer " + w in t and not any(x in t for x in ("secret", "app-plan", "DECLINED", "Btn", "```"))
    pick("A", "copy-text")
    got = pg.evaluate("window.__clip")
    check("copy of the open chat: who said what, no hidden blocks", clean(got, "alpha") and got.startswith("You: ask alpha") and "Assistant: answer alpha" in got, got)
    n = len(calls); pick("D", "copy-text")
    got = pg.evaluate("window.__clip")
    check("copy of a saved chat", clean(got, "delta") and act() == "A", got)
    pg.evaluate("() => { window.__pw = window.pywebview; window.pywebview = { api: { files: { save_text: async (n, t) => { window.__name = n; window.__file = t; return { ok: true, path: 'C:\\\\x\\\\' + n }; } } } } }")
    pick("D", "save-file", 1200)
    name, got = pg.evaluate("[window.__name, window.__file]")
    pg.evaluate("() => { window.pywebview = window.__pw }")
    check("save to a file: safe name, Markdown, no hidden blocks", name == "Del ta x.md" and clean(got, "delta") and "**You:**" in got and "**Assistant:**" in got, (name, got))

    pick("D", "details", 500); q = asks()
    check("details of a session", q and all(x in q[0] for x in ("Created: ", "Last used: ", "Messages: 1", "Pictures: 2", "Videos: 1", "Cost: $1.50", "Close")) and "Cancel" not in q[0], q)
    if SHOT: pg.screenshot(path=os.path.join(SHOT, "details_raw.png"))
    pg.click(".ah-ask .ah-ask-ok"); wait(500)
    pick("B", "details", 500); q = asks()
    check("an unknown cost says Unknown", q and "Cost: Unknown" in q[0], q)
    pg.keyboard.press("Escape"); wait(500)

    # clear the open chat
    n = len(calls); pick("A", "clear-chat", 500); q = asks()
    check("clear asks first and keeps pictures", q and "Pictures and videos are kept" in q[0] and not [c for c in sent("POST", n) if "clear" in c[1]], q)
    pg.click(".ah-ask .ah-ask-cancel"); wait(400)
    check("cancel leaves the chat", "answer alpha" in box())
    pick("A", "clear-chat", 500); n = len(calls); pg.click(".ah-ask .ah-ask-ok"); wait(3000)
    got = [(c[1], c[3]) for c in sent("POST", n) if "clear" in c[1]]
    check("open chat cleared on server, screen and AI notes", got[0][0] == "/api/sessions/A/clear-chat" and any(c[0] == "/api/assistant/clear-context" and c[1] == {"session_id": "A"} for c in got) and "answer alpha" not in box(), (got, box()))
    pg.click(row("B")); wait(1000); pg.click(row("A")); wait(1000)
    check("old chat is not written back after Clear", not old_saves("A", "alpha", n) and "answer alpha" not in box(), old_saves("A", "alpha", n))
    check("the cleared chat offers no Clear or Copy", not {"clear-chat", "copy-text", "save-file"} & set(menu("A")), keys())
    pg.keyboard.press("Escape")

    # clear a chat that is live in the background
    fresh()
    pg.click(row("B")); wait(900); pg.click(row("A")); wait(900)
    pg.evaluate("() => { const c = window.__chatState; c.markUnsaved(c.getHidden('B').box) }")
    FAIL.add(("CLEAR", "B")); pick("B", "clear-chat", 500); pg.click(".ah-ask .ah-ask-ok"); wait(1500); FAIL.clear()
    check("a failed clear leaves the chat", "Could not clear the chat: disk is full" in pg.inner_text("body") and "answer beta" in (pg.evaluate("window.__chatState.getHidden('B').html") or ""))
    pick("B", "clear-chat", 500); n = len(calls); pg.click(".ah-ask .ah-ask-ok"); wait(2500)
    check("a background chat is cleared, the open one is left alone", act() == "A" and "answer alpha" in box() and "/api/sessions/B/clear-chat" in [c[1] for c in sent("POST", n)] and sessions["A"]["chat_html"] != "" and sessions["A"]["history"], (act(), box()))
    pg.click(row("B")); wait(1000)
    check("background chat stays cleared", "answer beta" not in box() and not old_saves("B", "beta", n) and sessions["B"]["chat_html"].find("answer beta") < 0, (box(), old_saves("B", "beta", n)))

    # a running reply is stopped before the chat is cleared
    fresh()
    pg.evaluate("() => { const c = window.__chatState; window.__busy = c.isSessionBusy; window.__stop = c.stopReply; window.__on = true; c.isSessionBusy = id => id === 'B' && window.__on; c.stopReply = id => { window.__on = false; window.__stopped = id; return true } }")
    pick("B", "clear-chat", 500); q = asks(); n = len(calls); pg.click(".ah-ask .ah-ask-ok"); wait(1500)
    check("the reply is mentioned and stopped first", q and "is stopped first" in q[0] and pg.evaluate("window.__stopped") == "B" and "/api/sessions/B/clear-chat" in [c[1] for c in sent("POST", n)], q)
    pg.evaluate("window.__chatState.isSessionBusy = window.__busy; window.__chatState.stopReply = window.__stop")

    # ---- picture ----
    if SHOT:
        reset(); mk("P", "Harbour at dusk", 1, pinned=True, messages_count=3); mk("Q", "Old sketches", 100, archived=True, messages_count=2)
        sessions.pop("E"); sessions["B"].update(image_count=2, chat_html='<div class="msg msg-user">hello</div><div class="msg msg-ai">hi</div>'); PODS["B"] = {"pod_id": "podB", "status": "running", "comfy_ready": True, "gpu_label": "GPU x", "cost_per_hr": .4, "estimated_cost": .1}
        shots = []
        for light in (False, True):
            if light: LOOK["app"] = {"bg": {"kind": "preset", "preset": 3, "file": ""}}
            load("B")
            pg.evaluate("window.crdPollNow()"); wait(900)
            pg.click("[data-ses-arch]"); wait(300); menu("B"); wait(400)
            r = pg.query_selector("#ah-sessions-panel").bounding_box(); m = pg.query_selector("#ah-ses-ctx").bounding_box()
            f = os.path.join(SHOT, "menu_%s.png" % ("light" if light else "dark"))
            pg.screenshot(path=f, clip={"x": r["x"], "y": r["y"], "width": max(r["width"], m["x"] + m["width"] - r["x"]) + 12, "height": min(r["height"], 860)})
            shots.append(f)
        import base64
        pg.set_content("<body style='margin:0;display:flex;gap:16px;background:#777'>" + "".join("<img src='data:image/png;base64,%s'>" % base64.b64encode(open(f, "rb").read()).decode() for f in shots) + "</body>")
        wait(500)
        s = pg.evaluate("[document.body.scrollWidth, Math.max(...[...document.images].map(i => i.height))]")
        pg.set_viewport_size({"width": s[0], "height": s[1]})
        pg.screenshot(path=os.path.join(SHOT, "session_menu.png"))
    check("no page error", not errs, errs[:5])
    br.close()
print("FAILS:", fails, flush=True)
os._exit(1 if fails else 0)
