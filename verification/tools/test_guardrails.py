"""Unit tests for the deterministic guardrails (verification/tools/guardrails.py, G6 ridge silhouette in compile_city,
style_lock warm / neutral gate, per-object harmonisation, entourage); synthetic data only, $0.

  python verification/tools/test_guardrails.py      # exit 0 = all pass
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guardrails as GR  # noqa: E402


class G1TerrainSmooth(unittest.TestCase):
    def test_tapered_ridge_passes_and_cut_ridge_fails(self):
        ok = {"id": "R_ok", "peak_y": 40, "end_ratio": 0.38, "end_taper": 0.32}
        cut = {"id": "R_cut", "peak_y": 40, "end_ratio": 0.9, "end_taper": 0.05}
        self.assertEqual(GR.ridge_end_check([ok]), [])
        # with a 0.05 taper the envelope still reaches 0 exactly at u = 0 / 1: a cut-off needs a non-tapered end,
        # so emulate it by a ridge dict whose taper is disabled through a monkeypatched crest
        orig = GR.ridge_crest
        try:
            GR.ridge_crest = lambda rg, u: 40.0 if rg["id"] == "R_cut" else orig(rg, u)
            self.assertEqual(len(GR.ridge_end_check([cut])), 2)
        finally:
            GR.ridge_crest = orig

    def test_wall_check_flags_tall_plain_wall_only(self):
        sq = [[0, 0], [10, 0], [10, 10], [0, 10]]
        ground = lambda x, z: 10.0 if (0 <= x <= 10 and 0 <= z <= 10) else 0.0
        tall = {"id": "T_wall", "y": 10.0, "edge": "retaining_wall", "poly": sq}
        cliff = {"id": "T_cliff", "y": 10.0, "edge": "cliff_outcrop", "poly": sq}
        low = {"id": "T_low", "y": 3.0, "edge": "retaining_wall", "poly": sq}
        self.assertEqual([w["terrace"] for w in GR.wall_check([tall, cliff, low], ground)], ["T_wall"])

    def test_crease_share_flat_vs_smooth(self):
        # two triangles folded 40 degrees along a shared edge: flat normals -> creased, averaged -> smooth
        a = math.radians(40)
        P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 0], [1, 0, 0], [0, -math.cos(a), math.sin(a)]], float)
        n1, n2 = np.array([0, 0, 1.0]), np.array([0, math.sin(a), math.cos(a)])
        flat = np.array([n1, n1, n1, n2, n2, n2])
        avg = (n1 + n2) / np.linalg.norm(n1 + n2)
        smooth = flat.copy()
        smooth[[0, 1, 3, 4]] = avg
        self.assertGreater(GR.crease_share(P, flat), 0.9)
        self.assertEqual(GR.crease_share(P, smooth), 0.0)

    def test_right_angle_step_is_not_a_crease(self):
        P = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 0], [1, 0, 0]], float)
        N = np.array([[0, 1, 0], [0, 1, 0], [0, 0, 1], [0, 0, 1]], float)
        self.assertEqual(GR.crease_share(P, N), 0.0)


class G2TreeGrounding(unittest.TestCase):
    streets = [{"kind": "street", "width": 4.0, "pts": [[-20, 0], [20, 0]]}]

    def test_snap_hovering_root(self):
        trees = [{"group": "g", "c": [0, 10], "y": 2.5, "h": 8}]
        kept, log = GR.tree_grounding(trees, self.streets, lambda x, z: 2.0)
        self.assertAlmostEqual(kept[0]["y"], 2.0)
        self.assertTrue(any(e["action"] == "snapped to ground" for e in log))

    def test_within_tolerance_untouched(self):
        trees = [{"group": "g", "c": [0, 10], "y": 2.015, "h": 8}]      # within the 0.02 m snap tolerance
        kept, log = GR.tree_grounding(trees, self.streets, lambda x, z: 2.0)
        self.assertEqual(kept[0]["y"], 2.015)
        self.assertEqual(log, [])

    def test_trunk_in_street_is_nudged_out(self):
        trees = [{"group": "g", "c": [3.0, 1.0], "y": 0.0, "h": 8}]
        kept, log = GR.tree_grounding(trees, self.streets, lambda x, z: 0.0)
        self.assertEqual(len(kept), 1)
        self.assertGreaterEqual(abs(kept[0]["c"][1]), 2.0 + GR.TRUNK_CLEAR_M)
        self.assertTrue(any("nudged" in e["action"] for e in log))

    def test_trunk_that_cannot_escape_is_dropped(self):
        streets = self.streets + [{"kind": "street", "width": 4.0, "pts": [[-20, 2.6], [20, 2.6]]},
                                  {"kind": "street", "width": 4.0, "pts": [[-20, -2.6], [20, -2.6]]}]
        trees = [{"group": "g", "c": [0.0, 0.2], "y": 0.0, "h": 8}]
        kept, log = GR.tree_grounding(trees, streets, lambda x, z: 0.0)
        self.assertEqual(kept, [])
        self.assertEqual(log[0]["action"], "dropped (in street corridor)")

    def test_foliage_card_check(self):
        good = {"veg_0": {"is_leaves": False, "alpha_mask": False, "green_share": 0.0},
                "veg_0_leaves": {"is_leaves": True, "alpha_mask": True, "green_share": 0.0}}
        blob = {"veg_0": {"is_leaves": False, "alpha_mask": False, "green_share": 0.9}}
        self.assertEqual(GR.foliage_card_check(good), [])
        self.assertEqual(len(GR.foliage_card_check(blob)), 2)
        nomask = dict(good, veg_0_leaves={"is_leaves": True, "alpha_mask": False, "green_share": 0.0})
        self.assertEqual(len(GR.foliage_card_check(nomask)), 1)


def gltf(nodes_mats):
    js = {"nodes": [], "meshes": [], "materials": []}
    for name, mat in nodes_mats:
        js["materials"].append(mat)
        js["meshes"].append({"primitives": [{"attributes": {}, "material": len(js["materials"]) - 1}]})
        js["nodes"].append({"name": name, "mesh": len(js["meshes"]) - 1})
    return js


class G3BakeExclusion(unittest.TestCase):
    def test_baked_sky_water_ridge_leaves_fail(self):
        baked = {"name": "skin_x", "extensions": {"KHR_materials_unlit": {}}}
        js = gltf([("Sky", baked), ("Water", baked), ("Ridges", baked), ("veg_0_leaves", baked), ("B_1", baked)])
        bad = GR.bake_exclusion_check(js)
        self.assertEqual(len(bad), 4)
        self.assertFalse(any("B_1" in b for b in bad))

    def test_procedural_materials_pass(self):
        js = gltf([("Ridges", {"name": "m2_ridge"}), ("veg_0_leaves", {"name": "foliage_cards", "alphaMode": "MASK"}),
                   ("Water", {"name": "m2_water"})])
        self.assertEqual(GR.bake_exclusion_check(js), [])


class G4Matte(unittest.TestCase):
    def test_default_metallic_fails_and_fix_is_exact(self):
        js = gltf([("a", {"name": "glossy"}), ("b", {"name": "ok", "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0}}),
                   ("c", {"name": "unlit", "extensions": {"KHR_materials_unlit": {}}}),
                   ("d", {"name": "spec", "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0},
                          "extensions": {"KHR_materials_specular": {"specularFactor": 0.5}}})])
        self.assertEqual(len(GR.matte_check(js)), 2)
        GR.matte_check(js, fix=True)
        self.assertEqual(GR.matte_check(js), [])
        self.assertEqual(js["materials"][0]["pbrMetallicRoughness"], {"metallicFactor": 0.0, "roughnessFactor": 1.0})


class G5ViewOcclusion(unittest.TestCase):
    eye = [0.0, 1.6, 0.0]
    buildings = [{"c": [0.0, -30.0 - 4 * i], "yaw": 0.0, "w": 20.0, "d": 3.0, "base": 0.0, "h": 8.0} for i in range(5)]

    def rays(self):
        fwd, right, up = np.array([0, 0, -1.0]), np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
        return GR.frame_rays(fwd, right, up, 400.0, 400, 300, 0.0, 24, 18)

    def test_open_view_passes(self):
        occ = GR.view_occlusion(self.eye, self.rays(), self.buildings, [], landmark_top=[0, 30, -60])
        self.assertGreater(occ["midground_rays"], 0)
        self.assertEqual(occ["blocked_share"], 0.0)
        self.assertFalse(occ["landmark_hidden"])

    def test_big_foreground_crown_blocks(self):
        tree = {"c": [0.0, -8.0], "y": -5.0, "h": 12.0, "crown": {"form": "cloud", "aspect_wh": 1.6}}
        occ = GR.view_occlusion(self.eye, self.rays(), self.buildings, [tree], landmark_top=[0, 2.5, -60])
        self.assertGreater(occ["blocked_share"], GR.OCCLUSION_MAX)
        self.assertTrue(occ["landmark_hidden"])


class UniversalGrounding(unittest.TestCase):
    tb = {"x0": -10.0, "z0": -10.0, "step": 1.0, "nx": 21, "nz": 21, "sink_m": 0.08,
          "h": [-0.08] * (21 * 21)}
    sq = [[-5, -5], [5, -5], [5, 5], [-5, 5]]

    def test_continuity_missing_gap_and_poke(self):
        st = [{"id": "S", "kind": "stair", "pts": [[0, 0], [2, 0]], "y": [0.0, 0.5]}]
        ter = [{"id": "T", "y": 0.0, "poly": self.sq}]
        self.assertEqual(GR.terrain_continuity(None, st, ter), ["terrain_base missing"])
        self.assertEqual(GR.terrain_continuity(self.tb, st, ter), [])
        high = dict(self.tb, h=[0.5] * (21 * 21))                   # base above the walking surface
        self.assertTrue(GR.terrain_continuity(high, st, ter))
        gap = [{"id": "S", "kind": "stair", "pts": [[0, 0], [2, 0]], "y": [9.0, 9.5]}]   # hollow under a flight
        self.assertTrue(any("gap" in b for b in GR.terrain_continuity(self.tb, gap, [])))
        off = [{"id": "S", "kind": "street", "pts": [[0, 0], [40, 0]], "y": [0.0, 0.0]}]
        self.assertTrue(any("no terrain_base" in b for b in GR.terrain_continuity(self.tb, off, [])))

    def test_embedding(self):
        st = [{"id": "S2", "kind": "stair", "y": [4.0, 6.0]}, {"id": "B1", "kind": "bridge", "y": [3.0, 3.0]}]
        b = [{"id": "B_1", "foot": -2.0}]
        ok = {"S2": 1.5, "B1": -2.0, "B_1": -2.0}
        self.assertEqual(GR.embedding_check(ok, st, b, water_level=0.0), [])
        bad = {"S2": 3.5, "B1": 1.0, "B_1": 0.0}
        self.assertEqual(len(GR.embedding_check(bad, st, b, water_level=0.0)), 3)

    def test_coplanar(self):
        ter = [{"id": "T", "y": 4.5, "poly": self.sq}]
        flat = {"S": [[0, 4.5, 0], [1, 4.5, 0], [2, 4.5, 1]]}
        lifted = {"S": [[0, 4.54, 0], [1, 4.54, 0], [2, 4.54, 1]]}
        self.assertTrue(GR.coplanar_check(flat, ter))
        self.assertEqual(GR.coplanar_check(lifted, ter), [])

    def test_tree_ground_check(self):
        streets = [{"id": "S", "kind": "street", "width": 4.0, "pts": [[-20, 0], [20, 0]]}]
        ok = [{"group": "g", "c": [0, 10], "y": 1.0}]
        hover = [{"group": "g", "c": [0, 10], "y": 1.5}]
        inst = [{"group": "g", "c": [0, 0.5], "y": 1.0}]
        g = lambda x, z: 1.0
        self.assertEqual(GR.tree_ground_check(ok, streets, g), [])
        self.assertTrue(GR.tree_ground_check(hover, streets, g))
        self.assertTrue(GR.tree_ground_check(inst, streets, g))

    def test_painting_view_and_entourage_exclusion(self):
        ids = np.zeros((10, 10), int)
        ids[:2, :] = 5                                               # 20 % building pixels
        lum = np.full((10, 10), 0.5)
        r = GR.painting_view_check(ids, {5}, lum)
        self.assertEqual(r["warn"], [])
        ids2 = np.zeros((10, 10), int)
        ids2[0, :5] = 5                                              # 5 % -> loud warning
        lum2 = lum.copy()
        lum2[:3, :] = 0.05                                           # 30 % crushed
        r2 = GR.painting_view_check(ids2, {5}, lum2)
        self.assertEqual(len(r2["warn"]), 2)
        js = gltf([("Entourage_0", {"name": "skin_e", "extensions": {"KHR_materials_unlit": {}}})])
        self.assertEqual(len(GR.bake_exclusion_check(js)), 1)



class EntourageTests(unittest.TestCase):
    """entourage placement primitives (tools/m2_skin/entourage.py): exact vertical snap, ping-pong walker"""

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import entourage as ENT
        self.E = ENT

    def test_snap_picks_top_below_hint(self):
        # two stacked horizontal quads (street at y=1, roof at y=5) over the same footprint
        def quad(y):
            return np.array([[[0, y, 0], [4, y, 0], [4, y, 4]], [[0, y, 0], [4, y, 4], [0, y, 4]]], float)
        s = self.E.Surface(np.concatenate([quad(1.0), quad(5.0)]))
        self.assertAlmostEqual(s.height(2, 2, y_hint=1.0), 1.0)      # roof above reach is ignored
        self.assertAlmostEqual(s.height(2, 2), 5.0)
        self.assertIsNone(s.height(9, 9, 1.0))

    def test_snap_interpolates_slope(self):
        tri = np.array([[[0, 0, 0], [10, 2, 0], [0, 0, 10]], [[10, 2, 0], [10, 2, 10], [0, 0, 10]]], float)
        self.assertAlmostEqual(self.E.Surface(tri).height(5, 5, 1.0), 1.0, places=6)

    def _cam(self, depth_fill):
        # camera at origin looking down -Z, 200 x 200 px, f = 100 px; a figure 10 m ahead fills the middle of the frame
        M = np.eye(4)
        return {"name": "c", "role": "walk", "M": M, "inv": np.linalg.inv(M), "W": 200, "H": 200,
                "k": {"fx": 100.0, "fy": 100.0, "cx": 100.0, "cy": 100.0}, "depth": depth_fill}

    def test_visibility_open_blocked_half(self):
        pos = (0.0, -1.0, -10.0)                                   # feet 1 m below the eye, 10 m ahead
        far = np.full((200, 200), 600.0)
        self.assertAlmostEqual(self.E.visibility(pos, 1.7, self._cam(far))["vis"], 1.0)
        wall = np.full((200, 200), 4.0)                            # occluder 4 m ahead everywhere
        self.assertAlmostEqual(self.E.visibility(pos, 1.7, self._cam(wall))["vis"], 0.0)
        half = far.copy()
        half[100:, :] = 4.0                                        # a low wall hides the lower half of the frame
        v = self.E.visibility(pos, 1.7, self._cam(half))
        self.assertTrue(0.3 < v["vis"] < 0.8, v)
        self.assertAlmostEqual(v["dist"], math.hypot(0.1, 10.0), places=3)

    def test_visibility_report_flags_hidden(self):
        wall = np.full((200, 200), 4.0)
        r = self.E.visibility_report(Path("."), [{"id": "f0", "pos": [0, -1, -10], "height_m": 1.7}], cams=[self._cam(wall)])
        self.assertTrue(any("hidden" in x for x in r["fail"]))
        far = np.full((200, 200), 600.0)
        r2 = self.E.visibility_report(Path("."), [{"id": "f0", "pos": [0, -1, -10], "height_m": 1.7}], cams=[self._cam(far)])
        self.assertEqual(r2["fail"], [])
        self.assertEqual(r2["near_figures"], 1)

    def test_walker_pingpong_and_bob(self):
        f = {"path": [[i * 0.2, 0.0, 0.0] for i in range(11)], "speed_mps": 1.0, "phase_m": 0.0}   # 2 m long
        self.assertAlmostEqual(self.E.walker_pos(f, 1.0)[0], 1.0, places=6)
        self.assertAlmostEqual(self.E.walker_pos(f, 3.0)[0], 1.0, places=6)       # turned back at 2 m
        ys = [self.E.walker_pos(f, t)[1] for t in np.linspace(0, 2, 41)]
        self.assertLessEqual(max(ys), 0.03 + 1e-9)
        self.assertGreaterEqual(min(ys), 0.0)


class WarmNeutralGate(unittest.TestCase):
    """style_lock warm / neutral balance (12-02): grey-blue houses against a warm painting are rejected, only on the
    building mask; no mask -> the check is skipped (whole-frame content varies with the view)"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import style_lock as SL
        cls.SL = SL

    def lab_img(self, L, a, b, shape=(80, 80)):
        lab = np.zeros(shape + (3,))
        lab[..., 0], lab[..., 1], lab[..., 2] = L, a, b
        return lab

    def test_metric(self):
        warm = self.SL.warm_neutral(self.lab_img(70, 3, 16))
        grey = self.SL.warm_neutral(self.lab_img(70, -2, -5))
        self.assertEqual((warm["neutral_share"], warm["warm_share"]), (0.0, 1.0))
        self.assertAlmostEqual(warm["warm_b"], 16.0, places=3)
        self.assertEqual((grey["neutral_share"], grey["warm_share"]), (1.0, 0.0))
        dark = self.SL.warm_neutral(self.lab_img(20, 3, 16))             # lines / shadow do not count
        self.assertIsNone(dark["neutral_share"])

    def test_gate_rejects_grey_buildings_only_with_mask(self):
        from PIL import Image
        SL = self.SL
        lab = self.lab_img(72, 2, 15, (120, 160))
        lab[30:90, 40:120, 1:] = (-2.0, -6.0)                              # the houses came back grey-blue
        img = Image.fromarray(SL.lab_to_srgb(lab))
        prof = SL.profile(img)
        prof.update({"bld_neutral_share": 0.10, "bld_warm_share": 0.90, "bld_warm_b": 14.0})
        mask = np.zeros((120, 160), bool)
        mask[30:90, 40:120] = True
        g = SL.gate(img, prof, locked=img, obj_mask=mask)
        self.assertFalse(g["ok"])
        self.assertTrue(any("buildings grey" in w for w in g["why"]))
        self.assertTrue(SL.gate(img, prof, locked=img)["ok"])            # no mask -> not judged
        lab2 = lab.copy()
        lab2[30:90, 40:120, 1:] = (2.0, 15.0)
        img2 = Image.fromarray(SL.lab_to_srgb(lab2))
        self.assertEqual([w for w in SL.gate(img2, prof, locked=img2, obj_mask=mask)["why"] if "buildings" in w], [])


