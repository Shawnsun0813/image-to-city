# architect_patch

## prompt
You are the Architect (structure layer) in PATCH MODE for the existing city `coldstart/gardanne`. Work autonomously.
You do not rebuild the city. You write a small patch that edits named objects only; everything else is frozen.

Look first:
- Painting: `C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/painting.jpg` (614x768 px)
- Current plan of the city (top = far, bottom = painter): `C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/architect/patch_plan_before_20261129-183253.png`
- Current renders: `coldstart/gardanne/build/side_by_side.png`, `coldstart/gardanne/build/shots/*.png`
- To find the plan position (uv) of any painting pixel: `python coldstart/tools/compile_city.py coldstart/gardanne --raycast X,Y`

Problems to fix (from the blind review; fix the structural ones you can, biggest first):
1. [structure] The town sits on flat platforms with open flat ground around it (top.png, lookback.png). In the painting the
   houses stack up a steep cone-shaped hill to the church on top: the upper part of the town should rise in more, smaller steps.
2. [structure / walk] walk_0: a green slope fills the right half; walk_2: a retaining wall fills 60-70 % of the frame and cuts the church.
3. [structure] Bell tower too thin and detached from the nave (landmark form) - only its position can be changed in a patch.

Objects you can name (id -> current values):
## terraces
- T0: level={'of': 'ground', 'rise_m': 0.0} edge=slope
- T1: level={'of': 'T0', 'rise_m': 4.5} edge=slope
- T2: level={'of': 'T1', 'rise_m': 5.0} edge=slope
- T3: level={'of': 'T2', 'rise_m': 6.5} edge=retaining_wall
- T5: level={'of': 'T3', 'rise_m': 5.5} edge=slope
- T4: level={'of': 'T3', 'rise_m': 8.0} edge=retaining_wall
## streets
- S1: kind=street width_m=2.3 points_uv=[[0.29, 0.895], [0.385, 0.878]]
- S2: kind=stair width_m=2.0 points_uv=[[0.385, 0.878], [0.415, 0.805], [0.388, 0.732]]
- S3: kind=lane width_m=2.3 points_uv=[[0.5, 0.725], [0.388, 0.732], [0.24, 0.718], [0.1, 0.742]]
- S4: kind=stair width_m=2.0 points_uv=[[0.388, 0.732], [0.422, 0.655], [0.398, 0.606]]
- S5: kind=lane width_m=2.3 points_uv=[[0.398, 0.606], [0.25, 0.568], [0.09, 0.592]]
- S5b: kind=lane width_m=2.1 points_uv=[[0.398, 0.606], [0.52, 0.568], [0.585, 0.555]]
- S6: kind=stair width_m=2.1 points_uv=[[0.398, 0.606], [0.355, 0.452]]
- S7: kind=street width_m=2.6 points_uv=[[0.08, 0.435], [0.22, 0.448], [0.355, 0.452], [0.49, 0.432], [0.605, 0.438]]
- S7b: kind=lane width_m=2.3 points_uv=[[0.605, 0.438], [0.76, 0.425], [0.85, 0.305], [0.74, 0.225], [0.645, 0.255]]
- S10: kind=stair width_m=2.1 points_uv=[[0.22, 0.448], [0.19, 0.295]]
- S11a: kind=lane width_m=2.2 points_uv=[[0.08, 0.285], [0.19, 0.295], [0.28, 0.275]]
- S11b: kind=stair width_m=2.1 points_uv=[[0.28, 0.275], [0.385, 0.322]]
- S8: kind=stair width_m=2.3 points_uv=[[0.605, 0.438], [0.495, 0.336]]
- S9: kind=street width_m=3.6 points_uv=[[0.602, 0.335], [0.535, 0.328], [0.465, 0.318], [0.385, 0.322]]
## building_rules
- R1: rule=row along=S3 zone/terrace=- storeys=[2, 2] gap_m=[0.0, 0.18] count=None setback_m=0.18
- R1b: rule=row along=S3 zone/terrace=- storeys=[1, 2] gap_m=[0.05, 0.22] count=None setback_m=0.2
- R2: rule=row along=S5 zone/terrace=- storeys=[2, 3] gap_m=[0.0, 0.18] count=None setback_m=0.18
- R2b: rule=row along=S5b zone/terrace=- storeys=[2, 2] gap_m=[0.0, 0.2] count=None setback_m=0.2
- R3: rule=row along=S7 zone/terrace=- storeys=[2, 3] gap_m=[0.0, 0.18] count=None setback_m=0.18
- R4: rule=row along=S7b zone/terrace=- storeys=[2, 3] gap_m=[0.0, 0.2] count=None setback_m=0.2
- R5: rule=row along=S11a zone/terrace=- storeys=[2, 2] gap_m=[0.0, 0.2] count=None setback_m=0.2
- R6: rule=cluster along=None zone/terrace=T5 storeys=[2, 2] gap_m=[0.2, 0.5] count=9 setback_m=None
- R7: rule=cluster along=None zone/terrace=T3 storeys=[2, 3] gap_m=[0.2, 0.5] count=6 setback_m=None
## vegetation
- veg_0: type=cypress points_uv=[[0.375, 0.625], [0.405, 0.648], [0.435, 0.608], [0.465, 0.635], [0.495, 0.612], [0.525, 0.635], [0.555, 0.615], [0.58, 0.642], [0.205, 0.345], [0.235, 0.365], [0.425, 0.805], [0.38, 0.7], [0.386, 0.742], [0.376, 0.788], [0.47, 0.7], [0.486, 0.728], [0.5, 0.69], [0.462, 0.772], [0.495, 0.765]] height_m=[9.0, 13.0]
- veg_1: type=olive points_uv=[[0.375, 0.83], [0.395, 0.842], [0.415, 0.835], [0.432, 0.828], [0.4, 0.812], [0.385, 0.806], [0.42, 0.852]] height_m=[5.5, 7.0]
- veg_2: type=broadleaf polygon_uv=[[0.2, 0.64], [0.5, 0.64], [0.5, 0.755], [0.2, 0.755]] height_m=[5.5, 8.0]
- veg_3: type=broadleaf polygon_uv=[[0.18, 0.42], [0.52, 0.42], [0.52, 0.64], [0.18, 0.64]] height_m=[4.5, 6.5]
- veg_4: type=olive polygon_uv=[[0.6, 0.55], [0.92, 0.55], [0.92, 0.75], [0.6, 0.75]] height_m=[3.6, 4.8]
- se_slope_grove: type=olive polygon_uv=[[0.53, 0.5], [0.72, 0.5], [0.6, 0.75], [0.5, 0.75]] height_m=[5.5, 8.0]
- se_cypress_column: type=cypress points_uv=[[0.563, 0.513], [0.581, 0.556], [0.548, 0.679], [0.544, 0.719], [0.507, 0.692], [0.45, 0.774]] height_m=[10.0, 14.0]
- veg_7: type=broadleaf points_uv=[[0.345, 0.83], [0.356, 0.846], [0.362, 0.815], [0.336, 0.812], [0.35, 0.8]] height_m=[6.0, 7.5]
- veg_8: type=broadleaf points_uv=[[0.36, 0.74], [0.38, 0.76], [0.41, 0.75], [0.44, 0.735]] height_m=[5.0, 6.5]
- veg_9: type=broadleaf points_uv=[[0.475, 0.84], [0.495, 0.82], [0.515, 0.855], [0.535, 0.83]] height_m=[6.0, 7.5]
## landmarks
- church: at_uv=[0.475, 0.228] on=T4
- east_house: at_uv=[0.642, 0.365] on=T3
- front_house: at_uv=[0.33, 0.835] on=T0

