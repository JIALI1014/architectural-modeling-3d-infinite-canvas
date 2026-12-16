# SPDX-License-Identifier: Apache-2.0
"""Minimal stdio MCP server; current image tools are supplied by the client."""
import base64
import json
from pathlib import Path
import sys

from . import __version__, canvas
from .cli import open_session
from .raster_worker import MAX_PROTECTED_REGIONS
from .schema import validate_arguments


def tools():
    key = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
    sha = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    region = {"type": "object", "additionalProperties": False, "properties": {k: {"type": "integer", "minimum": 1 if k in ("width", "height") else 0, "maximum": 8192} for k in ("x", "y", "width", "height")}, "required": ["x", "y", "width", "height"]}
    def item(name, description, props, required, write=True, **constraints):
        return {"name": "canvas_" + name, "description": description,
                "inputSchema": {"type": "object", "additionalProperties": False,
                                "properties": {**props, **({"confirmed": {"const": True}} if write else {})},
                                "required": [*required, *(["confirmed"] if write else [])], **constraints},
                "annotations": {"readOnlyHint": not write, "destructiveHint": False, "openWorldHint": False}}
    return [
        item("open", "Start/reuse a local image-design canvas. No modeling host is launched and no model API is called. Load the returned connector file in an optional native plugin.",
             {"application": {"enum": ["browser", "sketchup", "rhino"]}, "session_id": key, "open_browser": {"type": "boolean"}}, []),
        item("status", "Read sessions or private cards, paths, capture-time IDs and visual_choices by source. Choices never authorize model writes. A saved capture does not certify a live modeling connection.", {"session_id": key}, [], False),
        item("import", "Import one actual saved PNG/JPEG into an existing canvas. This does not read or change native geometry.",
             {"session_id": key, "path": {"type": "string", "minLength": 1, "maxLength": 4096}, "label": {"type": "string", "maxLength": 120}}, ["session_id", "path"]),
        item("request", "Queue an image edit and optional crop in original image pixels. Use a real image-editing tool available to the current client.",
             {"session_id": key, "image_id": key, "prompt": {"type": "string", "minLength": 1, "maxLength": 4000},
              "region": region,
              "protected_regions": {"type": "array", "items": region, "maxItems": MAX_PROTECTED_REGIONS,
                                    "description": "Rectangles in full source pixels inside region. Overlaps are allowed. Leave at least one pixel editable."},
              "keep": {"type": "string", "maxLength": canvas.MAX_CONDITION_LENGTH, "description": "What the image editor should preserve."},
              "check": {"type": "string", "maxLength": canvas.MAX_CONDITION_LENGTH, "description": "Acceptance criteria for reviewing the result."}},
             ["session_id", "image_id", "prompt"],
             anyOf=[{"required": ["region"]}, {"properties": {"protected_regions": {"maxItems": 0}}}]),
        item("claim", "Claim a pending unchanged request before a real image edit. Claimed and completed requests cannot automatically replay.",
             {"session_id": key, "request_id": key, "request_sha256": sha}, ["session_id", "request_id", "request_sha256"]),
        item("complete", "Register a real saved image-tool result with exact hashes. Region compositing preserves all outside and protected pixels. No image model or native model is called here.",
             {"session_id": key, "request_id": key, "request_sha256": sha, "claim_id": key, "result_path": {"type": "string", "minLength": 1, "maxLength": 4096}, "result_sha256": sha, "fit_to_region": {"type": "boolean"}},
             ["session_id", "request_id", "request_sha256", "claim_id", "result_path", "result_sha256"]),
        item("close", "Stop this exact local canvas service while preserving cards and requests. Does not close or save a modeling host.", {"session_id": key}, ["session_id"]),
    ]


CATALOG = tools()
SCHEMAS = {row["name"]: row["inputSchema"] for row in CATALOG}


