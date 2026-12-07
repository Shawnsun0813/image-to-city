"""Cross-engine whitebox check (M1 gate G4), painting-agnostic, no dependencies beyond numpy.

  python verification/tools/glb_check.py coldstart/<city> export/<city>/whitebox.glb [--compare OTHER.glb]

Checks: every architect_ir id of the compiled layout (terraces T*, streets S*, buildings B_*, landmarks LM_*,
vegetation groups) has its own node; every visual mesh has UV0 and the UV0 triangles do not overlap (rasterised at
1024 px, overlap = pixels covered by >1 triangle of the same mesh); collision meshes are separate *_col nodes; no
*_Ink outline shells; materials are standard PBR (no unnamed / missing materials), COLOR_0 alpha is 1.
--compare: node-name diff against another export (stable-id check after a Patch).
Guardrails (verification/tools/guardrails.py): G1 ridge / terrain normals not creased, G2 every vegetation group has an
alpha-masked '<group>_leaves' card mesh and no green crown blobs in its opaque mesh, G4 matte lock on every lit
material; with --skinned <whitebox_skinned.glb> also G3 (sky / water / ridges / foliage never baked) and G4 on the skin.
Entourage (tools/m2_skin/entourage.py, if <bundle>/entourage/entourage.json exists): every figure anchor and walking-path
sample within 0.05 m of a walk-collider top, and no entourage node inside the .glb (figures are never baked / collided).
--fix rewrites only the matte factors in place (exact, safe); leaf-card meshes are exempt from the unique-UV rules
(cards share one brush texture and are never baked).
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guardrails as GR  # noqa: E402

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def load_glb(path):
    b = Path(path).read_bytes()
    magic, ver, length = struct.unpack_from("<III", b, 0)
    assert magic == 0x46546C67, "not a glb"
    off, js, binc = 12, None, b""
    while off < length:
        clen, ctype = struct.unpack_from("<II", b, off)
        chunk = b[off + 8: off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:
            binc = chunk
        off += 8 + clen
    return js, binc


def accessor(js, binc, i):
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    dt = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride", 0)
    itemsize = np.dtype(dt).itemsize * n
    if stride and stride != itemsize:
        raw = np.frombuffer(binc, np.uint8, count=stride * a["count"], offset=start).reshape(a["count"], stride)
        return raw[:, :itemsize].copy().view(dt).reshape(a["count"], n)
    return np.frombuffer(binc, dt, count=a["count"] * n, offset=start).reshape(a["count"], n)


def uv_overlap(uv, idx, res=1024):
    """Share of covered UV pixels that more than one triangle covers (0 = no overlap)."""
    cnt = np.zeros((res, res), np.uint16)
    tris = uv[idx.reshape(-1, 3)] * (res - 1)
    for t in tris:
        x0, y0 = np.floor(t.min(0)).astype(int)
        x1, y1 = np.ceil(t.max(0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, res - 1), min(y1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = t
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-9:
            continue
        l1 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / d
        l2 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / d
        l3 = 1 - l1 - l2
        e = -1e-4      # strictly inside (shared edges between neighbour charts are not overlaps)
        inside = (l1 > -e) & (l2 > -e) & (l3 > -e)
        cnt[y0:y1 + 1, x0:x1 + 1] += inside.astype(np.uint16)
    covered = (cnt > 0).sum()
    return float((cnt > 1).sum()) / float(max(covered, 1)), float(covered) / (res * res)


def check(city, glb, compare=None):
    js, binc = load_glb(glb)
    layout = json.loads((Path(city) / "build" / "layout.json").read_text(encoding="utf-8"))
    nodes = js.get("nodes", [])
    names = [n.get("name", "") for n in nodes]
    nameset = set(names)
    want = {"terraces": {t["id"] for t in layout["terraces"]},
            "streets": {s["id"] for s in layout["streets"]},
            "buildings": {b["id"] for b in layout["buildings"]},
            "landmarks": {"LM_" + l["id"] for l in layout["landmarks"]},
            "vegetation": {t.get("group") for t in layout["trees"] if t.get("group")} | {h["id"] for h in layout.get("hedges", [])}}
    missing = {k: sorted(v - nameset) for k, v in want.items() if v - nameset}
    cols = [n for n in names if n.endswith("_col")]
    ink = [n for n in names if n.endswith("_Ink")]
    mats = js.get("materials", [])
    uv_rep, worst, no_uv, alpha_bad, no_mat = [], 0.0, [], [], []
    for n in nodes:
        if "mesh" not in n or n.get("name", "").endswith("_col") or n.get("name", "").endswith("_leaves"):
            continue
        for prim in js["meshes"][n["mesh"]]["primitives"]:
            at = prim["attributes"]
            if prim.get("material") is None:
                no_mat.append(n["name"])
            if "TEXCOORD_0" not in at:
                no_uv.append(n["name"])
                continue
            uv = accessor(js, binc, at["TEXCOORD_0"]).astype(np.float64)
            idx = accessor(js, binc, prim["indices"]).ravel() if "indices" in prim else np.arange(len(uv))
            ov, cov = uv_overlap(uv, idx)
            worst = max(worst, ov)
            uv_rep.append({"node": n["name"], "tris": int(len(idx) // 3), "overlap": round(ov, 5), "coverage": round(cov, 3),
                           "in_unit_square": bool(uv.min() >= -1e-4 and uv.max() <= 1 + 1e-4)})
            if "COLOR_0" in at:
                c = accessor(js, binc, at["COLOR_0"])
                if c.shape[1] == 4:
                    amin = c[:, 3].min() / (65535.0 if c.dtype == np.uint16 else 255.0 if c.dtype == np.uint8 else 1.0)
                    if amin < 0.999:
                        alpha_bad.append(n["name"])
    rep = {"glb": str(glb), "nodes": len(nodes), "missing_ids": missing,
           "id_counts": {k: len(v) for k, v in want.items()},
           "colliders": len(cols), "ink_shells": len(ink), "materials": [m.get("name") for m in mats],
           "meshes_without_uv": no_uv, "meshes_without_material": no_mat, "alpha_not_opaque": alpha_bad,
           "uv_worst_overlap": round(worst, 5), "uv_meshes": len(uv_rep),
           "uv_outside_unit": [u["node"] for u in uv_rep if not u["in_unit_square"]]}
    # ---- guardrails
    g = {}
    crease = {}
    organic = {t["id"] for t in layout["terraces"] if str(t.get("edge", "")) in ("slope", "vegetated_slope", "natural")}
    for n in nodes:
        nm = n.get("name", "")
        # organic surfaces only: ridges / hill and the hillside skins of slope-edged terraces (stepped curbs and
        # retaining walls are architecture with intended hard edges)
        if "mesh" not in n or not (GR.is_never_bake(nm) == "ridge" or (nm.endswith("_skin") and nm[:-5] in organic)):
            continue
        for prim in js["meshes"][n["mesh"]]["primitives"]:
            at = prim["attributes"]
            if "NORMAL" in at:
                crease[nm] = round(GR.crease_share(accessor(js, binc, at["POSITION"]).astype(np.float64),
                                                   accessor(js, binc, at["NORMAL"]).astype(np.float64)), 4)
    g["G1_creased_share"] = crease
    g1 = [f"{k}: {v * 100:.1f}% creased vertices" for k, v in crease.items() if v > GR.CREASE_SHARE_MAX]
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = i
    veg = {}
    for i, n in enumerate(nodes):
        if "mesh" not in n or parent.get(i) is None or nodes[parent[i]].get("name") != "vegetation":
            continue
        nm = n.get("name", "")
        alpha_mask, greens, tris = False, 0, 0
        for prim in js["meshes"][n["mesh"]]["primitives"]:
            mi = prim.get("material")
            if mi is not None and mats[mi].get("alphaMode") == "MASK":
                alpha_mask = True
            if "COLOR_0" in prim["attributes"] and not nm.endswith("_leaves"):
                c = accessor(js, binc, prim["attributes"]["COLOR_0"]).astype(np.float64)
                if c.max() > 1.5:
                    c = c / (65535.0 if c.max() > 255 else 255.0)
                idx = accessor(js, binc, prim["indices"]).ravel() if "indices" in prim else np.arange(len(c))
                tc = c[idx.reshape(-1, 3)].mean(1)
                greens += int(((tc[:, 1] > tc[:, 0] + 0.02) & (tc[:, 1] > tc[:, 2])).sum())
                tris += len(tc)
        veg[nm] = {"is_leaves": nm.endswith("_leaves"), "alpha_mask": alpha_mask, "green_share": greens / tris if tris else 0.0}
    g2 = GR.foliage_card_check(veg)
    g4 = GR.matte_check(js, fix=False)
    g.update(G2_foliage=g2, G4_matte=g4)
    # ---- universal watertight grounding
    world = {}
    for i, n in enumerate(nodes):
        if "mesh" not in n:
            continue
        nm = n.get("name", "")
        P = np.concatenate([accessor(js, binc, pr["attributes"]["POSITION"]).astype(np.float64)
                            for pr in js["meshes"][n["mesh"]]["primitives"]])
        t = np.array(n.get("translation", [0, 0, 0]), float)
        world[nm] = P + t
    tb = layout.get("terrain_base")
    gc = GR.terrain_continuity(tb, layout["streets"], layout["terraces"])
    if "TerrainBase" not in world:
        gc.append("TerrainBase node missing from the .glb")
    water = layout.get("water") or []
    wl = min(float(w["level_m"]) for w in water) if water else None
    ge = GR.embedding_check({k: float(v[:, 1].min()) for k, v in world.items()}, layout["streets"], layout["buildings"], wl)
    tops = {}
    for stt in layout["streets"]:
        if stt["id"] in world and stt["kind"] in ("street", "lane"):
            V = world[stt["id"]]
            tops[stt["id"]] = V[V[:, 1] >= np.percentile(V[:, 1], 40)]
    gz = GR.coplanar_check(tops, layout["terraces"])
    gtf = None
    if tb:
        from matplotlib.path import Path as MPath
        tpaths = [(MPath(np.asarray(t["poly"], float)), float(t["y"])) for t in layout["terraces"]]
        samp = GR.terrain_base_sampler(tb)

        def ground(x, z):     # same as compile_city.solid_ground: terrace top or hill body, whichever is higher
            ins = [y for pth, y in tpaths if pth.contains_point((x, z))]
            h = samp(x, z)
            hb = (h + float(tb.get("sink_m", 0.08))) if h is not None else -1e9
            return max(max(ins) if ins else 0.0, hb)
        gtf = GR.tree_ground_check(layout["trees"], layout["streets"], ground)
    g.update(terrain_continuity=gc, solid_embedding=ge, coplanar=gz, tree_grounding=gtf or [])
    # painting-view occlusion / clay luminance (bundle passes next to the glb)
    bdir = Path(glb).parent
    pv = {}
    if (bdir / "id_painting.png").exists() and (bdir / "ids.json").exists():
        from PIL import Image
        idj = json.loads((bdir / "ids.json").read_text(encoding="utf-8"))
        lut = np.array(idj["lut"], float)
        raw = np.asarray(Image.open(bdir / "id_painting.png").convert("RGB"))
        q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
        codes = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
        bcodes = {v for k, v in idj["nodes"].items() if k.startswith("B_") or k.startswith("LM_")}
        lum = None
        if (bdir / "clay_view_painting.png").exists():
            cl = np.asarray(Image.open(bdir / "clay_view_painting.png").convert("RGB"), float) / 255.0
            lum = cl @ np.array([0.2126, 0.7152, 0.0722])
        pv = GR.painting_view_check(codes, bcodes, lum)
    g["painting_view"] = pv
    ent = {"present": False, "fail": []}
    if (bdir / "entourage" / "entourage.json").exists():
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import entourage as ENT
        ent = ENT.check(Path(city), bdir)
    g["entourage"] = ent
    # G7 hinterland (compile_city.complete_hinterland): every generated house must be in the glb, under the painting
    # skyline and overlap-free
    hl = layout.get("hinterland") or {}
    ghl = []
    if hl.get("triggered"):
        hl_ids = {b["id"] for b in layout["buildings"] if b.get("hinterland")}
        if hl_ids - nameset:
            ghl.append(f"{len(hl_ids - nameset)} hinterland houses missing from the glb")
        if hl.get("skyline_violations"):
            ghl.append(f"{hl['skyline_violations']} hinterland houses above the painting skyline")
        if hl.get("overlaps"):
            ghl.append(f"{hl['overlaps']} hinterland overlaps")
    g["hinterland"] = {"triggered": bool(hl.get("triggered")), "placed": hl.get("placed", 0), "fail": ghl}
    rep["guardrails"] = g
    rep["guardrail_warn"] = pv.get("warn", [])
    rep["guardrail_fail"] = (g1 + g2 + [f"G4 {x}" for x in g4] + [f"terrain {x}" for x in gc] + [f"embed {x}" for x in ge]
                             + [f"coplanar {x}" for x in gz] + [f"trees {x}" for x in (gtf or [])] + pv.get("fail", [])
                             + [f"entourage {x}" for x in ent["fail"]] + [f"G7 {x}" for x in ghl])
    rep["pass"] = (not missing and not ink and not no_uv and not no_mat and not alpha_bad and cols and worst <= 0.001
                   and not rep["uv_outside_unit"] and not rep["guardrail_fail"])
    if compare:
        js2, _ = load_glb(compare)
        n2 = {n.get("name", "") for n in js2.get("nodes", [])}
        rep["compare"] = {"only_in_this": sorted(nameset - n2), "only_in_other": sorted(n2 - nameset)}
    return rep, uv_rep


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cmp_ = sys.argv[sys.argv.index("--compare") + 1] if "--compare" in sys.argv else None
    if cmp_ in args:
        args.remove(cmp_)
    sk = sys.argv[sys.argv.index("--skinned") + 1] if "--skinned" in sys.argv else None
    if sk in args:
        args.remove(sk)
    if "--fix" in sys.argv:       # G4 auto-fix: rewrite matte factors only, in place
        for path in [args[1]] + ([sk] if sk else []):
            js0, bin0 = load_glb(path)
            fixed = GR.matte_check(js0, fix=True)
            if fixed:
                jb = json.dumps(js0, separators=(",", ":")).encode("utf-8")
                while len(jb) % 4:
                    jb += b" "
                with open(path, "wb") as fh:
                    fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin0)))
                    fh.write(struct.pack("<II", len(jb), 0x4E4F534A)); fh.write(jb)
                    fh.write(struct.pack("<II", len(bin0), 0x004E4942)); fh.write(bin0)
                print(f"G4 fixed {len(fixed)} materials in {path}")
    rep, uv_rep = check(args[0], args[1], cmp_)
    if sk:
        js2, _ = load_glb(sk)
        g3 = GR.bake_exclusion_check(js2)
        g4s = GR.matte_check(js2)
        rep["guardrails"]["G3_bake_exclusion"] = g3
        rep["guardrails"]["G4_matte_skinned"] = g4s
        rep["guardrail_fail"] += [f"G3 {x}" for x in g3] + [f"G4 skin {x}" for x in g4s]
        rep["pass"] = rep["pass"] and not g3 and not g4s
    out = Path(args[1]).with_name("glb_check.json")
    out.write_text(json.dumps({"summary": rep, "uv": uv_rep}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    sys.exit(0 if rep["pass"] else 1)
