# SPDX-License-Identifier: Apache-2.0
"""Standalone entrypoints; credentials and images default to a user data directory."""
import argparse
import json
import os
from pathlib import Path
import sys
import webbrowser

from . import __version__, canvas


def default_data_dir():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "ArchitecturalModeling3DCanvas"


def data_directory(value=None):
    root = Path(value).expanduser().resolve() if value else default_data_dir().resolve()
    try:
        root.mkdir(parents=True, mode=0o700, exist_ok=False)
    except FileExistsError:
        if not root.is_dir():
            raise ValueError("The data directory path is not a directory") from None
        # Existing directories may belong to the user or another application;
        # do not change their permissions, including after a creation race.
    return root


def open_session(root, application="browser", session_id=None, open_browser=False):
    session_id = session_id or canvas.create(root, application)
    location, session = canvas.load(root, session_id)
    if session["application"] != application:
        raise ValueError("Session application differs from the requested application")
    canvas.start(root, session_id)
    origin, _ = canvas.endpoint(root, session_id)
    if open_browser:
        webbrowser.open(canvas.private_url(root, session_id))
    return {"ok": True, "session_id": session_id, "application": application,
            "origin": origin, "connector_file": str(location / "connector.json"),
            "browser_open_requested": open_browser, "native_host_opened": False,
            "native_model_modified": False, "model_api_called": False,
            "next_step": "Import an image, or load connector.json from the SketchUp/Rhino plugin and use its Capture viewport menu."}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="architectural-canvas", description="Architectural Modeling 3D Infinite Canvas")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "open"):
        sub = subs.add_parser(name)
        sub.add_argument("--data-dir", type=Path)
        sub.add_argument("--application", choices=("browser", "sketchup", "rhino"), default="browser")
        sub.add_argument("--session-id")
        sub.add_argument("--open-browser", action="store_true")
    for name in ("mcp", "status", "close"):
        sub = subs.add_parser(name)
        sub.add_argument("--data-dir", type=Path)
        if name == "status":
            sub.add_argument("--session-id")
        elif name == "close":
            sub.add_argument("--session-id", required=True)
    args = parser.parse_args(argv)
    root = data_directory(args.data_dir)
    if args.command == "mcp":
        from .mcp import serve
        serve(root)
        return 0
    try:
        if args.command == "serve":
            from .server import serve
            sid = args.session_id or canvas.create(root, args.application)
            _, session = canvas.load(root, sid)
            if session["application"] != args.application:
                raise ValueError("Session application differs from the requested application")
            def ready(server, connector):
                print(json.dumps({"ok": True, "session_id": sid, "application": args.application,
                                  "origin": server.origin, "connector_file": str(connector),
                                  "credential_printed": False, "model_api_called": False}), flush=True)
                if args.open_browser:
                    webbrowser.open(server.origin + "/#token=" + server.secret)
            serve(root, sid, on_ready=ready)
            return 0
        if args.command == "open":
            result = open_session(root, args.application, args.session_id, args.open_browser)
        elif args.command == "status":
            result = canvas.state(root, args.session_id, private=True) if args.session_id else {"ok": True, "sessions": canvas.sessions(root)}
        else:
            result = canvas.close(root, args.session_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error), "automatic_replay": False}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
