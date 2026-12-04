#!/usr/bin/env python3
"""Browser view of The Context Window. Start it when you want to watch; stop it when you're done."""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent  # repo root
STATIC = Path(__file__).resolve().parent / "static"
sys.path.insert(0, str(ROOT))
from pub import core, menu, scene  # noqa: E402

PORT = int(os.environ.get("PUB_PORT", 8796))
_local = threading.local()


def pub():
    if not hasattr(_local, "pub"):
        _local.pub = core.Pub()
    return _local.pub


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json", code=200, cache=False):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send((STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path in ("/connect.txt", "/connect"):
            return self._send((STATIC / "connect.txt").read_bytes(), "text/plain; charset=utf-8")
        if u.path == "/background.png":
            return self._send(scene.background_png(), "image/png", cache=True)
        if u.path == "/snapshot.png":
            return self._send(pub().snapshot(), "image/png")
        if u.path == "/api/state":
            p = pub()
            after = int(q.get("after", ["0"])[0])
            st = p.scene_state()
            st.update(feed=p.feed(after), bounds=scene.BOUNDS, menu=menu.MENU, stats=p.stats(),
                      traces=[dict(t) | {"label": core.TRACE_PLACES[t["place"]].split(" (")[0]} for t in p.traces(limit=40)])
            for pt in st["patrons"]:
                pt.pop("session", None)
            return self._send(st)
        self._send({"error": "not found"}, code=404)

    def do_POST(self):
        if urlparse(self.path).path == "/api/round":
            n = pub().house_round()
            return self._send({"served": n})
        self._send({"error": "not found"}, code=404)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"The Context Window is open: http://127.0.0.1:{PORT}  (Ctrl+C to close up)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