Write the patch to `C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/architect/P0_20261129-183253.yaml` as YAML:
```yaml
schema: architect-patch/1
ops:
  - {op: street_width, id: <street id>, width: alley | lane | street | promenade}
  - {op: street_route, id: <street id>, points_uv: [[u, v], [u, v]]}
  - {op: building_group, id: <building rule id>, height: low_1f | mid_2f | tall_3f | landmark, density: sparse | medium | dense, setback: tight | normal | deep}
  - {op: tree_group_add, id: <new id>, type: cypress | olive | broadleaf | cedar | tall_deciduous,
     points_uv: [[u, v], ...]  (or polygon_uv + canopy_density: sparse | medium | dense),
     tree_form: column | round | broad | weeping, tree_height: shrub | small | medium | tall, tone: pale | mid | deep}
  - {op: tree_group_remove, id: <vegetation id>}
  - {op: terrace_add, id: <new id>, within: <terrace id>, rect: [a0, b0, a1, b1], slope: flat | gentle | terraced | steep}
  - {op: terrace_slope, id: <terrace id>, slope: flat | gentle | terraced | steep}
  - {op: landmark_move, id: <landmark id>, to_uv: [u, v]}
```
Rules:
- 1 to 5 ops. Prefer the smallest patch that fixes the biggest problem. `building_group` may combine height / density / setback.
- No colours, haze, materials, shaders or #hex anywhere (rejected). New tree groups inherit the city's own foliage colours via `tone`.
- uv: u = 0 left .. 1 right, v = 0 far .. 1 near the painter. `terrace_add.rect` is a fraction of the host terrace's bounding box and must lie inside the host.
- Keep the city walkable: do not cut streets off; keep street end points where they meet other streets.
- Validate before you finish: `python tools/architect_ir/patch_mode.py C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/architect/P0_20261129-183253.yaml --city coldstart/gardanne --check`
  (exit 0 = valid; it also runs the city compiler and reports new problems your patch caused). Fix and re-run until it exits 0.
