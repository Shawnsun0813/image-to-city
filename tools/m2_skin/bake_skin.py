"""M2 visual skin, step 2: project the restyled camera frames onto the whitebox UV atlases ($0, local). v1.

  python tools/m2_skin/bake_skin.py export/<city> [--max-angle 72] [--power 6] [--erode 3] [--edge-px 3] [--legacy]

Reads export/<city>/whitebox.glb (non-overlapping UV0 per node), cameras.json (calibrated intrinsics + poses),
depth_<cam>_16.png (packed 16-bit view depth), id_<cam>.png + ids.json (object-id pass) and skin/restyle_<cam>.png.
For every texel of every visual mesh: world position -> each camera -> accepted only if
  (a) it lies inside ITS OWN object's id mask eroded by --erode px,
  (b) no nearer surface sits inside a --edge-px window around it (depth-discontinuity margin),
  (c) the view ray is within --max-angle of the surface normal (grazing views rejected).
Weight = |n.v|^--power x (pixels per metre)^--res-weight x frame-border fade (painting camera x --hero-weight).
Frequency-split fusion: low frequencies = weighted mean of all accepted views, high frequencies = the single best
(most head-on) view. Unobserved texels are filled smoothly by push-pull from observed texels of the same object;
objects never observed take their semantic-class mean, modulated by their vertex-colour value.
--legacy reproduces v0 (depth test only, |n.v|^2, nearest-texel padding, vertex-colour fallback) for comparisons.
Writes skin/whitebox_skinned.glb (skin/whitebox_skinned_v0.glb with --legacy): one baseColor texture per node,
KHR_materials_unlit, COLOR_0 removed, colliders untouched; and skin/skin_report.json (observed vs filled UV coverage,
per-camera share, cross-view consistency).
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

GROUPS = ("terraces", "streets", "buildings", "landmarks", "vegetation", "context", "colliders")


def node_matrices(js):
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
        if js["nodes"][i].get("name", "") in GROUPS:
            return js["nodes"][i]["name"]
    return "context"


def rasterize(uv_px, tri, res):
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


def nblur(img, w, sigma):
    """Mask-aware Gaussian blur: unobserved texels contribute nothing."""
    num = np.stack([ndimage.gaussian_filter(img[..., k] * w, sigma) for k in range(3)], -1)
    den = ndimage.gaussian_filter(w, sigma)[..., None]
    return np.where(den > 1e-6, num / np.maximum(den, 1e-6), img)


def pushpull(img, w):
    """Smooth hole filling: average observed texels down a pyramid, fill holes from coarser levels on the way up."""
    levels = [(img * w[..., None], w.astype(np.float64))]
    while levels[-1][1].shape[0] > 1 or levels[-1][1].shape[1] > 1:
        c, ww = levels[-1]
        h, wd = ww.shape
        h2, w2 = (h + 1) // 2, (wd + 1) // 2
        cp = np.zeros((h2 * 2, w2 * 2, 3)); wp = np.zeros((h2 * 2, w2 * 2))
        cp[:h, :wd] = c; wp[:h, :wd] = ww
        levels.append((cp.reshape(h2, 2, w2, 2, 3).sum((1, 3)), wp.reshape(h2, 2, w2, 2).sum((1, 3))))
    c, ww = levels[-1]
    col = c / np.maximum(ww[..., None], 1e-9)
    for c, ww in reversed(levels[:-1]):
        h, wd = ww.shape
        up = np.repeat(np.repeat(col, 2, 0), 2, 1)[:h, :wd]
        up = ndimage.uniform_filter(up, size=(3, 3, 1))
        own = c / np.maximum(ww[..., None], 1e-9)
        a_ = np.clip(ww, 0, 1)[..., None]
        col = own * a_ + up * (1 - a_)
    return col


def add_texture(js, bin_out, samp, prim, name, png):
    off = len(bin_out)
    bin_out += png
    while len(bin_out) % 4:
        bin_out.append(0)
    js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(png)})
    js["images"].append({"bufferView": len(js["bufferViews"]) - 1, "mimeType": "image/png", "name": f"skin_{name}"})
    js["textures"].append({"sampler": samp, "source": len(js["images"]) - 1})
    js.setdefault("materials", []).append({"name": f"skin_{name}",
                                           "pbrMetallicRoughness": {"baseColorTexture": {"index": len(js["textures"]) - 1},
                                                                    "metallicFactor": 0.0, "roughnessFactor": 1.0},
                                           "extensions": {"KHR_materials_unlit": {}}})
    prim["material"] = len(js["materials"]) - 1
    prim["attributes"].pop("COLOR_0", None)


def png_bytes(tex):
    buf = io.BytesIO()
    Image.fromarray(np.clip(tex, 0, 255).astype(np.uint8)).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--px-per-m", type=float, default=10.0)
    ap.add_argument("--hero-weight", type=float, default=2.0)
    ap.add_argument("--max-res", type=int, default=1024)
    ap.add_argument("--max-angle", type=float, default=72.0)
    ap.add_argument("--fallback-angle", type=float, default=85.0,
                    help="texels with no view inside --max-angle may use views up to this angle (flat ground / water seen from low eyes)")
    ap.add_argument("--power", type=float, default=6.0)
    ap.add_argument("--erode", type=int, default=3)
    ap.add_argument("--edge-px", type=int, default=3)
    ap.add_argument("--res-weight", type=float, default=2.0, help="weight views by (px per metre)^this; 0 = v0 distance falloff")
    ap.add_argument("--legacy", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    bundle = Path(a.bundle)
    skin = bundle / "skin"
    cj = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))
    far = float(cj["depth"]["far_m"])
    idj = json.loads((bundle / "ids.json").read_text(encoding="utf-8")) if (bundle / "ids.json").exists() else None
    lut = np.array(idj["lut"], dtype=np.float64) if idj and len(idj.get("lut", [])) == 256 else None
    node_id = idj["nodes"] if idj else {}
    cos_min = 0.08 if a.legacy else float(np.cos(np.radians(a.max_angle)))
    cos_fb = 0.08 if a.legacy else float(np.cos(np.radians(a.fallback_angle)))
    power = 2.0 if a.legacy else a.power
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
        idmap = None
        idp = bundle / f"id_{c['name']}.png"
        if not a.legacy and idp.exists() and lut is not None:
            raw = np.asarray(Image.open(idp).convert("RGB")).astype(int)
            q = np.rint((lut[raw] - 8.0) / 16.0).clip(0, 15).astype(int)
            idmap = q[..., 0] + 16 * q[..., 1] + 256 * q[..., 2]
        dmin = depth if a.legacy else ndimage.minimum_filter(depth, size=2 * a.edge_px + 1)
        cams.append({"name": c["name"], "R": M[:3, :3], "t": M[:3, 3], "k": c["intrinsics"], "w": c["width"], "h": c["height"],
                     "depth": depth, "dmin": dmin, "img": col, "hero": c["role"] == "painting", "id": idmap, "erode": {}})
    js, binc = load_glb(bundle / "whitebox.glb")
    G, parent = node_matrices(js)
    bin_out = bytearray(binc)
    while len(bin_out) % 4:
        bin_out.append(0)
    js.setdefault("images", []); js.setdefault("textures", []); js.setdefault("samplers", [])
    js["samplers"].append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    samp = len(js["samplers"]) - 1
    report = {"nodes": {}, "groups": {}, "camera_share": {c["name"]: 0.0 for c in cams}, "cameras": [c["name"] for c in cams]}
    spread_all, n_multi, pending, done_mesh = [], 0, [], set()
    for ni, n in enumerate(js["nodes"]):
        name = n.get("name", str(ni))
        if "mesh" not in n or name.endswith("_col") or n["mesh"] in done_mesh:
            continue
        grp = group_of(js, parent, ni)
        if grp == "colliders":
            continue
        done_mesh.add(n["mesh"])
        M = G[ni]
        oid = node_id.get(name)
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
            pos = P[tri[ti, 0]] * bary[:, :1] + P[tri[ti, 1]] * bary[:, 1:2] + P[tri[ti, 2]] * bary[:, 2:3]
            nrm = fn[ti]
            base = lin_to_srgb(vc[tri[ti, 0]] * bary[:, :1] + vc[tri[ti, 1]] * bary[:, 1:2] + vc[tri[ti, 2]] * bary[:, 2:3]) * 255.0
            S = len(pos)
            wsum = np.zeros(S); csum = np.zeros((S, 3)); c2sum = np.zeros((S, 3)); ncam = np.zeros(S, int)
            bestw = np.zeros(S); bestc = np.zeros((S, 3))
            fsum = np.zeros(S); fcsum = np.zeros((S, 3))
            for c in cams:
                pc = (pos - c["t"]) @ c["R"]
                z = -pc[:, 2]
                ok = z > 0.3
                k = c["k"]
                u = k["cx"] + k["fx"] * pc[:, 0] / np.where(ok, z, 1)
                v = k["cy"] - k["fy"] * pc[:, 1] / np.where(ok, z, 1)
                ok &= (u >= 0) & (u < c["w"] - 1) & (v >= 0) & (v < c["h"] - 1)
                if not ok.any():
                    continue
                okw = np.where(ok)[0]
                iu, iv = u[ok].astype(int), v[ok].astype(int)
                zz = z[ok]
                good = zz <= c["depth"][iv, iu] + 0.12 + 0.012 * zz
                if not a.legacy:
                    good &= zz - c["dmin"][iv, iu] <= 0.25 + 0.02 * zz        # (b) depth-discontinuity margin
                    if c["id"] is not None and oid is not None:              # (a) own eroded object mask
                        em = c["erode"].get(oid)
                        if em is None:
                            em = ndimage.binary_erosion(c["id"] == oid, iterations=a.erode) if a.erode > 0 else (c["id"] == oid)
                            c["erode"][oid] = em
                        good &= em[iv, iu]
                vis = okw[good]
                if len(vis) == 0:
                    continue
                vd = c["t"][None, :] - pos[vis]
                vd /= np.linalg.norm(vd, axis=1, keepdims=True) + 1e-9
                cosv = np.abs((nrm[vis] * vd).sum(1))
                bu = np.minimum(u[vis], c["w"] - u[vis]) / c["w"]
                bv = np.minimum(v[vis], c["h"] - v[vis]) / c["h"]
                fade = np.clip(np.minimum(bu, bv) / 0.06, 0.15, 1.0)
                if a.legacy or a.res_weight <= 0:
                    dist_term = 1.0 / (1.0 + (z[vis] / 80.0) ** 2)
                else:                      # resolution priority: (pixels per metre on the surface)^res_weight
                    dist_term = np.minimum(k["fy"] / np.maximum(z[vis], 0.5) / 20.0, 50.0) ** a.res_weight
                w = cosv ** power * fade * dist_term * (a.hero_weight if c["hero"] else 1.0)
                fb = (cosv < cos_min) & (cosv >= cos_fb)                       # grazing tier, used only where no head-on view
                if fb.any() and not a.legacy:
                    colf = bilinear(c["img"], u[vis[fb]], v[vis[fb]])
                    wf = w[fb]
                    fsum[vis[fb]] += wf; fcsum[vis[fb]] += colf * wf[:, None]
                w = np.where(cosv < cos_min, 0.0, w)                          # (c) grazing views rejected
                keep = w > 0
                vis, w = vis[keep], w[keep]
                if len(vis) == 0:
                    continue
                col = bilinear(c["img"], u[vis], v[vis])
                wsum[vis] += w; csum[vis] += col * w[:, None]; c2sum[vis] += col * col * w[:, None]
                ncam[vis] += 1
                better = w > bestw[vis]
                bestw[vis[better]] = w[better]; bestc[vis[better]] = col[better]
                report["camera_share"][c["name"]] += float(w.sum())
            seen = wsum > 1e-12
            out = base.copy()
            out[seen] = csum[seen] / wsum[seen, None]
            fbuse = (~seen) & (fsum > 1e-12)
            if fbuse.any():
                fc = fcsum[fbuse] / fsum[fbuse, None]
                out[fbuse] = fc
                bestc[fbuse] = fc
            seen_head = seen.copy()
            seen = seen | fbuse
            multi = ncam >= 2
            if multi.any():
                var = np.maximum(c2sum[multi] / wsum[multi, None] - out[multi] ** 2, 0)
                spread_all.append(np.sqrt(var).mean(1))
                n_multi += int(multi.sum())
            report["nodes"][name] = {"group": grp, "res": res, "texels": S, "observed": round(float(seen.mean()), 3),
                                     "observed_head_on": round(float(seen_head.mean()), 3), "filled": round(1.0 - float(seen.mean()), 3)}
            g = report["groups"].setdefault(grp, {"texels": 0, "seen": 0, "head_on": 0})
            g["texels"] += S; g["seen"] += int(seen.sum()); g["head_on"] += int(seen_head.sum())
            if a.legacy:
                tex = np.zeros((res, res, 3), np.float32)
                have = np.zeros((res, res), bool)
                tex[ty, tx] = out
                have[ty, tx] = True
                if (~have).any():
                    _, (iy, ix) = ndimage.distance_transform_edt(~have, return_indices=True)
                    tex = tex[iy, ix]
                add_texture(js, bin_out, samp, prim, name, png_bytes(tex))
                continue
            A = np.zeros((res, res, 3)); B = np.zeros((res, res, 3)); obs = np.zeros((res, res))
            A[ty[seen], tx[seen]] = out[seen]
            B[ty[seen], tx[seen]] = bestc[seen]
            obs[ty[seen], tx[seen]] = 1.0
            tex = None
            if obs.sum() > 0:
                sig = max(1.5, res / 256.0)
                fused = np.clip(nblur(A, obs, sig) + (B - nblur(B, obs, sig)), 0, 255)   # low = all views, high = best view
                tex = pushpull(fused, obs)
            pending.append({"prim": prim, "name": name, "grp": grp, "tex": tex, "res": res, "base_mean": base.mean(0),
                            "obs_mean": out[seen].mean(0) if seen.any() else None})
        print(f"{name:28s} {grp:10s} {report['nodes'].get(name, {}).get('res', '-')!s:>5} observed {report['nodes'].get(name, {}).get('observed', '-')}")
    if not a.legacy:
        cls = {}
        for it in pending:
            if it["obs_mean"] is not None:
                cls.setdefault(it["grp"], []).append((it["obs_mean"], it["base_mean"]))
        allp = [p for v in cls.values() for p in v]
        for it in pending:
            tex = it["tex"]
            if tex is None:                                   # never observed: semantic-class mean, own value kept
                pairs = cls.get(it["grp"]) or allp
                om = np.mean([p[0] for p in pairs], 0) if pairs else np.array([170.0, 160.0, 140.0])
                bm = np.mean([p[1] for p in pairs], 0) if pairs else it["base_mean"]
                kv = (it["base_mean"].mean() + 1.0) / (bm.mean() + 1.0)
                tex = np.tile(np.clip(om * kv, 0, 255), (it["res"], it["res"], 1))
                report["nodes"][it["name"]]["class_fill"] = True
            add_texture(js, bin_out, samp, it["prim"], it["name"], png_bytes(tex))
    js.setdefault("extensionsUsed", [])
    if "KHR_materials_unlit" not in js["extensionsUsed"]:
        js["extensionsUsed"].append("KHR_materials_unlit")
    js["buffers"][0]["byteLength"] = len(bin_out)
    jb = json.dumps(js, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    outname = "whitebox_skinned_v0.glb" if a.legacy else "whitebox_skinned.glb"
    with open(skin / outname, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin_out)))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A)); f.write(jb)
        f.write(struct.pack("<II", len(bin_out), 0x004E4942)); f.write(bytes(bin_out))
    tot = sum(g["texels"] for g in report["groups"].values())
    report["observed_uv"] = round(sum(g["seen"] for g in report["groups"].values()) / max(tot, 1), 3)
    report["observed_head_on_uv"] = round(sum(g.get("head_on", g["seen"]) for g in report["groups"].values()) / max(tot, 1), 3)
    report["observed_grazing_fallback_uv"] = round(report["observed_uv"] - report["observed_head_on_uv"], 3)
    report["filled_uv"] = round(1.0 - report["observed_uv"], 3)
    report["fill_method"] = "nearest texel + vertex colour (v0)" if a.legacy else "push-pull within object; semantic-class mean for never-observed objects"
    report["class_filled_objects"] = sum(1 for v in report["nodes"].values() if v.get("class_fill"))
    report["params"] = {k: getattr(a, k) for k in ("max_angle", "fallback_angle", "power", "erode", "edge_px", "hero_weight", "px_per_m", "res_weight", "legacy")}
    for g in report["groups"].values():
        g["observed"] = round(g["seen"] / max(g["texels"], 1), 3)
    s = sum(report["camera_share"].values()) or 1
    report["camera_share"] = {k: round(v / s, 3) for k, v in report["camera_share"].items()}
    sp = np.concatenate(spread_all) if spread_all else np.zeros(1)
    report["cross_view"] = {"texels_seen_by_2plus": n_multi, "median_rgb_spread": round(float(np.median(sp)), 1),
                            "p90_rgb_spread": round(float(np.percentile(sp, 90)), 1)}
    report["glb"] = (skin / outname).as_posix()
    (skin / ("skin_report_v0.json" if a.legacy else "skin_report.json")).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("observed_uv", "observed_head_on_uv", "observed_grazing_fallback_uv", "filled_uv", "class_filled_objects", "camera_share", "cross_view")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
