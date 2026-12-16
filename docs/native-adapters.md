# Native viewport adapters

The standalone canvas works in a browser with imported PNG/JPEG files. The optional adapters below add a dedicated window and **capture the current viewport** in an already open model. They do not install ArchJIA, reuse its paired bridge, save a model, or execute modeling code.

The intended native targets are **SketchUp 2025** and **Rhino 8 on Windows**. These extracted adapters have contract and SDK-double tests; they have not been certified by a new end-to-end native installation or GUI test in this standalone project. A previously tested ArchJIA installation is not proof that this independent adapter is loaded. Other host versions need separate testing.

## Start a session

First install this Python project and its declared dependencies as described in the main README. For SketchUp:

```text
architectural-canvas serve --application sketchup
```

For Rhino:

```text
architectural-canvas serve --application rhino
```

The CLI displays the session's `connector.json` path. The server and session data belong in your user data directory or an explicitly selected data directory, outside the source checkout. Keep the service running while the native window is open.

The connector is a local capability file with `schema_version`, `application`, `origin`, `session_id` and `token`. It is **not a model API key**. Never commit or share its contents, put it in an Issue, or record it in a video. Use the file picker to choose its path; no JSON contents need to be pasted into the host's console. A newly started session has its own file and needs to be selected again.

## SketchUp

1. Place `adapters/sketchup/architectural_canvas.rb` in your own SketchUp 2025 Plugins directory, or ask SketchUp's Ruby Console to load this reviewed local Ruby file once. The file is a standalone source adapter, not a signed RBZ or an Extension Warehouse product. Do not overwrite another extension.
2. In the currently opened model, use **Extensions → Architectural Modeling 3D Infinite Canvas → Choose connector JSON…** and choose the SketchUp session's connector.
3. Choose **Open canvas window**. This uses SketchUp's `UI::HtmlDialog` and the existing loopback service.
4. Set the desired native viewport normally, then choose **Capture current viewport** from the same extension menu. A PNG is uploaded to the selected local session and appears as an image card. The current view's aspect ratio is preserved, with a longest edge capped at 2048 pixels.
5. Import/arrange/select images and queue an image-edit request in the canvas. Ask your current AI client to read that request and use its actual image-editing tool. The adapter does not call a model provider.

The capture code executes from the host menu on SketchUp's UI thread. It compares the native document observation before and after capture. Its uniquely generated temporary PNG is removed after the request attempt; it does not delete, replace or save the user's model. Closing the canvas window does not stop the Python service.

## Rhino

1. Open the intended document in Rhino 8 Windows and use the Python 3 mode of **ScriptEditor** to open and run `adapters/rhino/architectural_canvas.py`. Do not run it with system Python; the SDK and Eto window live inside Rhino. This is a script adapter, not an installed `.rhp` plugin.
2. A floating **Architectural Modeling 3D Infinite Canvas** window appears. The script marshals window creation to Rhino's UI thread and retains the form through Rhino's script context.
3. Choose **Choose connector JSON…** and select the Rhino session's connector. The window checks the running session and loads its page in an Eto WebView.
4. Arrange the desired model view and click **Capture current viewport** in the native window's toolbar. The adapter calls `Rhino.Display.ViewCapture.CaptureToBitmap`, preserves the viewport aspect ratio, encodes the bitmap in memory and uploads it to the local session.
5. If the native WebView cannot load, use the browser-based canvas and import a manually exported viewport PNG. That fallback is not a claim that the native window works on the current machine.

The capture does not change the camera, render mode, geometry, materials or saved file. It observes the active document's runtime identity before and after capture; the PNG still represents only that capture time. It disposes the native bitmap after use. Closing the floating form does not save or close the model or the Python service.

## Direction of data and evidence

```text
SketchUp / Rhino current view
    → native PNG capture
    → authenticated local /api/native-capture
    → source image card
    → current client's explicit image-edit task
    → a new result image card
```

The first standalone adapter sends images **from the host to the canvas**. The web page cannot issue an arbitrary command back into SketchUp/Rhino and does not offer a general modeling bridge. The canvas's capture guidance points you to the native menu or toolbar; it is not a secretly disconnected “capture” button.

The endpoint records this as `native_capture_reported`: the sender supplied a before/after document observation with the local capability. That token is not cryptographic authentication of a signed host executable, a continuous live link, or proof that external plugins did not modify a model. The captured image is not CAD geometry, an object selection, or a model revision.

Only after accepting a visual proposal should you separately request a native model edit using a tool that actually supports that edit. This standalone project does not implement that second step. Images and numerical quality checks do not certify structural or regulatory compliance.

## Optional object references in 0.2

Select the intended objects in the model before capture to attach a read-only
observation. Clear the selection for a view-only capture. Each selected view
records up to 128 references. The public card shows a count and fingerprint.
The local private MCP status includes the capture document and optional
selection. Keep the session directory private. A reported selection or document
change across a capture aborts that capture. A later change can go unnoticed
until the next capture or independent inspection.

- SketchUp combines the [active instance path](https://ruby.sketchup.com/Sketchup/Model.html#active_path-instance_method)
  with each [persistent ID](https://ruby.sketchup.com/Sketchup/Entity.html#persistent_id-instance_method).
  A path may contain up to 32 IDs. Editing a shared definition can affect other
  instances even when the full paths differ.
- Rhino reports whole objects from [GetSelectedObjects](https://developer.rhino3d.com/api/rhinocommon/rhino.docobjects.tables.objecttable/getselectedobjects).
  A surface point or pixel does not select a specific face.
- Matching references do not prove that geometry, camera or materials are unchanged.
  Reinspect those independently in a native workflow before proposing a model edit.

Update both service and adapter together. Older capture clients can supply
view-only observations. New selection metadata requires the updated service.

## Failure and recovery

- A connector for the other application, a remote hostname, URL query, redirect, malformed ID/token or unexpected response is rejected. Native requests use the exact loopback origin and bypass environment proxies.
- Capture sends PNG data and a bounded document title/process/runtime identifier, not the native model file or its disk path.
- Local requests have short timeouts and no automatic replay. If an upload's response is lost, inspect the current canvas cards before capturing again; the first image may already have arrived.
- A stopped/restarted server or a changed session requires a new connector selection. Do not edit credentials or reuse a dead port to force recovery.
- A license/login dialog, unavailable SDK/WebView, a hidden/minimized host or no open document is an actual precondition failure, not a successful connection.

The app, plugin installation, native window, capture, image editing and model editing are distinct stages. Report only what was actually observed for the current document.
