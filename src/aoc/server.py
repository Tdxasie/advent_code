"""Tiny local web server for the puzzle page and the replays.

    python -m aoc.server <repo> <port>

`aoc` starts it in the background when needed (see ensure_server in cli.py).
It only listens on 127.0.0.1 and only serves:
    /puzzle            -> .aoc/puzzle.html
    /viz/<year>/       -> viz/<year>/index.html
Every page gets a small script that reloads it when its file changes, so a
tab left open follows `aoc new`, `aoc p2` and `aoc run` by itself. The same
script tells the server which pages are open in a browser, so `aoc viz
--browser` can find a tab that's already there instead of opening another.
"""
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8737

LIVE_RELOAD = rb"""<script>(() => {
  // one id per tab (sessionStorage survives reloads), and is this a real browser or VS Code's?
  const tab = sessionStorage.aocTab || (sessionStorage.aocTab = Math.random().toString(36).slice(2));
  const ext = /Electron|Code\//.test(navigator.userAgent) ? 0 : 1;
  const q = 'page=' + encodeURIComponent(location.pathname) + '&tab=' + tab + '&ext=' + ext;
  let last = null, poke = null;
  const flash = () => {  // `aoc viz --browser` found this tab: say so in its title
    const title = document.title; let n = 0;
    try { window.focus(); } catch (e) {}
    const id = setInterval(() => { document.title = n % 2 ? title : '\u2605 here \u2605 ' + title; if (++n > 12) { clearInterval(id); document.title = title; } }, 500);
  };
  // poll the file's modification time (reload when it changes) and the "look here" counter
  setInterval(async () => {
    try {
      const [t, p] = (await (await fetch('/__mtime?' + q, { cache: 'no-store' })).text()).split(' ');
      if (poke !== null && p !== poke) { sessionStorage.aocFlash = '1'; if (t === last) { delete sessionStorage.aocFlash; flash(); } }  // or after the reload below
      if (last !== null && t !== last) location.reload();
      last = t; poke = p;
    } catch (e) {}
  }, 1000);
  if (sessionStorage.aocFlash) { delete sessionStorage.aocFlash; setTimeout(flash, 600); }  // poked, then reloaded
  addEventListener('pagehide', () => navigator.sendBeacon('/__bye?' + q));  // closed: forget this tab
})();</script>"""

# open tabs: tab id -> [page, last poll, real browser?]; "look here" counters per page
TABS, POKES, LOCK = {}, {}, threading.Lock()
ALIVE = 75  # seconds: a background tab may only poll once a minute (browsers slow hidden tabs down)


def browser_tabs(page):
    now = time.time()
    with LOCK:
        return sum(1 for p, seen, ext in TABS.values() if p == page and ext and now - seen < ALIVE)


def page_file(path):
    """URL path -> file on disk, or None for anything else (nothing else is served)."""
    parts = [p for p in path.split("/") if p]
    if parts == ["puzzle"]:
        return ROOT / ".aoc" / "puzzle.html"
    if len(parts) == 2 and parts[0] == "viz" and parts[1].isdigit():
        return ROOT / "viz" / parts[1] / "index.html"
    return None


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/__aoc":  # lets `aoc` check that this port is really us
            return self.reply(200, b"aoc", "text/plain")
        if url.path == "/__stop":
            self.reply(200, b"bye", "text/plain")
            return self.server.shutdown_later()
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        page = q.get("page", "")
        if url.path == "/__mtime":
            f = page_file(page)
            stamp = str(f.stat().st_mtime_ns) if f and f.exists() else "missing"
            if q.get("tab"):
                with LOCK:
                    TABS[q["tab"]] = [page, time.time(), q.get("ext") == "1"]
            return self.reply(200, f"{stamp} {POKES.get(page, 0)}".encode(), "text/plain")
        if url.path == "/__tabs":  # how many browser tabs show this page
            return self.reply(200, str(browser_tabs(page)).encode(), "text/plain")
        if url.path == "/__poke":  # make them flash their title
            with LOCK:
                POKES[page] = POKES.get(page, 0) + 1
            return self.reply(200, b"ok", "text/plain")
        if url.path == "/":
            years = sorted((p.name for p in (ROOT / "viz").glob("*") if (p / "index.html").exists()), reverse=True)
            links = "".join(f'<li><a href="/viz/{y}/">Replays {y}</a></li>' for y in years)
            body = f'<ul><li><a href="/puzzle">Puzzle</a></li>{links}</ul>'.encode()
            return self.reply(200, body, "text/html; charset=utf-8")
        f = page_file(url.path)
        if f is None or not f.exists():
            return self.reply(404, b"not found: run aoc puzzle / aoc viz first", "text/plain")
        html = f.read_bytes()
        html = html.replace(b"</body>", LIVE_RELOAD + b"</body>", 1) if b"</body>" in html else html + LIVE_RELOAD
        self.reply(200, html, "text/html; charset=utf-8")

    def do_POST(self):  # sendBeacon from a tab being closed
        url = urlparse(self.path)
        if url.path == "/__bye":
            tab = parse_qs(url.query).get("tab", [""])[0]
            with LOCK:
                TABS.pop(tab, None)
        self.reply(204, b"", "text/plain")

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silent: it runs in the background
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def shutdown_later(self):
        import threading
        threading.Thread(target=self.shutdown, daemon=True).start()


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Handler).serve_forever()
