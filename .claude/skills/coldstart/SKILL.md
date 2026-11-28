---
name: coldstart
description: Run the 5-step closed-loop Cold-Start Harness (coldstart/) to turn a single city painting into a walkable, provenance-tagged Godot 3D city with zero painting-specific code. Use when adding, rebuilding, or verifying any painting under coldstart/<city>.
---

# Cold-Start Harness v1 Routine (`coldstart/`)

Execute the 5 steps in strict order. Fix `spec.json` or generic solver/runtime code; never add painting-specific logic to `compile_city.py` or `city.gd`.

## v2 operating rules (WORKFLOW v1.7, 2026-11-28) — these override anything below that conflicts
Generic for ANY painting: no rule, threshold or tool names a specific object, style or region.

| # | Rule | Tool | Hard stop |
|---|---|---|---|
| 0 | **Measure the painting before building.** Extract value, colour and the top-5 colour blocks (share + position) | `python verification/tools/visual_inventory.py coldstart/<city>` → `build/visual_inventory.json` | No geometry before this file exists. Use its block shares as screen-area budgets when writing `spec.json`. |
| 1 | **Build only from generic primitives.** Express the painting through `spec.json` parameters of `coldstart/PRIMITIVES.md` | `PRIMITIVES.md` | If no primitive can do it: upgrade the generic primitive first, register it, then rebuild. No city names / object ids in tool code. |
| 2 | **Visual gate before any blind review.** | `python verification/tools/visual_gate.py coldstart/<city>` (~2 s) | FAIL ⇒ blind review forbidden. |
| 3 | **Three layers, one owner each.** ① structure (geometry, massing, screen share, terrain, water/land shape, layout, vegetation cover, walkability) → ② composition (camera, framing, subject position/size, far backdrop, sky) → ③ rendering (light, haze, palette, value contrast, darks, materials, outlines, strokes). Downstream reads upstream only. | `verification/harness/routing.json`, `python verification/tools/layer_guard.py coldstart/<city>` | Never relabel an upstream problem as downstream and release the task. A wrong shape is ① even if it "looks like a painting problem". |
| 4 | **Iteration lock: biggest deficit only.** Each round unlocks the layer(s) of the top 1–2 deficits; passing gates are frozen. | `python verification/tools/next_round.py coldstart/<city>` → `verification/harness/rounds/<city>/round-NN.json` | Don't touch frozen dimensions (e.g. walk test once PASS). Don't edit outside `allow` in the ticket. |
| 5 | **Validate harness changes on an unseen painting.** | `verification/harness/holdout.json` | Never claim the harness improved from the scores of paintings being debugged. Metrics: zero-intervention first-draft score, rounds to ≥3.5. |

Round loop: `next_round.py` → fix inside the ticket → compile → walk → capture → `visual_gate.py` → `layer_guard.py` → (both PASS) blind review → `next_round.py`.

## 1. Pass 1 — Visual Element Inventory (`看画识形`) & Metric Grounding
1. Inspect `<city>/painting.jpg` (or `.png`) first and follow `architect-layer` **§0 (`看画识形`)**: measure image dimensions `[W_px, H_px]`, `H_roof : H_wall` ratio, roof pitch (degrees), roof shell thickness, hip ratio, main ridge angle to the picture plane, step-back offset between neighbouring houses, foreground water/ground ratio, tree crown flatness / trunk share / droop, and hill slope aspect ratio — as numbers, never as region or style names. Write these measured visual facts into `reading.md` before touching any book template.
2. Draft initial `site.extent_m`, rough `terraces` / `water` levels, and at least 5 landmark/terrace `px` anchors in `<city>/spec.json`.
3. Run `python coldstart/tools/compile_city.py coldstart/<city> --uv-grid` to fit the painting camera and generate `<city>/build/uv_guide.png`.
4. Use `--raycast x,y[,terrace_id]` (or `uv_guide.png`) to convert key painting pixel coordinates into exact planar `[u, v]` coordinates. Do not guess perspective depth by eye.