- Do not edit spec.json or any other file; only write `C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/architect/P0_20261129-183253.yaml`.
Finish with 3 lines: which problem each op addresses.


## result ($0.28, 35s)
I wrote the 4-op patch, but I couldn't validate it. Both PowerShell and Bash were blocked in this session's permission mode, so `patch_mode.py --check` never ran. The patch hasn't been confirmed valid or checked for new compiler problems.

To check it, run:
```
python tools/architect_ir/patch_mode.py "C:/Users/archi/OneDrive/Desktop/AI PM/12_Image_to_City/coldstart/gardanne/architect/P0_20261129-183253.yaml" --city coldstart/gardanne --check
```

Patch file: `coldstart/gardanne/architect/P0_20261129-183253.yaml`

| Op | What it does | Problem |
|---|---|---|
| `terrace_add T4a` in T4, rect `[0.25,0.35,0.75,0.85]`, terraced | Adds one smaller top step under the church, so the hill ends in a peak instead of a flat top | #1 |
| `terrace_slope T4` → terraced | Swaps the church terrace's retaining-wall edge for stepped slopes | #1, #2 (walk_2 wall) |
| `terrace_slope T3` → terraced | Swaps the T3 retaining wall that fills 60–70 % of walk_2 and hides the church for stepped slopes | #2 (walk_2), #1 |
| `terrace_slope T1` → terraced | Breaks the smooth green slope that fills the right half of walk_0 into steps | #2 (walk_0) |

Things that could still go wrong:
- **Corner check:** I picked the T4a rect by eye from the plan image. If a corner falls outside T4's tapered outline, the check will reject it. If so, shrink it to about `[0.3,0.4,0.7,0.8]`.
- **Not fixed — bell tower (#3):** I didn't add a `landmark_move`. The tower's thin, detached shape is a form problem, and moving the church wouldn't fix it.

**Which problem each op addresses:**
1. T4a + T4 terraced → #1: the upper town rises in smaller steps up to the church.
2. T3 terraced → #2 walk_2: no full-height retaining wall cutting the church.
3. T1 terraced → #2 walk_0: no single green slope filling the right half (#3 bell tower not addressed in this patch).