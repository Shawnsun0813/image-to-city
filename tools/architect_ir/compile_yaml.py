"""Architect IR compiler: two-level YAML (architect-ir/1) -> structural fields of a coldstart spec.json.

Deterministic. Whitelist-checked. Colour / haze / material / shader fields are rejected (exit 3):
colours are inherited from the base spec by semantic id, never authored by the structure layer.

  python tools/architect_ir/compile_yaml.py IR.yaml --base <city>/spec.json --out <city>/spec.json
  python tools/architect_ir/compile_yaml.py IR.yaml --base <city>/spec.json --check      # validate only
  python tools/architect_ir/compile_yaml.py --self-test

Exit codes: 0 ok, 2 structure error, 3 permission boundary, 4 unknown preset level.
"""
from __future__ import annotations

import argparse
import base64
import copy
import json
import math
import re
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
PRESETS_PATH = HERE / "presets.yaml"
SCHEMA_TAG = "architect-ir/1"


class IRError(Exception):
    code = 2


class IRPermissionError(IRError):
    code = 3


class IRPresetError(IRError):
    code = 4


# ---------------------------------------------------------------- permission boundary
FORBIDDEN_TOKENS = ("colour", "color", "hex", "rgb", "hue", "satur", "tint", "shade", "shadow", "fog", "haze", "mist",
                    "material", "textur", "shader", "albedo", "palette", "style", "ink", "gloss", "rough", "wet", "glow",
                    "paint", "light")


# preset LEVEL names that describe geometry but happen to contain a rendering word (exact match only)
GEOMETRY_LEVEL_NAMES = {"painterly_cloud"}


def forbidden_key(k):
    """A key is forbidden when any of its words (split on _ - . and camelCase) starts with a rendering-layer word."""
    if str(k) in GEOMETRY_LEVEL_NAMES:
        return False
    words = re.split(r"[_.\s-]+|(?<=[a-z])(?=[A-Z])", str(k))
    return any(w.lower().startswith(t) for w in words if w for t in FORBIDDEN_TOKENS)


HEX_VALUE = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?:[0-9a-fA-F]{2})?\b")


def scan_permissions(node, path="$"):
    if isinstance(node, dict):
        for k, v in node.items():
            if forbidden_key(k):
                raise IRPermissionError(f"{path}.{k}: colour / haze / material / shader fields belong to the rendering "
                                        f"layer and cannot be written by the structure layer")
            scan_permissions(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            scan_permissions(v, f"{path}[{i}]")
    elif isinstance(node, str) and HEX_VALUE.search(node):
        raise IRPermissionError(f"{path}: '#hex' colour value found ({node!r}); colours are inherited from the base spec")


# ---------------------------------------------------------------- whitelist helpers
def only(d, allowed, path, required=()):
    if not isinstance(d, dict):
        raise IRError(f"{path}: expected a mapping, got {type(d).__name__}")
    extra = sorted(set(d) - set(allowed))
    if extra:
        raise IRError(f"{path}: unknown field(s) {extra}; allowed: {sorted(allowed)}")
    for r in required:
        if r not in d:
            raise IRError(f"{path}: missing required field '{r}'")
    return d


def frac(x, path, lo=0.0, hi=1.0):
    if not isinstance(x, (int, float)) or isinstance(x, bool) or not (lo <= float(x) <= hi):
        raise IRError(f"{path}: expected a number in [{lo}, {hi}], got {x!r}")
    return float(x)


def ident(x, path):
    if not isinstance(x, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]*", x):
        raise IRError(f"{path}: ids must start with a letter and use letters, digits, '_' or '-' (got {x!r})")
    return x


def load_presets(path=PRESETS_PATH):
    p = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    scan_permissions({k: v for k, v in p.items() if k != "version"}, "presets")
    return p


def level(presets, family, name, path):
    table = presets.get(family)
    if table is None:
        raise IRPresetError(f"{path}: unknown preset family '{family}'")
    if isinstance(table, list):
        if name not in table:
            raise IRPresetError(f"{path}: '{name}' is not a {family}; allowed: {table}")
        return name
    if name not in table:
        raise IRPresetError(f"{path}: '{name}' is not a {family} level; allowed: {sorted(table)}")
    return table[name]


# ---------------------------------------------------------------- Level 1: layout
ZONE_KEYS = {"id", "terrace", "water", "no_build", "inset", "label", "provenance", "edge", "outline"}
SIDES = ("back", "right", "front", "left")
NO_BUILD_KINDS = {"plaza", "garden", "foreground_void", "orchard", "view_corridor"}
PROVENANCE = {"原画可见", "根据原画推断", "新增设计"}


class Layout:
    def __init__(self, presets):
        self.P = presets
        self.zones = {}          # id -> dict(rect, terrace, water, no_build, label, provenance, order)
        self.order = []

    def add_zone(self, z, rect, path, prev_id=None, first_above=None):
        only(z, ZONE_KEYS, path, required=("id",))
        zid = ident(z["id"], f"{path}.id")
        if zid in self.zones:
            raise IRError(f"{path}: duplicate zone id '{zid}'")
        inset = frac(z.get("inset", 0.0), f"{path}.inset", 0.0, 0.45)
        u0, v0, u1, v1 = rect
        du, dv = (u1 - u0) * inset, (v1 - v0) * inset
        rect = (u0 + du, v0 + dv, u1 - du, v1 - dv)
        rec = {"id": zid, "rect": rect, "label": z.get("label", zid), "provenance": z.get("provenance", "根据原画推断")}
        if rec["provenance"] not in PROVENANCE:
            raise IRError(f"{path}.provenance: must be one of {sorted(PROVENANCE)}")
        kinds = [k for k in ("terrace", "water", "no_build") if k in z]
        if len(kinds) > 1 and not (kinds == ["terrace", "no_build"]):
            raise IRError(f"{path}: a zone is one of terrace / water (a terrace may also be a no_build area)")
        if "terrace" in z:
            t = only(z["terrace"], {"slope", "above", "first_above"}, f"{path}.terrace", required=("slope",))
            lv = level(self.P, "terrace_slope", t["slope"], f"{path}.terrace.slope")
            above = t.get("above", "ground")
            if above == "previous":
                above = prev_id if prev_id else t.get("first_above", first_above or "ground")
            rec["terrace"] = {"slope": t["slope"], "above": above, **lv}
        if "water" in z:
            w = only(z["water"], {"edge"}, f"{path}.water", required=("edge",))
            rec["water"] = {"edge": w["edge"], **level(self.P, "water_edge", w["edge"], f"{path}.water.edge")}
        if "edge" in z:
            if "terrace" not in z:
                raise IRError(f"{path}.edge: only a terrace zone has an edge transition")
            rec["edge"] = {"level": z["edge"], **level(self.P, "edge_transition", z["edge"], f"{path}.edge")}
        if "outline" in z:
            if "terrace" not in z:
                raise IRError(f"{path}.outline: only terrace zones can have a polyline outline")
            ol = only(z["outline"], set(SIDES), f"{path}.outline")
            rec["outline"] = {}
            for sd, offs in ol.items():
                if not (isinstance(offs, list) and 2 <= len(offs) <= 12):
                    raise IRError(f"{path}.outline.{sd}: 2-12 offsets (local fractions of the zone size, + = outward)")
                rec["outline"][sd] = [frac(o, f"{path}.outline.{sd}", -0.45, 0.45) for o in offs]
        if "no_build" in z:
            nb = only(z["no_build"], {"kind"}, f"{path}.no_build", required=("kind",))
            if nb["kind"] not in NO_BUILD_KINDS:
                raise IRPresetError(f"{path}.no_build.kind: '{nb['kind']}' not in {sorted(NO_BUILD_KINDS)}")
            rec["no_build"] = nb["kind"]
        rec["order"] = len(self.order)
        self.zones[zid] = rec
        self.order.append(zid)
        return zid

    def node(self, n, rect, path, prev_id=None):
        keys = [k for k in ("split", "repeat", "zone") if k in n] if isinstance(n, dict) else []
        if len(keys) != 1:
            raise IRError(f"{path}: a layout node has exactly one of split / repeat / zone")
        k = keys[0]
        u0, v0, u1, v1 = rect
        if k == "zone":
            only(n, {"zone"}, path)
            return self.add_zone(n["zone"], rect, f"{path}.zone", prev_id)
        if k == "split":
            only(n, {"split", "parts"}, path, required=("parts",))
            sp = only(n["split"], {"axis", "ratios"}, f"{path}.split", required=("axis", "ratios"))
            if sp["axis"] not in ("u", "v"):
                raise IRError(f"{path}.split.axis: 'u' or 'v'")
            ratios = sp["ratios"]
            if not isinstance(ratios, list) or not ratios or any((not isinstance(r, (int, float))) or r <= 0 for r in ratios):
                raise IRError(f"{path}.split.ratios: a non-empty list of positive numbers")
            parts = n["parts"]
            if not isinstance(parts, list) or len(parts) != len(ratios):
                raise IRError(f"{path}.parts: needs exactly {len(ratios)} parts (one per ratio)")
            tot = float(sum(ratios))
            acc = 0.0
            last = prev_id
            for i, (r, part) in enumerate(zip(ratios, parts)):
                a, b = acc / tot, (acc + r) / tot
                acc += r
                sub = (u0 + (u1 - u0) * a, v0, u0 + (u1 - u0) * b, v1) if sp["axis"] == "u" else \
                      (u0, v0 + (v1 - v0) * a, u1, v0 + (v1 - v0) * b)
                last = self.node(part, sub, f"{path}.parts[{i}]", last)
            return last
        only(n, {"repeat", "part"}, path, required=("part",))
        rp = only(n["repeat"], {"count", "axis"}, f"{path}.repeat", required=("count", "axis"))
        cnt = rp["count"]
        if not isinstance(cnt, int) or not (1 <= cnt <= 24):
            raise IRError(f"{path}.repeat.count: integer 1–24")
        if rp["axis"] not in ("u", "v"):
            raise IRError(f"{path}.repeat.axis: 'u' or 'v'")
        tpl = n["part"]
        if not (isinstance(tpl, dict) and set(tpl) == {"zone"} and "{i}" in str(tpl["zone"].get("id", ""))):
            raise IRError(f"{path}.part: must be a zone whose id contains '{{i}}'")
        last = None
        first_above = (tpl["zone"].get("terrace") or {}).get("first_above") or prev_id or "ground"
        for i in range(cnt):
            a, b = i / cnt, (i + 1) / cnt
            sub = (u0 + (u1 - u0) * a, v0, u0 + (u1 - u0) * b, v1) if rp["axis"] == "u" else \
                  (u0, v0 + (v1 - v0) * a, u1, v0 + (v1 - v0) * b)
            z = copy.deepcopy(tpl["zone"])
            z["id"] = z["id"].replace("{i}", str(i + 1))
            if "terrace" in z:
                z["terrace"].pop("first_above", None)
            last = self.add_zone(z, sub, f"{path}.part[{i + 1}]", last, first_above)
        return last

    # anchors ---------------------------------------------------------
    def anchor(self, a, path, base=None):
        if not isinstance(a, str):
            raise IRError(f"{path}: anchors are strings like 'zone.center', 'zone.front@0.3', 'zone:0.2/0.7', 'landmark:id'")
        if a.startswith("landmark:"):
            lid = a.split(":", 1)[1]
            for lm in (base or {}).get("landmarks", []):
                if lm.get("id") == lid and lm.get("at_uv"):
                    return [float(lm["at_uv"][0]), float(lm["at_uv"][1])]
            raise IRError(f"{path}: landmark '{lid}' not found in the base spec")
        m = re.fullmatch(r"([A-Za-z][\w\-]*):([0-9.]+)/([0-9.]+)", a)
        if m:
            z = self._zone(m.group(1), path)
            u0, v0, u1, v1 = z["rect"]
            fa, fb = frac(float(m.group(2)), path), frac(float(m.group(3)), path)
            return [u0 + (u1 - u0) * fa, v0 + (v1 - v0) * fb]
        m = re.fullmatch(r"([A-Za-z][\w\-]*)\.(center|front|back|left|right)(?:@([0-9.]+))?", a)
        if not m:
            raise IRError(f"{path}: bad anchor {a!r}")
        z = self._zone(m.group(1), path)
        u0, v0, u1, v1 = z["rect"]
        t = frac(float(m.group(3)), path) if m.group(3) else 0.5
        side = m.group(2)
        if side == "center":
            if m.group(3):
                raise IRError(f"{path}: '.center' takes no '@t'")
            return [(u0 + u1) / 2, (v0 + v1) / 2]
        if side == "back":
            return [u0 + (u1 - u0) * t, v0]
        if side == "front":
            return [u0 + (u1 - u0) * t, v1]
        if side == "left":
            return [u0, v0 + (v1 - v0) * t]
        return [u1, v0 + (v1 - v0) * t]

    def _zone(self, zid, path):
        if zid not in self.zones:
            raise IRError(f"{path}: unknown zone '{zid}'")
        return self.zones[zid]


def rect_poly(r):
    u0, v0, u1, v1 = r
    return [[round(u0, 4), round(v0, 4)], [round(u1, 4), round(v0, 4)], [round(u1, 4), round(v1, 4)], [round(u0, 4), round(v1, 4)]]


def r4(p):
    return [round(float(p[0]), 4), round(float(p[1]), 4)]


# ---------------------------------------------------------------- polyline terrace outlines (shared edges stay closed)
def _side_line(rect, side):
    """Canonical corner order per side: back L->R, right B->F, front R->L, left F->B."""
    u0, v0, u1, v1 = rect
    return {"back": [(u0, v0), (u1, v0)], "right": [(u1, v0), (u1, v1)],
            "front": [(u1, v1), (u0, v1)], "left": [(u0, v1), (u0, v0)]}[side]


def _outline_side(rect, side, offs):
    """Polyline for one side: len(offs) vertices evenly spaced along the side, pushed outward by off x zone size."""
    u0, v0, u1, v1 = rect
    du, dv = u1 - u0, v1 - v0
    (a0, b0), (a1, b1) = _side_line(rect, side)
    n = len(offs)
    out = []
    for i, o in enumerate(offs):
        t = i / (n - 1)
        u, v = a0 + (a1 - a0) * t, b0 + (b1 - b0) * t
        if side == "back":
            v -= o * dv
        elif side == "front":
            v += o * dv
        elif side == "left":
            u -= o * du
        else:
            u += o * du
        out.append((u, v))
    return out


OPPOSITE = {"back": "front", "front": "back", "left": "right", "right": "left"}


def build_terrace_polygons(lay, terr_ids, eps=1e-6):
    """Polygon per terrace zone. A zone's `outline` reshapes its sides into polylines; a neighbouring terrace whose
    opposite side lies on the same line takes the same polyline over the shared range, so no gap or sliver opens."""
    sides = {zid: {sd: None for sd in SIDES} for zid in terr_ids}
    funcs = {}   # (zid, side) -> polyline points (canonical order)
    for zid in terr_ids:
        z = lay.zones[zid]
        for sd, offs in (z.get("outline") or {}).items():
            funcs[(zid, sd)] = _outline_side(z["rect"], sd, offs)
    for (zid, sd), pts in funcs.items():
        sides[zid][sd] = pts
    # neighbours take the shared polyline
    for (zid, sd), pts in funcs.items():
        ra = lay.zones[zid]["rect"]
        horiz = sd in ("back", "front")
        line = ra[1] if sd == "back" else ra[3] if sd == "front" else ra[0] if sd == "left" else ra[2]
        lo_a, hi_a = (ra[0], ra[2]) if horiz else (ra[1], ra[3])
        key = 0 if horiz else 1          # coordinate running along the side
        prof = sorted(((p[key], p[1 - key]) for p in pts))   # (along, across)
        for nid in terr_ids:
            if nid == zid:
                continue
            rb = lay.zones[nid]["rect"]
            osd = OPPOSITE[sd]
            oline = rb[1] if osd == "back" else rb[3] if osd == "front" else rb[0] if osd == "left" else rb[2]
            lo_b, hi_b = (rb[0], rb[2]) if horiz else (rb[1], rb[3])
            if abs(oline - line) > eps or min(hi_a, hi_b) - max(lo_a, lo_b) <= eps:
                continue
            if (nid, osd) in funcs:
                raise IRError(f"zones '{zid}' and '{nid}' both outline their shared edge; outline it on one side only")
            al = [lo_b] + [a for a, _ in prof if lo_b + eps < a < hi_b - eps] + [hi_b]
            al = sorted(set(al))

            def across(a):
                if a < lo_a - eps or a > hi_a + eps:
                    return line
                return float(_interp(a, prof))
            cur = sides[nid][osd]
            new = [((a, across(a)) if horiz else (across(a), a)) for a in al]
            if cur is not None:   # two outlined zones meet on one neighbour side: merge vertices
                merged = {round(p[key], 9): p for p in cur}
                for p in new:
                    if abs(p[1 - key] - line) > eps or round(p[key], 9) not in merged:
                        merged[round(p[key], 9)] = p
                new = [merged[k] for k in sorted(merged)]
            canon = _side_line(rb, osd)
            if (canon[1][key] - canon[0][key]) < 0:
                new = new[::-1]
            sides[nid][osd] = new
    polys = {}
    for zid in terr_ids:
        rect = lay.zones[zid]["rect"]
        pts = []
        for sd in SIDES:
            seg = sides[zid][sd] or _side_line(rect, sd)
            for p in seg:
                q = (round(p[0], 4), round(p[1], 4))
                if not pts or q != pts[-1]:
                    pts.append(q)
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) < 3 or _poly_area(pts) <= 1e-6:
            raise IRError(f"zone '{zid}': outline collapses the terrace (offsets too large)")
        if _self_intersects(pts):
            raise IRError(f"zone '{zid}': outline makes the terrace polygon cross itself (reduce the offsets)")
        polys[zid] = [[p[0], p[1]] for p in pts]
    return polys


