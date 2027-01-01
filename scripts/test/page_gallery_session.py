"""The Gallery showing one session's files (window.crdGalleryShowSession), against a mock server. Optional argument: a png path for a shot of the chip."""
import json, mimetypes, struct, sys, threading, time, zlib
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs, quote, unquote
from playwright.sync_api import sync_playwright

FE = "f:/Stash/comfy-runpod-dashboard/frontend/"
D1, D2 = "2026-12-30", "2026-12-31"
ODD = "c img#1+&.png"
FILES = [(D1, "a.png"), (D1, "b.png"), (D1, "b2.png"), (D2, ODD), (D2, "v.mp4"), (D2, "dup.png"), (D1, "added sp.png"),
         (D1, "dup.png"), (D1, "other.png"), (D2, "other2.png"), (D2, "v2.mp4")]
MINE = sorted("%s|%s" % f for f in FILES[:7])
ALL = sorted("%s|%s" % f for f in FILES)
TITLE = '<script>window.__xss=1</script> "Beach" & co'

def thumb(d, n):
    return "/api/outputs/thumb?date=%s&name=%s" % (quote(d, safe=""), quote(n, safe=""))

def rec(k, d, n):
    return {"k": k, "name": n, "date": d, "status": "done"}

KEYS = ["job:j1", "job:j2", "img:" + ODD, "job:j3", "job:j4", "pod:1"]
S1 = {"id": "s1", "title": TITLE, "thumbs": [thumb(D2, ODD)],
      "added_thumbs": ["/outputs/%s/%s?v=12" % (D1, quote("added sp.png"))],
      "outputs": [rec("job:j1", D1, "a.png"), rec("job:j2", D1, "b.png"), rec("img:" + ODD, "", ODD), rec("job:j3", D2, "v.mp4"),
                  rec("job:j4", D2, "dup.png"), {"k": "pod:1", "kind": "pod"}]}
S2 = {"id": "s2", "title": "Nothing yet", "thumbs": [], "added_thumbs": [], "outputs": []}
QUEUE = [{"job_id": "j2", "session_id": "s1", "status": "done", "output_files": ["F:\\x\\outputs\\%s\\b.png" % D1, "F:\\x\\outputs\\%s\\b2.png" % D1]},
         {"job_id": "jx", "session_id": "s1", "status": "done", "output_files": ["/x/outputs/%s/other.png" % D1]}]
main = {"id": "m", "title": "Main", "outputs": [], "history": [], "chat_html": "", "messages": [], "experiment_state": {}, "messages_count": 0}
slow = [1.5]

def png(rgb, w=240, h=240):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    part = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")

def colour(name):
    v = zlib.crc32(name.encode())
    return (v & 255, (v >> 8) & 255, (v >> 16) & 255)

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def send(self, obj, code=200, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlsplit(self.path); p = u.path; q = parse_qs(u.query)
        if p == "/": return self.send(open(FE + "index.html", "rb").read(), ctype="text/html; charset=utf-8")
        if p.startswith("/static/"):
            try: data = open(FE + p[8:], "rb").read()
            except Exception: return self.send({}, 404)
            return self.send(data, ctype=mimetypes.guess_type(p)[0] or "application/octet-stream")
        if p == "/api/outputs":
            time.sleep(slow[0])
            return self.send([{"name": n, "date": d, "url": "/outputs/%s/%s" % (d, quote(n)), "thumb": thumb(d, n), "mtime": 1} for d, n in FILES])
        if p == "/api/outputs/thumb": return self.send(png(colour(q.get("name", [""])[0])), ctype="image/png")
        if p.startswith("/outputs/"): return self.send(png(colour(unquote(p))), ctype="image/png")
        if p == "/api/gallery/favorites": return self.send({"favorites": ["a.png", "other.png"]})
        if p == "/api/sessions": return self.send({"sessions": [main], "groups": [], "active_id": "m"})
        if p == "/api/sessions/s1": return self.send({"session": S1})
        if p == "/api/sessions/s2": return self.send({"session": S2})
        if p == "/api/sessions/m": return self.send({"session": main})
        if p == "/api/queue": return self.send({"ok": True, "jobs": QUEUE if q.get("session_id") == ["s1"] else []})
        return self.send({})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n: self.rfile.read(n)
        if self.path.startswith("/api/sessions"): return self.send({"session": main, "reused": True})
        return self.send({"ok": True})
    do_PATCH = do_POST

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()

fails = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else "  -> " + str(detail)[:400]), flush=True)
    if not cond: fails.append(name)

