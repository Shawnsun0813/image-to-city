---
name: whitebox
description: Rebuild and verify the V1 whitebox of the watercolor harbor city from config/masterplan.json (plan checks → Godot generation → capsule walk test → captures → 720p bench). Use when the master plan, lot rules, or tools/whitebox.gd change, or when asked to regenerate / check the walkable city.
---

# Whitebox routine (stage 3 of WORKFLOW.md)

Follow in order; stop at the first failure and fix the **plan**, not the checker.

1. Edit only `config/masterplan.json` (or generator code). Never hand-edit `city.plan.json` or `reports/masterplan/compiled.json`.
2. Run `.\city.ps1 whitebox -NoPlay`. It runs the master plan checks (`tools/masterplan.py`), embeds the hash-stamped plan, generates `whitebox/City.scn`, and runs the capsule walk test.
3. Master plan must report **0 errors**. Typical fixes:
   - `stair.flight`: move the lower node further from the wall.
   - `edge.seam`: the street crosses a retaining wall, so make it a stair.
   - `node.in_building`: move the node out of the building.
4. Walk test (`verification/whitebox/walk.json`) must PASS through all six districts, with both bridges crossed in both directions.
   - "卡住" (stuck): look for an obstacle near the reported coordinate (a train, a parapet, a wall).
   - "高度不符" (height mismatch): the terrain mesh differs from the plan's slope (ramp subdivision).
5. Capture the views: `Godot_v4.5.1-stable_win64.exe --path . --resolution 1536x1024 res://whitebox.tscn -- --capture=verification/whitebox/v1`. Then open `painting.png` next to `harbor-five-views/01-harbor.png`. Check:
   - bay shape
   - hill → rail terrace → market → water layering
   - station standing out
   - continuous dark band under the market eaves
6. Bench at 720p: `... --resolution 1280x720 res://whitebox.tscn -- --bench=verification/whitebox/bench-720p.json`. The target is ≥ 30 fps on every view. Record draw calls.
7. Metrics to respect:
   - stair 0.17 m rise, flight grade ≤ 0.62
   - street grade ≤ 10 %, path ≤ 15 %, bridge ≤ 30 %
   - bridge clearance ≥ 3 m
   - capsule radius 0.3 m, eye height 1.55 m
8. Keep IDs stable: landmark / bridge / interaction IDs are save keys. Lot IDs derive from street ID + side + index.
9. Open `.\city.ps1 review` (four-view review desk).
   - The version chips in the page header must all be green: plan, compiled, scene, walk and captures all carry the same hash.
   - Spot-check one landmark, one bridge and one stair across all four panes.
10. **Independent review (mandatory).** Spawn a fresh subagent that did not do the work. Give it only:
    - the painting paths (`harbor-five-views/*.png`)
    - this run's captures (`verification/whitebox/v1/*.png`)

    Do not include your own assessment. Ask it to score and rank issues on land/water, layering, landmarks, density and style. It saves the report to `verification/reviews/YYYYMMDD-HHMM-<task>.md`.
    Do not overwrite the captures while it is reading them. Report its top 3 issues to the user.
11. Update the progress table in `WORKFLOW.md`. Report the numbers plainly, including failures.