def _interp(a, prof):
    xs = [p[0] for p in prof]
    ys = [p[1] for p in prof]
    if a <= xs[0]:
        return ys[0]
    for i in range(len(xs) - 1):
        if xs[i] <= a <= xs[i + 1]:
            t = (a - xs[i]) / ((xs[i + 1] - xs[i]) or 1e-12)
            return ys[i] + (ys[i + 1] - ys[i]) * t
    return ys[-1]


def _poly_area(pts):
    return 0.5 * abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts))))


def _self_intersects(pts):
    n = len(pts)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = pts[j], pts[(j + 1) % n]
            d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
            if ((d1 > 1e-12 and d2 < -1e-12) or (d1 < -1e-12 and d2 > 1e-12)) and                ((d3 > 1e-12 and d4 < -1e-12) or (d3 < -1e-12 and d4 > 1e-12)):
                return True
    return False


def deflect_polyline(pts_uv, at, angle_deg, side, W, D):
    """Insert a bend (Cullen deflection) at fraction `at` of the street length, turning by angle_deg."""
    P = [(p[0] * W, p[1] * D) for p in pts_uv]
    L = [math.hypot(P[i + 1][0] - P[i][0], P[i + 1][1] - P[i][1]) for i in range(len(P) - 1)]
    tot = sum(L)
    s_t, acc = at * tot, 0.0
    for i, l in enumerate(L):
        if acc + l >= s_t - 1e-9:
            break
        acc += l
    t = (s_t - acc) / (L[i] or 1e-9)
    x = P[i][0] + (P[i + 1][0] - P[i][0]) * t
    y = P[i][1] + (P[i + 1][1] - P[i][1]) * t
    dx, dy = (P[i + 1][0] - P[i][0]) / (L[i] or 1), (P[i + 1][1] - P[i][1]) / (L[i] or 1)
    nx, ny = (-dy, dx) if side == "left" else (dy, -dx)
    l1, l2 = s_t, tot - s_t
    a = math.radians(angle_deg)
    lo, hi = 0.0, max(l1, l2)
    for _ in range(60):   # bend angle at the new vertex = atan(h/l1) + atan(h/l2)
        h = (lo + hi) / 2
        if math.atan2(h, l1) + math.atan2(h, l2) < a:
            lo = h
        else:
            hi = h
    h = (lo + hi) / 2
    # the two street ends stay put; the new vertex is pushed sideways so the street turns by angle_deg there
    newP = P[:i + 1] + [(x + nx * h, y + ny * h)] + P[i + 1:]
    return [[round(q[0] / W, 4), round(q[1] / D, 4)] for q in newP]


