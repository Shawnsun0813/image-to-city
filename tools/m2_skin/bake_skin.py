"""M2 visual skin, step 2: project the restyled camera frames onto the whitebox UV atlases ($0, local).

  python tools/m2_skin/bake_skin.py export/<city> [--px-per-m 10] [--hero-weight 2.0]

Reads export/<city>/whitebox.glb (non-overlapping UV0 per node), cameras.json (calibrated intrinsics + poses),
depth_<cam>_16.png (packed 16-bit view depth) and skin/restyle_<cam>.png. For every texel of every visual mesh:
world position -> each camera -> in frame and not occluded (depth test) -> colour weighted by |n . view|^2, distance
and frame-border fade (the painting camera gets --hero-weight). Unseen texels fall back to the mesh vertex colour;
empty atlas space is padded from the nearest texel (no seams under mip-mapping).
Writes skin/whitebox_skinned.glb (one baseColor texture per node, KHR_materials_unlit, COLOR_0 removed, colliders
untouched) and skin/skin_report.json: coverage per node / group, per-camera share, and cross-view consistency
(weighted colour spread of texels seen by >= 2 cameras, 0-255).
"""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verification" / "tools"))
from glb_check import load_glb, accessor  # noqa: E402


def node_matrices(js):
    """Global 4x4 matrix per node index."""
    nodes = js.get("nodes", [])
    local = []
    for n in nodes:
        if "matrix" in n:
            local.append(np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T)
            continue
        t = np.array(n.get("translation", [0, 0, 0]), dtype=np.float64)
        x, y, z, w = n.get("rotation", [0, 0, 0, 1])
        s = np.array(n.get("scale", [1, 1, 1]), dtype=np.float64)
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        M = np.eye(4)
        M[:3, :3] = R * s
        M[:3, 3] = t
        local.append(M)
    glob = [None] * len(nodes)
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = i

    def g(i):
        if glob[i] is None:
            glob[i] = (g(parent[i]) @ local[i]) if i in parent else local[i]
        return glob[i]
    for i in range(len(nodes)):
        g(i)
    return glob, parent


def group_of(js, parent, i):
    while i in parent:
        i = parent[i]
        nm = js["nodes"][i].get("name", "")
        if nm in ("terraces", "streets", "buildings", "landmarks", "vegetation", "context", "colliders"):
            return nm
    return "context"


def rasterize(uv_px, tri, res):
    """Texel samples of the UV triangles: (ty, tx, tri_index, bary[3]). Tiny triangles get their centroid texel."""
    ys, xs, ti, bs = [], [], [], []
    for k, (a, b, c) in enumerate(tri):
        A, B, C = uv_px[a], uv_px[b], uv_px[c]
        x0, y0 = np.floor(np.minimum(np.minimum(A, B), C)).astype(int)
        x1, y1 = np.ceil(np.maximum(np.maximum(A, B), C)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, res - 1), min(y1, res - 1)
        d = (B[1] - C[1]) * (A[0] - C[0]) + (C[0] - B[0]) * (A[1] - C[1])
        if abs(d) < 1e-12 or x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        l1 = ((B[1] - C[1]) * (gx - C[0]) + (C[0] - B[0]) * (gy - C[1])) / d
        l2 = ((C[1] - A[1]) * (gx - C[0]) + (A[0] - C[0]) * (gy - C[1])) / d
        l3 = 1 - l1 - l2
        m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
        if not m.any():
            cx, cy = (A + B + C) / 3
            ys.append(np.array([min(int(cy), res - 1)])); xs.append(np.array([min(int(cx), res - 1)]))
            ti.append(np.array([k])); bs.append(np.array([[1 / 3, 1 / 3, 1 / 3]]))
            continue
        ys.append((gy[m] - 0.5).astype(int)); xs.append((gx[m] - 0.5).astype(int))
        ti.append(np.full(m.sum(), k)); bs.append(np.stack([l1[m], l2[m], l3[m]], 1))
    if not ys:
        return None
    return np.concatenate(ys), np.concatenate(xs), np.concatenate(ti), np.concatenate(bs)


