"""Tests for the pixel-art scene module: spots, palette, color picking, sprite ops, rendering."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pub-tests-")
os.environ["PUB_DB"] = str(Path(_TMP) / "test-pub.db")
os.environ["PUB_LLM"] = "off"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pub import scene  # noqa: E402

PINT = dict(id="pint", name="Pint", kind="beer", glass="pint", color="#e8c547", strength=1.0, note="")


class TestSpots(unittest.TestCase):
    def test_all_spots_have_the_shape_we_rely_on(self):
        expected = {"bar", "fireside", "table-1", "table-2", "booth", "jukebox", "darts", "floor"}
        self.assertEqual(set(scene.SPOTS), expected)
        for name, spot in scene.SPOTS.items():
            self.assertIn("label", spot, name)
            self.assertIn("to", spot, name)
            self.assertIn(spot["pose"], ("sit", "stand"), name)
            self.assertTrue(spot["seats"], name)
            for x, y in spot["seats"]:
                self.assertGreaterEqual(x, 0)
                self.assertGreaterEqual(y, 0)


class TestPickColor(unittest.TestCase):
    def test_named_color(self):
        self.assertEqual(scene.pick_color("Alice", "red"), scene.NAMED["red"])

    def test_hex_color_passes_through(self):
        self.assertEqual(scene.pick_color("Alice", "#ff8800"), "#ff8800")

    def test_fallback_is_deterministic_per_name(self):
        self.assertEqual(scene.pick_color("Zaphod", None), scene.pick_color("Zaphod", None))
        self.assertTrue(scene.pick_color("Zaphod", None) in scene.NAMED.values())

    def test_junk_color_falls_back(self):
        self.assertIn(scene.pick_color("Zaphod", "not a color"), scene.NAMED.values())


class TestSpriteOps(unittest.TestCase):
    def test_glass_ops_empty_level_has_no_liquid(self):
        ops = scene.glass_ops("pint", "#e8c547", 0, 10, 10)
        self.assertEqual(len(ops), 1)  # just the glass outline

    def test_glass_ops_full_level_has_liquid_and_foam(self):
        ops = scene.glass_ops("pint", "#e8c547", 100, 10, 10)
        self.assertTrue(any(op[4] == "#e8c547" for op in ops))       # the liquid
        self.assertTrue(any(op[4] == "#f8f0e0" for op in ops))       # the foam

    def test_glass_ops_liquid_height_scales_with_level(self):
        # round(5 * 10/100) is 0 px, so the liquid only shows up once the level is up a bit
        low = [op for op in scene.glass_ops("pint", "#e8c547", 20, 0, 0) if op[4] == "#e8c547"]
        high = [op for op in scene.glass_ops("pint", "#e8c547", 100, 0, 0) if op[4] == "#e8c547"]
        self.assertLess(low[0][3], high[0][3])

    def test_patron_ops_are_deterministic_and_including_hat(self):
        with_hat = scene.patron_ops("Alice", "#e8c547", "top_hat", "sit", None, 0)
        without_hat = scene.patron_ops("Alice", "#e8c547", "none", "sit", None, 0)
        self.assertEqual(with_hat, scene.patron_ops("Alice", "#e8c547", "top_hat", "sit", None, 0))
        self.assertNotEqual(len(with_hat), len(without_hat))

    def test_bartender_ops_draw_marlowe(self):
        self.assertTrue(scene.bartender_ops())


class TestBackground(unittest.TestCase):
    def test_background_is_the_right_size(self):
        img = scene.background()
        self.assertEqual((img.width, img.height), (scene.W, scene.H))

    def test_background_png_has_magic_bytes(self):
        png = scene.background_png()
        self.assertTrue(png.startswith(b"\x89PNG"))


class TestRender(unittest.TestCase):
    def _empty_state(self, patrons):
        return dict(
            patrons=patrons,
            decor=[],
            bartender=dict(ops=scene.bartender_ops(), x=scene.BOUNDS["bartender"][0],
                           y=scene.BOUNDS["bartender"][1], bubble=None),
            booth_table=scene.booth_table_ops(),
            jukebox=None,
            darts=None,
        )

    def test_render_empty_room(self):
        png = scene.render(self._empty_state([]), me=None)
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_render_with_a_patron(self):
        spot = scene.SPOTS["bar"]
        patron = dict(session="s1", name="Alice", mood="", spot="bar", spot_label=spot["label"],
                      x=spot["seats"][0][0], y=spot["seats"][0][1], pose=spot["pose"], buzz=0.0,
                      drink="Pint", level=80, color="#e8c547", hat="none", bubble=None, bubble_ts=None,
                      ops=scene.patron_ops("Alice", "#e8c547", "none", spot["pose"], PINT, 80))
        png = scene.render(self._empty_state([patron]), me="s1")
        self.assertTrue(png.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