class HarmonizeObjects(unittest.TestCase):
    """tools/m2_skin/harmonize_objects.py: per-object roof / wall chroma pulled toward the painting's, L and lines kept"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import harmonize_objects as HO
        import style_lock as SL
        cls.HO, cls.SL = HO, SL

    def test_cold_and_warm_neighbours_converge(self):
        from PIL import Image
        SL, HO = self.SL, self.HO
        lab = np.zeros((60, 120, 3))
        lab[..., 0] = 70
        lab[:, :60, 1:] = (-2.0, -6.0)                                     # house A cold
        lab[:, 60:, 1:] = (4.0, 24.0)                                      # house B over-warm
        lab[28:31, :, 0] = 15                                              # an ink line across both
        img = Image.fromarray(SL.lab_to_srgb(lab))
        A = np.zeros((60, 120), bool)
        A[:, 4:56] = True
        B = np.zeros((60, 120), bool)
        B[:, 64:116] = True
        tg = {"wall": [1.5, 15.0], "roof": [0.5, 12.0]}
        out, moves = HO.harmonize(img, {(1, "wall"): A, (2, "wall"): B}, tg, keep=0.35)
        o = SL.srgb_to_lab(np.asarray(out))
        ra, rb = o[10:20, 20:40].reshape(-1, 3).mean(0), o[10:20, 80:100].reshape(-1, 3).mean(0)
        self.assertAlmostEqual(rb[2] - ra[2], 0.35 * 30.0, delta=1.5)       # gap shrinks to keep x the old gap
        self.assertAlmostEqual(ra[2], 15.0 + 0.35 * (-6.0 - 15.0), delta=1.0)   # cold house now warm: target + keep x own offset
        self.assertAlmostEqual(ra[0], 70.0, delta=1.0)                      # lightness untouched
        self.assertAlmostEqual(o[29, 30, 0], 15.0, delta=1.5)               # line kept dark
        self.assertLess(abs(o[29, 30, 2] - SL.srgb_to_lab(np.asarray(img))[29, 30, 2]), 1.0)   # and its colour
        self.assertEqual(len(moves), 2)

    def test_up_ness_floor_vs_wall(self):
        HO = self.HO
        cam = {"intrinsics": {"fx": 50.0, "fy": 50.0, "cx": 20.0, "cy": 20.0},
               "world_from_camera": np.eye(4).tolist()}                    # camera looks down -Z, Y up
        H = W = 40
        v = np.arange(H, dtype=float)[:, None].repeat(W, 1)
        # a horizontal floor 2 m below the eye: depth z = 2 * fy / (v - cy) below the horizon
        floor = np.where(v > 22, 2.0 * 50.0 / np.maximum(v - 20.0, 1e-3), 50.0)
        self.assertGreater(np.median(HO.up_ness(floor, cam)[30:38, 5:35]), 0.9)
        wall = np.full((H, W), 5.0)                                         # a wall facing the camera
        self.assertLess(np.median(HO.up_ness(wall, cam)[5:35, 5:35]), 0.1)


class G6RidgeSilhouette(unittest.TestCase):
    """compile_city.ridge_silhouette_fit: at the painting camera a ridge is clipped to the traced x-range and lowered
    to the traced crest line; colour / other fields untouched"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "coldstart" / "tools"))
        import compile_city as CC
        cls.CC = CC

    def stub(self, ridge, contour):
        CC = self.CC

        class S:
            pass
        st = S()
        st.camera = {"fitted": True, "eye": [0.0, 0.0, 0.0], "yaw": 0.0, "pitch": 0.0, "fov": 60.0, "cy_offset": 0.0}
        st.spec = {"painting": {"size_px": [1000, 600]}, "diagram": {"contours": [contour]}}
        st.ridges = [ridge]
        st.autofix, st.passes, st.guard = [], [], {}
        st._painting_lab = lambda: None
        f = 300.0 / math.tan(math.radians(30))

        def project(params, X, size):                                      # looking down -Z, Y up
            X = np.asarray(X, float)
            zc = -X[:, 2]
            u = 500.0 + f * X[:, 0] / np.maximum(zc, 0.1)
            v = 300.0 - f * X[:, 1] / np.maximum(zc, 0.1)
            return np.stack([u, v], -1), zc
        st.project = project
        st.ridge_silhouette_fit = lambda **kw: CC.City.ridge_silhouette_fit(st, **kw)
        return st

    def crest_v(self, st, rg, x):
        uv, z = st.project(None, GR.ridge_crest_xyz(rg, 1.0, 81), None)   # topmost crest point (city.gd crest model)
        return float(uv[:, 1].min())

    def test_too_tall_is_lowered_and_colour_kept(self):
        rg = {"id": "far_ridge", "pts": [[-150.0, -200.0], [150.0, -200.0]], "peak_y": 60.0, "end_ratio": 0.4, "color": "#6b8096"}
        c = {"id": "C_FAR", "kind": "ridge", "ridge": "far_ridge", "points_px": [[0, 240], [500, 230], [1000, 240]]}
        st = self.stub(rg, c)
        st.ridge_silhouette_fit()
        self.assertLess(rg["peak_y"], 60.0)
        self.assertLessEqual(230.0 - self.crest_v(st, rg, 0.0), 0.015 * 600 + 1.0)   # top now on the traced line
        self.assertEqual(rg["color"], "#6b8096")
        self.assertTrue(any(a.startswith("G6") for a in st.autofix))

    def test_extent_clipped_to_trace(self):
        rg = {"id": "west_ridge", "pts": [[-200.0, -200.0], [200.0, -200.0]], "peak_y": 10.0, "end_ratio": 0.4}
        c = {"id": "C_W", "kind": "ridge", "ridge": "west_ridge", "points_px": [[200, 280], [350, 270], [450, 275]]}
        st = self.stub(rg, c)
        st.ridge_silhouette_fit()
        xs = np.asarray(rg["pts"])[:, 0]
        f = 300.0 / math.tan(math.radians(30))
        self.assertLessEqual(500.0 + f * xs.max() / 200.0, 450 + 0.04 * 1000 + 25)   # no longer runs to the right
        self.assertLess(xs.max(), 200.0)
        self.assertTrue(-150.0 < xs.min() < -110.0)                        # left end clipped to the trace start (u 200 - margin)

    def test_fitting_ridge_untouched(self):
        rg = {"id": "ok_ridge", "pts": [[-100.0, -200.0], [100.0, -200.0]], "peak_y": 20.0, "end_ratio": 0.4}
        c = {"id": "C_OK", "kind": "ridge", "ridge": "ok_ridge", "points_px": [[0, 250], [500, 250], [1000, 250]]}
        st = self.stub(rg, c)
        st.ridge_silhouette_fit()
        self.assertEqual(rg["peak_y"], 20.0)
        self.assertEqual(st.autofix, [])