with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 1500, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route_web_socket("**/api/ws/**", lambda w: None)
    pg.goto("http://127.0.0.1:%d/" % srv.server_address[1], wait_until="domcontentloaded", timeout=20000)
    pg.wait_for_function("!!window.crdGalleryShowSession && !!window.AH && !!window.AH.openPage && window.AH.isOn()", timeout=15000)
    tiles = lambda: sorted(pg.evaluate("[...document.querySelectorAll('#ah-gal-body .ah-tile')].map(t => t.dataset.k)"))
    chip = lambda: pg.evaluate("(() => { const b = document.getElementById('ah-gal-sesbar'); return b && !b.hidden && b.offsetHeight ? document.getElementById('ah-gal-ses-name').textContent : null; })()")
    body = lambda: pg.evaluate("document.getElementById('ah-gal-body').innerText")
    def show(s, keys):
        pg.evaluate("o => window.crdGalleryShowSession(o)", {"id": s["id"], "title": s["title"], "keys": keys, "thumbs": s["thumbs"] + s["added_thumbs"]})
    def nav(v, ms=900):
        pg.evaluate("v => window.AH.goView(v)", v); pg.wait_for_timeout(ms)

    # called before the Gallery was ever opened, with a slow file list
    show(S1, KEYS); pg.wait_for_timeout(400)
    check("before load: shows loading, not an empty message", "Loading" in body() and not tiles(), (body()[:200], tiles()))
    pg.wait_for_timeout(3000); slow[0] = 0
    check("only this session's files (jobs, multi-file job, odd name, video, dated duplicate, added)", tiles() == MINE, tiles())
    check("chip shows the title as plain text", chip() == "Session: " + TITLE and not pg.evaluate("!!window.__xss") and pg.evaluate("!document.querySelector('#ah-gal-sesbar script')"), chip())
    if len(sys.argv) > 1:
        pg.mouse.move(5, 890); pg.wait_for_timeout(600)
        pg.screenshot(path=sys.argv[1], clip={"x": 0, "y": 0, "width": 1500, "height": 460})

    # drawn twice (group-by change redraws)
    pg.select_option("#ah-gal-groupby", index=1); pg.wait_for_timeout(300)
    pg.select_option("#ah-gal-groupby", index=0); pg.wait_for_timeout(300)
    check("redrawn twice: same files and chip", tiles() == MINE and chip() is not None, tiles())
    show(S1, KEYS); pg.wait_for_timeout(1200)
    check("called again while open: same files", tiles() == MINE, tiles())

    # other filters combine
    pg.click("[data-ah-tab='favorites']"); pg.wait_for_timeout(400)
    check("Favorites tab combines with the session", tiles() == [D1 + "|a.png"] and chip() is not None, tiles())
    pg.click("[data-ah-tab='all']"); pg.fill("#ah-gal-search-input", "dup"); pg.wait_for_timeout(500)
    check("search combines with the session", tiles() == [D2 + "|dup.png"], tiles())
    pg.fill("#ah-gal-search-input", "zzzz"); pg.wait_for_timeout(500)
    check("no match in the session: says so", "Nothing from this session matches" in body() and not tiles(), body()[:200])
    pg.fill("#ah-gal-search-input", ""); pg.wait_for_timeout(500)

    pg.click("#ah-gal-ses-x"); pg.wait_for_timeout(500)
    check("x removes the filter", tiles() == ALL and chip() is None, (tiles(), chip()))

    show(S1, KEYS); pg.wait_for_timeout(1500)
    nav("create"); nav("gallery", 1500)
    check("opened normally: no filter", tiles() == ALL and chip() is None, (tiles(), chip()))

    nav("create")
    show(S2, []); pg.wait_for_timeout(1800)
    check("session with nothing: plain empty message, chip kept", "no pictures or videos" in body() and not tiles() and chip() == "Session: Nothing yet", (body()[:200], chip()))
    pg.click("#ah-gal-ses-x"); pg.wait_for_timeout(500)
    check("x on the empty one shows everything", tiles() == ALL, tiles())
    check("no page error", not errs, errs[:5])
    br.close()
srv.shutdown()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
