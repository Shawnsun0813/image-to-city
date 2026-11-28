---
name: coldstart
description: Run the 5-step closed-loop Cold-Start Harness (coldstart/) to turn a single city painting into a walkable, provenance-tagged Godot 3D city with zero painting-specific code. Use when adding, rebuilding, or verifying any painting under coldstart/<city>.
---

# Cold-Start Harness v1 Routine (`coldstart/`)

Execute the 5 steps in strict order. Fix `spec.json` or generic solver/runtime code; never add painting-specific logic to `compile_city.py` or `city.gd`.

## 1. Pass 1 — Visual Element Inventory (`看画识形`) & Metric Grounding
1. Inspect `<city>/painting.jpg` (or `.png`) first and follow `architect-layer` **§0 (`看画识形`)**: measure image dimensions `[W_px, H_px]`, `H_roof : H_wall` ratio, roof pitch (`48°–54°` steep thatch vs `22°–28°` shallow tile), gable/ridge perspective orientation (`雁行` echelon vs parallel `平入`), foreground water/ground ratio, tree trunk-to-crown ratio, and hill slope aspect ratio. Write these measured visual facts into `reading.md` before touching any book template.
2. Draft initial `site.extent_m`, rough `terraces` / `water` levels, and at least 5 landmark/terrace `px` anchors in `<city>/spec.json`.
3. Run `python coldstart/tools/compile_city.py coldstart/<city> --uv-grid` to fit the painting camera and generate `<city>/build/uv_guide.png`.
4. Use `--raycast x,y[,terrace_id]` (or `uv_guide.png`) to convert key painting pixel coordinates into exact planar `[u, v]` coordinates. Do not guess perspective depth by eye.

## 2. Pass 2 — Architect Intermediate Layer (`spec.json` + `reading.md` + 4 Drawings)
Design the unseen 70% of the city as an architect before generating 3D meshes (`coldstart/SCHEMA.md` & `HARNESS.md` §三):
1. **Sectional Datum (`sections.png`)**: Establish water/foot datum `±0.00`, relative terrace `rise_m` tree, retaining walls/embankments, and slope-governed circulation (`street ≤ 10%`, `ramp ≤ 15%`, `stair ≤ 35°`, `bridge` parabolic deck clearance).
2. **Nolli Public Voids & Continuous Parcels (`plan.png`)**: Carve public voids first (main streets, landmark forecourt `parvis`, bridgehead `plaza`, canals), then subdivide continuous street-front parcels (`gap_m: [0.0, 0.25]`) so houses form enclosing street walls rather than scattered boxes.
3. **View Corridors & Serial Vision (`camera_overlay.png`)**: Protect the painting camera's foreground sightline with `no_build_zones` and align street turns/stairs toward primary landmarks.
4. **Regional Tectonic Typology**: Define 4-part regional grammar — sloped stone plinth (`foot` down to `min_corner_y - 2.5 m`) + ground interface (wall / `arcade` / projecting shopfront eave) + upper bays + roof form & ridge orientation relative to contours/water; assemble landmarks from `parts[]` (`box`, `open_belfry`, `arcade`, `chimney`).
5. **Three-Color Provenance (`provenance_map.png`)**: Tag every element with `原画可见`, `根据原画推断`, or `新增设计`, and record key assumptions in `reading.md` / `unknowns`.

## 3. 1-Second Deterministic Pre-Review Guards
Run all four checks before any visual review; stop and fix on failure:
1. **Compile & Scene Info**: `python coldstart/tools/compile_city.py coldstart/<city>` → `checks.json` must have `0 errors`; inspect `build/scene_info.json` and `build/camera_overlay.png` (`RMS < 5%` of image width).
2. **Capsule Walk Test**: Run Godot headless/console with `--city=res://coldstart/<city> --walktest=<abs>/walk.json` → must return `PASS` (`0 problems`). If stuck, read the colliding `object_id` from `walk.json`.
3. **Captures + Exposure & Occlusion Guards**: Run Godot `--capture=<abs>/shots` and assemble `build/side_by_side.png`:
   - `painting.png` median luminance must stay within `±0.12` of the original painting (no blown-out `#FFFFF0` ground).
   - Every pedestrian shot (`walk_0..3.png`, `lookback.png`) must pass the `2.5 m` ray-fan clearance check (`0` shots blocked by tree crowns or walls).
4. **720p Performance & GLB Export**: Run `--bench=<abs>/bench.json` at `1280x720` (`≥ 30 FPS`) and `--export=<abs>/block.glb` (verify clean re-import).

## 4. VIGA Dual-Phase Self-Correction (`≤ 2` Rounds)
Switch to Read-Only Verifier mode:
1. Read `painting.jpg`, `build/side_by_side.png`, `build/camera_overlay.png`, `build/shots/*.png`, and `build/scene_info.json`.
2. Write at most **3 quantitative prescriptions** per round in `<city>/LOG.md`:
   `[object_id] -> [current state + pixel region] -> [target delta in metres / uv / degrees / #hex]`.
3. Switch back to Generator mode, apply the prescriptions to `spec.json`, re-run Step 3, and overwrite the previous round's captures so stale images never accumulate.

## 5. Milestone Independent Blind Review (`city-reviewer`)
At completion of the painting, spawn a fresh `city-reviewer` subagent that took zero part in building the city:
- Pass **only** `<city>/painting.*`, `<city>/build/side_by_side.png`, and `<city>/build/shots/*.png` (never pass your own assessment).
- Save the verbatim report to `verification/reviews/YYYYMMDD-HHMM-<task>.md`.
- Target milestone gate: average score `≥ 3.5 / 5`, human `spec.json` edits `≤ 3`, painting-specific code `0` lines.
