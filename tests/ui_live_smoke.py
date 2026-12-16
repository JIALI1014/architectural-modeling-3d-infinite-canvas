# SPDX-License-Identifier: Apache-2.0
"""Optional browser smoke against the real backend using technical rasters.

Run after installing the project and with Node 22+ plus Chromium available:
    python tests/ui_live_smoke.py --output /outside/repository/ui-artifacts
No image model, host application, or user browser profile is used.
"""
import argparse
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from urllib import request as urlrequest

from PIL import Image, ImageDraw
from architectural_canvas import canvas
from architectural_canvas.server import CanvasServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    node = shutil.which("node")
    if not node:
        print(json.dumps({"skipped": True, "reason": "Node.js is unavailable"}))
        return 0
    with tempfile.TemporaryDirectory(prefix="architectural-canvas-live-ui-") as temporary:
        root = Path(temporary)
        session = canvas.create(root, "browser")
        server = CanvasServer(root, session)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            image = Image.new("RGBA", (1000, 500), (20, 24, 20, 255))
            drawing = ImageDraw.Draw(image)
            drawing.rectangle((60, 50, 940, 450), outline=(180, 187, 170), width=5)
            for x in range(170, 940, 110):
                drawing.line((x, 50, x, 450), fill=(140, 156, 145), width=3)
            for y in (160, 250, 340):
                drawing.line((60, y, 940, y), fill=(140, 156, 145), width=3)
            source = root / "technical-source.png"
            image.save(source)
            original_digest = canvas.digest(source)
            body = json.dumps({"data_url": "data:image/png;base64," + base64.b64encode(source.read_bytes()).decode("ascii"), "label": "Technical floor-plan fixture"}).encode()
            request = urlrequest.Request(server.origin + "/api/import", data=body, headers={"Authorization": "Bearer " + server.secret, "Content-Type": "application/json"})
            with urlrequest.urlopen(request, timeout=20) as response:
                source_id = json.load(response)["image_id"]
            region = {"x": 300, "y": 0, "width": 400, "height": 500}
            pending = canvas.request_edit(root, session, source_id, "Technical UI test: compare the supplied gold diagram region. No image model was called.", region,
                protected_regions=[dict(x=460, y=70, width=80, height=300)],
                keep="Retain the central bay", check="Review the mullion spacing")["request"]
            claimed = canvas.claim(root, session, pending["id"], pending["request_sha256"])["request"]
            generated = image.crop((300, 0, 700, 500))
            drawing = ImageDraw.Draw(generated)
            for x in range(0, 400, 35):
                drawing.line((x, 50, x, 450), fill=(210, 181, 116), width=3)
            result_path = root / "technical-result.png"
            generated.save(result_path)
            done = canvas.complete(root, session, pending["id"], pending["request_sha256"], claimed["claim_id"], str(result_path), canvas.digest(result_path))
            assert done["completion"]["deterministic_composition"]["outside_pixels_unchanged"]
            assert canvas.digest(source) == original_digest
            canvas.move(root, session, source_id, 0, 0)
            canvas.move(root, session, done["result_image_id"], 490, 0)
            process = subprocess.run([node, str(Path(__file__).with_name("ui_browser_smoke.cjs")), "--live", "--output=" + str(output)], input=json.dumps({"url": server.origin + "/#token=" + server.secret}), capture_output=True, text=True, encoding="utf-8", timeout=120)
            if process.returncode:
                raise RuntimeError("Independent live UI browser test failed: " + process.stderr.replace(server.secret, "[redacted]"))
            report = json.loads(process.stdout)
            if report.get("skipped"):
                print(json.dumps(report))
                return 0
            saved = canvas.state(root, session)["visual_choices"][source_id]
            assert saved["result_image_id"] == done["result_image_id"]
            assert saved["native_geometry_write_authorized"] is False
            report.update(choice_verified=True, protected_pixels=24000, actual_http_server=True, actual_raster_worker=True, source_unchanged=True, outside_pixels_unchanged=True, model_api_called=False, host_application_called=False, paired_secret_recorded=False)
            (output / "live-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
            return 0
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