def bilinear(img, u, v):
    h, w = img.shape[:2]
    u = np.clip(u - 0.5, 0, w - 1.001)
    v = np.clip(v - 0.5, 0, h - 1.001)
    x0, y0 = u.astype(int), v.astype(int)
    fx, fy = (u - x0)[:, None], (v - y0)[:, None]
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy)
            + img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--px-per-m", type=float, default=10.0)
    ap.add_argument("--hero-weight", type=float, default=2.0)
    ap.add_argument("--max-res", type=int, default=1024)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    bundle = Path(a.bundle)
    skin = bundle / "skin"
    cj = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))
    far = float(cj["depth"]["far_m"])
    cams = []
    for c in cj["cameras"]:
        rp = skin / f"restyle_{c['name']}.png"
        dp = bundle / f"depth_{c['name']}_16.png"
        if not rp.exists() or not dp.exists():
            print(f"skip camera {c['name']} (missing restyle or depth)")
            continue
        M = np.array(c["world_from_camera"], dtype=np.float64)
        d16 = np.asarray(Image.open(dp).convert("RGB"), dtype=np.float64)
        depth = (d16[..., 0] * 256 + d16[..., 1]) / 65535.0 * far
        col = np.asarray(Image.open(rp).convert("RGB").resize((c["width"], c["height"])), dtype=np.float32)
        cams.append({"name": c["name"], "R": M[:3, :3], "t": M[:3, 3], "k": c["intrinsics"], "w": c["width"], "h": c["height"],
                     "depth": depth, "img": col, "hero": c["role"] == "painting"})
    js, binc = load_glb(bundle / "whitebox.glb")
    G, parent = node_matrices(js)
    bin_out = bytearray(binc)
    while len(bin_out) % 4:
        bin_out.append(0)
    js.setdefault("images", []); js.setdefault("textures", []); js.setdefault("samplers", [])
    js["samplers"].append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    samp = len(js["samplers"]) - 1
    report = {"nodes": {}, "groups": {}, "camera_share": {c["name"]: 0.0 for c in cams}, "cameras": [c["name"] for c in cams]}
    spread_all, n_multi = [], 0
    done_mesh = {}
    for ni, n in enumerate(js["nodes"]):
        if "mesh" not in n or n.get("name", "").endswith("_col") or group_of(js, parent, ni) == "colliders":
            continue
        if n["mesh"] in done_mesh:
            continue
        done_mesh[n["mesh"]] = ni
        grp = group_of(js, parent, ni)
        M = G[ni]
        for prim in js["meshes"][n["mesh"]]["primitives"]:
            at = prim["attributes"]
            if "TEXCOORD_0" not in at:
                continue
            P = accessor(js, binc, at["POSITION"]).astype(np.float64)
            P = (M[:3, :3] @ P.T).T + M[:3, 3]
            uv = accessor(js, binc, at["TEXCOORD_0"]).astype(np.float64)
            idx = accessor(js, binc, prim["indices"]).ravel() if "indices" in prim else np.arange(len(P))
            tri = idx.reshape(-1, 3)
            vc = accessor(js, binc, at["COLOR_0"]).astype(np.float64)[:, :3] if "COLOR_0" in at else np.full((len(P), 3), 0.6)
            if vc.max() > 1.5:
                vc = vc / (65535.0 if vc.max() > 255 else 255.0)
            fa = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
            area = 0.5 * np.linalg.norm(fa, axis=1).sum()
            res = int(2 ** np.clip(np.ceil(np.log2(max(np.sqrt(area) * a.px_per_m, 32))), 5, np.log2(a.max_res)))
            fn = fa / (np.linalg.norm(fa, axis=1, keepdims=True) + 1e-12)
            r = rasterize(uv * res, tri, res)
            if r is None:
                continue
            ty, tx, ti, bary = r
            pos = (P[tri[ti, 0]] * bary[:, :1] + P[tri[ti, 1]] * bary[:, 1:2] + P[tri[ti, 2]] * bary[:, 2:3])
            nrm = fn[ti]
            base = (vc[tri[ti, 0]] * bary[:, :1] + vc[tri[ti, 1]] * bary[:, 1:2] + vc[tri[ti, 2]] * bary[:, 2:3])
            base = lin_to_srgb(base) * 255.0
            S = len(pos)
            wsum = np.zeros(S); csum = np.zeros((S, 3)); c2sum = np.zeros((S, 3)); ncam = np.zeros(S, int)
            for c in cams:
                pc = (pos - c["t"]) @ c["R"]                     # camera coords (R columns = camera axes)
                z = -pc[:, 2]
                ok = z > 0.3
                k = c["k"]
                u = k["cx"] + k["fx"] * pc[:, 0] / np.where(ok, z, 1)
                v = k["cy"] - k["fy"] * pc[:, 1] / np.where(ok, z, 1)
                ok &= (u >= 0) & (u < c["w"] - 1) & (v >= 0) & (v < c["h"] - 1)
                if not ok.any():
                    continue
                iu, iv = u[ok].astype(int), v[ok].astype(int)
                d = c["depth"][iv, iu]
                vis = np.zeros(S, bool)
                vis[np.where(ok)[0]] = z[ok] <= d + 0.12 + 0.012 * z[ok]
                if not vis.any():
                    continue
                vd = c["t"][None, :] - pos[vis]
                vd /= np.linalg.norm(vd, axis=1, keepdims=True) + 1e-9
                cosv = np.abs((nrm[vis] * vd).sum(1))
                bu = np.minimum(u[vis], c["w"] - u[vis]) / c["w"]
                bv = np.minimum(v[vis], c["h"] - v[vis]) / c["h"]
                fade = np.clip(np.minimum(bu, bv) / 0.06, 0.15, 1.0)
                w = cosv ** 2 * fade / (1.0 + (z[vis] / 80.0) ** 2) * (a.hero_weight if c["hero"] else 1.0)
                w = np.where(cosv < 0.08, 0.0, w)
                col = bilinear(c["img"], u[vis], v[vis])
                wsum[vis] += w; csum[vis] += col * w[:, None]; c2sum[vis] += col * col * w[:, None]
                ncam[vis] += (w > 0)
                report["camera_share"][c["name"]] += float(w.sum())
            seen = wsum > 1e-9
            out = base.copy()
            out[seen] = csum[seen] / wsum[seen, None]
            multi = ncam >= 2
            if multi.any():
                var = np.maximum(c2sum[multi] / wsum[multi, None] - out[multi] ** 2, 0)
                spread_all.append(np.sqrt(var).mean(1))
                n_multi += int(multi.sum())
            tex = np.zeros((res, res, 3), np.float32)
            have = np.zeros((res, res), bool)
            tex[ty, tx] = out
            have[ty, tx] = True
            if (~have).any():
                _, (iy, ix) = ndimage.distance_transform_edt(~have, return_indices=True)
                tex = tex[iy, ix]
            buf = io.BytesIO()
            Image.fromarray(np.clip(tex, 0, 255).astype(np.uint8)).save(buf, "PNG", optimize=True)
            png = buf.getvalue()
            off = len(bin_out)
            bin_out += png
            while len(bin_out) % 4:
                bin_out.append(0)
            js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(png)})
            js["images"].append({"bufferView": len(js["bufferViews"]) - 1, "mimeType": "image/png", "name": f"skin_{n.get('name', ni)}"})
            js["textures"].append({"sampler": samp, "source": len(js["images"]) - 1})
            js.setdefault("materials", []).append({"name": f"skin_{n.get('name', ni)}",
                                                   "pbrMetallicRoughness": {"baseColorTexture": {"index": len(js["textures"]) - 1},
                                                                            "metallicFactor": 0.0, "roughnessFactor": 1.0},
                                                   "extensions": {"KHR_materials_unlit": {}}})
            prim["material"] = len(js["materials"]) - 1
            at.pop("COLOR_0", None)
            cov = float(seen.mean())
            report["nodes"][n.get("name", str(ni))] = {"group": grp, "res": res, "texels": S, "seen": round(cov, 3)}
            g = report["groups"].setdefault(grp, {"texels": 0, "seen": 0})
            g["texels"] += S; g["seen"] += int(seen.sum())
        print(f"{n.get('name', ni):28s} {grp:10s} res {report['nodes'].get(n.get('name', str(ni)), {}).get('res', '-')}"
              f" seen {report['nodes'].get(n.get('name', str(ni)), {}).get('seen', '-')}")
    js.setdefault("extensionsUsed", [])
    if "KHR_materials_unlit" not in js["extensionsUsed"]:
        js["extensionsUsed"].append("KHR_materials_unlit")
    js["buffers"][0]["byteLength"] = len(bin_out)
    jb = json.dumps(js, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    total = 12 + 8 + len(jb) + 8 + len(bin_out)
    with open(skin / "whitebox_skinned.glb", "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A)); f.write(jb)
        f.write(struct.pack("<II", len(bin_out), 0x004E4942)); f.write(bytes(bin_out))
    tot = sum(g["texels"] for g in report["groups"].values())
    report["coverage_all"] = round(sum(g["seen"] for g in report["groups"].values()) / max(tot, 1), 3)
    for g in report["groups"].values():
        g["coverage"] = round(g["seen"] / max(g["texels"], 1), 3)
    s = sum(report["camera_share"].values()) or 1
    report["camera_share"] = {k: round(v / s, 3) for k, v in report["camera_share"].items()}
    sp = np.concatenate(spread_all) if spread_all else np.zeros(1)
    report["cross_view"] = {"texels_seen_by_2plus": n_multi, "median_rgb_spread": round(float(np.median(sp)), 1),
                            "p90_rgb_spread": round(float(np.percentile(sp, 90)), 1)}
    report["glb"] = (skin / "whitebox_skinned.glb").as_posix()
    (skin / "skin_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("coverage_all", "groups", "camera_share", "cross_view")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
