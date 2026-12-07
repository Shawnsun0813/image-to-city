"""Unit tests for tools/m2_skin/style_lock.py and extract_style_profile.py (synthetic images only, $0).

  python tools/m2_skin/test_style_lock.py        # exit 0 = all pass
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import style_lock as SL  # noqa: E402

rng = np.random.default_rng(7)


def paper(w=600, h=400, rgb=(214, 204, 172), noise=6.0):
    a = np.clip(np.array(rgb, float) + rng.normal(0, noise, (h, w, 3)), 0, 255).astype(np.uint8)
    return Image.fromarray(a)


def soft_painting(w=600, h=400):
    """loose low-contrast colour patches on a warm ground, no dark lines"""
    im = paper(w, h)
    d = ImageDraw.Draw(im)
    for _ in range(120):
        x, y = rng.integers(0, w), rng.integers(0, h)
        c = tuple(int(v) for v in rng.integers(120, 200, 3))
        d.ellipse((x, y, x + rng.integers(20, 60), y + rng.integers(10, 40)), fill=c)
    return im


def inked_painting(w=600, h=400):
    """same patches plus many thin near-black outlines"""
    im = soft_painting(w, h)
    d = ImageDraw.Draw(im)
    for _ in range(140):
        x, y = rng.integers(0, w), rng.integers(0, h)
        d.rectangle((x, y, x + rng.integers(20, 80), y + rng.integers(20, 60)), outline=(25, 22, 20), width=2)
    return im


def harsh_restyle(w=600, h=400):
    """high-contrast render: black crushed shadows + heavy marker outlines"""
    im = soft_painting(w, h)
    a = np.asarray(im, float)
    a[:, : w // 3] *= 0.15                          # a third of the frame crushed to near black
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    for _ in range(220):
        x, y = rng.integers(w // 3, w), rng.integers(0, h)
        d.line((x, y, x + rng.integers(-60, 60), y + rng.integers(-60, 60)), fill=(10, 10, 10), width=3)
    return im


class Profile(unittest.TestCase):
    def test_soft_has_no_ink(self):
        p = SL.profile(soft_painting())
        self.assertFalse(p["has_ink_outlines"], p["dark_edge_ratio"])

    def test_inked_has_ink(self):
        p = SL.profile(inked_painting())
        self.assertTrue(p["has_ink_outlines"], p["dark_edge_ratio"])

    def test_percentiles_ordered_and_tint_is_ground(self):
        p = SL.profile(soft_painting())
        self.assertLess(p["L_p5"], p["L_p50"])
        self.assertLess(p["L_p50"], p["L_p95"])
        self.assertLess(p["C_p50"], p["C_p90"])
        # the dominant light low-chroma ground of the synthetic painting is (214, 204, 172)
        self.assertLess(np.abs(np.array(p["paper_tint_rgb"]) - [214, 204, 172]).max(), 20, p["paper_tint_rgb"])

    def test_prompt_follows_ink_flag(self):
        t0 = SL.style_prompt(SL.profile(soft_painting()))
        t1 = SL.style_prompt(SL.profile(inked_painting()))
        self.assertIn("NO dark ink", t0)
        self.assertIn("thin outlines", t1)
        for t in (t0, t1):
            self.assertIn("marker hatching", t)

    def test_cli_writes_profile(self):
        with tempfile.TemporaryDirectory() as td:
            city, bundle = Path(td) / "city", Path(td) / "bundle"
            city.mkdir()
            soft_painting().save(city / "painting.jpg")
            (city / "spec.json").write_text(json.dumps({"painting": {"file": "painting.jpg"}}), encoding="utf-8")
            r = subprocess.run([sys.executable, str(HERE / "extract_style_profile.py"), str(city), str(bundle), "--crops"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            p = json.loads((bundle / "skin/style_profile.json").read_text(encoding="utf-8"))
            self.assertIn("has_ink_outlines", p)
            self.assertTrue((bundle / "skin/brushwork_1.png").exists() and (bundle / "skin/brushwork_2.png").exists())


class Crops(unittest.TestCase):
    def test_two_textured_nonoverlapping_crops(self):
        im = paper(800, 600, noise=1.0)
        busy = inked_painting(240, 240)
        im.paste(busy, (500, 300))                  # the only textured region
        crops = SL.brushwork_crops(im, n=2, zoom=2.5, out_px=256)
        self.assertEqual(len(crops), 2)
        self.assertEqual(crops[0].size, (256, 256))
        g0 = np.asarray(crops[0].convert("L"), float).std()
        self.assertGreater(g0, 20, "best crop should land on the textured region")


class SoftClay(unittest.TestCase):
    def test_lifts_darks_keeps_lights(self):
        a = np.zeros((50, 100, 3), np.uint8)
        a[:, 50:] = 240
        out = np.asarray(SL.soft_clay(Image.fromarray(a), blur=0), float)
        self.assertGreater(out[:, :40].mean(), 100)     # black crevice -> mid-grey
        self.assertGreater(out[:, 60:].mean(), 230)     # light face stays light


class ToneLock(unittest.TestCase):
    def test_moves_stats_toward_profile_and_clamps_shadows(self):
        p = SL.profile(soft_painting())
        harsh = harsh_restyle()
        before = SL.drift(harsh, p)
        after = SL.drift(SL.tone_lock(harsh, p), p)
        self.assertLess(after["L_std_ratio"], before["L_std_ratio"])
        self.assertLess(after["dark_crush"], before["dark_crush"] * 0.5)
        self.assertLess(abs(after["dL_mean"]), abs(before["dL_mean"]) + 1e-6)

    def test_identity_on_the_painting_itself(self):
        im = soft_painting()
        p = SL.profile(im)
        d = SL.drift(SL.tone_lock(im, p), p)
        self.assertLess(abs(d["dL_mean"]), 3.0)
        self.assertLess(abs(d["L_std_ratio"] - 1.0), 0.15)


class Gate(unittest.TestCase):
    def test_rejects_harsh_inked_view_for_soft_painting(self):
        p = SL.profile(soft_painting())
        g = SL.gate(harsh_restyle(), p)
        self.assertFalse(g["ok"])
        self.assertTrue(any("line work" in w for w in g["why"]), g["why"])

    def test_accepts_view_in_the_paintings_own_style(self):
        p = SL.profile(soft_painting())
        g = SL.gate(soft_painting(), p)
        self.assertTrue(g["ok"], g["why"])

    def test_inked_painting_tolerates_its_own_line_density(self):
        p = SL.profile(inked_painting())
        g = SL.gate(inked_painting(), p)
        self.assertTrue(g["ok"], g["why"])


def shadow_wall_view(w=600, h=400):
    """the soft painting's own style plus one solid near-black wall plane (a shaded face copied from clay)"""
    im = soft_painting(w, h)
    ImageDraw.Draw(im).polygon([(360, 40), (560, 90), (560, 360), (360, 330)], fill=(52, 50, 46))
    return im