# ---------------------------------------------------------------- colour inheritance (rendering-layer fields, base spec only)
WATER_COLOUR_KEYS = ("color", "shallow_color")
BRIDGE_KEEP_KEYS = ("deck_color", "railing_color", "bridge_style", "deck_profile")
RULE_COLOUR_KEYS = ("wall_colors", "roof_colors", "plinth_color")


def inherit(dst, src_list, sid, keys, fallback_pred=None):
    """Copy rendering-layer keys from the base item with the same id, else from the first base item matching fallback_pred."""
    src = next((s for s in src_list if s.get("id") == sid), None)
    if src is None and fallback_pred is not None:
        src = next((s for s in src_list if fallback_pred(s)), None)
    if src is not None:
        for k in keys:
            if k in src:
                dst[k] = copy.deepcopy(src[k])
    return dst


# ---------------------------------------------------------------- main compile
TOP_KEYS = {"schema", "urban_layout", "components", "notes"}
LAYOUT_KEYS = {"frame", "root", "overlays", "network", "walk"}
COMP_KEYS = {"buildings", "bridges", "vegetation", "landmarks", "links"}
RELATIONS = {"fronts", "crosses", "overlooks", "connects", "frames", "screens", "terminates_vista"}


def order_like(base_list, new_list):
    """Items whose id exists in the base list keep the base order (so per-item diffs line up); new ids follow in IR order."""
    pos = {it.get("id"): i for i, it in enumerate(base_list or []) if isinstance(it, dict) and it.get("id")}
    known = sorted((it for it in new_list if it.get("id") in pos), key=lambda it: pos[it["id"]])
    return known + [it for it in new_list if it.get("id") not in pos]


KIT_FACE = {"right": "east", "left": "west", "front": "south", "back": "north"}


def _part_role(pt, hall_h):
    sh = pt.get("shape", "box")
    if sh == "open_belfry":
        return "open_belfry_lantern"
    if sh == "spire":
        return "spire"
    if pt.get("attach_to") is None and sh in ("gable", "hip", "stepped_gable", "pagoda", "box"):
        return "hall"
    if sh in ("box", "cylinder") and float((pt.get("size_m") or [0, 0, 0])[2]) > hall_h:
        return "tower_base"
    return None


def apply_landmark_kit(lm, ir_lm, P, pth):
    """Compound landmark from kit elements. Sizes are ratios of the main hall: the base landmark's existing main hall
    (size_m), else its footprint_m / height_m, else a landmark_scale level. Part ids and part colour keys of the base
    landmark are reused by role, so camera anchors that name a part (e.g. '<tower>.top') keep working and colours stay
    with the rendering layer. keep_parts: extra base parts (porch, aisle, ...) kept as they are."""
    kit = ir_lm["kit"]
    if not isinstance(kit, list) or not kit:
        raise IRError(f"{pth}.kit: a non-empty list of landmark_kit elements")
    els = {k: level(P, "landmark_kit", k, f"{pth}.kit") for k in kit}
    if "stepped_gables" in els and "pagoda_roof" in els:
        raise IRError(f"{pth}.kit: stepped_gables and pagoda_roof both replace the main hall; pick one")
    for k in ("open_belfry_lantern", "spire"):
        if k in els and "tower_base" not in els and "pagoda_roof" in els:
            raise IRError(f"{pth}.kit: {k} sits on a tower_base (a pagoda roof has its own finial)")
    if "scale" in ir_lm:
        sc = level(P, "landmark_scale", ir_lm["scale"], f"{pth}.scale")
        fw, fd, fh = sc["footprint_m"][0], sc["footprint_m"][1], sc["height_m"]
    else:
        old_hall = next((q for q in lm.get("parts", []) if q.get("attach_to") is None and q.get("size_m")), None)
        if old_hall:
            fw, fd, fh = [float(x) for x in old_hall["size_m"]]
        else:
            fw, fd = [float(x) for x in (lm.get("footprint_m") or P["landmark_scale"]["medium"]["footprint_m"])]
            fh = float(lm.get("height_m", P["landmark_scale"]["medium"]["height_m"]))
    side = ir_lm.get("tower_side", "right")
    if side not in KIT_FACE:
        raise IRError(f"{pth}.tower_side: right | left | front | back")
    old = lm.get("parts", []) or []
    roles = {}
    for q in old:
        r = _part_role(q, fh)
        if r and r not in roles:
            roles[r] = q

    def pid(role, default):
        return roles[role]["id"] if role in roles else default

    def colours(role):
        q = roles.get(role)
        return {k: copy.deepcopy(v) for k, v in (q or {}).items() if k.endswith("_color")}

    def size(el, ref=(fw, fd, fh)):
        r = els[el]["size"]
        return [round(ref[0] * r[0], 2), round(ref[1] * r[1], 2), round(ref[2] * r[2], 2)]

    hall_el = "stepped_gables" if "stepped_gables" in els else "pagoda_roof" if "pagoda_roof" in els else "main_hall"
    hall_def = els.get(hall_el) or level(P, "landmark_kit", "main_hall", f"{pth}.kit")
    hall = {"id": pid("hall", "main_hall"), "shape": hall_def["shape"],
            "size_m": [round(fw * hall_def["size"][0], 2), round(fd * hall_def["size"][1], 2), round(fh * hall_def["size"][2], 2)],
            "attach_to": None, "on_face": "center", "align": "flush_bottom", **colours("hall")}
    for k in ("steps", "step_drop", "tiers"):
        if k in hall_def:
            hall[k] = hall_def[k]
    parts = [hall]
    top_id = None
    if "tower_base" in els:
        tw = {"id": pid("tower_base", "tower_base"), "shape": "box", "size_m": size("tower_base"), "attach_to": hall["id"],
              "on_face": KIT_FACE[side], "align": "flush_bottom", "roof": "flat", **colours("tower_base")}
        parts.append(tw)
        top_id = tw["id"]
    if "open_belfry_lantern" in els:
        bd = els["open_belfry_lantern"]
        bf = {"id": pid("open_belfry_lantern", "belfry"), "shape": "open_belfry", "size_m": size("open_belfry_lantern"),
              "attach_to": top_id or hall["id"], "on_face": "top", "roof": bd.get("roof", "lantern"),
              **colours("open_belfry_lantern")}
        parts.append(bf)
        top_id = bf["id"]
    if "spire" in els:
        parts.append({"id": pid("spire", "spire"), "shape": "spire", "size_m": size("spire"),
                      "attach_to": top_id or hall["id"], "on_face": "top", **colours("spire")})
    keep_ids = ir_lm.get("keep_parts", []) or []
    if not isinstance(keep_ids, list):
        raise IRError(f"{pth}.keep_parts: a list of base part ids")
    new_ids = {q["id"] for q in parts}
    for kid in keep_ids:
        q = next((x for x in old if x.get("id") == kid), None)
        if q is None:
            raise IRError(f"{pth}.keep_parts: base landmark has no part '{kid}'")
        if kid in new_ids:
            raise IRError(f"{pth}.keep_parts: '{kid}' is replaced by the kit")
        if q.get("attach_to") and q["attach_to"] not in new_ids | set(keep_ids):
            raise IRError(f"{pth}.keep_parts: '{kid}' hangs on '{q['attach_to']}', which the kit removed")
        parts.append(copy.deepcopy(q))
    lm["parts"] = parts
    if "scale" in ir_lm or not old_hall_used(lm, fw, fd):
        lm["footprint_m"] = [fw, fd]
    lm["ir_kit"] = list(kit)
    keep = {q["id"] for q in parts}
    lm["anchors"] = [a for a in lm.get("anchors", []) if str(a.get("part", "")).split(".")[0] in keep]


def old_hall_used(lm, fw, fd):
    """Keep the base footprint when it already encloses the kit hall (the footprint then also covers kept parts)."""
    fp = lm.get("footprint_m")
    return bool(fp) and float(fp[0]) >= fw and float(fp[1]) >= fd


def enclosure_warnings(spec, P, W, D):
    """Sitte / Ashihara street enclosure: D/H of primary streets (D = street width + both setbacks, H = eave height of
    the row houses along it). Streets without a role: the widest street that has row houses counts as primary."""
    rows = [r for r in spec.get("building_rules", []) if r.get("rule") == "row" and r.get("along")]
    streets = {s["id"]: s for s in spec.get("streets", []) if s.get("kind") != "bridge"}
    prim = [s for s in streets.values() if s.get("role") == "primary"]
    if not prim and not any(s.get("role") for s in streets.values()):
        lined = [s for s in streets.values() if any(r["along"] == s["id"] for r in rows)]
        prim = sorted(lined, key=lambda s: -float(s.get("width_m", 0)))[:1]
    out = []
    lo, hi = P["street_role"]["primary"]["dh"]
    for s in prim:
        rr = [r for r in rows if r["along"] == s["id"]]
        if not rr:
            out.append(f"{s['id']}: primary street has no row houses along it (no street wall, D/H undefined)")
            continue
        hs = [0.5 * (r["storeys"][0] + r["storeys"][1]) * float(r.get("storey_h_m", 3.0)) for r in rr]
        sb = sum(float(r.get("setback_m", 0.0)) for r in rr) / len(rr)
        d = float(s.get("width_m", 3.0)) + 2 * sb
        dh = d / (sum(hs) / len(hs))
        if not (lo <= dh <= hi):
            out.append(f"{s['id']}: primary street enclosure D/H {dh:.2f} outside {lo}-{hi} "
                       f"({'too wide / walls too low' if dh > hi else 'too narrow / walls too high'})")
    return out