def call(root, name, args):
    if name not in SCHEMAS:
        raise ValueError("Unknown canvas tool")
    validate_arguments(args, SCHEMAS[name])
    sid = args.get("session_id")
    if name == "canvas_open":
        return open_session(root, args.get("application", "browser"), sid, args.get("open_browser", False))
    if name == "canvas_status":
        return canvas.state(root, sid, private=True) if sid else {"ok": True, "sessions": canvas.sessions(root)}
    if name == "canvas_import":
        path = Path(args["path"])
        if not path.is_absolute() or not path.is_file() or canvas.linked(path) or not 0 < path.stat().st_size <= canvas.MAX_IMAGE_BYTES:
            raise ValueError("Select an absolute regular PNG/JPEG file no larger than 16 MiB")
        info = canvas.worker(root, {"action": "inspect", "source": str(path)})
        return canvas.import_data(root, sid, "data:" + info["mime"] + ";base64," + base64.b64encode(path.read_bytes()).decode(), args.get("label", path.name))
    if name == "canvas_request":
        return canvas.request_edit(root, sid, args["image_id"], args["prompt"], args.get("region"),
                                   protected_regions=args.get("protected_regions", []),
                                   keep=args.get("keep", ""), check=args.get("check", ""))
    if name == "canvas_claim":
        return canvas.claim(root, sid, args["request_id"], args["request_sha256"])
    if name == "canvas_complete":
        return canvas.complete(root, sid, args["request_id"], args["request_sha256"], args["claim_id"], args["result_path"], args["result_sha256"], args.get("fit_to_region", False))
    return canvas.close(root, sid)


def handle(root, message):
    def error(ident, code, text):
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": text}}
    if not isinstance(message, dict):
        return error(None, -32600, "JSON-RPC message must be an object")
    ident, method = message.get("id"), message.get("method")
    if "id" in message and not (ident is None or type(ident) in (str, int)):
        return error(None, -32600, "JSON-RPC id must be a string, integer or null")
    if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return error(ident, -32600, "Invalid JSON-RPC envelope")
    if "params" in message and not isinstance(message["params"], dict):
        return error(ident, -32602, "params must be an object")
    if "id" not in message:
        return None
    params = message.get("params", {})
    def reply(result):
        return {"jsonrpc": "2.0", "id": ident, "result": result}
    if method == "initialize":
        version = params.get("protocolVersion")
        if version is not None and not isinstance(version, str):
            return error(ident, -32602, "protocolVersion must be a string")
        versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        return reply({"protocolVersion": version if version in versions else versions[0],
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "architectural-modeling-3d-infinite-canvas", "version": __version__},
                      "instructions": "Image canvas for 3D modeling discussion. Inspect images and the requested region, claim once, use an actual image editor available to this client, then complete with the real saved file and digest. No hidden provider API and no native geometry writes. Do not replay uncertain image generation."})
    if method == "ping":
        return reply({})
    if method == "tools/list":
        return reply({"tools": CATALOG})
    if method != "tools/call":
        return error(ident, -32601, "Unknown method")
    try:
        result = call(root, params.get("name"), params.get("arguments", {}))
        failed = result.get("ok") is False
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Canvas operation failed. Check the local session files."
        result, failed = {"ok": False, "error": message, "automatic_replay": False, "native_model_modified": False}, True
    return reply({"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, allow_nan=False)}], "structuredContent": result, "isError": failed})


def serve(root):
    def unique_pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = value
        return result
    def reject_constant(value):
        raise ValueError("Non-finite JSON number")
    for line in iter(lambda: sys.stdin.buffer.readline(24 * 1024 * 1024 + 1), b""):
        try:
            if len(line) > 24 * 1024 * 1024:
                raise ValueError("Message exceeds size limit")
            response = handle(root, json.loads(line, object_pairs_hook=unique_pairs, parse_constant=reject_constant))
        except (ValueError, UnicodeError) as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        if response is not None:
            # ASCII escapes are valid UTF-8 JSON and remain safe when a client
            # starts Python with an ASCII or legacy Windows stdout encoding.
            sys.stdout.write(json.dumps(response, ensure_ascii=True, allow_nan=False) + "\n")
            sys.stdout.flush()
