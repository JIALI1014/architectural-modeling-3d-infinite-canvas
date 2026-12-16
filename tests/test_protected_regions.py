# SPDX-License-Identifier: Apache-2.0
"""Synthetic RGBA fixtures exercise actual requests, disk images and composition."""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image
from architectural_canvas import canvas, mcp, raster_worker
from architectural_canvas.server import CanvasServer


def rect(x, y, width, height):
    return dict(x=x, y=y, width=width, height=height)


REGION = rect(2, 2, 6, 5)
PROTECTED = [rect(3, 2, 3, 3), rect(5, 4, 3, 3)]
CONDITIONS = dict(keep="保留窗框和视角", check="复核玻璃边界", protected_regions=PROTECTED)


class ProtectedRegionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="canvas-region-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sid = canvas.create(self.root, "browser")
        self.location = canvas.folder(self.root, self.sid)
        self.source = Image.new("RGBA", (10, 9))
        for y in range(9):
            for x in range(10):
                self.source.putpixel((x, y), (x, y, 60, 0 if y == 3 else 127))
        source = self.root / "source.png"
        self.source.save(source)
        url = "data:image/png;base64," + base64.b64encode(source.read_bytes()).decode()
        self.image_id = canvas.import_data(self.root, self.sid, url)["image_id"]
        self.args = dict(image_id=self.image_id, prompt="调整玻璃", region=REGION)
        self.result = self.root / "result.png"

    def queue(self, **options):
        return canvas.request_edit(self.root, self.sid, **{**self.args, **options})["request"]

    def claim(self, row):
        return mcp.call(self.root, "canvas_claim", dict(confirmed=True, session_id=self.sid,
                        request_id=row["id"], request_sha256=row["request_sha256"]))["request"]

    def complete(self, claim, fit=False):
        return canvas.complete(self.root, self.sid, claim["id"], claim["request_sha256"], claim["claim_id"],
                               self.result, canvas.digest(self.result), fit_to_region=fit)

    def test_invalid_protection_and_conditions_leave_no_request(self):
        point = rect(2, 2, 1, 1)
        for invalid in (None, False, {}, [None], [point] * 9, [{**point, "x": True}],
                        [{**point, "height": 1.0}], [{**point, "extra": 1}], [{"x": 2}],
                        [rect(1, 2, 1, 1)], [rect(2, 1, 1, 1)], [rect(7, 2, 2, 1)],
                        [rect(2, 6, 1, 2)], [rect(2, 2, 0, 1)], [rect(2, 2, 1, -1)],
                        [REGION], [rect(2, 2, 4, 5), rect(5, 2, 3, 5)]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.queue(protected_regions=invalid)
        with self.assertRaises(ValueError):
            self.queue(region=None, protected_regions=[point])
        for field in ("keep", "check"):
            for value in (None, {}, False, "坏\0值", "字" * 1001):
                with self.subTest(field=field, value=type(value)), self.assertRaises(ValueError):
                    self.queue(**{field: value})
        self.assertEqual(list((self.location / "requests").iterdir()), [])
        self.assertEqual(canvas.state(self.root, self.sid)["requests"], [])

    def test_mcp_boundary_values_and_overlapping_union(self):
        args = dict(self.args, confirmed=True, session_id=self.sid, keep="保" * 1000, check="验" * 1000,
                    protected_regions=[rect(2, 2, 6, 4)] * 7 + [rect(2, 6, 5, 1)])
        schema = mcp.SCHEMAS["canvas_request"]
        no_region = {key: value for key, value in args.items() if key != "region"}
        for bad in (no_region, dict(args, protected_regions=[REGION] * 9),
                    dict(args, protected_regions=[rect(2, 2, False, 2)]), dict(args, check="验" * 1001)):
            with self.assertRaises(ValueError):
                mcp.validate_arguments(bad, schema)
        new = mcp.call(self.root, "canvas_request", args)
        claimed = self.claim(new["request"])
        for field in CONDITIONS:
            self.assertEqual(claimed[field], args[field])
        full = mcp.call(self.root, "canvas_request", dict(no_region, protected_regions=[]))
        self.assertIsNone(full["request"]["region"])

    def test_http_request_state_claim_and_hash(self):
        with CanvasServer(self.root, self.sid) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def post(fields):
                request = Request(server.origin + "/api/request", data=json.dumps(fields).encode(),
                                  headers={"Authorization": "Bearer " + server.secret,
                                           "Content-Type": "application/json", "Origin": server.origin})
                with urlopen(request, timeout=5) as response:
                    return json.load(response)
            try:
                for bad in (dict(protected_regions=None), dict(protected_regions=[REGION]),
                            dict(keep=1), dict(check="验" * 1001), dict(unknown=True)):
                    with self.assertRaises(HTTPError) as error:
                        post({**self.args, **bad})
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()
                response = post({**self.args, **CONDITIONS})
                self.assertNotIn(self.root.name, json.dumps(response))
                self.assertNotIn(server.secret, json.dumps(response))
                failure = OSError(2, "File unavailable", str(self.root / "private.png"))
                with patch.object(canvas, "request_edit", side_effect=failure), self.assertRaises(HTTPError) as failed:
                    post({**self.args, **CONDITIONS})
                with failed.exception as error:
                    self.assertNotIn(self.root.name, error.read().decode())
            finally:
                server.shutdown()
                thread.join(3)
        row = response["request"]
        private = canvas.state(self.root, self.sid, private=True)["requests"][0]
        path = Path(private["request_path"])
        self.assertEqual(canvas.digest(path), row["request_sha256"])
        for data in (row, response["state"]["requests"][0], canvas.read(path), private, self.claim(row)):
            for key, value in CONDITIONS.items():
                self.assertEqual(data[key], value)

    def test_private_paths_are_absent_from_failure_receipts(self):
        invalid = self.root / "unreadable.png"
        invalid.write_bytes(b"\x89PNG\r\n\x1a\ninvalid")
        with self.assertRaises(ValueError) as failure:
            canvas.worker(self.root, {"action": "inspect", "source": str(invalid)})
        self.assertNotIn(self.root.name, str(failure.exception))
        args = dict(self.args, **CONDITIONS, confirmed=True, session_id="0" * 32)
        response = mcp.handle(self.root, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "canvas_request", "arguments": args}})
        self.assertTrue(response["result"]["isError"])
        self.assertNotIn(self.root.name, json.dumps(response))

    def test_rgba_verified_and_counted_after_overlap_and_optional_resize(self):
        for fit in (False, True):
            with self.subTest(fit=fit):
                claim = self.claim(self.queue(**CONDITIONS))
                with Image.open(claim["input_image_path"]) as crop:
                    self.assertEqual(crop.tobytes(), self.source.crop((2, 2, 8, 7)).tobytes())
                generated = Image.new("RGBA", (12, 10) if fit else (6, 5), (201, 30, 15, 255))
                if not fit:
                    generated.putpixel((0, 0), (2, 2, 60, 128))  # alpha only
                    generated.putpixel((0, 1), (25, 3, 60, 0))  # hidden RGB only
                    generated.putpixel((0, 2), self.source.getpixel((2, 4)))  # unchanged
                generated.save(self.result)
                if fit:
                    with self.assertRaisesRegex(ValueError, "dimensions"):
                        self.complete(claim)
                done = self.complete(claim, fit)
                evidence = done["completion"]["deterministic_composition"]
                self.assertTrue(evidence["outside_pixels_unchanged"])
                self.assertTrue(evidence["protected_pixels_verified"])
                self.assertEqual(evidence["protected_pixel_count"], 17)
                self.assertEqual(evidence["changed_pixel_count"], 13 if fit else 12)
                self.assertEqual(evidence["result_resized_to_region"], fit)
                self.assertEqual(done["state"]["requests"][-1]["composition"], evidence)
                self.assertNotIn(self.root.name, json.dumps(done))
                masked = self.source.copy()
                path, _ = canvas.image_file(self.root, self.sid, done["result_image_id"])
                with Image.open(path) as output:
                    for y in range(9):
                        for x in range(10):
                            expected = self.source.getpixel((x, y))
                            protected = (3 <= x < 6 and 2 <= y < 5) or (5 <= x < 8 and 4 <= y < 7)
                            if 2 <= x < 8 and 2 <= y < 7 and not protected:
                                expected = generated.getpixel((x - 2, y - 2))
                                masked.putpixel((x, y), (0, 0, 0, 0))
                            self.assertEqual(output.getpixel((x, y)), expected)
                self.assertEqual(evidence["outside_rgba_sha256"], hashlib.sha256(masked.tobytes()).hexdigest())
                self.assertEqual(canvas.image_file(self.root, self.sid, self.image_id)[0].read_bytes(),
                                 (self.root / "source.png").read_bytes())

    def test_saved_protected_and_outside_pixel_tampering_fails(self):
        self.source.crop((2, 2, 8, 7)).save(self.result)
        save = Image.Image.save
        for index, pixel in enumerate(((0, 3), (3, 3))):
            def corrupt(image, *args, **kwargs):
                image.putpixel(pixel, (77, 3, 60, 0))
                save(image, *args, **kwargs)
            with patch.object(Image.Image, "save", corrupt), self.assertRaisesRegex(ValueError, "Pixels"):
                raster_worker.run(dict(action="composite", source=self.root / "source.png",
                                       result=self.result, output=self.root / f"corrupt-{index}.png",
                                       region=REGION, protected_regions=PROTECTED))

    def test_reviewed_request_and_session_tampering_is_rejected(self):
        row = self.queue(**CONDITIONS)
        location, data = canvas.load(self.root, self.sid)
        request = location / data["requests"][0]["request_file"]
        original = canvas.read(request)
        for key, value in (("keep", "changed"), ("check", ""), ("protected_regions", [])):
            canvas.atomic(request, {**original, key: value})
            with self.assertRaisesRegex(ValueError, "changed"):
                self.claim(row)
        canvas.atomic(request, original)
        claim = self.claim(row)
        data = canvas.load(self.root, self.sid)[1]
        data["requests"][0]["protected_regions"] = []
        canvas.atomic(location / "session.json", data)
        self.source.crop((2, 2, 8, 7)).save(self.result)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.complete(claim)

    def test_legacy_request_without_new_fields_stays_claimable(self):
        self.queue()
        location, data = canvas.load(self.root, self.sid)
        row = data["requests"][0]
        path = location / row["request_file"]
        original = canvas.read(path)
        for field in CONDITIONS:
            row.pop(field, None)
            original.pop(field, None)
        canvas.atomic(path, original)
        row["request_sha256"] = canvas.digest(path)
        canvas.atomic(location / "session.json", data)
        claim = self.claim(row)
        self.source.crop((2, 2, 8, 7)).save(self.result)
        evidence = self.complete(claim)["completion"]["deterministic_composition"]
        self.assertEqual(evidence["protected_pixel_count"], 0)
        self.assertNotIn("protected_pixels_verified", evidence)
        self.assertEqual(evidence["changed_pixel_count"], 0)
        self.assertEqual(canvas.digest(path), row["request_sha256"])


if __name__ == "__main__":
    unittest.main()