def compile_ir(ir: dict, base: dict, presets: dict | None = None, source: str = "") -> dict:
    P = presets or load_presets()
    scan_permissions(ir, "$")
    only(ir, TOP_KEYS, "$", required=("schema", "urban_layout"))
    if ir["schema"] != SCHEMA_TAG:
        raise IRError(f"$.schema: expected '{SCHEMA_TAG}'")
    ul = only(ir["urban_layout"], LAYOUT_KEYS, "$.urban_layout", required=("root",))
    frame = ul.get("frame", [0.0, 0.0, 1.0, 1.0])
    if not (isinstance(frame, list) and len(frame) == 4):
        raise IRError("$.urban_layout.frame: [u0, v0, u1, v1]")
    frame = [frac(f, f"$.urban_layout.frame[{i}]", -0.5, 1.5) for i, f in enumerate(frame)]
    if frame[2] <= frame[0] or frame[3] <= frame[1]:
        raise IRError("$.urban_layout.frame: u1 > u0 and v1 > v0")
    W, D = [float(x) for x in base.get("site", {}).get("extent_m", [100.0, 100.0])]

    lay = Layout(P)
    lay.node(ul["root"], tuple(frame), "$.urban_layout.root")
    for i, ov in enumerate(ul.get("overlays", []) or []):
        pth = f"$.urban_layout.overlays[{i}]"
        only(ov, ZONE_KEYS | {"within", "rect"}, pth, required=("id", "within", "rect"))
        host = lay._zone(ov["within"], f"{pth}.within")
        rr = ov["rect"]
        if not (isinstance(rr, list) and len(rr) == 4):
            raise IRError(f"{pth}.rect: [a0, b0, a1, b1] local fractions")
        a0, b0, a1, b1 = [frac(x, f"{pth}.rect") for x in rr]
        if a1 <= a0 or b1 <= b0:
            raise IRError(f"{pth}.rect: a1 > a0 and b1 > b0")
        hu0, hv0, hu1, hv1 = host["rect"]
        sub = (hu0 + (hu1 - hu0) * a0, hv0 + (hv1 - hv0) * b0, hu0 + (hu1 - hu0) * a1, hv0 + (hv1 - hv0) * b1)
        z = {k: v for k, v in ov.items() if k not in ("within", "rect")}
        lay.add_zone(z, sub, pth)
        lay.zones[z["id"]]["within"] = ov["within"]

    out = copy.deepcopy(base)
    terr_ids = [zid for zid in lay.order if "terrace" in lay.zones[zid]]
    for zid in terr_ids:
        ab = lay.zones[zid]["terrace"]["above"]
        if ab != "ground" and ab not in terr_ids:
            raise IRError(f"zone '{zid}': terrace.above '{ab}' is not a terrace zone")
    # level cycles
    for zid in terr_ids:
        seen, cur = set(), zid
        while cur != "ground":
            if cur in seen:
                raise IRError(f"terrace levels form a cycle at '{zid}'")
            seen.add(cur)
            cur = lay.zones[cur]["terrace"]["above"]

    # terraces
    base_terr = {t.get("id"): t for t in base.get("terraces", [])}
    warnings = []
    polys = build_terrace_polygons(lay, terr_ids)
    water_rects = [lay.zones[w]["rect"] for w in lay.order if "water" in lay.zones[w]]
    terraces = []
    for zid in terr_ids:
        z = lay.zones[zid]
        t = z["terrace"]
        item = {"id": zid, "label": z["label"], "polygon_uv": polys[zid],
                "level": {"of": t["above"], "rise_m": t["rise_m"]}, "edge": t["edge"],
                **{k: t[k] for k in ("slope_run_ratio", "slope_max_run_m") if k in t},
                "provenance": z["provenance"], "ir_slope": t["slope"]}
        if "edge" in z:
            ed = z["edge"]
            if ed["edge"] == "embankment":
                u0, v0, u1, v1 = z["rect"]
                near = any(min(u1, wr[2]) - max(u0, wr[0]) >= -0.02 and min(v1, wr[3]) - max(v0, wr[1]) >= -0.02
                           for wr in water_rects)
                if not near:
                    raise IRError(f"zone '{zid}': edge stone_embankment is a waterfront quay wall but no water zone touches it")
            if ed["edge"] == "vegetated_slope" and t["rise_m"] < ed.get("min_drop_m", 1.5):
                warnings.append(f"{zid}: vegetated_slope on a {t['rise_m']} m step (meant for level changes above "
                                f"{ed.get('min_drop_m', 1.5)} m)")
            item["edge"] = ed["edge"]
            item.pop("slope_run_ratio", None)
            item.pop("slope_max_run_m", None)
            item.update({k: v for k, v in ed.items() if k not in ("edge", "level", "min_drop_m")})
            item["ir_edge"] = ed["level"]
        if z.get("outline"):
            item["ir_outline"] = sorted(z["outline"])
        if zid in base_terr and base_terr[zid].get("evidence"):
            item["evidence"] = copy.deepcopy(base_terr[zid]["evidence"])
        terraces.append(item)
    if not terraces:
        raise IRError("urban_layout: at least one terrace zone is needed (walkable ground)")
    out["terraces"] = terraces

    # water
    base_water = base.get("water", []) or []
    water = []
    for zid in lay.order:
        z = lay.zones[zid]
        if "water" not in z:
            continue
        w = z["water"]
        item = {"id": zid, "polygon_uv": rect_poly(z["rect"]), "level_m": w["level_m"], "provenance": z["provenance"],
                "ir_edge": w["edge"]}
        inherit(item, base_water, zid, WATER_COLOUR_KEYS, lambda s: True)
        u0, v0, u1, v1 = z["rect"]
        clear = min((u1 - u0) * W, (v1 - v0) * D)
        lo, hi = w["width_m"]
        item["ir_width_check"] = "ok" if lo * 0.5 <= clear <= hi * 2.0 else f"clear width {clear:.0f} m vs {w['edge']} {lo}–{hi} m"
        water.append(item)
    out["water"] = water

    # no-build zones: IR zones + the base spec's sightline cones (camera / landmark protection, not layout)
    nbz = [{"id": zid, "kind": lay.zones[zid]["no_build"], "polygon_uv": rect_poly(lay.zones[zid]["rect"]),
            "note": lay.zones[zid]["label"]} for zid in lay.order if "no_build" in lay.zones[zid]]
    nbz += [copy.deepcopy(nb) for nb in base.get("no_build_zones", []) if nb.get("kind") == "sightline_cone"]
    out["no_build_zones"] = nbz

    # streets
    base_streets = base.get("streets", []) or []
    streets, street_ids = [], set()
    for i, s in enumerate(ul.get("network", []) or []):
        pth = f"$.urban_layout.network[{i}]"
        only(s, {"id", "width", "through", "kind", "label", "provenance", "role", "deflect", "vista"}, pth,
             required=("id", "width", "through"))
        sid = ident(s["id"], f"{pth}.id")
        if sid in street_ids:
            raise IRError(f"{pth}: duplicate street id '{sid}'")
        lv = level(P, "street_width", s["width"], f"{pth}.width")
        kind = s.get("kind", "auto")
        if kind not in ("auto", "stair", "ramp", "lane", "street"):
            raise IRPresetError(f"{pth}.kind: auto | stair | ramp | lane | street")
        thr = s["through"]
        if not isinstance(thr, list) or len(thr) < 2:
            raise IRError(f"{pth}.through: at least two anchors")
        pts = [r4(lay.anchor(a, f"{pth}.through[{j}]", base)) for j, a in enumerate(thr)]
        for j, dfl in enumerate(s.get("deflect", []) or []):
            dp = f"{pth}.deflect[{j}]"
            only(dfl, {"at", "angle_deg", "side"}, dp, required=("at", "angle_deg"))
            ang = dfl["angle_deg"]
            if not isinstance(ang, (int, float)) or not (5 <= ang <= 35):
                raise IRError(f"{dp}.angle_deg: 5-35 degrees (a deflection closes the view without a hard corner)")
            sd = dfl.get("side", "left")
            if sd not in ("left", "right"):
                raise IRError(f"{dp}.side: left | right")
            pts = deflect_polyline(pts, frac(dfl["at"], f"{dp}.at", 0.1, 0.9), float(ang), sd, W, D)
        item = {"id": sid, "kind": lv["kind"] if kind == "auto" else kind, "points_uv": pts,
                "width_m": lv["width_m"], "provenance": s.get("provenance", "根据原画推断"), "ir_width": s["width"]}
        if "role" in s:
            level(P, "street_role", s["role"], f"{pth}.role")
            item["role"] = s["role"]
        if s.get("deflect"):
            item["ir_deflect"] = len(s["deflect"])
        if "vista" in s:
            vid = str(s["vista"]).split(":", 1)[-1]
            if vid not in {lm.get("id") for lm in base.get("landmarks", [])}:
                raise IRError(f"{pth}.vista: landmark '{vid}' not found in the base spec")
            item["vista_target"] = vid
        streets.append(item)
        street_ids.add(sid)

    comps = only(ir.get("components", {}) or {}, COMP_KEYS, "$.components")
    for i, b in enumerate(comps.get("bridges", []) or []):
        pth = f"$.components.bridges[{i}]"
        only(b, {"id", "bridge_form", "archetype", "width", "from", "to", "provenance", "label"}, pth,
             required=("id", "width", "from", "to"))
        bid = ident(b["id"], f"{pth}.id")
        if "bridge_form" not in b and "archetype" not in b:
            raise IRError(f"{pth}: give bridge_form and / or archetype")
        arch = level(P, "bridge_archetype", b["archetype"], f"{pth}.archetype") if "archetype" in b else None
        bf = level(P, "bridge_form", b["bridge_form"], f"{pth}.bridge_form") if "bridge_form" in b else \
            {"rise_ratio": arch["rise_ratio"]}
        if not bf:
            continue                     # bridge_form: none
        lv = level(P, "street_width", b["width"], f"{pth}.width")
        a, c = lay.anchor(b["from"], f"{pth}.from", base), lay.anchor(b["to"], f"{pth}.to", base)
        span = math.hypot((c[0] - a[0]) * W, (c[1] - a[1]) * D)
        item = {"id": bid, "kind": "bridge", "points_uv": [r4(a), r4(c)], "width_m": lv["width_m"],
                "arch_rise_m": round(bf["rise_ratio"] * span, 2), "provenance": b.get("provenance", "根据原画推断"),
                "ir_bridge_form": b.get("bridge_form", b.get("archetype"))}
        inherit(item, base_streets, bid, BRIDGE_KEEP_KEYS, lambda s: s.get("kind") == "bridge")
        if arch:
            item.update({k: v for k, v in arch.items() if k not in ("rise_ratio", "structure")})
            item["bridge_style"] = arch["structure"]      # existing spec field name
            if arch.get("deck_profile"):
                item["deck_profile"] = arch["deck_profile"]   # compile_city: rise / span + railing from the profile
            item["ir_archetype"] = b["archetype"]
        streets.append(item)
        street_ids.add(bid)
    if not streets:
        raise IRError("urban_layout.network: at least one street")
    out["streets"] = streets

    # buildings
    base_rules = base.get("building_rules", []) or []
    rules, comp_ids = [], set(street_ids) | set(lay.zones)
    for i, b in enumerate(comps.get("buildings", []) or []):
        pth = f"$.components.buildings[{i}]"
        only(b, {"id", "zone", "along", "side", "cluster_layout", "tissue_pattern", "building_kit", "node", "height_class",
                 "roof_form", "roof_pitch", "plot_width", "count", "ridge_dir_deg", "ridge", "label", "provenance"}, pth,
             required=("id", "height_class", "roof_form", "roof_pitch", "plot_width"))
        rid = ident(b["id"], f"{pth}.id")
        if "cluster_layout" not in b and "tissue_pattern" not in b:
            raise IRError(f"{pth}: give cluster_layout and / or tissue_pattern")
        tp = level(P, "tissue_pattern", b["tissue_pattern"], f"{pth}.tissue_pattern") if "tissue_pattern" in b else None
        if "cluster_layout" in b:
            cl = level(P, "cluster_layout", b["cluster_layout"], f"{pth}.cluster_layout")
        else:
            cl = {"rule": "row" if "along" in b else "cluster", "gap_m": tp["gap_m"]}
        if tp is not None:
            if cl["rule"] not in tp["rules"]:
                raise IRError(f"{pth}: tissue_pattern '{b['tissue_pattern']}' works as {tp['rules']}, not as a {cl['rule']} "
                              f"({'needs along: <street>' if 'row' in tp['rules'] and len(tp['rules']) == 1 else 'needs zone: <zone>'})")
        hc = level(P, "height_class", b["height_class"], f"{pth}.height_class")
        rf = level(P, "roof_form", b["roof_form"], f"{pth}.roof_form")
        pitch = float(level(P, "roof_pitch", b["roof_pitch"], f"{pth}.roof_pitch")["deg"])
        pitch = max(pitch, float(rf.get("min_pitch_deg", 0)))
        pitch = min(pitch, float(rf.get("max_pitch_deg", 90)))
        pw = level(P, "plot_width", b["plot_width"], f"{pth}.plot_width")
        rule = {"id": rid, "rule": cl["rule"], "gap_m": cl["gap_m"], "bay_m": pw["bay_m"], "depth_m": pw["depth_m"],
                "storeys": hc["storeys"], "storey_h_m": hc["storey_h_m"], "roof": rf["roof"], "roof_pitch_deg": pitch,
                **{k: rf[k] for k in ("hip_ratio", "shell_thickness_m", "camber") if k in rf},
                "provenance": b.get("provenance", "根据原画推断"), "ir_levels": {k: b[k] for k in
                ("cluster_layout", "tissue_pattern", "building_kit", "height_class", "roof_form", "roof_pitch", "plot_width")
                if k in b}}
        if tp is not None:
            rule["tissue"] = b["tissue_pattern"]
            rule.update({k: copy.deepcopy(v) for k, v in tp.items() if k not in ("rules", "radius_ratio")})
        if "building_kit" in b:
            rule.update(level(P, "building_kit", b["building_kit"], f"{pth}.building_kit"))
        if cl["rule"] == "row":
            if "along" not in b:
                raise IRError(f"{pth}: cluster_layout '{b['cluster_layout']}' is a row: needs 'along: <street id>'")
            if b["along"] not in street_ids:
                raise IRError(f"{pth}.along: unknown street '{b['along']}'")
            side = b.get("side", "both")
            if side not in ("left", "right", "both"):
                raise IRError(f"{pth}.side: left | right | both")
            rule.update({"along": b["along"], "side": side, "setback_m": cl.get("setback_m", 0.0), "gap_prob": 0.0})
            if "ridge" in b:
                if b["ridge"] not in ("parallel", "perpendicular"):
                    raise IRError(f"{pth}.ridge: parallel | perpendicular")
                rule["ridge"] = b["ridge"]
        else:
            if "zone" not in b:
                raise IRError(f"{pth}: cluster layout needs 'zone: <zone id>'")
            z = lay._zone(b["zone"], f"{pth}.zone")
            host = b["zone"] if "terrace" in z else z.get("within")
            if host not in terr_ids:
                cu, cv = (z["rect"][0] + z["rect"][2]) / 2, (z["rect"][1] + z["rect"][3]) / 2
                host = next((t for t in terr_ids if lay.zones[t]["rect"][0] <= cu <= lay.zones[t]["rect"][2]
                             and lay.zones[t]["rect"][1] <= cv <= lay.zones[t]["rect"][3]), None)
            if host is None:
                raise IRError(f"{pth}.zone: '{b['zone']}' does not lie on a terrace")
            cnt = b.get("count")
            if not isinstance(cnt, int) or not (1 <= cnt <= 120):
                raise IRError(f"{pth}.count: integer 1–120 for a cluster")
            rd = b.get("ridge_dir_deg", 0)
            if not isinstance(rd, (int, float)) or not (-90 <= rd <= 90):
                raise IRError(f"{pth}.ridge_dir_deg: angle −90…90")
            rule.update({"on_terrace": host, "zone_uv": rect_poly(z["rect"]), "count": cnt, "ridge_dir_deg": rd,
                         "ridge_jitter_deg": cl.get("ridge_jitter_deg", 0)})
            if tp is not None and b["tissue_pattern"] == "scattered_cluster":
                node = lay.anchor(b["node"], f"{pth}.node", base) if "node" in b else \
                    [(z["rect"][0] + z["rect"][2]) / 2, (z["rect"][1] + z["rect"][3]) / 2]
                rule["node_uv"] = r4(node)
                rule["radius_m"] = round(tp["radius_ratio"] * min((z["rect"][2] - z["rect"][0]) * W,
                                                                  (z["rect"][3] - z["rect"][1]) * D), 2)
            elif "node" in b:
                raise IRError(f"{pth}.node: only a scattered_cluster tissue has a node")
        inherit(rule, base_rules, rid, RULE_COLOUR_KEYS, lambda s: any(k in s for k in RULE_COLOUR_KEYS))
        rules.append(rule)
        comp_ids.add(rid)
    out["building_rules"] = rules

    # vegetation
    base_veg = base.get("vegetation", []) or []
    veg = []
    for i, v in enumerate(comps.get("vegetation", []) or []):
        pth = f"$.components.vegetation[{i}]"
        only(v, {"id", "type", "zone", "points", "along", "canopy_density", "tree_form", "foliage", "tree_height", "count",
                 "label", "provenance"}, pth, required=("id", "tree_height"))
        vid = ident(v["id"], f"{pth}.id")
        fa = level(P, "foliage_archetype", v["foliage"], f"{pth}.foliage") if "foliage" in v else None
        if "tree_form" not in v and fa is None:
            raise IRError(f"{pth}: give tree_form and / or foliage")
        vtype = v.get("type") or (fa or {}).get("type")
        if not vtype:
            raise IRError(f"{pth}: missing required field 'type'")
        level(P, "tree_type", vtype, f"{pth}.type")
        tf = dict(level(P, "tree_form", v["tree_form"], f"{pth}.tree_form")) if "tree_form" in v else {}
        if fa is not None:
            tf.update({k: val for k, val in fa.items() if k != "type"})
        th = level(P, "tree_height", v["tree_height"], f"{pth}.tree_height")
        item = {"id": vid, "type": vtype, "height_m": th["height_m"], "crown": tf,
                "provenance": v.get("provenance", "根据原画推断"),
                "ir_levels": {k: v[k] for k in ("tree_form", "foliage", "tree_height", "canopy_density") if k in v}}
        if "along" in v:
            if (fa or {}).get("form") != "hedgerow":
                raise IRError(f"{pth}.along: only a hedgerow_mass band follows a line; trees use zone / points")
            if "zone" in v or "points" in v:
                raise IRError(f"{pth}: give exactly one of zone / points / along")
            if not isinstance(v["along"], list) or len(v["along"]) < 2:
                raise IRError(f"{pth}.along: at least two anchors")
            item["points_uv"] = [r4(lay.anchor(a, f"{pth}.along[{j}]", base)) for j, a in enumerate(v["along"])]
            item["line"] = True
            inherit(item, base_veg, vid, ("colors",), lambda s, t=vtype: s.get("type") == t and "colors" in s)
            veg.append(item)
            comp_ids.add(vid)
            continue
        if (fa or {}).get("form") == "hedgerow":
            raise IRError(f"{pth}: a hedgerow_mass band needs along: [anchors]")
        if ("zone" in v) == ("points" in v):
            raise IRError(f"{pth}: give exactly one of zone / points")
        if "zone" in v:
            z = lay._zone(v["zone"], f"{pth}.zone")
            item["polygon_uv"] = rect_poly(z["rect"])
            if "count" in v:
                if not isinstance(v["count"], int) or not (1 <= v["count"] <= 200):
                    raise IRError(f"{pth}.count: integer 1–200")
                item["count"] = v["count"]
            elif "canopy_density" in v:
                item["target_screen_coverage"] = level(P, "canopy_density", v["canopy_density"],
                                                       f"{pth}.canopy_density")["target_screen_coverage"]
            else:
                raise IRError(f"{pth}: a zone group needs canopy_density or count")
        else:
            if not isinstance(v["points"], list) or not v["points"]:
                raise IRError(f"{pth}.points: a non-empty list of anchors")
            item["points_uv"] = [r4(lay.anchor(a, f"{pth}.points[{j}]", base)) for j, a in enumerate(v["points"])]
        inherit(item, base_veg, vid, ("colors",), lambda s, t=vtype: s.get("type") == t and "colors" in s)
        veg.append(item)
        comp_ids.add(vid)
    out["vegetation"] = veg

    # landmark positions (geometry / parts stay in the base spec)
    lms = {lm.get("id"): lm for lm in out.get("landmarks", [])}
    for i, lm in enumerate(comps.get("landmarks", []) or []):
        pth = f"$.components.landmarks[{i}]"
        only(lm, {"id", "at", "on_terrace", "kit", "scale", "tower_side", "keep_parts"}, pth, required=("id",))
        if lm["id"] not in lms:
            raise IRError(f"{pth}.id: landmark '{lm['id']}' is not in the base spec (IR only places existing landmarks)")
        if "kit" in lm:
            apply_landmark_kit(lms[lm["id"]], lm, P, pth)
        elif "scale" in lm or "tower_side" in lm or "keep_parts" in lm:
            raise IRError(f"{pth}: scale / tower_side / keep_parts only work together with kit")
        if "at" in lm:
            lms[lm["id"]]["at_uv"] = r4(lay.anchor(lm["at"], f"{pth}.at", base))
        if "on_terrace" in lm:
            if lm["on_terrace"] not in terr_ids:
                raise IRError(f"{pth}.on_terrace: '{lm['on_terrace']}' is not a terrace zone")
            lms[lm["id"]]["on"] = lm["on_terrace"]
        comp_ids.add(lm["id"])
    comp_ids |= set(lms)

    links = []
    for i, ln in enumerate(comps.get("links", []) or []):
        pth = f"$.components.links[{i}]"
        only(ln, {"from", "to", "relation"}, pth, required=("from", "to", "relation"))
        if ln["relation"] not in RELATIONS:
            raise IRPresetError(f"{pth}.relation: one of {sorted(RELATIONS)}")
        for end in ("from", "to"):
            if ln[end] not in comp_ids:
                raise IRError(f"{pth}.{end}: unknown id '{ln[end]}'")
        if ln["relation"] == "terminates_vista":
            st_ = next((x for x in streets if x["id"] == ln["from"]), None)
            if st_ is None or ln["to"] not in lms:
                raise IRError(f"{pth}: terminates_vista links a street (from) to a landmark (to)")
            st_["vista_target"] = ln["to"]
        links.append(dict(ln))

    # references the base spec makes to terrace ids must survive
    for i, a in enumerate((base.get("camera", {}) or {}).get("anchors", []) or []):
        if a.get("on") and a["on"] not in terr_ids:
            raise IRError(f"base camera.anchors[{i}] stands on terrace '{a['on']}', which the IR no longer defines "
                          f"(keep that semantic id; existing ids: {terr_ids})")
    for lid, lm in lms.items():
        if lm.get("on") and lm["on"] not in terr_ids:
            raise IRError(f"landmark '{lid}' stands on terrace '{lm['on']}', which the IR no longer defines")

    if "walk" in ul:
        wk = only(ul["walk"], {"start"}, "$.urban_layout.walk", required=("start",))
        out.setdefault("walk", {})["start_uv"] = r4(lay.anchor(wk["start"], "$.urban_layout.walk.start", base))

    for key in ("terraces", "water", "streets", "building_rules", "vegetation"):
        out[key] = order_like(base.get(key), out[key])
    # colours of NEW ids come from the base item at the same list position (else the first base item that has them):
    # a renamed group then keeps exactly the colours the rendering layer already chose for that slot, so a structure
    # edit never shows up as a colour edit (field-level ownership stays with the rendering layer)
    for key, keys, pred in (("water", WATER_COLOUR_KEYS, None), ("building_rules", RULE_COLOUR_KEYS, None),
                            ("vegetation", ("colors",), "type")):
        blist = base.get(key) or []
        bids = {b.get("id") for b in blist if isinstance(b, dict)}
        for i, it in enumerate(out[key]):
            if it.get("id") in bids:
                continue
            src = blist[i] if i < len(blist) and any(k in blist[i] for k in keys) else None
            if src is None:
                src = next((b for b in blist if any(k in b for k in keys) and
                            (pred is None or b.get(pred) == it.get(pred))), None) or                       next((b for b in blist if any(k in b for k in keys)), None)
            if src is not None:
                for k in keys:
                    if k in src:
                        it[k] = copy.deepcopy(src[k])
    bstreets = base.get("streets") or []
    for i, it in enumerate(out["streets"]):
        if it.get("kind") == "bridge" and it.get("id") not in {b.get("id") for b in bstreets}:
            src = bstreets[i] if i < len(bstreets) and bstreets[i].get("kind") == "bridge" else None
            if src is not None:
                for k in BRIDGE_KEEP_KEYS:
                    if k == "bridge_style" and it.get("ir_archetype"):
                        continue          # structure chose the bridge type; only colours are inherited
                    if k in src:
                        it[k] = copy.deepcopy(src[k])
    warnings += enclosure_warnings(out, P, W, D)
    out["architect_ir"] = {"schema": SCHEMA_TAG, "source": source, "warnings": warnings,
                           "zones": {zid: {"rect": [round(x, 4) for x in lay.zones[zid]["rect"]],
                                           "kind": "terrace" if "terrace" in lay.zones[zid] else
                                           ("water" if "water" in lay.zones[zid] else
                                            ("no_build" if "no_build" in lay.zones[zid] else "open"))}
                                     for zid in lay.order},
                           "links": links}
    return out