class G6StripHeight(unittest.TestCase):
    """G6 vertical extent: a flat traced line = a distant strip; the crest may stand at most 1.5x the strip's drawn
    thickness (measured on the painting) above its visible foot; and the water palette picker"""

    def test_strip_thickness_measured_on_pixels(self):
        lab = np.zeros((300, 400, 3))
        lab[..., 0], lab[..., 2] = 80, 15                  # warm paper sky / fields
        lab[100:130, :, 0], lab[100:130, :, 2] = 55, -10   # a 30 px blue strip under the traced line at v = 100
        band = GR.strip_thickness(lab, [20, 380], [100, 100])
        self.assertAlmostEqual(band, 30, delta=4)

    def test_tall_far_ridge_is_flattened_to_a_strip(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "coldstart" / "tools"))
        import compile_city as CC

        class St:
            pass
        st = St()
        st.camera = {"fitted": True, "eye": [0.0, 0.0, 0.0], "yaw": 0.0, "pitch": 0.0, "fov": 60.0, "cy_offset": 0.0}
        f = 300.0 / math.tan(math.radians(30))
        rg = {"id": "far", "pts": [[-60.0, -200.0], [60.0, -200.0]], "peak_y": 40.0, "end_ratio": 0.6, "end_taper": 0.05}
        top = 300.0 - f * (rg["peak_y"] - 1.5) / 200.0                  # traced line at the current crest: top check passes
        st.spec = {"painting": {"size_px": [1000, 600]},
                   "diagram": {"contours": [{"id": "C", "kind": "ridge", "ridge": "far", "points_px": [[250, top], [750, top + 4]]}]}}
        st.ridges = [rg]
        st.autofix, st.passes, st.guard = [], [], {}
        lab = np.zeros((600, 1000, 3))
        lab[..., 0], lab[..., 2] = 80, 15
        lab[int(top):int(top) + 20, :, 0], lab[int(top):int(top) + 20, :, 2] = 55, -10    # painting draws a 20 px strip
        st._painting_lab = lambda: lab

        def project(params, X, size):
            X = np.asarray(X, float)
            zc = -X[:, 2]
            return np.stack([500.0 + f * X[:, 0] / np.maximum(zc, 0.1), 300.0 - f * X[:, 1] / np.maximum(zc, 0.1)], -1), zc
        st.project = project
        CC.City.ridge_silhouette_fit(st)
        h_px = f * (rg["peak_y"] - 1.5) / 200.0 + f * 1.5 / 200.0      # crest above the ground line under it
        self.assertLess(rg["peak_y"], 40.0)
        self.assertLessEqual(h_px, 1.5 * 22 + 2)
        self.assertTrue(any("strip" in a for a in st.autofix))

    def test_water_palette_prefers_diagram_and_drops_paper(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import bake_skin as B
        paper = np.tile([[185.0, 177.0, 159.0]], (3000, 1))
        water = np.tile([[118.0, 132.0, 140.0]], (3000, 1))
        pal = B.water_palette([], painting_px=paper, diagram_px=np.vstack([paper, water]), paper_lab=B._lab(np.array([185.0, 177.0, 159.0])))
        self.assertIn("diagram", pal["source"])
        self.assertLess(abs(pal["median"][2] - 140), 4)                   # the water, not the paper
        pal2 = B.water_palette([], painting_px=paper)
        self.assertIn("painting-camera water mask", pal2["source"])


class UntrustedPaintingCamera(unittest.TestCase):
    """12-03 (Delft zero-touch run): an unfitted painting camera or an unaligned hero restyle must never feed painting
    colours through id masks (they land on sky) - harmonisation is skipped, building profile is empty"""

    def test_guards(self):
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import harmonize_objects as HO
        import style_lock as SL
        self.assertFalse(SL.painting_cam_trusted(Path("export/__no_such_city__")))
        self.assertEqual(SL.building_profile(None, Path("export/__no_such_city__")), {})
        with tempfile.TemporaryDirectory() as td:
            b = Path(td) / "x"
            (b / "skin").mkdir(parents=True)
            (b / "skin" / "restyle_log.json").write_text('{"views": {"painting": {"edge_f1": 0.6}, "walk_0": {"edge_f1": 0.9}}}')
            f1 = HO.view_f1(b)
            self.assertLess(f1["painting"], HO.MIN_F1)
            self.assertGreater(f1["walk_0"], HO.MIN_F1)
            cams = [{"name": "painting", "role": "painting", "width": 8, "height": 8}]
            self.assertEqual(HO.painting_targets(Path("none.jpg"), b, cams, 600.0), {})


class ColdStartReadingGate(unittest.TestCase):
    """12-03: a cold-start blueprint has no landmark ids and no pixel anchors -> the reading pass must add both, and the
    gate must refuse a reading with too few points; restyles that do not follow their clay render are rejected"""

    def test_reading_conversion_and_gate(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "architect_ir"))
        import reading_pass as RP
        spec = {"painting": {"size_px": [1000, 800]}, "terraces": [{"id": "T1", "polygon_uv": [[0, 0], [1, 0], [1, 0.5], [0, 0.5]]}],
                "building_rules": [{"id": "rows"}]}
        data = {"tall_structures_visible": True,
                "camera_anchors": [{"px": [0.2, 0.6], "uv": [0.2, 0.5], "on": "T1", "y_offset_m": 0, "what": "edge"},
                                   {"px": [0.5, 0.6], "uv": [5.0, 0.5], "on": "T1", "y_offset_m": 0, "what": "off site"}],
                "landmarks": [{"id": "Rows", "type": "tower", "zone": "T1", "at_uv": [0.5, 0.3], "footprint_m": [8, 8],
                               "parts": [{"id": "shaft", "shape": "box", "size_m": [8, 8, 40], "attach_to": "", "on_face": "center"},
                                         {"id": "top", "shape": "spire", "size_m": [6, 6, 20], "attach_to": "nope", "on_face": "top"}],
                               "top_px": [0.5, 0.1], "top_part": "top", "base_px": [0.5, 1.4], "what": "t"}], "notes": ""}
        lms, anc, rep = RP.to_spec(data, spec)
        self.assertEqual(len(anc), 1)                                   # off-site anchor dropped
        self.assertEqual(anc[0]["px"], [200.0, 480.0])                  # fractions -> painting pixels
        self.assertNotEqual(lms[0]["id"], "rows")                       # no clash with an existing id
        self.assertEqual(lms[0]["parts"][1]["attach_to"], "shaft")      # unknown parent -> root
        self.assertEqual(lms[0]["anchors"][1]["px"], [500.0, 800.0])    # clipped into the frame
        self.assertEqual(RP.n_points(lms, anc), 3)
        self.assertLess(RP.n_points(lms, anc), RP.MIN_POINTS)           # this reading would be sent back

    def test_restyle_geometry_gate(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "m2_skin"))
        import restyle_views as RV
        self.assertFalse(RV.geom_ok(0.614, 0.535))   # Delft elevated view that copied the painting's sky
        self.assertFalse(RV.geom_ok(0.669, 0.58))
        self.assertTrue(RV.geom_ok(0.808, 0.713))


