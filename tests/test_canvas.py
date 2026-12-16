"""Real raster/HTTP tests with technical fixtures, not AI or native-host proof."""
import base64
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib import request as urlrequest
from urllib.error import HTTPError

from PIL import Image
from architectural_canvas import canvas as c
from architectural_canvas import mcp
from architectural_canvas.cli import data_directory, default_data_dir, open_session
from architectural_canvas.server import CanvasServer


def make_image(path, size=(12, 10), color=(30, 50, 70, 255)):
    Image.new("RGBA", size, color).save(path)
    return path


def data_url(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


class StoreFixture:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="architectural-canvas-test-")
        self.root = Path(self.temp.name)
        self.sid = c.create(self.root, "sketchup")
        self.location, _ = c.load(self.root, self.sid)
        self.png = make_image(self.root / "source.png")
        self.original = self.png.read_bytes()
        self.image_id = c.import_data(self.root, self.sid, data_url(self.png), "Technical fixture")["image_id"]

    def tearDown(self):
        self.temp.cleanup()

    def request(self, region=None):
        request = c.request_edit(self.root, self.sid, self.image_id, "Change the selected material", region)["request"]
        claimed = c.claim(self.root, self.sid, request["id"], request["request_sha256"])["request"]
        return request, claimed

    def complete(self, request, claimed, path, **kwargs):
        return c.complete(self.root, self.sid, request["id"], request["request_sha256"], claimed["claim_id"], str(path), c.digest(path), **kwargs)