def compile_file(ir_path, base_path, out_path=None, presets=None):
    ir = yaml.safe_load(Path(ir_path).read_text(encoding="utf-8"))
    base = json.loads(Path(base_path).read_text(encoding="utf-8"))
    spec = compile_ir(ir, base, presets, source=Path(ir_path).as_posix())
    if out_path:
        txt = json.dumps(spec, ensure_ascii=False, indent=1) + "\n"
        raw = Path(base_path).read_bytes()
        if b"\r\n" in raw:
            txt = txt.replace("\n", "\r\n")
        Path(out_path).write_bytes(txt.encode("utf-8"))
    return spec


# ---------------------------------------------------------------- self-test
SAMPLE_IR = """
schema: architect-ir/1
urban_layout:
  root:
    split: {axis: v, ratios: [3, 4, 3]}
    parts:
      - zone: {id: T_top, terrace: {slope: terraced, above: T_mid}, provenance: 原画可见}
      - split: {axis: u, ratios: [2, 1]}
        parts:
          - zone: {id: T_mid, terrace: {slope: gentle, above: T_low}}
          - repeat: {count: 2, axis: v}
            part: {zone: {id: "step_{i}", terrace: {slope: terraced, above: previous, first_above: T_low}}}
      - split: {axis: u, ratios: [1, 1]}
        parts:
          - zone: {id: T_low, terrace: {slope: flat, above: ground}}
          - zone: {id: canal, water: {edge: river}}
  overlays:
    - {id: front_orchard, within: T_low, rect: [0.0, 0.5, 1.0, 1.0], no_build: {kind: orchard}}
  network:
    - {id: main_street, width: street, through: [T_low.front@0.5, T_mid.center, T_top.front@0.5]}
    - {id: side_stair, width: lane, kind: stair, through: [T_mid.right@0.5, step_2.center]}
  walk: {start: T_low.front@0.5}
components:
  buildings:
    - {id: R_row, along: main_street, side: both, cluster_layout: linear_waterfront, height_class: mid_2f,
       roof_form: thatch_steep, roof_pitch: medium, plot_width: narrow}
    - {id: R_top, zone: T_top, cluster_layout: contour_staggered, count: 6, height_class: tall_3f,
       roof_form: gable, roof_pitch: low, plot_width: medium, ridge_dir_deg: 10}
  bridges:
    - {id: B_main, bridge_form: high_arch, width: street, from: T_low.right@0.3, to: canal.right@0.3}
  vegetation:
    - {id: V_orchard, type: olive, zone: front_orchard, canopy_density: dense, tree_form: round, tree_height: small}
    - {id: V_column, type: cypress, points: ["T_mid:0.2/0.8", "T_mid:0.3/0.9"], tree_form: column, tree_height: medium}
  landmarks:
    - {id: tower, at: "T_top:0.5/0.4", on_terrace: T_top}
  links:
    - {from: R_row, to: main_street, relation: fronts}
    - {from: B_main, to: canal, relation: crosses}
"""