class DarkMass(unittest.TestCase):
    def test_thin_hatching_is_not_dark_mass(self):
        L = np.full((200, 300), 70.0)
        L[:, ::6] = 10.0                                   # 1 px dark lines every 6 px
        self.assertLess(SL.dark_blob(L, 30.0), 0.001)

    def test_solid_dark_plane_is_measured(self):
        L = np.full((200, 300), 70.0)
        L[50:150, 100:250] = 10.0                          # 25 % of the frame
        self.assertAlmostEqual(SL.dark_blob(L, 30.0), 0.25, delta=0.02)

    def test_gate_rejects_shadow_wall_for_soft_painting(self):
        p = SL.profile(soft_painting())
        g = SL.gate(shadow_wall_view(), p)
        self.assertFalse(g["ok"])
        self.assertTrue(any("dark mass" in w for w in g["why"]), g["why"])

    def test_painting_with_dark_masses_keeps_them(self):
        dark_src = shadow_wall_view()                      # the source itself has this dark plane
        g = SL.gate(shadow_wall_view(), SL.profile(dark_src))
        self.assertFalse(any("dark mass" in w for w in g["why"]), g["why"])


class FlatClay(unittest.TestCase):
    def test_flag_from_numbers_only(self):
        self.assertTrue(SL.wants_flat_clay({"L_std": 12.0, "dark_pct": 0.008}))
        self.assertFalse(SL.wants_flat_clay({"L_std": 20.0, "dark_pct": 0.008}))
        self.assertFalse(SL.wants_flat_clay({"L_std": 12.0, "dark_pct": 0.08}))

    def test_flat_clay_has_no_dark_faces_and_keeps_object_edges(self):
        clay = Image.new("RGB", (300, 200), (150, 148, 145))
        ImageDraw.Draw(clay).rectangle((100, 50, 200, 150), fill=(146, 144, 141))   # second object, same value
        ids = Image.new("RGB", (300, 200), (8, 8, 8))
        ImageDraw.Draw(ids).rectangle((100, 50, 200, 150), fill=(24, 8, 8))
        out = np.asarray(SL.flat_clay(clay, ids).convert("L"), float) / 255
        self.assertGreater(np.median(out), 0.8)                 # lifted to a paper value
        self.assertGreater(out[100, 150], 0.75)                 # face interior stays light
        self.assertLess(out[100, 100], out[100, 150] - 0.1)     # object boundary drawn as a contour
        self.assertGreater(out.min(), 0.5)                      # nothing near black

    def test_prompt_mentions_even_light_only_when_flat(self):
        p = SL.profile(soft_painting())
        self.assertEqual("evenly lit" in SL.style_prompt(p), SL.wants_flat_clay(p))


if __name__ == "__main__":
    unittest.main(verbosity=1)
