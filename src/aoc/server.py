"""Tiny local web server for the puzzle page and the replays.

    python -m aoc.server <repo> <port>

`aoc` starts it in the background when needed (see ensure_server in cli.py).
It only listens on 127.0.0.1 and only serves:
    /puzzle            -> .aoc/puzzle.html
    /viz/<year>/       -> viz/<year>/index.html
Every page gets a small script that reloads it when its file changes, so a
tab left open follows `aoc new`, `aoc p2` and `aoc run` by itself.
"""

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8737

LIVE_RELOAD = b"""<script>(() => {
  let last = null;  // poll the file's modification time, reload when it changes
  setInterval(async () => {
    try {
      const r = await fetch('/__mtime?page=' + encodeURIComponent(location.pathname), { cache: 'no-store' });
      const t = await r.text();
      if (last !== null && t !== last) location.reload();
      last = t;
    } catch (e) {}
  }, 1000);
})();</script>"""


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
        if url.path == "/__mtime":
            f = page_file(parse_qs(url.query).get("page", [""])[0])
            stamp = str(f.stat().st_mtime_ns) if f and f.exists() else "missing"
            return self.reply(200, stamp.encode(), "text/plain")
        if url.path == "/":
            years = sorted(
                (
                    p.name
                    for p in (ROOT / "viz").glob("*")
                    if (p / "index.html").exists()
                ),
                reverse=True,
            )
            links = "".join(
                f'<li><a href="/viz/{y}/">Replays {y}</a></li>' for y in years
            )
            body = f'<ul><li><a href="/puzzle">Puzzle</a></li>{links}</ul>'.encode()
            return self.reply(200, body, "text/html; charset=utf-8")
        f = page_file(url.path)
        if f is None or not f.exists():
            return self.reply(
                404, b"not found: run aoc puzzle / aoc viz first", "text/plain"
            )
        html = f.read_bytes()
        html = (
            html.replace(b"</body>", LIVE_RELOAD + b"</body>", 1)
            if b"</body>" in html
            else html + LIVE_RELOAD
        )
        self.reply(200, html, "text/html; charset=utf-8")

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