SAMPLE_BASE = {
    "schema": "coldstart-spec-1",
    "painting": {"file": "painting.jpg", "size_px": [800, 600]},
    "site": {"extent_m": [120.0, 100.0]},
    "terraces": [{"id": "T_low", "evidence": [{"px": [10, 10], "note": "kept"}]}],
    "water": [{"id": "canal", "color": "#456f7d", "shallow_color": "#6b9398"}],
    "streets": [{"id": "B_main", "kind": "bridge", "deck_color": "#b89b72", "railing_color": "#9f8058",
                 "bridge_style": "timber_trestle"}],
    "no_build_zones": [{"id": "NB_cone", "kind": "sightline_cone", "polygon_uv": [[0.4, 0.4], [0.6, 0.4], [0.5, 0.9]]},
                       {"id": "NB_old", "kind": "plaza", "polygon_uv": [[0, 0], [0.1, 0], [0.1, 0.1]]}],
    "building_rules": [{"id": "R_row", "wall_colors": ["#c9b697"], "roof_colors": ["#b8643c"]},
                       {"id": "R_other", "wall_colors": ["#d8c39a"], "roof_colors": ["#a0522d"]}],
    "vegetation": [{"id": "V_column", "type": "cypress", "colors": ["#2f4636"]},
                   {"type": "olive", "colors": ["#56704a"]}],
    "landmarks": [{"id": "tower", "at_uv": [0.5, 0.2], "on": "T_top", "parts": [{"id": "x"}]}],
    "camera": {"anchors": [{"uv": [0.5, 0.9], "on": "T_low", "px": [400, 500]}]},
    "palette": {"sky": "#e8e0c8"},
    "style": {"ink_outline_strength": 0.5},
}

