"""Architect Patch Mode (architect-patch/1): edit an EXISTING city by object id only.

Full Mode (architect_entry.py) writes a whole city from scratch and is meant for unseen paintings.
Patch Mode changes only the objects it names; the compiler freezes everything else byte-for-byte.

  python tools/architect_ir/patch_mode.py PATCH.yaml --city coldstart/<city> [--check] [--no-static]
  python tools/architect_ir/patch_mode.py --self-test

Operations (all tied to existing ids, sizes as preset levels, positions as site-normalised uv):
  street_width       {id, width: <street_width level>}
  street_route       {id, points_uv: [[u, v], ...]}
  building_group     {id, height: <height_class level>?, density: <group_density level>?, setback: <setback level>?}
  tree_group_add     {id (new), type: <tree_type>?, points_uv: [...] | polygon_uv: [...], tree_form? and / or
                      foliage: <foliage_archetype level>?, tree_height, canopy_density? (polygon only),
                      tone: <tree_tone level>}     colours are inherited, never authored; hedgerow_mass: points_uv = line
  tree_group_remove  {id}
  terrace_add        {id (new), within: <terrace id>, rect: [a0, b0, a1, b1] | polygon: [[a, b], ...] (local fractions
                      of the host's box; polygon = any slanted / polyline outline), slope, edge?: <edge_transition>}
  terrace_slope      {id, slope: <terrace_slope level>}        (edge type / slope run only; the terrace height is kept)
  terrace_edge       {id, edge: <edge_transition level>}       (vegetated_slope / stepped_terrace / stone_embankment / cliff_outcrop)
  terrace_outline    {id, polygon_uv: [[u, v], ...]}          (slanted / polyline outline; the terrace height is kept)
  building_tissue    {id, tissue: <tissue_pattern level>, kit?: <building_kit level>}
  building_kit       {id, kit: <building_kit level>}
  bridge_archetype   {id, archetype: <bridge_archetype level>}  (on an existing kind=bridge street)
  landmark_kit       {id, kit: [<landmark_kit element>, ...], tower_side?, scale?, keep_parts?: [base part ids]}
  tree_group_form    {id, foliage: <foliage_archetype level>}   (crown massing of an existing group; colours kept)
  street_vista       {id, vista?: <landmark id>, role?: <street_role level>, deflect?: [{at, angle_deg, side}]}
  landmark_move      {id, to_uv: [u, v]}

Freeze contract: every object not named by an op, every unchanged field of a named object, and every
non-structural top-level key (painting, camera, ridges, palette, style, ...) must stay identical, including
colours. A patch that changes anything unnamed is rejected (exit 5). Colour / haze / material / shader keys and
#hex values are rejected (exit 3). Unknown ids, fields or preset levels: exit 2 / 4. Static compiler pre-check
problems (new errors or warnings vs. the base city): exit 6.
"""
from __future__ import annotations

import argparse
import copy
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import compile_yaml as cy  # noqa: E402

SCHEMA = "architect-patch/1"
LISTS = ("terraces", "streets", "building_rules", "vegetation", "landmarks", "water", "no_build_zones")
OPS = {
    "street_width": ({"op", "id", "width"}, ("id", "width")),
    "street_route": ({"op", "id", "points_uv"}, ("id", "points_uv")),
    "building_group": ({"op", "id", "height", "density", "setback"}, ("id",)),
    "tree_group_add": ({"op", "id", "type", "points_uv", "polygon_uv", "tree_form", "foliage", "tree_height", "canopy_density", "tone",
                        "provenance", "note"}, ("id", "tree_height", "tone")),
    "tree_group_remove": ({"op", "id"}, ("id",)),
    "terrace_add": ({"op", "id", "within", "rect", "polygon", "slope", "edge", "provenance", "note"}, ("id", "within", "slope")),
    "terrace_slope": ({"op", "id", "slope"}, ("id", "slope")),
    "terrace_edge": ({"op", "id", "edge"}, ("id", "edge")),
    "terrace_outline": ({"op", "id", "polygon_uv"}, ("id", "polygon_uv")),
    "building_tissue": ({"op", "id", "tissue", "kit"}, ("id", "tissue")),
    "building_kit": ({"op", "id", "kit"}, ("id", "kit")),
    "bridge_archetype": ({"op", "id", "archetype"}, ("id", "archetype")),
    "landmark_kit": ({"op", "id", "kit", "tower_side", "scale", "keep_parts"}, ("id", "kit")),
    "tree_group_form": ({"op", "id", "foliage"}, ("id", "foliage")),
    "street_vista": ({"op", "id", "vista", "role", "deflect"}, ("id",)),
    "landmark_move": ({"op", "id", "to_uv"}, ("id", "to_uv")),
}
OP_LIST = {"street_width": "streets", "street_route": "streets", "building_group": "building_rules",
           "tree_group_add": "vegetation", "tree_group_remove": "vegetation", "terrace_add": "terraces",
           "terrace_slope": "terraces", "terrace_edge": "terraces", "terrace_outline": "terraces",
           "building_tissue": "building_rules", "building_kit": "building_rules", "bridge_archetype": "streets",
           "landmark_kit": "landmarks", "street_vista": "streets", "landmark_move": "landmarks",
           "tree_group_form": "vegetation"}
EDGE_PARAM_KEYS = ("slope_run_ratio", "slope_max_run_m", "slope_deg", "step_max_m", "step_run_m", "batter_deg")
TISSUE_KEYS = ("tissue", "gap_m", "stagger_m", "setback_jitter_m", "yaw_jitter_deg", "height_jitter_m", "break_every",
               "break_gap_m", "row_step_m", "courtyard_ratio", "ground_interface", "bay_m", "node_uv", "radius_m")


def _set_edge(o, lv):
    for k in EDGE_PARAM_KEYS:
        o.pop(k, None)
    o["edge"] = lv["edge"]
    o.update({k: v for k, v in lv.items() if k not in ("edge", "min_drop_m")})


