# SPDX-License-Identifier: Apache-2.0
"""Capture-time selection observations from SDK doubles and synthetic PNGs only."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import UUID

from PIL import Image
from architectural_canvas import canvas, mcp


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rhino_selection", ROOT / "adapters/rhino/architectural_canvas.py")
rhino = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rhino)
DOCUMENT = dict(title="Selection fixture", process_id=85, document_id="85:19")
GUID_A = "aaaaaaaa-1234-4321-8000-aaaaaaaaaaaa"
GUID_B = "bbbbbbbb-4321-1234-8000-bbbbbbbbbbbb"


def png():
    stream = io.BytesIO()
    Image.new("RGB", (12, 10), (82, 159, 222)).save(stream, format="PNG")
    return stream.getvalue()


class RhinoSelectionTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(schema_version=rhino.SCHEMA, application="rhino",
                           origin="http://127.0.0.1:12345", session_id="a" * 32, token="b" * 64)
        self.ids = [GUID_B.upper(), GUID_A.upper()]
        selected = Mock(side_effect=lambda *flags: [SimpleNamespace(Id=i) for i in self.ids])
        view = SimpleNamespace(ActiveViewport=SimpleNamespace(Size=SimpleNamespace(Width=12, Height=10)))
        self.doc = SimpleNamespace(Name="Fixture", RuntimeSerialNumber=19, Views=SimpleNamespace(ActiveView=view),
                                   Objects=SimpleNamespace(GetSelectedObjects=selected))
        self.bitmap = SimpleNamespace(Dispose=Mock())
        self.capture = Mock(return_value=self.bitmap)
        self.sdk = SimpleNamespace(RhinoDoc=SimpleNamespace(ActiveDoc=self.doc),
                                   Display=SimpleNamespace(ViewCapture=lambda: SimpleNamespace(CaptureToBitmap=self.capture)))

    def payload(self):
        return rhino.capture_payload(self.config, self.sdk, lambda image: png())

    def test_whole_object_ids_are_sorted_lowercase_and_bound_to_capture(self):
        self.capture.side_effect = lambda view: self.ids.reverse() or self.bitmap
        payload = self.payload()
        self.assertEqual(payload["document"], payload["document_after"])
        self.assertEqual(payload["document"]["selection"], [GUID_A, GUID_B])
        calls = self.doc.Objects.GetSelectedObjects.call_args_list
        self.assertGreaterEqual(len(calls), 2)
        self.assertTrue(all(call.args == (False, False) for call in calls))
        self.bitmap.Dispose.assert_called_once_with()
        self.ids.clear()
        self.assertNotIn("selection", rhino.document_info(self.doc))

    def test_selection_change_discards_capture_and_disposes_bitmap(self):
        def switch_selection(view):
            self.ids[:] = [GUID_A]
            return self.bitmap
        self.capture.side_effect = switch_selection
        with self.assertRaisesRegex(rhino.AdapterError, "selection"):
            self.payload()
        self.bitmap.Dispose.assert_called_once_with()

    def test_selection_limit_is_checked_before_capture_without_truncation(self):
        self.ids = [UUID(int=i) for i in range(1, 129)]
        self.assertEqual(rhino.document_info(self.doc)["selection"], [str(i) for i in self.ids])
        self.ids.append(UUID(int=129))
        with self.assertRaisesRegex(rhino.AdapterError, "128"):
            self.payload()
        self.capture.assert_not_called()


class SelectionCaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="canvas-selection-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sessions = {app: canvas.create(self.root, app) for app in ("sketchup", "rhino")}
        self.data_url = "data:image/png;base64," + base64.b64encode(png()).decode("ascii")

    def capture(self, app, before, after):
        sid = self.sessions[app]
        return canvas.native_capture(self.root, sid, app, sid, before, after, self.data_url)

    def test_public_counts_and_hashes_private_capture_and_persisted_evidence(self):
        for app, ids in (("rhino", [GUID_A, GUID_B]), ("sketchup", ["11/22/33", "11/22/44"])):
            with self.subTest(app=app):
                sid = self.sessions[app]
                doc = dict(DOCUMENT, selection=ids)
                result = self.capture(app, doc, dict(doc))
                public = result["state"]
                image = public["images"][0]
                self.assertEqual(image["selection_count"], len(ids))
                digest = hashlib.sha256(canvas.encoded([app, doc])).hexdigest()
                self.assertEqual(image["selection_sha256"], digest)
                self.assertEqual(public["host"]["document"], DOCUMENT)
                self.assertNotIn("capture_document", image)
                self.assertNotIn("source_document", image)
                self.assertNotIn(self.root.name, json.dumps(result))
                for identifier in ids:
                    self.assertNotIn(identifier, json.dumps(result))
                self.assertFalse(result["native_model_modified"])
                self.assertFalse(public["host"]["connected"])
                status = mcp.call(self.root, "canvas_status", {"session_id": sid})
                self.assertEqual(status["images"][0]["capture_document"], doc)
                location = canvas.folder(self.root, sid)
                record = canvas.read(location / "evidence" / (image["id"] + ".json"))
                self.assertEqual(record["document_before"], doc)
                self.assertEqual(record["document_after"], doc)
                self.assertFalse(record["native_geometry_write_requested"])

    def test_same_leaf_under_different_instances_and_documents_stays_distinct(self):
        sid = self.sessions["sketchup"]
        first = dict(DOCUMENT, selection=["14/22/33"])
        docs = [first, dict(first, selection=["15/22/33"]), dict(first, document_id="85:20")]
        for doc in docs:
            result = self.capture("sketchup", doc, dict(doc))
        images = result["state"]["images"]
        self.assertEqual(len({image["sha256"] for image in images}), 1)
        self.assertEqual(len({image["selection_sha256"] for image in images}), 3)
        # Queue from the first card while a different document was reported last.
        request = canvas.request_edit(self.root, sid, images[0]["id"], "Fixture request")
        self.assertNotIn(first["selection"][0], json.dumps(request))
        private = canvas.state(self.root, sid, private=True)
        self.assertEqual([image["capture_document"] for image in private["images"]], docs)
        path = Path(private["requests"][0]["request_path"])
        self.assertEqual(canvas.digest(path), request["request"]["request_sha256"])
        self.assertEqual(canvas.read(path)["source_document"], first)

    def test_legacy_view_only_capture_and_plain_import_have_no_selection(self):
        for app, sid in self.sessions.items():
            with self.subTest(app=app):
                self.capture(app, DOCUMENT, dict(DOCUMENT))
                canvas.import_data(self.root, sid, self.data_url)
                old, plain = canvas.state(self.root, sid, private=True)["images"]
                self.assertEqual(old["capture_document"], DOCUMENT)
                self.assertNotIn("capture_document", plain)
                for image in (old, plain):
                    self.assertNotIn("selection_sha256", image)
                    self.assertNotIn("selection_count", image)

    def test_valid_cardinality_and_depth_boundaries(self):
        cases = (("rhino", [str(UUID(int=i)) for i in range(1, 129)]),
                 ("sketchup", sorted(str(i) for i in range(1, 129))),
                 ("sketchup", ["/".join(["8" * 20] * 32)]))
        for app, ids in cases:
            doc = dict(DOCUMENT, selection=ids)
            result = self.capture(app, doc, dict(doc))
            self.assertEqual(result["state"]["images"][-1]["selection_count"], len(ids))

    def assert_no_artifacts(self, app):
        sid = self.sessions[app]
        state = canvas.state(self.root, sid)
        self.assertFalse(state["images"])
        self.assertNotIn("document", state["host"])
        for name in ("images", "evidence"):
            self.assertFalse(list((canvas.folder(self.root, sid) / name).iterdir()))

    def test_invalid_selection_formats_order_and_limits_are_rejected_before_import(self):
        malformed = {
            "rhino": [[GUID_A.upper()], [str(UUID(int=0))], [GUID_A[:-1]], ["11/22/33"],
                      [GUID_A, GUID_A], [GUID_B, GUID_A], [str(UUID(int=i)) for i in range(1, 130)]],
            "sketchup": [["0"], ["-1"], ["01"], ["1/0/2"], ["1//2"], ["1/"], ["/2"], ["2/../3"],
                         ["8" * 21], ["/".join(["1"] * 33)], [GUID_A], ["1", "1"], ["2", "1"],
                         sorted(str(i) for i in range(1, 130))],
        }
        for app, values in malformed.items():
            for value in [None, [], {}, "1", [None], [True], [42], [" "], *values]:
                doc = dict(DOCUMENT, selection=value)
                with self.subTest(app=app, value=value), self.assertRaises(ValueError):
                    self.capture(app, doc, dict(doc))
            self.assert_no_artifacts(app)

    def test_missing_or_changed_selection_and_document_are_rejected(self):
        for app, left, right in (("sketchup", "11/22/33", "12/22/33"), ("rhino", GUID_A, GUID_B)):
            doc = dict(DOCUMENT, selection=[left])
            for other in (DOCUMENT, None, dict(doc, selection=[right]), dict(doc, process_id=86),
                          dict(doc, document_id="85:20"), dict(doc, title="Changed"), dict(doc, path="fixture"),
                          {k: value for k, value in doc.items() if k != "document_id"}):
                for before, after in ((doc, other), (other, doc)):
                    with self.subTest(app=app, other=other), self.assertRaises(ValueError):
                        self.capture(app, before, after)
            self.assert_no_artifacts(app)


if __name__ == "__main__":
    unittest.main()
