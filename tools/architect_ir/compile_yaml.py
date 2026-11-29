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


def forbidden_key(k):
    """A key is forbidden when any of its words (split on _ - . and camelCase) starts with a rendering-layer word."""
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
ZONE_KEYS = {"id", "terrace", "water", "no_build", "inset", "label", "provenance"}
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


# ---------------------------------------------------------------- colour inheritance (rendering-layer fields, base spec only)
WATER_COLOUR_KEYS = ("color", "shallow_color")
BRIDGE_KEEP_KEYS = ("deck_color", "railing_color", "bridge_style")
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
RELATIONS = {"fronts", "crosses", "overlooks", "connects", "frames", "screens"}


def order_like(base_list, new_list):
    """Items whose id exists in the base list keep the base order (so per-item diffs line up); new ids follow in IR order."""
    pos = {it.get("id"): i for i, it in enumerate(base_list or []) if isinstance(it, dict) and it.get("id")}
    known = sorted((it for it in new_list if it.get("id") in pos), key=lambda it: pos[it["id"]])
    return known + [it for it in new_list if it.get("id") not in pos]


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
    terraces = []
    for zid in terr_ids:
        z = lay.zones[zid]
        t = z["terrace"]
        item = {"id": zid, "label": z["label"], "polygon_uv": rect_poly(z["rect"]),
                "level": {"of": t["above"], "rise_m": t["rise_m"]}, "edge": t["edge"],
                **{k: t[k] for k in ("slope_run_ratio", "slope_max_run_m") if k in t},
                "provenance": z["provenance"], "ir_slope": t["slope"]}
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
        only(s, {"id", "width", "through", "kind", "label", "provenance"}, pth, required=("id", "width", "through"))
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
        streets.append({"id": sid, "kind": lv["kind"] if kind == "auto" else kind, "points_uv": pts,
                        "width_m": lv["width_m"], "provenance": s.get("provenance", "根据原画推断"), "ir_width": s["width"]})
        street_ids.add(sid)

    comps = only(ir.get("components", {}) or {}, COMP_KEYS, "$.components")
    for i, b in enumerate(comps.get("bridges", []) or []):
        pth = f"$.components.bridges[{i}]"
        only(b, {"id", "bridge_form", "width", "from", "to", "provenance", "label"}, pth,
             required=("id", "bridge_form", "width", "from", "to"))
        bid = ident(b["id"], f"{pth}.id")
        bf = level(P, "bridge_form", b["bridge_form"], f"{pth}.bridge_form")
        if not bf:
            continue                     # bridge_form: none
        lv = level(P, "street_width", b["width"], f"{pth}.width")
        a, c = lay.anchor(b["from"], f"{pth}.from", base), lay.anchor(b["to"], f"{pth}.to", base)
        span = math.hypot((c[0] - a[0]) * W, (c[1] - a[1]) * D)
        item = {"id": bid, "kind": "bridge", "points_uv": [r4(a), r4(c)], "width_m": lv["width_m"],
                "arch_rise_m": round(bf["rise_ratio"] * span, 2), "provenance": b.get("provenance", "根据原画推断"),
                "ir_bridge_form": b["bridge_form"]}
        inherit(item, base_streets, bid, BRIDGE_KEEP_KEYS, lambda s: s.get("kind") == "bridge")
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
        only(b, {"id", "zone", "along", "side", "cluster_layout", "height_class", "roof_form", "roof_pitch",
                 "plot_width", "count", "ridge_dir_deg", "ridge", "label", "provenance"}, pth,
             required=("id", "cluster_layout", "height_class", "roof_form", "roof_pitch", "plot_width"))
        rid = ident(b["id"], f"{pth}.id")
        cl = level(P, "cluster_layout", b["cluster_layout"], f"{pth}.cluster_layout")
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
                ("cluster_layout", "height_class", "roof_form", "roof_pitch", "plot_width")}}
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
        inherit(rule, base_rules, rid, RULE_COLOUR_KEYS, lambda s: any(k in s for k in RULE_COLOUR_KEYS))
        rules.append(rule)
        comp_ids.add(rid)
    out["building_rules"] = rules

    # vegetation
    base_veg = base.get("vegetation", []) or []
    veg = []
    for i, v in enumerate(comps.get("vegetation", []) or []):
        pth = f"$.components.vegetation[{i}]"
        only(v, {"id", "type", "zone", "points", "canopy_density", "tree_form", "tree_height", "count", "label",
                 "provenance"}, pth, required=("id", "type", "tree_form", "tree_height"))
        vid = ident(v["id"], f"{pth}.id")
        level(P, "tree_type", v["type"], f"{pth}.type")
        tf = level(P, "tree_form", v["tree_form"], f"{pth}.tree_form")
        th = level(P, "tree_height", v["tree_height"], f"{pth}.tree_height")
        item = {"id": vid, "type": v["type"], "height_m": th["height_m"], "crown": dict(tf),
                "provenance": v.get("provenance", "根据原画推断"),
                "ir_levels": {k: v[k] for k in ("tree_form", "tree_height", "canopy_density") if k in v}}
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
        inherit(item, base_veg, vid, ("colors",), lambda s, t=v["type"]: s.get("type") == t and "colors" in s)
        veg.append(item)
        comp_ids.add(vid)
    out["vegetation"] = veg

    # landmark positions (geometry / parts stay in the base spec)
    lms = {lm.get("id"): lm for lm in out.get("landmarks", [])}
    for i, lm in enumerate(comps.get("landmarks", []) or []):
        pth = f"$.components.landmarks[{i}]"
        only(lm, {"id", "at", "on_terrace"}, pth, required=("id",))
        if lm["id"] not in lms:
            raise IRError(f"{pth}.id: landmark '{lm['id']}' is not in the base spec (IR only places existing landmarks)")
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
                    if k in src:
                        it[k] = copy.deepcopy(src[k])
    out["architect_ir"] = {"schema": SCHEMA_TAG, "source": source,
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
