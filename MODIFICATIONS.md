# Source and modifications

The screenshot-design canvas was introduced in ArchJIA 0.8.0-preview. This
repository extracts that feature instead of republishing the full workflow.
The original Apache-2.0 attribution is retained in LICENSE and NOTICE.

- Adapted session/image/request/claim/completion logic from
  `core/design_canvas.py`.
- Adapted the authenticated local HTTP service from
  `core/design_canvas_server.py` and raster operations from
  `core/design_canvas_worker.py`.
- Adapted the image-card UI from `assets/design-canvas/index.html`, translating
  it to English and using the standalone product name.
- Replaced bundled-runtime paths, the large workflow catalogue and original
  native client dependencies with an installable Python package and focused
  command-line/MCP entry points.
- Added narrowly scoped SketchUp/Rhino view-capture adapters. They do not
  expose a general remote script executor or write native model geometry.

The 0.2.0 preview further adapts the session store, local server, raster
worker, MCP schemas, embedded panel and regression tests. It adds bounded
preservation masks, verified review preferences and read-only selection
snapshots in the capture adapters. The standalone skill and Chinese guide
describe this release. PROVENANCE.json continues to identify the original
upstream inputs.

The full ArchJIA repository, third-party engines, model weights, runtime
executables, historical source archives, models, recordings and credentials
are outside this distribution. The original full workflow remains a separate
project; its broader publication review does not certify this subset and is
not represented here as completed.
