"""Contract and SDK-double tests; never imports a live modeling application."""
import base64
from contextlib import contextmanager
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request as urlrequest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rhino_canvas_adapter", ROOT / "adapters/rhino/architectural_canvas.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)


def config(port=12345):
    return {"schema_version": "architectural-canvas-connector/1", "application": "rhino", "origin": "http://127.0.0.1:" + str(port), "session_id": "a" * 32, "token": "b" * 64}


@contextmanager
def http_service(callback):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            code, headers, value = callback(self.path, dict(self.headers), raw)
            output = json.dumps(value).encode()
            self.send_response(code)
            for key, val in headers.items():
                self.send_header(key, val)
            self.end_headers()
            self.wfile.write(output)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


class NativeAdapterTests(unittest.TestCase):
    def test_connector_rejects_foreign_hosts_and_credentials_in_url(self):
        origins = ["https://127.0.0.1:12345", "http://localhost:12345", "http://127.0.0.1:12345/", "http://127.0.0.1:12345?token=fake", "http://127.0.0.1:12345/#token=fake", "http://127.0.0.1:12345.evil.example", "http://user@127.0.0.1:12345", "http://127.0.0.1:80", "http://127.0.0.1:65536", "http://127.0.0.1:01234"]
        for origin in origins:
            with self.subTest(origin=origin), self.assertRaises(adapter.AdapterError):
                adapter.validate_connector(dict(config(), origin=origin))
        self.assertEqual(adapter.validate_connector(config())["application"], "rhino")

    def test_connector_app_and_identifier_types_are_checked(self):
        for key, value in (("application", "sketchup"), ("session_id", "../fake"), ("session_id", None), ("token", "short"), ("schema_version", "unknown")):
            with self.subTest(key=key), self.assertRaises(adapter.AdapterError):
                adapter.validate_connector(dict(config(), **{key: value}))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "connector.json"
            path.write_text(json.dumps(config()), encoding="utf-8")
            self.assertEqual(adapter.read_connector(str(path)), config())
            path.write_text("x" * 4097)
            with self.assertRaises(adapter.AdapterError):
                adapter.read_connector(str(path))

    def test_native_http_posts_only_to_exact_local_endpoint(self):
        received = []
        def receive(path, headers, raw):
            received.append((path, headers, json.loads(raw)))
            return 200, {}, {"ok": True, "image_id": "c" * 32}
        with http_service(receive) as port:
            settings = config(port)
            payload = {"application": "rhino", "session_id": settings["session_id"], "data_url": "technical-fixture"}
            result = adapter.request(settings, "/api/native-capture", payload)
        self.assertTrue(result["ok"])
        self.assertEqual(len(received), 1)
        path, headers, body = received[0]
        self.assertEqual(path, "/api/native-capture")
        self.assertEqual(headers["Authorization"], "Bearer " + settings["token"])
        self.assertEqual(body, payload)
        with self.assertRaises(adapter.AdapterError):
            adapter.request(config(), "/api/arbitrary-model-execution", {})

    def test_redirect_does_not_forward_capability_or_replay_request(self):
        received = []
        def redirect(path, headers, raw):
            received.append(path)
            return 307, {"Location": "http://127.0.0.1:9/steal"}, {"ok": False}
        with http_service(redirect) as port:
            with self.assertRaises(adapter.AdapterError) as failure:
                adapter.request(config(port), "/api/native-capture", {"fixture": True})
        self.assertEqual(len(received), 1)
        self.assertNotIn(config()["token"], str(failure.exception))

    def test_capture_uses_current_doc_observations_and_disposes_bitmap(self):
        disposed = []
        bitmap = types.SimpleNamespace(Dispose=lambda: disposed.append(True))
        view = types.SimpleNamespace(ActiveViewport=types.SimpleNamespace(Size=types.SimpleNamespace(Width=1920, Height=1080)))
        doc = types.SimpleNamespace(Name="Independent technical model", RuntimeSerialNumber=19, Views=types.SimpleNamespace(ActiveView=view))
        capture = types.SimpleNamespace(CaptureToBitmap=lambda actual: bitmap)
        sdk = types.SimpleNamespace(RhinoDoc=types.SimpleNamespace(ActiveDoc=doc), Display=types.SimpleNamespace(ViewCapture=lambda: capture))
        png = b"\x89PNG\r\n\x1a\n" + b"technical SDK double" * 2
        payload = adapter.capture_payload(config(), sdk, lambda image: png)
        self.assertEqual(payload["document"], payload["document_after"])
        self.assertEqual(payload["document"]["document_id"].split(":")[-1], "19")
        self.assertNotIn("path", payload["document"])
        self.assertEqual(base64.b64decode(payload["data_url"].split(",", 1)[1]), png)
        self.assertEqual((capture.Width, capture.Height), (1920, 1080))
        self.assertEqual(disposed, [True])

    def test_capture_rejects_document_switch_before_upload(self):
        disposed = []
        bitmap = types.SimpleNamespace(Dispose=lambda: disposed.append(True))
        doc = types.SimpleNamespace(Name="First", RuntimeSerialNumber=19, Views=types.SimpleNamespace(ActiveView=types.SimpleNamespace(ActiveViewport=types.SimpleNamespace(Size=types.SimpleNamespace(Width=100, Height=100)))))
        sdk = types.SimpleNamespace(RhinoDoc=types.SimpleNamespace(ActiveDoc=doc))
        def capture(view):
            sdk.RhinoDoc.ActiveDoc = types.SimpleNamespace(Name="Second", RuntimeSerialNumber=20)
            return bitmap
        sdk.Display = types.SimpleNamespace(ViewCapture=lambda: types.SimpleNamespace(CaptureToBitmap=capture))
        with self.assertRaisesRegex(adapter.AdapterError, "document changed"):
            adapter.capture_payload(config(), sdk, lambda image: b"\x89PNG\r\n\x1a\n" + b"technical fixture" * 2)
        self.assertEqual(disposed, [True])

    def test_capture_rejects_no_document_and_no_view(self):
        sdk = types.SimpleNamespace(RhinoDoc=types.SimpleNamespace(ActiveDoc=None))
        with self.assertRaises(adapter.AdapterError):
            adapter.capture_payload(config(), sdk)
        sdk.RhinoDoc.ActiveDoc = types.SimpleNamespace(Views=types.SimpleNamespace(ActiveView=None))
        with self.assertRaises(adapter.AdapterError):
            adapter.capture_payload(config(), sdk)

    def test_sketchup_source_contract_is_narrow(self):
        source = (ROOT / "adapters/sketchup/architectural_canvas.rb").read_text(encoding="utf-8")
        self.assertIn("UI::HtmlDialog.new", source)
        self.assertIn("view.write_image", source)
        self.assertIn("Net::HTTP.new('127.0.0.1', port, nil)", source)
        self.assertIn("http.max_retries = 0", source)
        self.assertIn("document_info(active) == before", source)
        self.assertIn("'/api/native-capture'", source)
        for forbidden in ("eval(", "instance_eval", "class_eval", "start_operation", "add_face", "entities.add", "model.save", "run_script"):
            self.assertNotIn(forbidden, source)

    def test_adapter_client_to_real_standalone_capture_endpoint(self):
        # This is a real HTTP/Pillow handoff using a technical PNG and reported
        # identity. It is deliberately not evidence of a live Rhino document.
        from PIL import Image
        from architectural_canvas import canvas
        from architectural_canvas.server import CanvasServer
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = canvas.create(root, "rhino")
            server = CanvasServer(root, session)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                settings = dict(config(server.server_port), session_id=session, token=canvas.token(root, session))
                image = io.BytesIO()
                Image.new("RGB", (12, 10), (120, 100, 80)).save(image, format="PNG")
                doc = {"title": "SDK integration technical fixture", "process_id": 123, "document_id": "technical:19"}
                payload = {"application": "rhino", "session_id": session, "document": doc, "document_after": dict(doc), "data_url": "data:image/png;base64," + base64.b64encode(image.getvalue()).decode("ascii"), "label": "Technical HTTP test"}
                result = adapter.request(settings, "/api/native-capture", payload)
                self.assertTrue(result["ok"])
                state = canvas.state(root, session)
                self.assertEqual(len(state["images"]), 1)
                self.assertEqual(state["images"][0]["source_kind"], "native_capture_reported")
                self.assertFalse(state["host"]["connected"])
                self.assertFalse(state["native_model_modified"])
                self.assertNotIn(settings["token"], json.dumps(result))
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