class HinterlandCompletion(unittest.TestCase):
    """12-04: hollow frontage (lots of unbuilt buildable land behind the front row) grows secondary blocks; dense towns
    are left alone; no hinterland house rises above the painting-view skyline or overlaps anything"""

    @staticmethod
    def _city(name):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "coldstart" / "tools"))
        import compile_city as CC
        c = CC.City(Path(__file__).resolve().parents[2] / "coldstart" / name)
        c.resolve_terraces(); c.resolve_streets(); c.cap_void_stairs(); c.resolve_landmarks(); c.fit_camera(); c.resolve_buildings()
        n0 = len(c.buildings)
        c.complete_hinterland()
        return c, n0

    def test_dense_towns_untouched(self):
        for name in ("gardanne", "hodogaya"):
            c, n0 = self._city(name)
            self.assertFalse(c.hinterland["triggered"], name)
            self.assertEqual(len(c.buildings), n0, name)

    def test_hollow_frontage_filled_under_skyline(self):
        c, n0 = self._city("delft")
        h = c.hinterland
        self.assertTrue(h["triggered"])
        self.assertGreater(h["placed"], 10)
        self.assertEqual(h["skyline_violations"], 0)
        self.assertEqual(h["overlaps"], 0)
        self.assertGreater(h["after"]["coverage_behind"], h["before"]["coverage_behind"] + 0.05)
        self.assertTrue(h["regularised"])                               # scattered cluster behind the frontage re-laid
        for b in c.buildings[n0:]:
            self.assertFalse(c.in_no_build(b["c"], b["yaw"], b["w"], b["d"]))
            self.assertTrue(c.clears_streets(b["c"], b["yaw"], b["w"], b["d"]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
