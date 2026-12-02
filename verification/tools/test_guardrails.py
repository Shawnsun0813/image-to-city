"""Unit tests for the five deterministic guardrails (verification/tools/guardrails.py); synthetic data only, $0.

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