## 2. Pass 2 — Architect Intermediate Layer (`spec.json` + `reading.md` + 4 Drawings)
Design the unseen 70% of the city as an architect before generating 3D meshes (`coldstart/SCHEMA.md` & `HARNESS.md` §三):
1. **Sectional Datum (`sections.png`)**: Establish water/foot datum `±0.00`, relative terrace `rise_m` tree, retaining walls/embankments, and slope-governed circulation (`street ≤ 10%`, `ramp ≤ 15%`, `stair ≤ 35°`, `bridge` parabolic deck clearance).
2. **Nolli Public Voids & Continuous Parcels (`plan.png`)**: Carve public voids first (main streets, landmark forecourt `parvis`, bridgehead `plaza`, canals), then subdivide continuous street-front parcels (`gap_m: [0.0, 0.25]`) so houses form enclosing street walls rather than scattered boxes.
3. **View Corridors & Serial Vision (`camera_overlay.png`)**: Protect the painting camera's foreground sightline with `no_build_zones` and align street turns/stairs toward primary landmarks.
4. **Measured Tectonic Grammar** (numbers from step 1, not a regional template): define a 4-part grammar — sloped stone plinth (`foot` down to `min_corner_y - 2.5 m`) + ground interface (wall / `arcade` / projecting shopfront eave) + upper bays + roof form & ridge orientation relative to contours/water; assemble landmarks from `parts[]` (`box`, `open_belfry`, `arcade`, `chimney`).
5. **Three-Color Provenance (`provenance_map.png`)**: Tag every element with `原画可见`, `根据原画推断`, or `新增设计`, and record key assumptions in `reading.md` / `unknowns`.

## 3. 1-Second Deterministic Pre-Review Guards
Run all four checks before any visual review; stop and fix on failure:
1. **Compile & Scene Info**: `python coldstart/tools/compile_city.py coldstart/<city>` → `checks.json` must have `0 errors`; inspect `build/scene_info.json` and `build/camera_overlay.png` (`RMS < 5%` of image width).
2. **Capsule Walk Test**: Run Godot headless/console with `--city=res://coldstart/<city> --walktest=<abs>/walk.json` → must return `PASS` (`0 problems`). If stuck, read the colliding `object_id` from `walk.json`.
3. **Captures + Exposure & Occlusion Guards**: Run Godot `--capture=<abs>/shots` and assemble `build/side_by_side.png`:
   - `painting.png` median luminance must stay within `±0.12` of the original painting (no blown-out `#FFFFF0` ground).
   - Every pedestrian shot (`walk_0..3.png`, `lookback.png`) must pass the `2.5 m` ray-fan clearance check (`0` shots blocked by tree crowns or walls).
4. **720p Performance & GLB Export**: Run `--bench=<abs>/bench.json` at `1280x720` (`≥ 30 FPS`) and `--export=<abs>/block.glb` (verify clean re-import).
5. **Visual gate (v2 rule 2)**: `python verification/tools/visual_gate.py coldstart/<city>` → `build/visual_gate.json|png`. Compares the painting-camera render with `visual_inventory.json`: colour-block share (±0.15) and position (≤0.15 frame), dark share (≥½ of painting), bright share (≤2×), median value (±0.12), contrast (≥0.70×), chroma (0.6–1.6×), value layout (corr ≥0.5), walk/lookback flat featureless area (≤35 %). Every check names its owning layer.

## 4. Locked Self-Correction Rounds (v2 rule 4)
Start every round with `python verification/tools/next_round.py coldstart/<city>`. Work only on the ticket's tasks, inside its `allow` list (spec keys / files / functions of the unlocked layers). Frozen checks must stay PASS; do not spend time improving them. Before applying a prescription answer the ticket's `capability_check` (spec parameters vs. primitive upgrade). End the round with `visual_gate.py` + `layer_guard.py`.
Within the round, switch to Read-Only Verifier mode:
1. Read `painting.jpg`, `build/side_by_side.png`, `build/camera_overlay.png`, `build/shots/*.png`, and `build/scene_info.json`.
2. Write at most **3 quantitative prescriptions** per round in `<city>/LOG.md`:
   `[object_id] -> [current state + pixel region] -> [target delta in metres / uv / degrees / #hex]`.
3. Switch back to Generator mode, apply the prescriptions to `spec.json`, re-run Step 3, and overwrite the previous round's captures so stale images never accumulate.

## 5. Milestone Independent Blind Review (`city-reviewer`)
Only when `visual_gate.py` and `layer_guard.py` both PASS (the round ticket says `blind_review_allowed: true`), spawn a fresh `city-reviewer` subagent that took zero part in building the city:
- Pass **only** `<city>/painting.*`, `<city>/build/side_by_side.png`, and `<city>/build/shots/*.png` (never pass your own assessment).
- Save the verbatim report to `verification/reviews/YYYYMMDD-HHMM-<task>.md`.
- The review must end with the machine-readable JSON block (layer per issue); `next_round.py` reads it to pick the next round's top 1–2 issues.
- Target milestone gate: average score `≥ 3.5 / 5`, human `spec.json` edits `≤ 3`, painting-specific code `0` lines.

## 6. Harness changes → unseen-painting run (v2 rule 5)
Any change to `coldstart/tools/`, `PRIMITIVES.md`, gates, this routine or the reviewer spec is a harness change (round ticket `harness_change: true`). Afterwards take the next `unused` painting from `verification/harness/holdout.json`, cold-start it with zero human intervention, and log first-draft blind score + rounds to ≥3.5 in `holdout.json → runs`. That painting then moves to the dev set.