class StoreTests(StoreFixture, unittest.TestCase):
    def test_original_bytes_and_public_state_keep_private_paths_out(self):
        self.assertEqual(c.image_file(self.root, self.sid, self.image_id)[0].read_bytes(), self.original)
        public = c.state(self.root, self.sid)
        self.assertNotIn(str(self.root), json.dumps(public))
        self.assertNotIn(c.token(self.root, self.sid), json.dumps(public))
        self.assertFalse(public["host"]["capture_available"])
        self.assertFalse(public["native_model_modified"])
        self.assertEqual(c.state(self.root, self.sid, private=True)["images"][0]["image_path"], str(c.image_file(self.root, self.sid, self.image_id)[0]))

    def test_only_actual_png_jpeg_and_valid_regions(self):
        invalid = ["data:image/png;base64," + base64.b64encode(b"not PNG").decode(), "data:image/svg+xml;base64,PHN2Zz4=", "data:image/jpeg;base64," + base64.b64encode(self.original).decode()]
        for value in invalid:
            with self.subTest(value=value[:30]), self.assertRaises(ValueError):
                c.import_data(self.root, self.sid, value)
        for region in ({"x": -1, "y": 0, "width": 1, "height": 1}, {"x": True, "y": 0, "width": 1, "height": 1}, {"x": 0, "y": 0, "width": 13, "height": 1}, {"x": 0, "y": 0, "width": 1, "height": 1, "script": "no"}):
            with self.subTest(region=region), self.assertRaises(ValueError):
                c.request_edit(self.root, self.sid, self.image_id, "Test", region)

    def test_real_crop_composite_and_every_outside_pixel_are_preserved(self):
        region = {"x": 3, "y": 2, "width": 4, "height": 5}
        request, claimed = self.request(region)
        with Image.open(claimed["input_image_path"]) as cropped:
            self.assertEqual(cropped.size, (4, 5))
        result = make_image(self.root / "result.png", (4, 5), (210, 180, 110, 128))
        done = self.complete(request, claimed, result)
        evidence = done["completion"]["deterministic_composition"]
        self.assertTrue(evidence["outside_pixels_unchanged"])
        with Image.open(c.image_file(self.root, self.sid, done["result_image_id"])[0]) as output:
            for y in range(10):
                for x in range(12):
                    expected = (210, 180, 110, 128) if 3 <= x < 7 and 2 <= y < 7 else (30, 50, 70, 255)
                    self.assertEqual(output.convert("RGBA").getpixel((x, y)), expected)
        self.assertEqual(c.image_file(self.root, self.sid, self.image_id)[0].read_bytes(), self.original)
        self.assertFalse(done["native_model_modified"])

    def test_explicit_region_resize_and_whole_image_real_resolution(self):
        request, claimed = self.request({"x": 0, "y": 0, "width": 4, "height": 3})
        large = make_image(self.root / "large.png", (8, 6))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            self.complete(request, claimed, large)
        done = self.complete(request, claimed, large, fit_to_region=True)
        self.assertTrue(done["completion"]["deterministic_composition"]["result_resized_to_region"])
        request, claimed = self.request()
        whole = make_image(self.root / "whole.png", (16, 9))
        done = self.complete(request, claimed, whole)
        self.assertEqual(c.image_file(self.root, self.sid, done["result_image_id"])[0].read_bytes(), whole.read_bytes())
        self.assertTrue(done["completion"]["deterministic_composition"]["aspect_changed"])

    def test_claim_replay_and_source_request_result_tamper_are_rejected(self):
        request, claimed = self.request()
        with self.assertRaisesRegex(ValueError, "already claimed"):
            c.claim(self.root, self.sid, request["id"], request["request_sha256"])
        result = make_image(self.root / "result.png")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            c.complete(self.root, self.sid, request["id"], request["request_sha256"], claimed["claim_id"], str(result), "0" * 64)
        self.complete(request, claimed, result)
        with self.assertRaisesRegex(ValueError, "claimed|replay"):
            self.complete(request, claimed, result)
        path = self.location / "requests" / request["id"] / "request.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            c.state(self.root, self.sid, private=True)

    def test_misleading_exif_and_oversized_files_are_rejected(self):
        rotated = self.root / "rotated.jpg"
        image = Image.new("RGB", (12, 10))
        exif = Image.Exif()
        exif[274] = 6
        image.save(rotated, exif=exif)
        with self.assertRaisesRegex(ValueError, "EXIF"):
            c.import_data(self.root, self.sid, "data:image/jpeg;base64," + base64.b64encode(rotated.read_bytes()).decode())
        request, claimed = self.request()
        huge = self.root / "huge.bin"
        with huge.open("wb") as stream:
            stream.truncate(c.MAX_IMAGE_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "16 MiB"):
            c.complete(self.root, self.sid, request["id"], request["request_sha256"], claimed["claim_id"], str(huge), "0" * 64)

    def test_plugin_capture_is_explicitly_reported_and_checks_document_pair(self):
        document = {"title": "Technical fixture", "process_id": 123, "document_id": "123:fixture-document"}
        before_count = len(c.state(self.root, self.sid)["images"])
        for app, sid, after in (("rhino", self.sid, document), ("sketchup", "0" * 32, document), ("sketchup", self.sid, {**document, "document_id": "different"})):
            with self.subTest(app=app, sid=sid, after=after), self.assertRaises(ValueError):
                c.native_capture(self.root, self.sid, app, sid, document, after, data_url(self.png))
        self.assertEqual(len(c.state(self.root, self.sid)["images"]), before_count)
        done = c.native_capture(self.root, self.sid, "sketchup", self.sid, document, document, data_url(self.png))
        self.assertEqual(done["state"]["images"][-1]["source_kind"], "native_capture_reported")
        self.assertFalse(done["state"]["host"]["connected"])
        self.assertTrue(done["state"]["host"]["last_capture_reported"])
        with self.assertRaisesRegex(ValueError, "plugin"):
            c.capture(self.root, self.sid)

    def test_layout_close_and_owned_id_validation(self):
        c.move(self.root, self.sid, self.image_id, -20, 340)
        self.assertEqual(c.state(self.root, self.sid)["images"][0]["x"], -20)
        for ident in ("../escape", "a" * 31, "g" * 32):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                c.image_file(self.root, self.sid, ident)
        c.mark_closed(self.root, self.sid)
        self.assertTrue(c.image_file(self.root, self.sid, self.image_id)[0].exists())
        with self.assertRaisesRegex(ValueError, "closed"):
            c.request_edit(self.root, self.sid, self.image_id, "No replay")


