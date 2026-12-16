# Architectural Modeling 3D Infinite Canvas

A local infinite image workspace for architectural 3D modeling workflows.
Capture a view from SketchUp or Rhino, arrange screenshots, select an image
region, describe a design change, and compare the returned image proposal.

**0.2.0-preview · Apache-2.0 · Python 3.11+**

The workspace contains image cards taken from 3D views. It does not contain a
live mesh/BRep editor. A generated visual proposal does not modify the native
model: accept the image direction first, then request native modeling as a
separate operation in your modeling workflow.

[中文使用说明](docs/quickstart-zh.md) · [Agent Skill](skills/architectural-canvas/SKILL.md) · [Worked examples](skills/architectural-canvas/references/architecture-cases.md)

## Revise one detail

Consider an entrance where the canopy looks heavy but the columns and sign are right.

1. Capture the view. Optionally select the target objects in the host first.
   The new adapters record the capture-time selection for later comparison.
2. Draw **Select region** around the canopy, including its edge and local shadow.
   Choose **Protect** and drag over the columns and sign. The striped rectangles
   preserve those exact pixels. **Undo last** removes a lock. **Clear region**
   removes the entire scope, including the locks.
3. Write **Change** (folded metal edge), **Keep** (existing column spacing)
   and **Check** (no doubled seams at either end). Only the pixel locks are
   enforced mechanically. Queue the edit and ask your image-capable AI client
   to process it.
4. In **Review variations**, compare the result with its source or a sibling.
   **Wipe** uses equal-size images. **New variation from source** restores the
   original scope and instructions. **Refine this result** starts a new branch
   from the proposal. Recheck its landmarks. Neither action generates an image.
5. **Choose for modeling brief** saves a local visual preference per source and
   selects a JSON brief for copying. The current client can read the choice via
   `canvas_status`. Verify the live document, selected instances and dimensions
   again before a separately authorized model change.

## What it includes

- Pan and zoom a continuous workspace; move, select and compare image cards.
- Import, drop or paste single-frame PNG/JPEG images.
- Mark one edit rectangle and up to eight protected rectangles in source pixels.
- Review same-source alternatives and check how many pixels actually changed.
- Queue, claim and complete image-edit requests with source/result hashes.
- Keep originals. Regional composition preserves RGBA pixels outside the
  selected rectangle; resizing a result to the rectangle is explicit.
- Localhost-only HTTP service, session credentials and persistent image files.
- Seven stdio MCP tools for an AI client with a real image-editing capability.
- Optional lightweight SketchUp/Rhino window and viewport-capture adapters.
- Standalone Python packaging; no dependency on the complete ArchJIA install.

No AI account, paid image generation, model weights, CAD host, runtime binary
or general native-code execution bridge is bundled. The server does not inject
messages into a chat or silently start a model API call.

## Quick start

Install Python 3.11 or newer, then open a terminal in the extracted source:

```sh
python -m venv .venv
```

Activate the environment:

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

```sh
# macOS / Linux
source .venv/bin/activate
```

Install and start the canvas:

```sh
python -m pip install .
architectural-canvas serve --application browser --open-browser
```

Keep the foreground process running. Its local connector file contains the
session credential: do not upload it or share its private browser URL.
Sessions are stored in the per-user application-data directory, outside this
source tree. Use `--data-dir` on each command to select another private data
directory. A foreground server stops with Ctrl+C.

For a background session:

```sh
architectural-canvas open --application browser --open-browser
architectural-canvas status
architectural-canvas close --session-id SESSION_ID
```

Restarting a closed/stopped service does not silently restore an old listener.
Keep images, start a new session and import the saved images when needed.

## SketchUp and Rhino

Start a session for the host:

```sh
architectural-canvas open --application sketchup
# or:
architectural-canvas open --application rhino
```

Load the returned `connector.json` through the optional host adapter. The
adapter opens the canvas in a native window and sends the current viewport
using its **Capture viewport** command. The canvas itself does not remotely
drive the host: use the host command to capture another view.

See [native adapter installation](docs/native-adapters.md) for the exact
commands. Adapters read the current document and do not create or modify model
geometry. Captures are plugin-reported observations, not persistent live-host
certification or remote attestation.

The adapter source targets SketchUp HtmlDialog and Rhino 8 Windows Eto/
Python 3. This extracted release has not been certified through complete real
host GUI tests; SDK doubles and source checks are labeled separately. Browser
use and imported images do not require either commercial application.

## Agent Skill

The [standalone skill](skills/architectural-canvas/SKILL.md) uses the seven
`canvas_*` tools below. Copy the complete `skills/architectural-canvas` directory
to the skills directory of a compatible client. A skills-only download needs
the matching service and MCP configuration as well. A wheel installation places
copies of the skill, adapters and guides under `share/architectural-canvas`
in the installation prefix. It never modifies client settings or host plugins.

The [full ArchJIA skill](https://github.com/JIALI1014/archjia/tree/main/skills/archjia-design-canvas)
uses its own `archjia_canvas_*` tools. Check the live schema before using a
field from this standalone project. The two services have separate sessions.

## Current AI client / MCP

Install the package into the environment your MCP client will use. Example
configuration; replace the executable with that environment's absolute path:

```json
{
  "mcpServers": {
    "architectural-canvas": {
      "command": "/absolute/path/to/venv/python",
      "args": ["-m", "architectural_canvas", "mcp"]
    }
  }
}
```

The stdio server exposes `canvas_open`, `canvas_status`, `canvas_import`,
`canvas_request`, `canvas_claim`, `canvas_complete` and `canvas_close`.
Read the actual `tools/list` schemas; write tools require `confirmed: true`.

1. Import or capture an image; select it or draw a region and submit a prompt.
2. In your current AI conversation, ask it to read and process that canvas task.
3. The client checks that a real image editor is available, reads the actual
   input and claims the request before invoking that tool.
4. It completes the request with the real saved image path and SHA-256.
5. The canvas adds a result card without replacing the original.

Example: “Preserve the camera and building massing. Change only the selected
entrance canopy to champagne metal and transparent glass. Return an image
proposal; do not modify the native model.”

A text-only API is not an image editor. If an actual image tool is unavailable,
keep the request pending; do not substitute a copied original or test fixture.
No paid request is automatically replayed after an uncertain response.

## Tests and scope

```sh
python -m unittest discover -s tests -p "test_*.py" -v
python -m unittest discover -s tests -p "ui_*.py" -v
```

UI logic checks use Node.js when available. GitHub CI tests installation and
the HTTP/raster/MCP behavior on Windows and Linux with Python 3.11 and 3.13;
it does not launch SketchUp or Rhino. Technical fixtures are not AI generation
or native-host acceptance evidence. See the actual Actions result for the
tested revision, rather than treating a workflow file as a passing run.

This preview is experimental. Camera/geometry consistency,
constructability and engineering dimensions require separate native-model
verification. Large image requests have explicit limits; this is a local
single-user service, not an Internet-hosted collaboration server.

## License and sources

[Apache-2.0](LICENSE), with source attribution in [NOTICE](NOTICE),
[modifications](MODIFICATIONS.md) and [provenance](PROVENANCE.json). This
project extracts the screenshot-design canvas introduced in ArchJIA
0.8.0-preview. It does not redistribute the full original workflow or rename
third-party authorship. Pillow and development tools retain their own terms;
see [third-party notes](THIRD_PARTY_NOTICES.md).

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) ·
[Changelog](CHANGELOG.md)