# painting-agnostic sample that exercises every 2026-11-29 primitive family
PRIM_IR = """
schema: architect-ir/1
urban_layout:
  root:
    split: {axis: v, ratios: [3, 3, 4]}
    parts:
      - zone: {id: T_top, terrace: {slope: steep, above: T_mid}, edge: stepped_terrace,
               outline: {front: [0.0, 0.25, -0.1, 0.15]}}
      - zone: {id: T_mid, terrace: {slope: terraced, above: T_low}, edge: vegetated_slope}
      - split: {axis: u, ratios: [3, 1]}
        parts:
          - zone: {id: T_low, terrace: {slope: flat, above: ground}, edge: stone_embankment,
                   outline: {right: [0.0, 0.2]}}
          - zone: {id: canal, water: {edge: river}}
  network:
    - {id: main_street, width: promenade, role: primary, through: [T_low.front@0.4, T_mid.center, T_top.center],
       deflect: [{at: 0.5, angle_deg: 15, side: right}], vista: tower}
    - {id: back_lane, width: lane, through: [T_low.left@0.5, T_low.right@0.5]}
components:
  buildings:
    - {id: R_contour, zone: T_top, tissue_pattern: contour_terrace, building_kit: standard, count: 8,
       height_class: mid_2f, roof_form: gable, roof_pitch: low, plot_width: medium}
    - {id: R_shops, along: main_street, side: both, tissue_pattern: row_shopfront, building_kit: deep_eave,
       height_class: mid_2f, roof_form: gable, roof_pitch: medium, plot_width: narrow}
    - {id: R_block, zone: T_mid, tissue_pattern: perimeter_block, building_kit: masonry, count: 10,
       height_class: tall_3f, roof_form: hip, roof_pitch: low, plot_width: medium}
    - {id: R_hamlet, zone: T_low, tissue_pattern: scattered_cluster, building_kit: slender, count: 5,
       node: "T_low:0.3/0.4", height_class: low_1f, roof_form: gable, roof_pitch: medium, plot_width: wide}
  bridges:
    - {id: B_timber, archetype: arched_timber, width: street, from: T_low.right@0.3, to: canal.right@0.3}
  vegetation:
    - {id: V_cloud, foliage: painterly_cloud, zone: T_mid, canopy_density: sparse, tree_height: small}
    - {id: V_spires, foliage: cypress_spire, points: ["T_top:0.8/0.5", "T_top:0.9/0.6"], tree_height: medium}
    - {id: V_pines, foliage: pine_tiers, points: ["T_mid:0.1/0.5"], tree_height: tall}
    - {id: V_hedge, foliage: hedgerow_mass, along: [T_mid.front@0.0, T_mid.front@1.0], tree_height: shrub}
  landmarks:
    - {id: tower, at: "T_top:0.5/0.4", on_terrace: T_top, kit: [stepped_gables, tower_base, open_belfry_lantern],
       tower_side: right}
  links:
    - {from: back_lane, to: tower, relation: terminates_vista}
"""

PRIM_BASE = copy.deepcopy(SAMPLE_BASE)
PRIM_BASE["landmarks"] = [{"id": "tower", "at_uv": [0.5, 0.2], "on": "T_top", "footprint_m": [16.0, 10.0],
                           "parts": [{"id": "nave", "shape": "gable", "size_m": [16, 10, 12], "attach_to": None,
                                      "wall_color": "#d0c090"},
                                     {"id": "shaft", "shape": "box", "size_m": [5, 5, 20], "attach_to": "nave", "on_face": "east"},
                                     {"id": "bells", "shape": "open_belfry", "size_m": [4.6, 4.6, 5], "attach_to": "shaft",
                                      "on_face": "top", "roof": "lantern"}],
                           "anchors": [{"part": "shaft.top", "px": [10, 10]}, {"part": "gone.top", "px": [1, 1]}]}]
PRIM_BASE["camera"] = {"anchors": [{"uv": [0.5, 0.9], "on": "T_low", "px": [400, 500]}]}

# painting / place names that must never appear in this module (stored reversed so the scan does not find itself)
_BANNED = [s[::-1] for s in ("ennadrag", "ayagodoh", "ottelanac", "ennazec", "egihsorih", "ecinev", "ikasuko")]


