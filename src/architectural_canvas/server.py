# SPDX-License-Identifier: Apache-2.0
# Adapted from ArchJIA 0.8.0: external state, host-reported captures, protected regions.
"""Authenticated loopback image canvas; no model API and no geometry writes."""
from pathlib import Path
import argparse
import hmac
import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from architectural_canvas import canvas


class CanvasServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, root, session_id):
        self.root = Path(root).resolve()
        self.session_id = session_id
        self.secret = canvas.token(self.root, session_id)
        self.nonce = secrets.token_hex(32)
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = "http://127.0.0.1:" + str(self.server_address[1])
        self.ready = {"session_id": session_id, "port": self.server_address[1], "pid": os.getpid(),
                      "instance_nonce": self.nonce, "server_source_sha256": canvas.digest(Path(__file__)),
                      "core_source_sha256": canvas.digest(Path(canvas.__file__)), "started_at": canvas.now()}


class Handler(BaseHTTPRequestHandler):
    server_version = "ArchitecturalCanvas/0.2"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *args):
        pass

    def _send(self, status, value, mime="application/json; charset=utf-8"):
        raw = canvas.encoded(value) if isinstance(value, dict) else value
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def _guard(self, auth=True):
        if self.client_address[0] != "127.0.0.1" or self.headers.get("Host") != "127.0.0.1:" + str(self.server.server_address[1]):
            raise PermissionError("Only this exact local canvas origin is accepted")
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            raise PermissionError("Foreign/null origins are not accepted")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise PermissionError("Cross-site canvas requests are rejected")
        if auth and not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + self.server.secret):
            raise PermissionError("Canvas authorization is required")

    def _json(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("Use a JSON request")
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or not 0 < int(size) <= canvas.MAX_IMAGE_BYTES * 4 // 3 + 8192:
            raise ValueError("Canvas request is empty or too large")
        raw = self.rfile.read(int(size))
        if len(raw) != int(size):
            raise ValueError("Incomplete request body")
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("Duplicate JSON field")
                result[key] = value
            return result
        def bad(value):
            raise ValueError("Non-finite JSON number")
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=bad)
        if not isinstance(value, dict):
            raise ValueError("Canvas body must be an object")
        return value

    def _error(self, error):
        # Only validation errors and explicit origin/auth checks are public.
        public = isinstance(error, ValueError) or (isinstance(error, PermissionError) and not error.filename)
        message = str(error) if public else "Canvas operation failed. Check the local session files."
        self._send(403 if isinstance(error, PermissionError) else 400,
                   {"ok": False, "error": message.replace(self.server.secret, "[redacted]")[:1200],
                    "automatic_replay": False, "native_model_modified": False})

    def do_GET(self):
        try:
            path = urlsplit(self.path)
            if path.query or path.fragment:
                raise ValueError("Canvas endpoints do not accept query credentials")
            if path.path == "/":
                self._guard(auth=False)
                return self._send(200, Path(__file__).with_name("static").joinpath("index.html").read_bytes(), "text/html; charset=utf-8")
            self._guard()
            if path.path == "/api/health":
                return self._send(200, {"ok": True, "product": "Architectural Modeling 3D Infinite Canvas", "schema_version": canvas.SCHEMA, **self.server.ready})
            if path.path == "/api/state":
                return self._send(200, canvas.state(self.server.root, self.server.session_id))
            if path.path.startswith("/api/image/"):
                file, mime = canvas.image_file(self.server.root, self.server.session_id, path.path.removeprefix("/api/image/"))
                return self._send(200, file.read_bytes(), mime)
            self._send(404, {"ok": False, "error": "Canvas endpoint not found"})
        except Exception as error:
            self._error(error)

    def do_POST(self):
        try:
            self._guard()
            data, path = self._json(), urlsplit(self.path)
            if path.query or path.fragment:
                raise ValueError("Unexpected endpoint query")
            root, session = self.server.root, self.server.session_id
            def exact(required, optional=()):
                if set(data) - set(required) - set(optional) or set(required) - set(data):
                    raise ValueError("Unexpected canvas parameters")
            if path.path == "/api/capture":
                exact(())
                result = canvas.capture(root, session)
            elif path.path == "/api/import":
                exact(("data_url",), ("label",))
                result = canvas.import_data(root, session, data["data_url"], data.get("label", "Imported image"))
            elif path.path == "/api/native-capture":
                exact(("application", "session_id", "document", "document_after", "data_url"), ("label",))
                result = canvas.native_capture(root, session, data["application"], data["session_id"], data["document"], data["document_after"], data["data_url"], data.get("label", "Viewport capture"))
            elif path.path == "/api/request":
                exact(("image_id", "prompt"), ("region", "protected_regions", "keep", "check"))
                result = canvas.request_edit(root, session, **data)
            elif path.path == "/api/visual-choice":
                exact(("request_id", "request_sha256", "result_id", "result_sha256", "previous_request_id"), ("clear",))
                result = canvas.choose_visual(root, session, **data)
            elif path.path == "/api/layout":
                exact(("image_id", "x", "y"))
                result = canvas.move(root, session, data["image_id"], data["x"], data["y"])
            elif path.path == "/api/close":
                exact(())
                result = canvas.mark_closed(root, session)
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                return self._send(404, {"ok": False, "error": "Canvas endpoint not found"})
            self._send(200, result)
        except Exception as error:
            self._error(error)

    def do_OPTIONS(self):
        self._send(403, {"ok": False, "error": "Cross-origin access is not supported"})


def serve(root, session_id, on_ready=None):
    root = Path(root).resolve()
    location, data = canvas.load(root, session_id)
    if data["closed"]:
        raise ValueError("Closed sessions are not silently reopened")
    ready = canvas.safe(location, "ready.json")
    if ready.exists():
        raise ValueError("Session already has a readiness record; inspect it, or create a new session")
    server = CanvasServer(root, session_id)
    connector = {"schema_version": "architectural-canvas-connector/1", "application": data["application"],
                 "origin": server.origin, "session_id": session_id, "token": server.secret}
    try:
        with ready.open("xb") as stream:
            stream.write(canvas.encoded(server.ready))
        connector_path = canvas.safe(location, "connector.json")
        with connector_path.open("xb") as stream:
            stream.write(canvas.encoded(connector))
        if os.name != "nt":
            connector_path.chmod(0o600)
            canvas.safe(location, "token").chmod(0o600)
        if on_ready:
            on_ready(server, connector_path)
        server.serve_forever(poll_interval=.2)
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    args = parser.parse_args()
    serve(args.root, args.session_id)
