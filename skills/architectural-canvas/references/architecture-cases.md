# Local revisions in architectural images

## Worked example with overlapping protections

> 门头只换成浅灰色折板，字牌和右边的柱子一个像素也别动。三块板的分缝位置要对得上。先帮我把要求写好。

The user wants a brief. Reply in Chinese without queuing or generating. For example, “只换门头三块板的表面。字牌和右侧立柱单独设保护区，框外保持原样。验收时看两条板缝能否接上原来的端点，再核对字牌和柱子的像素。”

Suppose the user later requests a canvas task and the reviewed source measures 1800 × 1200 px. The following is an illustrative `canvas_request` fragment. Derive the coordinates from the actual image and add its `session_id`, `image_id` and the authorized write flag `confirmed: true`.

```json
{
  "region": {"x": 420, "y": 510, "width": 720, "height": 300},
  "protected_regions": [
    {"x": 920, "y": 560, "width": 160, "height": 48},
    {"x": 1040, "y": 510, "width": 48, "height": 300}
  ],
  "prompt": "只把入口门头三块面板改为浅灰色哑光金属折板，沿用原来的折边和受光方向。",
  "keep": "字牌和右侧立柱的像素保持原样。保留三块面板、两条分缝、上下边线和现有透视。",
  "check": "逐一核对两条分缝的四个端点与原图重合。上下边线在选区边缘连续。保护区内和选区外均无像素变化。"
}
```

- The editor gets a 720 × 300 crop. The sign begins at (500, 50) **in the crop**. Keep (920, 560) in the canvas request. If the editor takes a local mask, subtract the region origin only when constructing that mask.
- The sign overlaps the column by 40 × 48 pixels. Their union covers 160 × 48 + 48 × 300 − 40 × 48 = **20,160** pixels. At most **195,840** of the 216,000 crop pixels may change. The actual count comes from the receipt.
- Check the four joint endpoints on the final full-size card against the source. Protected pixels can match perfectly while a line breaks where it meets the column. If one endpoint is obscured, report it as unverified. Do not infer a physical tolerance from a screenshot.

## Adapt the brief to the view

Choose observable criteria from the actual design. Use these examples only where the corresponding features exist.

| Target | Anchor the selection to | Check in the finished view |
| --- | --- | --- |
| Entrance canopy | Wall contacts, door head, outer tip and existing shade | Both ends still meet their supports. The shadow terminates naturally and no new post blocks a door. |
| Window infill or curtain wall | One bay between floor edges, mullion centerlines and returns | Count panes. Trace verticals across the spandrel. Check that reflections follow the adjacent glass. |
| Roof edge or pitched roof | Eave ends, ridge, parapet steps and background silhouette | Compare peak count and outline. Inspect the sky edge for doubled profiles and clipped overhangs. |
| Historic frontage | Existing opening reveals, carved trim and signage | Retain the original arch count and lettering. Inspect corners for invented ornament or erased weathering. |
| Atrium or small interior | Ceiling grid, column faces, visible lights and floor joints | Trace an axis to its vanishing point. Check fixture count, reflected light and transitions around columns. |
| Courtyard, terrace or street | Thresholds, paving joints, planting edges and foreground occluders | Follow paving scale into depth. Check visible path continuity, trunk contacts and railing edges. |
| Elevation or section | Grid intersections, datum lines and annotations | Compare line endpoints, labels and opening counts. Treat changed drawing marks as visual annotations only. |

### When a rectangle is a poor fit

- **Curved boundary.** Protect rectangular areas that must stay exact. A written instruction cannot guarantee an arbitrary contour. If the rectangles cannot isolate it, narrow the edit or explain the remaining uncertainty and seek agreement on the scope.
- **Two separated details.** Avoid exposing a large unrelated middle area. For two changes in one final image, apply the second authorized change to the verified first result, protecting any overlap. For independent proposals, start both from the same source.
- **New shadows beyond the selection.** Show where the current boundary would cut off the effect. Offer a smaller projection or a wider authorized rectangle. Keep the user's original boundary until resolved.

## Distinguish alternatives from revisions

> 用同一张原图看两版。A 用深灰铝板，B 用暖灰陶板，别改窗洞。

> B 的颜色可以，接下来只把最左边一块板做窄一点。

For the first turn, compare the two finishes on the same base with identical opening constraints. Link A and B to their respective request and result IDs. For the second, start from B's completed card, trace the leftmost joint and its neighbors, and check whether narrowing a panel would require changing a second panel. Resolve any conflict with fixed openings or a strict one-panel limit before editing.

## After the user accepts a direction

“效果可以” accepts the visual direction. If the user also asks to model it, pass the chosen card, the intended change, unchanged neighbors and any unresolved dimensions to a separate native workflow. Trace `parent_id` to the original capture because later cards may lack capture metadata.

If present, read `capture_document` from that source card. Its `title`, `process_id`, `document_id` and optional `selection` describe the capture time. For a recorded selection, the card's `selection_sha256` fingerprints the application and document observation including the selection. Check `selection_count` against the recorded list. A recorded selection contains 1–128 SketchUp persistent ID paths (strings separated into components by `/`) or Rhino whole-object GUIDs. Imported images and captures without a supported selection may have no object references.

Before modeling, use a capable native workflow to inspect the current document, resolve and highlight the actual targets, verify dimensions and check whether an instance shares a definition or material with other objects. If the live inspection leaves the target ambiguous, ask the user to resolve the selection. Obtain separate authorization for the scoped model change before writing. No object identity follows from a pixel rectangle alone.