class HTTPTests(StoreFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = CanvasServer(self.root, self.sid)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = self.server.origin

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        super().tearDown()

    def http(self, path="/api/state", body=None, *, auth=True, origin=None, host=None, raw_body=None):
        headers = {"Host": host or self.base.removeprefix("http://")}
        if auth:
            headers["Authorization"] = "Bearer " + self.server.secret
        if origin is not None:
            headers["Origin"] = origin
        if body is not None or raw_body is not None:
            headers["Content-Type"] = "application/json"
        request = urlrequest.Request(self.base + path, data=raw_body if raw_body is not None else json.dumps(body).encode() if body is not None else None, headers=headers)
        return urlrequest.urlopen(request, timeout=5)

    def test_choose_from_same_source_verify_on_disk_and_clear(self):
        def proposal(region):
            request, claimed = self.request(region)
            path = make_image(self.root / "fixture.png", (4, 4), (11, 55, 99, 255))
            result = self.complete(request, claimed, path)
            card = result["state"]["images"][-1]
            return dict(request_id=request["id"], request_sha256=request["request_sha256"],
                        result_id=card["id"], result_sha256=card["sha256"], previous_request_id=None)

        def choose(body):
            with self.http("/api/visual-choice", body) as response:
                return json.load(response)["choice"]

        a = proposal(None)
        b = proposal(dict(x=1, y=2, width=4, height=4))
        for invalid in [dict(a, result_sha256="0"*64), dict(a, result_id=b["result_id"]),
                        dict(a, clear=1), dict(a, native_geometry_write_authorized=True)]:
            with self.assertRaises(HTTPError):
                choose(invalid)
        self.assertFalse(choose(a)["native_geometry_write_authorized"])
        with self.assertRaises(HTTPError):
            choose(b)  # another tab is looking at an older preference
        b["previous_request_id"] = a["request_id"]
        self.assertEqual(choose(b)["result_image_id"], b["result_id"])
        status = mcp.call(self.root, "canvas_status", {"session_id": self.sid})
        self.assertEqual(status["visual_choices"][self.image_id]["request_id"], b["request_id"])
        self.assertFalse(status["native_model_modified"])
        self.assertIsNone(choose(dict(b, previous_request_id=b["request_id"], clear=True)))
        self.assertEqual(c.state(self.root, self.sid)["visual_choices"], {})
        path, _ = c.image_file(self.root, self.sid, a["result_id"])
        path.write_bytes(b"changed")
        with self.assertRaises(HTTPError):
            choose(a)

    def test_real_http_auth_origin_host_and_path_guards(self):
        for kwargs in ({"auth": False}, {"origin": "null"}, {"origin": "https://other.example"}, {"host": "other.example"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(HTTPError) as failure:
                self.http(**kwargs)
            self.assertEqual(failure.exception.code, 403)
        with self.http() as response:
            text = response.read().decode()
            self.assertNotIn(self.server.secret, text)
            self.assertNotIn(str(self.root), text)
            self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
        with self.http("/api/image/" + self.image_id) as response:
            self.assertEqual(response.read(), self.original)
        with self.assertRaises(HTTPError):
            self.http("/api/image/../../token")
        with self.assertRaises(HTTPError):
            self.http("/api/state?token=no")

    def test_real_http_region_queue_layout_and_duplicate_json_rejection(self):
        with self.http("/api/request", {"image_id": self.image_id, "prompt": "Technical fixture", "region": {"x": 0, "y": 0, "width": 3, "height": 4}}, origin=self.base) as response:
            queued = json.load(response)
        self.assertEqual(queued["request"]["status"], "pending_current_client")
        with self.http("/api/layout", {"image_id": self.image_id, "x": 100, "y": 240}) as response:
            self.assertTrue(json.load(response)["ok"])
        with self.assertRaises(HTTPError):
            self.http("/api/request", raw_body=b'{"prompt":"one","prompt":"two"}')
        with self.assertRaises(HTTPError):
            self.http("/api/request", {"image_id": self.image_id, "prompt": "No", "script": "invalid"})

    def test_real_http_plugin_capture_and_listener_nonce(self):
        document = {"title": "Fixture", "process_id": 123, "document_id": "fixture"}
        with self.http("/api/native-capture", {"application": "sketchup", "session_id": self.sid, "document": document, "document_after": document, "data_url": data_url(self.png)}) as response:
            self.assertEqual(json.load(response)["state"]["images"][-1]["source_kind"], "native_capture_reported")
        c.atomic(self.location / "ready.json", self.server.ready)
        self.assertTrue(c.remote(self.root, self.sid)["ok"])
        c.atomic(self.location / "ready.json", {**self.server.ready, "instance_nonce": "0" * 64})
        with self.assertRaisesRegex(ValueError, "identity"):
            c.remote(self.root, self.sid)


class PermissionTests(unittest.TestCase):
    def test_existing_user_data_directory_permissions_are_preserved(self):
        with tempfile.TemporaryDirectory(prefix="architectural-permissions-") as directory:
            root = Path(directory)
            if os.name != "nt":
                root.chmod(0o750)
            original_mode = root.stat().st_mode
            with mock.patch.object(Path, "chmod") as chmod:
                self.assertEqual(data_directory(root), root.resolve())
                chmod.assert_not_called()
            self.assertEqual(root.stat().st_mode, original_mode)

    def test_new_session_and_token_are_private_from_first_creation(self):
        with tempfile.TemporaryDirectory(prefix="architectural-permissions-") as directory:
            root = Path(directory)
            original_mkdir = Path.mkdir
            recorded = []
            def mkdir(path, *args, **kwargs):
                recorded.append((path, kwargs.get("mode")))
                return original_mkdir(path, *args, **kwargs)
            with mock.patch.object(Path, "mkdir", mkdir), mock.patch.object(c.os, "open", wraps=os.open) as opened:
                sid = c.create(root, "browser")
            location = c.folder(root, sid)
            self.assertIn((location, 0o700), recorded)
            self.assertEqual(opened.call_args.args[0], location / "token")
            self.assertEqual(opened.call_args.args[2], 0o600)
            self.assertTrue(opened.call_args.args[1] & os.O_EXCL)
            if os.name != "nt":
                self.assertEqual(location.stat().st_mode & 0o777, 0o700)
                self.assertEqual((location / "token").stat().st_mode & 0o777, 0o600)


class MCPTests(unittest.TestCase):
    def test_exact_schema_and_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(len(mcp.CATALOG), 7)
            for args in ({}, {"confirmed": False}, {"confirmed": True, "script": "not allowed"}):
                with self.assertRaises(ValueError):
                    mcp.call(root, "canvas_open", args)
            initialized = mcp.handle(root, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            self.assertEqual(initialized["result"]["protocolVersion"], "2024-11-05")

    def test_actual_detached_service_connector_and_close(self):
        with tempfile.TemporaryDirectory(prefix="architectural-service-test-") as directory:
            root = Path(directory)
            opened = open_session(root, "rhino")
            sid = opened["session_id"]
            try:
                self.assertNotIn("token", opened)
                connector = json.loads(Path(opened["connector_file"]).read_text())
                self.assertEqual(connector["schema_version"], "architectural-canvas-connector/1")
                self.assertEqual(connector["origin"], opened["origin"])
                self.assertEqual(len(connector["token"]), 64)
                self.assertTrue(c.remote(root, sid)["ok"])
                self.assertEqual(open_session(root, "rhino", sid)["session_id"], sid)
            finally:
                closed = c.close(root, sid)
                self.assertTrue(closed["server_process_exit_verified"])
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    try:
                        c.remote(root, sid)
                    except ValueError:
                        break
                    time.sleep(.1)
                self.assertTrue(c.state(root, sid)["closed"])

    def test_real_stdio_initialize_discovery_and_invalid_call(self):
        with tempfile.TemporaryDirectory(prefix="architectural-mcp-test-") as directory:
            messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "canvas_open", "arguments": {"confirmed": False}}}]
            response = subprocess.run([sys.executable, "-m", "architectural_canvas", "mcp", "--data-dir", directory], input="".join(json.dumps(row) + "\n" for row in messages), capture_output=True, text=True, timeout=15)
            self.assertEqual(response.returncode, 0, response.stderr)
            rows = [json.loads(line) for line in response.stdout.splitlines()]
            self.assertEqual(len(rows), 3)
            self.assertEqual(len(rows[1]["result"]["tools"]), 7)
            self.assertTrue(rows[2]["result"]["isError"])
            self.assertNotIn("Traceback", response.stdout)

    def test_stdio_rejects_duplicate_nonfinite_and_invalid_ids_without_crashing(self):
        with tempfile.TemporaryDirectory(prefix="architectural-mcp-test-") as directory:
            lines = [
                '{"jsonrpc":"2.0","id":NaN,"method":"ping"}',
                '{"jsonrpc":"2.0","id":1,"method":"ping","method":"tools/list"}',
                '{"jsonrpc":"2.0","id":true,"method":"ping"}',
                '{"jsonrpc":"2.0","id":[],"method":"ping"}',
                '{"jsonrpc":"2.0","id":{},"method":"ping"}',
                '{"jsonrpc":"2.0","id":9,"method":"ping"}',
            ]
            response = subprocess.run([sys.executable, "-m", "architectural_canvas", "mcp", "--data-dir", directory], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=15)
            self.assertEqual(response.returncode, 0, response.stderr)
            rows = [json.loads(line) for line in response.stdout.splitlines()]
            self.assertEqual(len(rows), 6)
            self.assertEqual([row["error"]["code"] for row in rows[:2]], [-32700, -32700])
            self.assertTrue(all(row["error"]["code"] == -32600 for row in rows[2:5]))
            self.assertEqual(rows[-1], {"jsonrpc": "2.0", "id": 9, "result": {}})

    def test_stdio_unicode_id_roundtrips_with_ascii_environment(self):
        with tempfile.TemporaryDirectory(prefix="architectural-mcp-test-") as directory:
            ident = "设计🌤"
            message = {"jsonrpc": "2.0", "id": ident, "method": "ping"}
            payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
            response = subprocess.run([sys.executable, "-m", "architectural_canvas", "mcp", "--data-dir", directory], input=payload, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "ascii"}, timeout=15)
            self.assertEqual(response.returncode, 0, response.stderr.decode("utf-8", "replace"))
            self.assertEqual(json.loads(response.stdout), {"jsonrpc": "2.0", "id": ident, "result": {}})
            response.stdout.decode("ascii")

    def test_default_state_is_user_scoped_not_package_relative(self):
        import architectural_canvas
        self.assertFalse(default_data_dir().resolve().is_relative_to(Path(architectural_canvas.__file__).resolve().parent))


if __name__ == "__main__":
    unittest.main()