def self_test(verbose=True):
    results = []

    def check(name, fn):
        try:
            fn()
            results.append((name, True, ""))
        except AssertionError as e:
            results.append((name, False, str(e)))
        except Exception as e:  # unexpected
            results.append((name, False, f"{type(e).__name__}: {e}"))

    P = load_presets()
    ir = yaml.safe_load(SAMPLE_IR)

    def legal():
        a = compile_ir(copy.deepcopy(ir), copy.deepcopy(SAMPLE_BASE), P)
        b = compile_ir(copy.deepcopy(ir), copy.deepcopy(SAMPLE_BASE), P)
        assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True), "compile is not deterministic"
        tids = [t["id"] for t in a["terraces"]]
        assert tids == ["T_low", "T_top", "T_mid", "step_1", "step_2"], f"terrace ids/order (base ids first) {tids}"
        lv = {t["id"]: t["level"] for t in a["terraces"]}
        assert lv["step_1"] == {"of": "T_low", "rise_m": 3.5} and lv["step_2"]["of"] == "step_1", f"repeat levels {lv}"
        assert lv["T_top"] == {"of": "T_mid", "rise_m": 3.5}, lv["T_top"]
        st = {s["id"]: s for s in a["streets"]}
        assert st["main_street"]["width_m"] == 4.2 and st["side_stair"]["kind"] == "stair"
        assert st["B_main"]["kind"] == "bridge" and st["B_main"]["arch_rise_m"] > 0
        assert st["B_main"]["deck_color"] == "#b89b72", "bridge colours not inherited by id"
        rr = {r["id"]: r for r in a["building_rules"]}
        assert rr["R_row"]["rule"] == "row" and rr["R_row"]["roof_pitch_deg"] == 45, rr["R_row"]["roof_pitch_deg"]
        assert rr["R_row"]["wall_colors"] == ["#c9b697"], "rule colours not inherited by id"
        assert rr["R_top"]["rule"] == "cluster" and rr["R_top"]["on_terrace"] == "T_top"
        assert rr["R_top"]["wall_colors"] == ["#d8c39a"], "new rule id inherits the base rule at its list position"
        vg = {v["id"]: v for v in a["vegetation"]}
        assert vg["V_orchard"]["target_screen_coverage"] == 0.75 and vg["V_orchard"]["colors"] == ["#56704a"]
        assert vg["V_column"]["colors"] == ["#2f4636"] and len(vg["V_column"]["points_uv"]) == 2
        assert a["water"][0]["color"] == "#456f7d" and a["water"][0]["level_m"] == -2.0
        nb = {n["id"]: n["kind"] for n in a["no_build_zones"]}
        assert nb == {"front_orchard": "orchard", "NB_cone": "sightline_cone"}, nb
        assert a["landmarks"][0]["at_uv"] == [0.5, 0.12] and a["landmarks"][0]["parts"] == [{"id": "x"}]
        assert a["terraces"][0]["evidence"][0]["note"] == "kept"
        assert a["palette"] == SAMPLE_BASE["palette"] and a["style"] == SAMPLE_BASE["style"], "rendering fields changed"
        assert a["walk"]["start_uv"] == [0.25, 1.0]

    def expect(exc, mutate, needle=""):
        def run():
            bad = copy.deepcopy(ir)
            mutate(bad)
            try:
                compile_ir(bad, copy.deepcopy(SAMPLE_BASE), P)
            except exc as e:
                assert type(e) is exc, f"raised {type(e).__name__}, expected {exc.__name__}"
                assert needle in str(e), f"message {e!r} lacks {needle!r}"
                return
            raise AssertionError(f"no {exc.__name__} raised")
        return run

    check("legal compile (ids, levels, presets, colour inheritance, determinism)", legal)
    check("reject colour key", expect(IRPermissionError, lambda d: d["components"]["buildings"][0].update(wall_color="x")))
    check("reject haze key", expect(IRPermissionError, lambda d: d["urban_layout"].update(haze=0.2)))
    check("reject material key", expect(IRPermissionError, lambda d: d["components"]["bridges"][0].update(material="stone")))
    check("reject shader key", expect(IRPermissionError, lambda d: d.update(shader_params={"a": 1})))
    check("reject #hex value", expect(IRPermissionError, lambda d: d["components"]["vegetation"][0].update(label="#2f4a35")))
    check("reject unknown preset level", expect(IRPresetError, lambda d: d["components"]["buildings"][0].update(roof_pitch="super_steep"),
                                                "roof_pitch"))
    check("reject unknown terrace slope", expect(IRPresetError, lambda d: d["urban_layout"]["root"]["parts"][0]["zone"]["terrace"]
                                                 .update(slope="cliff")))
    check("reject unknown field", expect(IRError, lambda d: d["components"]["buildings"][0].update(height_m=9)))
    check("reject bad anchor", expect(IRError, lambda d: d["urban_layout"]["network"][0].update(through=["nowhere.center", "T_mid.center"])))
    def dropped_camera_id():
        base = copy.deepcopy(SAMPLE_BASE)
        base["camera"]["anchors"][0]["on"] = "T_gone"
        try:
            compile_ir(copy.deepcopy(ir), base, P)
        except IRError as e:
            assert type(e) is IRError and "camera" in str(e), str(e)
            return
        raise AssertionError("no IRError for a camera anchor on a terrace id the IR dropped")
    check("reject dropped camera terrace id", dropped_camera_id)

    def no_names():
        hits = []
        for f in sorted(HERE.rglob("*")):
            if f.is_file() and f.suffix in (".py", ".md", ".yaml", ".yml", ".txt"):
                low = f.read_text(encoding="utf-8", errors="ignore").lower()
                hits += [f"{f.name}: {n}" for n in _BANNED if n in low]
        assert not hits, f"painting-specific names found: {hits}"
    check("no painting-specific names in tools/architect_ir", no_names)

    def file_roundtrip():
        with tempfile.TemporaryDirectory() as td:
            ip, bp, op = Path(td, "ir.yaml"), Path(td, "spec.json"), Path(td, "out.json")
            ip.write_text(SAMPLE_IR, encoding="utf-8")
            bp.write_text(json.dumps(SAMPLE_BASE), encoding="utf-8")
            compile_file(ip, bp, op)
            assert json.loads(op.read_text(encoding="utf-8"))["architect_ir"]["schema"] == SCHEMA_TAG
    check("file compile round trip", file_roundtrip)

    # ---------------- 2026-11-29 primitive families
    prim = yaml.safe_load(PRIM_IR)

    def pc(mut=None, base=None):
        d = copy.deepcopy(prim)
        if mut:
            mut(d)
        return compile_ir(d, copy.deepcopy(base or PRIM_BASE), P)

    def pexpect(exc, mut, needle=""):
        def run():
            try:
                pc(mut)
            except exc as e:
                assert type(e) is exc, f"raised {type(e).__name__}, expected {exc.__name__}: {e}"
                assert needle in str(e), f"message {e!r} lacks {needle!r}"
                return
            raise AssertionError(f"no {exc.__name__} raised")
        return run

    def tissue():
        rr = {r["id"]: r for r in pc()["building_rules"]}
        assert rr["R_contour"]["tissue"] == "contour_terrace" and rr["R_contour"]["rule"] == "cluster"
        assert rr["R_contour"]["stagger_m"] > 0 and rr["R_contour"]["row_step_m"] > 0
        assert rr["R_shops"]["rule"] == "row" and rr["R_shops"]["tissue"] == "row_shopfront"
        assert rr["R_shops"]["bay_m"] == [3.6, 5.4] and rr["R_shops"]["ground_interface"] == "eave"
        assert rr["R_block"]["tissue"] == "perimeter_block" and rr["R_block"]["courtyard_ratio"] > 0
        h = rr["R_hamlet"]
        assert h["tissue"] == "scattered_cluster" and h["radius_m"] > 0 and len(h["node_uv"]) == 2
    check("tissue_pattern: contour_terrace / perimeter_block / row_shopfront / scattered_cluster", tissue)
    check("tissue_pattern: row_shopfront rejected on a zone",
          pexpect(IRError, lambda d: d["components"]["buildings"][2].update(tissue_pattern="row_shopfront"), "row"))
    check("tissue_pattern: unknown level (exit 4)",
          pexpect(IRPresetError, lambda d: d["components"]["buildings"][0].update(tissue_pattern="grid_city")))

    def kit():
        rr = {r["id"]: r for r in pc()["building_rules"]}
        for rid in rr:
            r = rr[rid]
            assert r["plinth"] == "auto" and 0.3 <= r["eave_m"] <= 0.7, (rid, r["eave_m"])
            assert 0.15 <= r["opening_depth_m"] <= 0.25 and r["opening_frame"] in ("sill", "frame"), rid
        assert not any(forbidden_key(k) for r in rr.values() for k in r if k not in RULE_COLOUR_KEYS)
    check("building_kit: auto plinth, eave 0.3-0.7 m, recessed openings 0.15-0.25 m", kit)

    def landmark_kit():
        lm = pc()["landmarks"][0]
        sh = [(q["id"], q["shape"]) for q in lm["parts"]]
        assert sh == [("nave", "stepped_gable"), ("shaft", "box"), ("bells", "open_belfry")], sh
        assert lm["parts"][2]["roof"] == "octagon_lantern" and lm["parts"][2]["attach_to"] == "shaft"
        assert lm["parts"][1]["on_face"] == "east" and lm["parts"][0]["wall_color"] == "#d0c090", "part colours by role"
        assert [a["part"] for a in lm["anchors"]] == ["shaft.top"], lm["anchors"]
        lm2 = pc(lambda d: d["components"]["landmarks"][0].update(kit=["pagoda_roof"], scale="small"))["landmarks"][0]
        assert lm2["parts"][0]["shape"] == "pagoda" and lm2["parts"][0]["tiers"] == 3 and lm2["footprint_m"] == [10.0, 7.0]
        lm3 = pc(lambda d: d["components"]["landmarks"][0].update(kit=["main_hall", "tower_base", "spire"], tower_side="left"))["landmarks"][0]
        assert lm["parts"][0]["size_m"] == [16.0, 10.0, 12.0], "hall sized from the base main hall"
        lm4 = pc(lambda d: d["components"]["landmarks"][0].update(kit=["stepped_gables", "tower_base"], keep_parts=["bells"]))["landmarks"][0]
        assert [q["id"] for q in lm4["parts"]] == ["nave", "shaft", "bells"], lm4["parts"]
        assert [q["shape"] for q in lm3["parts"]] == ["gable", "box", "spire"] and lm3["parts"][1]["on_face"] == "west"
    check("landmark_kit: stepped gables + tower + open octagonal belfry; pagoda; spire", landmark_kit)
    check("landmark_kit: stepped_gables with pagoda_roof rejected",
          pexpect(IRError, lambda d: d["components"]["landmarks"][0].update(kit=["stepped_gables", "pagoda_roof"]), "pick one"))

    def outlines():
        a = pc()
        tp = {t["id"]: t for t in a["terraces"]}
        top, mid = tp["T_top"]["polygon_uv"], tp["T_mid"]["polygon_uv"]
        assert len(top) >= 6 and len(mid) >= 6, (len(top), len(mid))
        front = [p for p in top if abs(p[1] - 0.3) > 1e-6 and p[1] > 0.0]
        assert len(front) >= 3 and all(p in mid for p in front), f"shared edge not closed: {front} vs {mid}"
        slanted = [p for p in tp["T_low"]["polygon_uv"] if p[0] >= 0.7499]
        assert len({p[0] for p in slanted}) == 2, f"slanted right edge expected: {slanted}"
        assert tp["T_top"]["edge"] == "stepped" and tp["T_top"]["step_max_m"] <= 1.2
        assert tp["T_mid"]["edge"] == "vegetated_slope" and 25 <= tp["T_mid"]["slope_deg"] <= 35
        assert tp["T_low"]["edge"] == "embankment" and "slope_run_ratio" not in tp["T_low"]
    check("polyline + slanted terrace outlines, shared edges closed; edge transitions", outlines)
    check("outline: both neighbours outlining one edge rejected",
          pexpect(IRError, lambda d: d["urban_layout"]["root"]["parts"][1]["zone"].update(outline={"back": [0.0, 0.1]}), "both outline"))
    check("outline: offset beyond 0.45 of the zone size rejected",
          pexpect(IRError, lambda d: d["urban_layout"]["root"]["parts"][0]["zone"].update(outline={"front": [0.0, 0.6]}), "outline.front"))

    def embankment_needs_water():
        d = copy.deepcopy(prim)
        d["urban_layout"]["root"]["parts"][0]["zone"]["edge"] = "stone_embankment"
        try:
            compile_ir(d, copy.deepcopy(PRIM_BASE), P)
        except IRError as e:
            assert "water" in str(e); return
        raise AssertionError("embankment away from water accepted")
    check("edge_transition: stone_embankment needs a water zone; cliff only when chosen", embankment_needs_water)

    def foliage():
        vg = {v["id"]: v for v in pc()["vegetation"]}
        assert vg["V_cloud"]["crown"]["form"] == "cloud" and vg["V_cloud"]["type"] == "broadleaf"
        assert vg["V_spires"]["crown"]["form"] == "spire" and vg["V_spires"]["type"] == "cypress"
        assert vg["V_pines"]["crown"]["form"] == "tiers" and vg["V_pines"]["crown"]["trunk_curve"] > 0
        assert vg["V_hedge"]["crown"]["form"] == "hedgerow" and vg["V_hedge"]["line"] and len(vg["V_hedge"]["points_uv"]) == 2
    check("foliage_archetype: painterly_cloud / cypress_spire / pine_tiers / hedgerow_mass", foliage)
    check("foliage: hedgerow without a line rejected",
          pexpect(IRError, lambda d: d["components"]["vegetation"][3].pop("along") or d["components"]["vegetation"][3].update(zone="T_mid"), "along"))
    check("foliage: geometry level name allowed, rendering key still rejected",
          pexpect(IRPermissionError, lambda d: d["components"]["vegetation"][0].update(paint_mix=0.3)))

    def bridge():
        st = {x["id"]: x for x in pc()["streets"]}
        b = st["B_timber"]
        assert b["bridge_style"] == "arched_timber", "archetype overwritten by inherited bridge_style"
        assert b["strut_angle_deg"] == 35 and b["arch_rise_m"] > 0 and b["deck_color"] == "#b89b72"
        for arch in ("stone_arch", "flat_footbridge"):
            b2 = {x["id"]: x for x in pc(lambda d, a=arch: d["components"]["bridges"][0].update(archetype=a))["streets"]}["B_timber"]
            assert b2["bridge_style"] == arch
    check("bridge_archetype: arched_timber / stone_arch / flat_footbridge", bridge)

    def enclosure():
        a = pc()
        st = {x["id"]: x for x in a["streets"]}
        assert len(st["main_street"]["points_uv"]) == 4 and st["main_street"]["ir_deflect"] == 1
        assert st["main_street"]["vista_target"] == "tower" and st["back_lane"]["vista_target"] == "tower"
        assert st["main_street"]["role"] == "primary"
        assert not any("D/H" in w for w in a["architect_ir"]["warnings"]), a["architect_ir"]["warnings"]
        wide = pc(lambda d: d["components"]["buildings"][1].update(height_class="low_1f"))
        assert any("D/H" in w and "too wide" in w for w in wide["architect_ir"]["warnings"]), wide["architect_ir"]["warnings"]
    check("enclosure_and_vistas: deflection, vista targets, D/H 0.8-2.0 warning", enclosure)

    ok = all(r[1] for r in results)
    if verbose:
        for name, passed, msg in results:
            print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  -> {msg}" if msg else ""))
        print(f"self-test: {sum(r[1] for r in results)}/{len(results)} passed")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ir", nargs="?")
    ap.add_argument("--base", help="base spec.json (colours, camera, ridges, landmarks are kept from it)")
    ap.add_argument("--out", help="write the compiled spec here")
    ap.add_argument("--check", action="store_true", help="validate and compile in memory only")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.self_test:
        return 0 if self_test() else 1
    if not a.ir or not a.base:
        ap.error("IR yaml and --base are required (or --self-test)")
    try:
        spec = compile_file(a.ir, a.base, None if a.check else a.out)
    except IRError as e:
        print(f"[architect_ir] {type(e).__name__}: {e}")
        return e.code
    except yaml.YAMLError as e:
        print(f"[architect_ir] YAML syntax error: {e}")
        return 2
    z = spec["architect_ir"]["zones"]
    print(f"[architect_ir] OK: {len(spec['terraces'])} terraces, {len(spec['water'])} water, {len(spec['streets'])} streets, "
          f"{len(spec['building_rules'])} building rules, {len(spec['vegetation'])} vegetation groups, {len(z)} zones"
          + ("" if a.check or not a.out else f" -> {a.out}"))
    for w in spec["architect_ir"].get("warnings", []):
        print(f"  WARNING {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
