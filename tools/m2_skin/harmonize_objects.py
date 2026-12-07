"""Per-object roof / wall colour harmonisation of the restyled views before baking (painting-agnostic, $0, no redraw).

  python tools/m2_skin/harmonize_objects.py coldstart/<city> <bundle> [--keep 0.35] [--dry]

Why: an image model restyles each building on its own, so neighbouring houses can come back alternately warm beige and
cold blue-grey, and the bake then freezes that alternation onto the model. The id pass tells us which pixels belong to
which building / landmark, and the depth pass gives each pixel's surface slope, so every object splits into ROOF
(surface facing up, slope < 60 deg) and WALL pixels.

Target = the painting itself: the same split under the fitted painting camera, applied to the painting's own pixels,
gives the painting's roof and wall colour (median a*, b* of the lit pixels). For every object part in every view, the
mean a*/b* of its lit pixels moves to  target + keep * (own - target)  (keep = 0.35: each house keeps a little of its
own variation, but none drifts to the other side of the colour wheel). Only chroma moves: lightness, line work,
brushwork and shadows stay as drawn; the shift fades out on dark pixels (lines, shadow) and at mask edges.

Inputs: <bundle>/cameras.json, id_<cam>.png + ids.json, depth_<cam>_16.png, whitebox.glb (groups), skin/restyle_<cam>.png.
Originals go to skin/restyle_preharm/ (re-running starts from them). Writes skin/harmonize_report.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_lock as SL  # noqa: E402

ROOF_UP = 0.5        # |n . up| above this = roof-like (slope < 60 deg)
LIGHT_L = 45.0       # lit pixels define an object's colour (lines / shadow do not)
MIN_PX = 150         # object parts smaller than this in a view are left alone
MIN_F1 = 0.70        # restyle edge F1 vs its clay render (restyle_log.json); below this the id masks do not line up with
                     # the drawn objects, so the view is left alone (and an unaligned hero view gives no target)


def view_f1(bundle: Path) -> dict:
    try:
        log = json.loads((bundle / "skin" / "restyle_log.json").read_text(encoding="utf-8"))
        return {k: v.get("edge_f1") for k, v in log.get("views", {}).items() if isinstance(v, dict)}
    except Exception:
        return {}


def up_ness(depth: np.ndarray, cam: dict) -> np.ndarray:
    """|surface normal . world up| per pixel from the linear view depth"""
    k = cam["intrinsics"]
    H, W = depth.shape
    u, v = np.meshgrid(np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64))
    z = depth
    P = np.stack([(u - k["cx"]) / k["fx"] * z, -(v - k["cy"]) / k["fy"] * z, -z], -1)
    du = np.gradient(P, axis=1)
    dv = np.gradient(P, axis=0)
    n = np.cross(du, dv)
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-9
    R = np.array(cam["world_from_camera"], float)[:3, :3]
    up_v = R.T @ np.array([0.0, 1.0, 0.0])
    return np.abs(n @ up_v)


def load_depth(bundle: Path, cam: dict, far: float) -> np.ndarray | None:
    p = bundle / f"depth_{cam['name']}_16.png"
    if not p.exists():
        return None
    d = np.asarray(Image.open(p).convert("RGB"), np.float64)
    return (d[..., 0] * 256 + d[..., 1]) / 65535.0 * far


def parts(bundle: Path, cam: dict, far: float):
    """{(code, 'roof'|'wall'): mask} for the buildings / landmarks a camera sees (eroded 1 px), plus the code map"""
    codes, want = SL.object_ids(bundle, cam["name"])
    depth = load_depth(bundle, cam, far)
    if codes is None or not want or depth is None:
        return {}, codes
    up = ndi.median_filter(up_ness(depth, cam), size=5) > ROOF_UP
    out = {}
    for code in want:
        m = ndi.binary_erosion(codes == code, iterations=1)
        if m.sum() < MIN_PX:
            continue
        for kind, sel in (("roof", up), ("wall", ~up)):
            mk = m & sel
            if mk.sum() >= MIN_PX:
                out[(code, kind)] = mk
    return out, codes


def ab_of(lab: np.ndarray, m: np.ndarray):
    lit = m & (lab[..., 0] > LIGHT_L)
    if lit.sum() < MIN_PX // 3:
        return None
    return np.median(lab[..., 1][lit]), np.median(lab[..., 2][lit])


def painting_targets(painting: Path, bundle: Path, cams: list, far: float) -> dict:
    """roof / wall a*, b* targets. Fitted painting camera: the painting's own pixels under its building masks.
    Unfitted camera (masks do not line up with the painting): the restyled painting view (pre-harmonisation copy)
    under the same masks - the views then agree with each other and with the hero restyle, never with sky pixels."""
    hero = next((c for c in cams if c.get("role") == "painting"), None)
    if hero is None:
        return {}
    P, _ = parts(bundle, hero, far)
    src = painting
    if not SL.painting_cam_trusted(bundle):
        f1 = view_f1(bundle).get(hero["name"])
        if f1 is not None and f1 < MIN_F1:
            return {}
        skin = bundle / "skin"
        f = skin / "restyle_preharm" / f"restyle_{hero['name']}.png"
        src = f if f.exists() else skin / f"restyle_{hero['name']}.png"
        if not src.exists():
            return {}
    im = Image.open(src).convert("RGB").resize((hero["width"], hero["height"]), Image.LANCZOS)
    lab = SL.srgb_to_lab(np.asarray(im))
    tg = {}
    for kind in ("roof", "wall"):
        m = np.zeros(lab.shape[:2], bool)
        for (code, k), mk in P.items():
            if k == kind:
                m |= ndi.binary_erosion(mk, iterations=3)
        r = ab_of(lab, m)
        if r is not None and m.sum() >= 1500:
            tg[kind] = [round(float(r[0]), 2), round(float(r[1]), 2)]
    if len(tg) == 1:                                   # painting shows only one kind: use it for both
        tg["roof" if "wall" in tg else "wall"] = list(next(iter(tg.values())))
    return tg


def harmonize(img: Image.Image, P: dict, tg: dict, keep: float):
    im = img.convert("RGB")
    H, W = next(iter(P.values())).shape
    if (im.width, im.height) != (W, H):
        im = im.resize((W, H), Image.LANCZOS)
    lab = SL.srgb_to_lab(np.asarray(im)).astype(np.float64)
    da = np.zeros((H, W))
    db = np.zeros((H, W))
    wsum = np.zeros((H, W))
    moves = []
    for (code, kind), m in P.items():
        r = ab_of(lab, m)
        if r is None or kind not in tg:
            continue
        ta, tb = tg[kind]
        na, nb = ta + keep * (r[0] - ta), tb + keep * (r[1] - tb)
        w = ndi.gaussian_filter(m.astype(np.float64), 1.5)
        da += w * (na - r[0])
        db += w * (nb - r[1])
        wsum += w
        moves.append(float(np.hypot(na - r[0], nb - r[1])))
    k = np.clip(wsum, 0, 1) / np.maximum(wsum, 1e-9)
    fade = np.clip((lab[..., 0] - 25.0) / 20.0, 0, 1)        # lines / deep shadow keep their colour
    lab[..., 1] += da * k * fade
    lab[..., 2] += db * k * fade
    out = Image.fromarray(SL.lab_to_srgb(lab))
    if out.size != img.size:
        out = out.resize(img.size, Image.LANCZOS)
    return out, moves


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--keep", type=float, default=0.35)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    city, bundle = Path(a.city), Path(a.bundle)
    skin = bundle / "skin"
    cj = json.loads((bundle / "cameras.json").read_text(encoding="utf-8"))
    far = float(cj["depth"]["far_m"])
    cams = cj["cameras"]
    prof, painting = SL.city_profile(city)
    tg = painting_targets(painting, bundle, cams, far)
    rep = {"targets_ab": tg, "keep": a.keep, "views": {},
           "target_source": "painting" if SL.painting_cam_trusted(bundle) else "restyled painting view (painting camera not fitted)"}
    print("target source:", rep["target_source"])
    if not tg:
        print("no trustworthy target (no building pixels, or painting camera unfitted and hero restyle unaligned): "
              "views left as drawn")
        pre = skin / "restyle_preharm"
        if pre.exists() and not a.dry:
            for f in pre.glob("restyle_*.png"):
                shutil.copy2(f, skin / f.name)          # undo an earlier harmonisation
        if not a.dry:
            (skin / "harmonize_report.json").write_text(json.dumps({**rep, "skipped": "no target"}, indent=1), encoding="utf-8")
        return
    print(f"painting targets (a*, b*): {tg}")
    pre = skin / "restyle_preharm"
    if not a.dry:
        pre.mkdir(exist_ok=True)
    bp = SL.building_profile(painting, bundle)
    f1s = view_f1(bundle)
    for c in cams:
        f = skin / f"restyle_{c['name']}.png"
        if not f.exists():
            continue
        if f1s.get(c["name"]) is not None and f1s[c["name"]] < MIN_F1:
            if (pre / f.name).exists() and not a.dry:
                shutil.copy2(pre / f.name, f)          # an earlier run may have harmonised it: restore the drawn view
            rep["views"][c["name"]] = {"skipped": f"edge F1 {f1s[c['name']]} < {MIN_F1}: masks do not line up"}
            print(f"{c['name']:18s} skipped (edge F1 {f1s[c['name']]} < {MIN_F1})")
            continue
        P, _ = parts(bundle, c, far)
        if not P:
            continue
        src = pre / f.name if (pre / f.name).exists() else f
        img = Image.open(src).convert("RGB")
        out, moves = harmonize(img, P, tg, a.keep)
        mask = SL.object_mask(bundle, c["name"], size=img.size)
        before = SL.warm_neutral(SL.srgb_to_lab(np.asarray(img)), mask)
        after = SL.warm_neutral(SL.srgb_to_lab(np.asarray(out)), mask)
        rep["views"][c["name"]] = {"parts": len(moves), "mean_shift_ab": round(float(np.mean(moves)), 2) if moves else 0.0,
                                   "before": before, "after": after}
        print(f"{c['name']:18s} parts {len(moves):3d} shift {rep['views'][c['name']]['mean_shift_ab']:5.1f}  "
              f"bld grey {before['neutral_share']} -> {after['neutral_share']}  warm {before['warm_share']} -> {after['warm_share']}  "
              f"warm b* {before['warm_b']} -> {after['warm_b']}")
        if not a.dry:
            if not (pre / f.name).exists():
                shutil.copy2(f, pre / f.name)
            out.save(f)
    rep["painting_buildings"] = bp
    if not a.dry:
        (skin / "harmonize_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
