"""Cross-engine whitebox check (M1 gate G4), painting-agnostic, no dependencies beyond numpy.

  python verification/tools/glb_check.py coldstart/<city> export/<city>/whitebox.glb [--compare OTHER.glb]

Checks: every architect_ir id of the compiled layout (terraces T*, streets S*, buildings B_*, landmarks LM_*,
vegetation groups) has its own node; every visual mesh has UV0 and the UV0 triangles do not overlap (rasterised at
1024 px, overlap = pixels covered by >1 triangle of the same mesh); collision meshes are separate *_col nodes; no
*_Ink outline shells; materials are standard PBR (no unnamed / missing materials), COLOR_0 alpha is 1.
--compare: node-name diff against another export (stable-id check after a Patch).
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np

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
        if "mesh" not in n or n.get("name", "").endswith("_col"):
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
    rep["pass"] = (not missing and not ink and not no_uv and not no_mat and not alpha_bad and cols and worst <= 0.001
                   and not rep["uv_outside_unit"])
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
    rep, uv_rep = check(args[0], args[1], cmp_)
    out = Path(args[1]).with_name("glb_check.json")
    out.write_text(json.dumps({"summary": rep, "uv": uv_rep}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    sys.exit(0 if rep["pass"] else 1)