def _apply_tissue(o, name, P, pth):
    tp = cy.level(P, "tissue_pattern", name, pth)
    rule = o.get("rule", "cluster")
    if rule not in tp["rules"]:
        raise cy.IRError(f"{pth}: tissue_pattern '{name}' works as {tp['rules']}, but group '{o['id']}' is a {rule}")
    for k in TISSUE_KEYS:
        if k in ("bay_m", "node_uv", "radius_m"):
            continue
        o.pop(k, None)
    o["tissue"] = name
    o.update({k: copy.deepcopy(v) for k, v in tp.items() if k not in ("rules", "radius_ratio")})
    if rule == "row":
        o["gap_prob"] = 0.0
    if name == "scattered_cluster":
        zone = o.get("zone_uv")
        if not zone:
            raise cy.IRError(f"{pth}: scattered_cluster needs a group with zone_uv")
        us, vs = [q[0] for q in zone], [q[1] for q in zone]
        o["node_uv"] = [round((min(us) + max(us)) / 2, 4), round((min(vs) + max(vs)) / 2, 4)]
        o["_radius_ratio"] = tp["radius_ratio"]


def _simple_poly(poly, path):
    if len(poly) < 3 or cy._poly_area([tuple(q) for q in poly]) <= 1e-6:
        raise cy.IRError(f"{path}: polygon has no area")
    if cy._self_intersects([tuple(q) for q in poly]):
        raise cy.IRError(f"{path}: polygon crosses itself")


class PatchFreezeError(cy.IRError):
    code = 5


class PatchStaticError(cy.IRError):
    code = 6


def ensure_ids(spec: dict):
    """Give id-less objects a stable id (`<list>_<index>`) so a patch can name them. Returns the ids added."""
    added = []
    for key in LISTS:
        for i, o in enumerate(spec.get(key, []) or []):
            if isinstance(o, dict) and not o.get("id"):
                o["id"] = f"{key[:3]}_{i}"
                added.append(o["id"])
    return added


def _by_id(spec, key):
    return {o["id"]: o for o in spec.get(key, []) or [] if isinstance(o, dict) and o.get("id")}


def _uv_list(x, path, n_min=1):
    if not (isinstance(x, list) and len(x) >= n_min and all(isinstance(p, list) and len(p) == 2 for p in x)):
        raise cy.IRError(f"{path}: expected a list of >= {n_min} [u, v] pairs")
    return [[round(cy.frac(p[0], path, -0.5, 1.5), 4), round(cy.frac(p[1], path, -0.5, 1.5), 4)] for p in x]


