"""Local HTTP API for LLM apps that call tools over HTTP (OpenAI-style function calling, web UIs, other agents).

  GET  /tools?format=openai|anthropic|mcp     tool definitions
  POST /call   {"tool": "...", "arguments": {...}}  ->  {"ok": true, "result": ...} or {"ok": false, "error": ...}
  GET  /health

Listens on 127.0.0.1 only. Requests from web pages (an Origin header other than localhost) are refused,
POST must be application/json, and --token adds a bearer token check. One shared session per server.
"""
from __future__ import annotations

import hmac
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .tools import EXPECTED_ERRORS, INSTRUCTIONS, call_tool, specs

MAX_BODY = 5 * 1024 * 1024
LOCAL_ORIGINS = ("http://localhost", "http://127.0.0.1", "https://localhost", "https://127.0.0.1")


def make_handler(token: str | None):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"presfc-pack/{__version__}"

        def log_message(self, fmt, *args):     # keep stdout clean
            pass

        def _send(self, code: int, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self) -> bool:
            origin = self.headers.get("Origin")
            if origin and not any(origin == o or origin.startswith(o + ":") for o in LOCAL_ORIGINS):
                self._send(403, {"ok": False, "error": "requests from web pages are not allowed"})
                return False
            if token:
                got = self.headers.get("Authorization", "")
                if not hmac.compare_digest(got, f"Bearer {token}"):
                    self._send(401, {"ok": False, "error": "missing or wrong token"})
                    return False
            return True

        def do_GET(self):
            if not self._allowed():
                return
            u = urlparse(self.path)
            if u.path == "/health":
                self._send(200, {"ok": True, "version": __version__})
            elif u.path == "/tools":
                fmt = parse_qs(u.query).get("format", ["openai"])[0]
                try:
                    self._send(200, {"ok": True, "instructions": INSTRUCTIONS, "tools": specs(fmt)})
                except EXPECTED_ERRORS as e:
                    self._send(400, {"ok": False, "error": str(e)})
            else:
                self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if not self._allowed():
                return
            if urlparse(self.path).path != "/call":
                self._send(404, {"ok": False, "error": "not found"})
                return
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                self._send(415, {"ok": False, "error": "Content-Type must be application/json"})
                return
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._send(413, {"ok": False, "error": "request too large"})
                return
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self._send(400, {"ok": False, "error": "body is not valid JSON"})
                return
            if not isinstance(req, dict) or "tool" not in req:
                self._send(400, {"ok": False, "error": 'body must be {"tool": ..., "arguments": {...}}'})
                return
            try:
                self._send(200, {"ok": True, "result": call_tool(req["tool"], req.get("arguments") or {})})
            except EXPECTED_ERRORS as e:
                self._send(200, {"ok": False, "error": str(e)})

        def do_OPTIONS(self):                   # no CORS: browsers cannot call this API
            self._send(405, {"ok": False, "error": "not allowed"})

    return Handler


def make_server(port: int = 8765, token: str | None = None) -> HTTPServer:
    return HTTPServer(("127.0.0.1", port), make_handler(token))


def serve(port: int = 8765, token: str | None = None):
    srv = make_server(port, token)
    import sys
    sys.stderr.write(f"presfc-pack HTTP API on http://127.0.0.1:{srv.server_port}  (Ctrl+C to stop)\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