def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i - 1], poly[i]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _lum(hexc):
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def apply_patch(patch: dict, base: dict, presets: dict | None = None):
    """Returns (patched_spec, touched{list: set(ids)}, removed{list: set(ids)})."""
    P = presets or cy.load_presets()
    cy.scan_permissions(patch, "$")
    cy.only(patch, {"schema", "target", "ops", "notes"}, "$", required=("schema", "ops"))
    if patch["schema"] != SCHEMA:
        raise cy.IRError(f"$.schema: expected '{SCHEMA}'")
    if not isinstance(patch["ops"], list) or not patch["ops"]:
        raise cy.IRError("$.ops: a non-empty list of operations")
    out = copy.deepcopy(base)
    touched = {k: set() for k in LISTS}
    removed = {k: set() for k in LISTS}
    for i, op in enumerate(patch["ops"]):
        pth = f"$.ops[{i}]"
        name = op.get("op") if isinstance(op, dict) else None
        if name not in OPS:
            raise cy.IRError(f"{pth}.op: unknown operation {name!r}; allowed: {sorted(OPS)}")
        allowed, required = OPS[name]
        cy.only(op, allowed, pth, required=required)
        key = OP_LIST[name]
        objs = _by_id(out, key)
        oid = cy.ident(op["id"], f"{pth}.id")
        is_add = name in ("tree_group_add", "terrace_add")
        if is_add and oid in objs:
            raise cy.IRError(f"{pth}.id: '{oid}' already exists in {key}; adds need a new id")
        if not is_add and oid not in objs:
            raise cy.IRError(f"{pth}.id: no {key} object with id '{oid}' (patches may only name existing objects)")
        o = objs.get(oid)

        if name == "street_width":
            lv = cy.level(P, "street_width", op["width"], f"{pth}.width")
            o["width_m"] = lv["width_m"]
        elif name == "street_route":
            o["points_uv"] = _uv_list(op["points_uv"], f"{pth}.points_uv", 2)
        elif name == "building_group":
            if not any(k in op for k in ("height", "density", "setback")):
                raise cy.IRError(f"{pth}: give at least one of height / density / setback")
            if "height" in op:
                lv = cy.level(P, "height_class", op["height"], f"{pth}.height")
                o["storeys"] = list(lv["storeys"]); o["storey_h_m"] = lv["storey_h_m"]
            if "density" in op:
                lv = cy.level(P, "group_density", op["density"], f"{pth}.density")
                if o.get("rule") == "row":
                    g = o.get("gap_m", [0.0, 0.3])
                    o["gap_m"] = [round(g[0] * lv["gap_scale"], 3), round(max(g[1] * lv["gap_scale"], 0.05), 3)]
                    o["gap_prob"] = lv["gap_prob"]
                else:
                    o["count"] = max(1, int(round(int(o.get("count", 5)) * lv["count_scale"])))
            if "setback" in op:
                lv = cy.level(P, "setback", op["setback"], f"{pth}.setback")
                o["setback_m"] = lv["setback_m"]
        elif name == "tree_group_add":
            fa = cy.level(P, "foliage_archetype", op["foliage"], f"{pth}.foliage") if "foliage" in op else None
            if "tree_form" not in op and fa is None:
                raise cy.IRError(f"{pth}: give tree_form and / or foliage")
            ttype = op.get("type") or (fa or {}).get("type")
            if ttype not in P["tree_type"]:
                raise cy.IRPresetError(f"{pth}.type: unknown tree type {ttype!r}; allowed {P['tree_type']}")
            form = dict(cy.level(P, "tree_form", op["tree_form"], f"{pth}.tree_form")) if "tree_form" in op else {}
            if fa is not None:
                form.update({k: v for k, v in fa.items() if k != "type"})
            hgt = cy.level(P, "tree_height", op["tree_height"], f"{pth}.tree_height")
            tone = cy.level(P, "tree_tone", op["tone"], f"{pth}.tone")
            has_pts, has_poly = "points_uv" in op, "polygon_uv" in op
            if has_pts == has_poly:
                raise cy.IRError(f"{pth}: give exactly one of points_uv / polygon_uv")
            pal = sorted({c for v in base.get("vegetation", []) for c in (v.get("colors") or [v.get("color")]) if c}, key=_lum)
            if not pal:
                raise cy.IRError(f"{pth}: the base city has no foliage colours to inherit")
            k = len(pal)
            pick = pal[: max(1, k // 3)] if tone["rank"] == "low" else pal[-max(1, k // 3):] if tone["rank"] == "high" else pal[k // 3: max(k // 3 + 1, 2 * k // 3)]
            new = {"id": oid, "type": ttype, "height_m": list(hgt["height_m"]), "colors": pick, "crown": dict(form),
                   "provenance": op.get("provenance", "新增设计"), "note": op.get("note", "architect patch")}
            if form.get("form") == "hedgerow":
                if not has_pts:
                    raise cy.IRError(f"{pth}: a hedgerow_mass band follows a line: give points_uv")
                new["points_uv"] = _uv_list(op["points_uv"], f"{pth}.points_uv", 2)
                new["line"] = True
            elif has_pts:
                new["points_uv"] = _uv_list(op["points_uv"], f"{pth}.points_uv")
            else:
                new["polygon_uv"] = _uv_list(op["polygon_uv"], f"{pth}.polygon_uv", 3)
                dens = cy.level(P, "canopy_density", op.get("canopy_density", "medium"), f"{pth}.canopy_density")
                new["target_screen_coverage"] = dens["target_screen_coverage"]
            out.setdefault("vegetation", []).append(new)
        elif name == "tree_group_remove":
            out["vegetation"] = [v for v in out["vegetation"] if v.get("id") != oid]
            removed[key].add(oid)
        elif name == "terrace_add":
            hosts = _by_id(out, "terraces")
            host = hosts.get(op["within"])
            if host is None:
                raise cy.IRError(f"{pth}.within: no terrace '{op['within']}'")
            if ("rect" in op) == ("polygon" in op):
                raise cy.IRError(f"{pth}: give exactly one of rect / polygon")
            if "rect" in op:
                a0, b0, a1, b1 = [cy.frac(x, f"{pth}.rect") for x in op["rect"]] if isinstance(op["rect"], list) and len(op["rect"]) == 4 \
                    else (_ for _ in ()).throw(cy.IRError(f"{pth}.rect: [a0, b0, a1, b1]"))
                if a1 <= a0 or b1 <= b0:
                    raise cy.IRError(f"{pth}.rect: a1 > a0 and b1 > b0")
                loc = [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]
            else:
                if not (isinstance(op["polygon"], list) and len(op["polygon"]) >= 3):
                    raise cy.IRError(f"{pth}.polygon: >= 3 [a, b] local fractions")
                loc = [(cy.frac(q[0], f"{pth}.polygon"), cy.frac(q[1], f"{pth}.polygon")) for q in op["polygon"]]
            hp = host["polygon_uv"]
            us, vs = [p[0] for p in hp], [p[1] for p in hp]
            u0, v0, u1, v1 = min(us), min(vs), max(us), max(vs)
            poly = [[round(u0 + (u1 - u0) * a, 4), round(v0 + (v1 - v0) * b, 4)] for a, b in loc]
            _simple_poly(poly, f"{pth}.polygon")
            if not all(_point_in_poly(p, hp) for p in poly):
                raise cy.IRError(f"{pth}: the new terrace must lie inside terrace '{op['within']}' (a corner falls outside it)")
            sl = cy.level(P, "terrace_slope", op["slope"], f"{pth}.slope")
            new = {"id": oid, "label": op.get("note", "architect patch terrace"), "polygon_uv": poly,
                   "level": {"of": op["within"], "rise_m": sl["rise_m"]}, "edge": sl["edge"],
                   **{k2: sl[k2] for k2 in ("slope_run_ratio", "slope_max_run_m") if k2 in sl},
                   "provenance": op.get("provenance", "新增设计")}
            if "edge" in op:
                _set_edge(new, cy.level(P, "edge_transition", op["edge"], f"{pth}.edge"))
            out["terraces"].append(new)
        elif name == "terrace_slope":
            sl = cy.level(P, "terrace_slope", op["slope"], f"{pth}.slope")
            o["edge"] = sl["edge"]
            for k2 in ("slope_run_ratio", "slope_max_run_m"):
                if k2 in sl:
                    o[k2] = sl[k2]
                else:
                    o.pop(k2, None)
        elif name == "terrace_edge":
            _set_edge(o, cy.level(P, "edge_transition", op["edge"], f"{pth}.edge"))
        elif name == "terrace_outline":
            poly = _uv_list(op["polygon_uv"], f"{pth}.polygon_uv", 3)
            _simple_poly(poly, f"{pth}.polygon_uv")
            o["polygon_uv"] = poly
        elif name in ("building_tissue", "building_kit"):
            if name == "building_tissue":
                _apply_tissue(o, op["tissue"], P, f"{pth}.tissue")
            if "kit" in op:
                o.update(cy.level(P, "building_kit", op["kit"], f"{pth}.kit"))
        elif name == "bridge_archetype":
            if o.get("kind") != "bridge":
                raise cy.IRError(f"{pth}.id: '{oid}' is not a bridge")
            arch = cy.level(P, "bridge_archetype", op["archetype"], f"{pth}.archetype")
            span = sum(((o["points_uv"][k + 1][0] - o["points_uv"][k][0]) ** 2 + (o["points_uv"][k + 1][1] - o["points_uv"][k][1]) ** 2) ** 0.5
                       for k in range(len(o["points_uv"]) - 1))
            W, D = [float(x) for x in base.get("site", {}).get("extent_m", [100.0, 100.0])]
            span_m = span * (W + D) / 2
            for k in ("strut_angle_deg", "pier_spacing_m", "arch_span_m", "parapet_h_m"):
                o.pop(k, None)
            o["bridge_style"] = arch["structure"]
            o.update({k: v for k, v in arch.items() if k not in ("structure", "rise_ratio")})
            o["arch_rise_m"] = round(arch["rise_ratio"] * span_m, 2)
        elif name == "landmark_kit":
            cy.apply_landmark_kit(o, op, P, pth)
        elif name == "tree_group_form":
            fa = cy.level(P, "foliage_archetype", op["foliage"], f"{pth}.foliage")
            if fa["form"] == "hedgerow" and not o.get("points_uv"):
                raise cy.IRError(f"{pth}: a hedgerow_mass band needs a group with points_uv (its line)")
            crown = dict(o.get("crown") or {})
            crown.update({k: v for k, v in fa.items() if k != "type"})
            o["crown"] = crown
            if fa["form"] == "hedgerow":
                o["line"] = True
        elif name == "street_vista":
            if not any(k in op for k in ("vista", "role", "deflect")):
                raise cy.IRError(f"{pth}: give at least one of vista / role / deflect")
            if "vista" in op:
                if op["vista"] not in _by_id(out, "landmarks"):
                    raise cy.IRError(f"{pth}.vista: no landmark '{op['vista']}'")
                o["vista_target"] = op["vista"]
            if "role" in op:
                cy.level(P, "street_role", op["role"], f"{pth}.role")
                o["role"] = op["role"]
            W, D = [float(x) for x in base.get("site", {}).get("extent_m", [100.0, 100.0])]
            for j, dfl in enumerate(op.get("deflect", []) or []):
                cy.only(dfl, {"at", "angle_deg", "side"}, f"{pth}.deflect[{j}]", required=("at", "angle_deg"))
                if not (5 <= float(dfl["angle_deg"]) <= 35):
                    raise cy.IRError(f"{pth}.deflect[{j}].angle_deg: 5-35 degrees")
                o["points_uv"] = cy.deflect_polyline(o["points_uv"], cy.frac(dfl["at"], f"{pth}.deflect[{j}].at", 0.1, 0.9),
                                                     float(dfl["angle_deg"]), dfl.get("side", "left"), W, D)
        elif name == "landmark_move":
            o["at_uv"] = _uv_list([op["to_uv"]], f"{pth}.to_uv")[0]
        touched[key].add(oid)
    W, D = [float(x) for x in base.get("site", {}).get("extent_m", [100.0, 100.0])]
    for r in out.get("building_rules", []) or []:
        if "_radius_ratio" in r:
            us, vs = [q[0] for q in r["zone_uv"]], [q[1] for q in r["zone_uv"]]
            r["radius_m"] = round(r.pop("_radius_ratio") * min((max(us) - min(us)) * W, (max(vs) - min(vs)) * D), 2)
    freeze_check(base, out, touched, removed)
    return out, touched, removed


def freeze_check(base: dict, out: dict, touched: dict, removed: dict):
    """Everything not named must be byte-for-byte identical (colours included)."""
    for k in set(base) | set(out):
        if k in LISTS:
            continue
        if json.dumps(base.get(k), sort_keys=True, ensure_ascii=False) != json.dumps(out.get(k), sort_keys=True, ensure_ascii=False):
            raise PatchFreezeError(f"top-level '{k}' changed, but a patch may only change named structural objects")
    for key in LISTS:
        b, o = _by_id(base, key), _by_id(out, key)
        for oid, obj in b.items():
            if oid in touched[key]:
                if oid in removed[key]:
                    continue
                # named object: colour fields must be unchanged
                for ck in ("color", "colors", "wall_colors", "roof_colors", "plinth_color", "shallow_color", "deck_color", "railing_color"):
                    if obj.get(ck) != o.get(oid, {}).get(ck):
                        raise PatchFreezeError(f"{key}.{oid}.{ck}: colours of an edited object must be kept")
                continue
            if oid not in o:
                raise PatchFreezeError(f"{key}.{oid} disappeared but was not named in the patch")
            if json.dumps(obj, sort_keys=True, ensure_ascii=False) != json.dumps(o[oid], sort_keys=True, ensure_ascii=False):
                raise PatchFreezeError(f"{key}.{oid} changed but was not named in the patch")
        for oid in o:
            if oid not in b and oid not in touched[key]:
                raise PatchFreezeError(f"{key}.{oid} appeared but was not named in the patch")
        # order of unchanged objects kept
        keep_b = [x for x in b if x in o and x not in touched[key]]
        keep_o = [x for x in o if x in b and x not in touched[key]]
        if keep_b != keep_o:
            raise PatchFreezeError(f"{key}: order of unchanged objects changed")


# ---------------------------------------------------------------- static compiler pre-check (no Godot)
def static_check(city: Path, spec: dict, timeout=240):
    """Compile the patched spec in a scratch copy of the city and report NEW errors / warnings vs. the base city."""
    city = Path(city)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    scratch = city / "architect" / f"precheck_{stamp}"
    (scratch / "build").mkdir(parents=True, exist_ok=True)
    base_spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    for f in [base_spec.get("painting", {}).get("file", "painting.jpg")]:
        if (city / f).exists():
            shutil.copy2(city / f, scratch / f)
    inv = city / "build" / "visual_inventory.json"
    if inv.exists():
        shutil.copy2(inv, scratch / "build" / "visual_inventory.json")

    def compile_at(folder, sp):
        (folder / "spec.json").write_text(json.dumps(sp, ensure_ascii=False, indent=1), encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "coldstart/tools/compile_city.py"), str(folder)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        return json.loads((folder / "build" / "checks.json").read_text(encoding="utf-8")) if (folder / "build" / "checks.json").exists() else {"errors": ["compiler crashed (no checks.json)"], "warnings": []}

    base_dir = city / "architect" / f"precheck_{stamp}_base"
    (base_dir / "build").mkdir(parents=True, exist_ok=True)
    for f in scratch.iterdir():
        if f.is_file():
            shutil.copy2(f, base_dir / f.name)
    if inv.exists():
        shutil.copy2(inv, base_dir / "build" / "visual_inventory.json")
    ck_base = compile_at(base_dir, base_spec)
    ck_new = compile_at(scratch, spec)

    def norm(msgs):
        import re
        return {re.sub(r"[-+]?\d+(\.\d+)?", "#", m) for m in msgs}
    new_err = [m for m in ck_new.get("errors", []) if m not in ck_base.get("errors", [])]
    nb = norm(ck_base.get("warnings", []))
    new_warn = [m for m in ck_new.get("warnings", []) if __import__("re").sub(r"[-+]?\d+(\.\d+)?", "#", m) not in nb]
    ok = not new_err and not new_warn
    report = {"ok": ok, "new_errors": new_err, "new_warnings": new_warn, "scratch": scratch.as_posix(),
              "counts": ck_new.get("counts", {})}
    return ok, report


# ---------------------------------------------------------------- schematic: base plan + highlighted changes
def render_patch(base: dict, patched: dict, touched: dict, removed: dict, out_path, painting_path=None):
    from PIL import Image, ImageDraw, ImageFont
    import render_schematic as rs
    hl, gone = (230, 0, 160), (120, 120, 120)

    def plan_with_highlight(spec, draw_hl):
        img = rs.draw_plan(rs.Scene(spec))
        if not draw_hl:
            return img
        dr = ImageDraw.Draw(img)
        Wp, Hp = img.size
        P = lambda uv: (uv[0] * Wp, uv[1] * Hp)
        T = {k: _by_id(spec, k) for k in LISTS}
        for tid in touched["terraces"] - removed["terraces"]:
            dr.line([P(p) for p in T["terraces"][tid]["polygon_uv"] + T["terraces"][tid]["polygon_uv"][:1]], fill=hl, width=4)
        for sid in touched["streets"]:
            dr.line([P(p) for p in T["streets"][sid]["points_uv"]], fill=hl, width=5)
        for vid in touched["vegetation"] - removed["vegetation"]:
            v = T["vegetation"][vid]
            if v.get("polygon_uv"):
                dr.line([P(p) for p in v["polygon_uv"] + v["polygon_uv"][:1]], fill=hl, width=3)
            for p in v.get("points_uv", []):
                u, w = P(p); dr.ellipse([u - 6, w - 6, u + 6, w + 6], outline=hl, width=3)
        for vid in removed["vegetation"]:
            v = _by_id(base, "vegetation")[vid]
            for p in v.get("points_uv", []) + v.get("polygon_uv", []):
                u, w = P(p); dr.line([u - 5, w - 5, u + 5, w + 5], fill=gone, width=2); dr.line([u - 5, w + 5, u + 5, w - 5], fill=gone, width=2)
        for rid in touched["building_rules"]:
            r = _by_id(spec, "building_rules")[rid]
            along = r.get("along")
            if along and along in T["streets"]:
                dr.line([P(p) for p in T["streets"][along]["points_uv"]], fill=(255, 140, 0), width=8)
        for lid in touched["landmarks"]:
            lm = T["landmarks"][lid]
            if lm.get("at_uv"):
                u, w = P(lm["at_uv"]); dr.ellipse([u - 14, w - 14, u + 14, w + 14], outline=hl, width=4)
        dr.text((6, Hp - 16), "magenta = changed by patch   orange = building group edited   grey x = removed", fill=hl, font=ImageFont.load_default())
        return img

    before = plan_with_highlight(base, False)
    after = plan_with_highlight(patched, True)
    painting = Image.open(painting_path).convert("RGB") if painting_path and Path(painting_path).exists() else None
    panels = ([("painting", painting)] if painting else []) + [("plan BEFORE", before), ("plan AFTER (changes highlighted)", after)]
    H = rs.H_PANEL
    fit = lambda im: im.resize((max(1, int(im.width * H / im.height)), H))
    panels = [(n, fit(im)) for n, im in panels]
    W = sum(im.width for _, im in panels) + 12 * (len(panels) - 1)
    sheet = Image.new("RGB", (W, H + 22), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    x = 0
    for n, im in panels:
        sheet.paste(im, (x, 22)); d.text((x + 4, 4), n, fill=(0, 0, 0)); x += im.width + 12
    sheet.save(out_path)
    return out_path


# ---------------------------------------------------------------- one Patch Mode round with an agent
def summarize(spec):
    """Compact object inventory for the agent: ids + the fields a patch can change."""
    lines = ["## terraces"] + [f"- {t['id']}: level={t['level']} edge={t.get('edge')}" for t in spec["terraces"]]
    lines += ["## streets"] + [f"- {s['id']}: kind={s['kind']} width_m={s.get('width_m')} points_uv={s['points_uv']}" for s in spec["streets"]]
    lines += ["## building_rules"] + [f"- {r['id']}: rule={r.get('rule')} along={r.get('along')} zone/terrace={r.get('on_terrace', r.get('zone_uv', '-'))} "
                                       f"storeys={r.get('storeys')} gap_m={r.get('gap_m')} count={r.get('count')} setback_m={r.get('setback_m')}"
                                       for r in spec["building_rules"]]
    lines += ["## vegetation"] + [f"- {v['id']}: type={v.get('type')} " + (f"points_uv={v['points_uv']}" if v.get("points_uv") else f"polygon_uv={v.get('polygon_uv')}")
                                   + f" height_m={v.get('height_m')}" for v in spec["vegetation"]]
    lines += ["## landmarks"] + [f"- {l['id']}: at_uv={l.get('at_uv')} on={l.get('on')}" for l in spec["landmarks"]]
    return "\n".join(lines)


def run(city: Path, tasks_text: str, agent, max_fix=0, write_spec=True, use_static=True, checker=None):
    city = Path(city)
    rel = city.resolve().relative_to(ROOT).as_posix() if city.resolve().is_relative_to(ROOT) else city.as_posix()
    adir = city / "architect"
    adir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    spec_path = city / "spec.json"
    base = json.loads(spec_path.read_text(encoding="utf-8"))
    added_ids = ensure_ids(base)
    if added_ids:   # one-off normalisation, structurally neutral: ids only
        spec_path.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    base_path = adir / f"patch_base_{stamp}.json"
    base_path.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    painting = city / base.get("painting", {}).get("file", "painting.jpg")
    plan_png = adir / f"patch_plan_before_{stamp}.png"
    render_patch(base, base, {k: set() for k in LISTS}, {k: set() for k in LISTS}, plan_png, painting)
    allowed = ["Read", "Glob", f"Write({rel}/architect/**)", f"Edit({rel}/architect/**)",
               "Bash(python tools/architect_ir/patch_mode.py*)", f"Bash(python coldstart/tools/compile_city.py {rel} --raycast*)"]
    tpl = (HERE / "prompts/patch.md").read_text(encoding="utf-8")
    log = {"city": rel, "stamp": stamp, "ids_added": added_ids, "attempts": [], "usd": 0.0}
    feedback = ""
    final = None
    for attempt in range(max_fix + 1):
        out_yaml = adir / f"P{attempt}_{stamp}.yaml"
        prompt = cy_fill(tpl, CITY=rel, PAINTING=painting.as_posix(), PLAN=plan_png.as_posix(), INVENTORY=summarize(base),
                         TASKS=tasks_text.strip() or "- (none)", OUT=out_yaml.as_posix(), BASE=base_path.as_posix(),
                         SIZE="x".join(str(x) for x in base.get("painting", {}).get("size_px", ["?", "?"])))
        if feedback:
            prompt += "\n\n## Your previous patch was rejected - fix it in this same round\n" + feedback
        r = agent("architect_patch", prompt, allowed)
        log["usd"] += float(r.get("usd", 0.0))
        rec = {"attempt": attempt, "file": out_yaml.as_posix()}
        if not out_yaml.exists():
            rec["error"] = "patch file was not written"; log["attempts"].append(rec)
            feedback = f"You did not write `{out_yaml.as_posix()}`."
            continue
        try:
            patch = yaml.safe_load(out_yaml.read_text(encoding="utf-8"))
            patched, touched, removed = apply_patch(patch, base)
        except cy.IRError as e:
            rec["error"] = f"{type(e).__name__} (exit {e.code}): {e}"; log["attempts"].append(rec)
            feedback = rec["error"]; continue
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"; log["attempts"].append(rec)
            feedback = rec["error"]; continue
        if use_static:
            ok, rep = (checker or static_check)(city, patched)
            rec["static"] = rep
            if not ok:
                log["attempts"].append(rec)
                feedback = ("The city compiler (static check, no game engine) reports problems your patch introduced:\n"
                            + "\n".join(f"- ERROR {m}" for m in rep["new_errors"]) + "\n" + "\n".join(f"- WARNING {m}" for m in rep["new_warnings"]))
                continue
        rec["ok"] = True
        rec["touched"] = {k: sorted(v) for k, v in touched.items() if v}
        log["attempts"].append(rec)
        final = (patch, patched, touched, removed, out_yaml)
        break
    if final is None:
        log.update(result="FAIL: no valid patch", freeze_ok=False)
    else:
        patch, patched, touched, removed, out_yaml = final
        sheet = adir / f"patch_compare_{stamp}.png"
        render_patch(base, patched, touched, removed, sheet, painting)
        if write_spec:
            spec_path.write_text(json.dumps(patched, ensure_ascii=False, indent=1), encoding="utf-8")
        log.update(result="OK", patch=out_yaml.as_posix(), sheet=sheet.as_posix(), freeze_ok=True,
                   touched={k: sorted(v) for k, v in touched.items() if v}, removed={k: sorted(v) for k, v in removed.items() if v})
    lp = adir / f"PATCH_LOG_{stamp}.json"
    lp.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    log["log_path"] = lp.as_posix()
    return log


def cy_fill(tpl, **kw):
    for k, v in kw.items():
        tpl = tpl.replace("{{" + k + "}}", str(v))
    return tpl


# ---------------------------------------------------------------- self-test
SAMPLE_PATCH = """
schema: architect-patch/1
ops:
  - {op: street_width, id: main_street, width: lane}
  - {op: building_group, id: R_row, height: tall_3f, density: dense, setback: deep}
  - {op: tree_group_add, id: V_new_grove, type: olive, polygon_uv: [[0.1, 0.8], [0.4, 0.8], [0.4, 0.95], [0.1, 0.95]],
     tree_form: round, tree_height: small, canopy_density: dense, tone: deep}
  - {op: tree_group_remove, id: V_column}
  - {op: terrace_add, id: T_new_step, within: T_mid, rect: [0.2, 0.2, 0.6, 0.6], slope: gentle}
  - {op: terrace_slope, id: T_low, slope: gentle}
  - {op: landmark_move, id: tower, to_uv: [0.52, 0.14]}
"""


PRIM_PATCH = """
schema: architect-patch/1
ops:
  - {op: terrace_edge, id: T_mid, edge: stepped_terrace}
  - {op: terrace_outline, id: T_low, polygon_uv: [[0.0, 0.6], [0.75, 0.6], [0.8, 0.8], [0.7, 1.0], [0.0, 1.0]]}
  - {op: terrace_add, id: T_wedge, within: T_top, polygon: [[0.1, 0.1], [0.6, 0.2], [0.2, 0.6]], slope: gentle, edge: vegetated_slope}
  - {op: building_tissue, id: R_block, tissue: contour_terrace, kit: deep_eave}
  - {op: building_kit, id: R_shops, kit: standard}
  - {op: building_tissue, id: R_contour, tissue: scattered_cluster}
  - {op: bridge_archetype, id: B_timber, archetype: stone_arch}
  - {op: landmark_kit, id: tower, kit: [main_hall, tower_base, spire]}
  - {op: street_vista, id: back_lane, vista: tower, role: secondary, deflect: [{at: 0.5, angle_deg: 12}]}
  - {op: tree_group_add, id: V_new_spires, foliage: cypress_spire, points_uv: [[0.8, 0.1], [0.85, 0.12]], tree_height: medium, tone: deep}
  - {op: tree_group_add, id: V_new_pines, foliage: pine_tiers, points_uv: [[0.2, 0.4]], tree_height: tall, tone: mid}
  - {op: tree_group_form, id: V_cloud, foliage: cypress_spire}
  - {op: tree_group_add, id: V_new_hedge, foliage: hedgerow_mass, points_uv: [[0.1, 0.55], [0.6, 0.58]], tree_height: shrub, tone: mid}
"""


def self_test(verbose=True):
    results = []

    def check(name, fn):
        try:
            fn(); results.append((name, True, ""))
        except AssertionError as e:
            results.append((name, False, str(e)))
        except Exception as e:
            results.append((name, False, f"{type(e).__name__}: {e}"))

    base = cy.compile_ir(yaml.safe_load(cy.SAMPLE_IR), copy.deepcopy(cy.SAMPLE_BASE))
    ensure_ids(base)
    patch = yaml.safe_load(SAMPLE_PATCH)

    def legal():
        out, touched, removed = apply_patch(copy.deepcopy(patch), base)
        st = _by_id(out, "streets"); rr = _by_id(out, "building_rules"); vg = _by_id(out, "vegetation")
        tr = _by_id(out, "terraces"); lm = _by_id(out, "landmarks")
        assert st["main_street"]["width_m"] == 2.6
        assert rr["R_row"]["storeys"] == [3, 3] and rr["R_row"]["setback_m"] == 2.0
        assert "V_column" not in vg and vg["V_new_grove"]["target_screen_coverage"] == 0.75
        assert vg["V_new_grove"]["colors"], "new group inherits base foliage colours"
        assert all(c in {c2 for v in base["vegetation"] for c2 in v.get("colors", [])} for c in vg["V_new_grove"]["colors"])
        assert tr["T_new_step"]["level"] == {"of": "T_mid", "rise_m": 1.5}
        assert tr["T_low"]["edge"] == "slope" and tr["T_low"]["level"] == _by_id(base, "terraces")["T_low"]["level"], "height kept"
        assert lm["tower"]["at_uv"] == [0.52, 0.14]
        assert out["palette"] == base["palette"] and out["style"] == base["style"] and out["camera"] == base["camera"]
        assert rr["R_row"]["wall_colors"] == _by_id(base, "building_rules")["R_row"]["wall_colors"]
    check("legal patch: all 8 operations, colours inherited, heights kept", legal)

    def unchanged_identical():
        out, touched, _ = apply_patch(copy.deepcopy(patch), base)
        for key in LISTS:
            b, o = _by_id(base, key), _by_id(out, key)
            for oid in b:
                if oid not in touched[key] and oid in o:
                    assert json.dumps(b[oid], sort_keys=True) == json.dumps(o[oid], sort_keys=True), f"{key}.{oid} changed"
    check("every unnamed object byte-for-byte identical", unchanged_identical)

    def freeze_rejects_unnamed():
        out = copy.deepcopy(base)
        out["streets"][-1]["width_m"] = 9.9
        try:
            freeze_check(base, out, {k: set() for k in LISTS}, {k: set() for k in LISTS})
        except PatchFreezeError:
            return
        raise AssertionError("freeze did not reject an unnamed change")
    check("freeze rejects a change to an unnamed object (exit 5)", freeze_rejects_unnamed)

    def freeze_rejects_colour():
        out = copy.deepcopy(base)
        out["building_rules"][0]["wall_colors"] = ["#000000"]
        try:
            freeze_check(base, out, {**{k: set() for k in LISTS}, "building_rules": {out["building_rules"][0]["id"]}}, {k: set() for k in LISTS})
        except PatchFreezeError:
            return
        raise AssertionError("freeze did not reject a colour change on a named object")
    check("freeze keeps colours of named objects", freeze_rejects_colour)

    def expect(exc, mutate, needle=""):
        def fn():
            p = copy.deepcopy(patch); mutate(p)
            try:
                apply_patch(p, base)
            except exc as e:
                assert type(e) is exc, f"{type(e).__name__} != {exc.__name__}"
                assert needle in str(e), str(e)
                return
            raise AssertionError(f"no {exc.__name__}")
        return fn
    check("reject unknown id (patch may only name existing objects)", expect(cy.IRError, lambda p: p["ops"][0].update(id="nope"), "no streets object"))
    check("reject add with an existing id", expect(cy.IRError, lambda p: p["ops"][2].update(id="V_orchard"), "already exists"))
    check("reject colour key", expect(cy.IRPermissionError, lambda p: p["ops"][1].update(roof_color="x")))
    check("reject #hex value", expect(cy.IRPermissionError, lambda p: p["ops"][2].update(note="#334455")))
    check("reject unknown preset level", expect(cy.IRPresetError, lambda p: p["ops"][0].update(width="boulevard")))
    check("reject unknown op", expect(cy.IRError, lambda p: p["ops"].append({"op": "move_mountain", "id": "x"})))
    def terrace_outside():
        b2 = copy.deepcopy(base)
        host = _by_id(b2, "terraces")["T_mid"]
        us, vs = [p[0] for p in host["polygon_uv"]], [p[1] for p in host["polygon_uv"]]
        host["polygon_uv"] = [[min(us), min(vs)], [max(us), min(vs)], [min(us), max(vs)]]   # triangular host
        p = copy.deepcopy(patch)
        p["ops"] = [{"op": "terrace_add", "id": "T_x", "within": "T_mid", "rect": [0.6, 0.6, 0.95, 0.95], "slope": "gentle"}]
        try:
            apply_patch(p, b2)
        except cy.IRError as e:
            assert "inside terrace" in str(e), str(e); return
        raise AssertionError("terrace outside its host was accepted")
    check("reject terrace outside its host", terrace_outside)

    def static_feedback_loop():
        td = Path(tempfile.mkdtemp(prefix="patch_selftest_")) / "city"
        td.mkdir(parents=True)
        (td / "spec.json").write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        from PIL import Image
        Image.new("RGB", (64, 48), (200, 200, 200)).save(td / "painting.jpg")
        calls = []

        def fake(role, prompt, allowed):
            calls.append(prompt)
            out = prompt.split("Write the patch to `")[1].split("`")[0]
            txt = SAMPLE_PATCH if len(calls) == 1 else "schema: architect-patch/1\nops:\n  - {op: street_width, id: main_street, width: street}\n"
            Path(out).write_text(txt, encoding="utf-8")
            return {"ok": True, "text": "", "usd": 0.0}

        def checker(city, spec):   # pretend the compiler finds a problem in the first, larger patch
            bad = _by_id(spec, "streets")["main_street"]["width_m"] == 2.6
            return (not bad), {"ok": not bad, "new_errors": ["S_main: floating street entrance"] if bad else [], "new_warnings": []}
        log = run(td, "- test", fake, max_fix=2, write_spec=True, use_static=True, checker=checker)
        assert log["result"] == "OK" and len(log["attempts"]) == 2, log
        assert "floating street entrance" in calls[1], "compiler error text was not fed back to the agent"
        sp = json.loads((td / "spec.json").read_text(encoding="utf-8"))
        assert _by_id(sp, "streets")["main_street"]["width_m"] == 4.2
        assert Path(log["sheet"]).exists(), "patch comparison sheet missing"
    check("static pre-check error is fed back and fixed in the same round", static_feedback_loop)

    prim_base = cy.compile_ir(yaml.safe_load(cy.PRIM_IR), copy.deepcopy(cy.PRIM_BASE))
    ensure_ids(prim_base)
    prim_patch = yaml.safe_load(PRIM_PATCH)

    def primitives():
        out, touched, _ = apply_patch(copy.deepcopy(prim_patch), prim_base)
        tr, rr = _by_id(out, "terraces"), _by_id(out, "building_rules")
        st, vg, lm = _by_id(out, "streets"), _by_id(out, "vegetation"), _by_id(out, "landmarks")
        assert tr["T_mid"]["edge"] == "stepped" and "slope_deg" not in tr["T_mid"]
        assert len(tr["T_low"]["polygon_uv"]) == 5 and tr["T_low"]["level"] == _by_id(prim_base, "terraces")["T_low"]["level"]
        assert len(tr["T_wedge"]["polygon_uv"]) == 3 and tr["T_wedge"]["edge"] == "vegetated_slope"
        assert rr["R_block"]["tissue"] == "contour_terrace" and rr["R_block"]["eave_m"] == 0.7
        assert rr["R_shops"]["opening_frame"] == "sill" and rr["R_shops"]["tissue"] == "row_shopfront"
        assert rr["R_contour"]["tissue"] == "scattered_cluster" and rr["R_contour"]["radius_m"] > 0
        assert st["B_timber"]["bridge_style"] == "stone_arch" and st["B_timber"]["parapet_h_m"] == 0.9
        assert st["B_timber"]["deck_color"] == _by_id(prim_base, "streets")["B_timber"]["deck_color"]
        assert st["back_lane"]["role"] == "secondary" and len(st["back_lane"]["points_uv"]) == 3
        assert [q["shape"] for q in lm["tower"]["parts"]] == ["gable", "box", "spire"]
        assert vg["V_new_spires"]["crown"]["form"] == "spire" and vg["V_new_hedge"]["line"]
        assert vg["V_new_pines"]["crown"]["form"] == "tiers" and vg["V_new_pines"]["type"] == "cedar"
        assert vg["V_cloud"]["crown"]["form"] == "spire" and vg["V_cloud"]["colors"] == _by_id(prim_base, "vegetation")["V_cloud"]["colors"]
    check("new ops: terrace_edge / terrace_outline / polygon terrace_add / tissue / kit / bridge / landmark kit / vista / foliage", primitives)

    def pexpect(exc, op, needle=""):
        def fn():
            try:
                apply_patch({"schema": SCHEMA, "ops": [op]}, prim_base)
            except exc as e:
                assert type(e) is exc, f"{type(e).__name__} != {exc.__name__}: {e}"
                assert needle in str(e), str(e)
                return
            raise AssertionError(f"no {exc.__name__}")
        return fn
    check("reject self-crossing terrace outline", pexpect(cy.IRError, {"op": "terrace_outline", "id": "T_low",
          "polygon_uv": [[0, 0.6], [0.7, 1.0], [0.7, 0.75], [0, 1.0]]}, "crosses itself"))
    check("reject row-only tissue on a cluster", pexpect(cy.IRError, {"op": "building_tissue", "id": "R_block", "tissue": "row_shopfront"}, "works as"))
    check("reject bridge archetype on a non-bridge", pexpect(cy.IRError, {"op": "bridge_archetype", "id": "back_lane", "archetype": "stone_arch"}, "not a bridge"))
    check("reject hedgerow without a line", pexpect(cy.IRError, {"op": "tree_group_add", "id": "V_h2", "foliage": "hedgerow_mass",
          "polygon_uv": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]], "tree_height": "shrub", "tone": "mid"}, "line"))

    def no_names():
        bad = [s[::-1] for s in ("ennadrag", "ayagodoh", "ottelanac", "ennazec", "egihsorih")]
        txt = Path(__file__).read_text(encoding="utf-8").lower() + (HERE / "prompts/patch.md").read_text(encoding="utf-8").lower()
        hits = [n for n in bad if n in txt]
        assert not hits, hits
    check("no painting-specific names in patch mode", no_names)

    ok = all(r[1] for r in results)
    if verbose:
        for name, passed, msg in results:
            print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  -> {msg}" if msg else ""))
        print(f"patch_mode self-test: {sum(r[1] for r in results)}/{len(results)} passed")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("patch", nargs="?")
    ap.add_argument("--city")
    ap.add_argument("--check", action="store_true", help="validate + freeze + static check, do not write the spec")
    ap.add_argument("--no-static", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.self_test:
        return 0 if self_test() else 1
    if not a.patch or not a.city:
        ap.error("PATCH.yaml and --city are required (or --self-test)")
    city = Path(a.city)
    base = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    ensure_ids(base)
    try:
        patched, touched, removed = apply_patch(yaml.safe_load(Path(a.patch).read_text(encoding="utf-8")), base)
    except cy.IRError as e:
        print(f"[patch_mode] {type(e).__name__}: {e}")
        return e.code
    except yaml.YAMLError as e:
        print(f"[patch_mode] YAML syntax error: {e}")
        return 2
    if not a.no_static:
        ok, rep = static_check(city, patched)
        if not ok:
            print("[patch_mode] static check: new compiler problems")
            for m in rep["new_errors"]:
                print("  ERROR", m)
            for m in rep["new_warnings"]:
                print("  WARNING", m)
            return PatchStaticError.code
    print(f"[patch_mode] OK: touched {{{', '.join(f'{k}: {sorted(v)}' for k, v in touched.items() if v)}}}")
    if not a.check:
        (city / "spec.json").write_text(json.dumps(patched, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  -> {city / 'spec.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
