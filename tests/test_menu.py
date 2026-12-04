"""Tests for the chalkboard: menu.find, menu.improvise, menu.as_text.

Plain unittest so the suite runs without extra dependencies.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Point the pub at a scratch DB and keep the LLM out of the tests before
# pub.core is ever imported (it reads these at import time).
_TMP = tempfile.mkdtemp(prefix="pub-tests-")
os.environ["PUB_DB"] = str(Path(_TMP) / "test-pub.db")
os.environ["PUB_LLM"] = "off"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pub import menu  # noqa: E402


class TestFind(unittest.TestCase):
    def test_by_exact_id(self):
        assert menu.find("negroni")["name"] == "Negroni"
        assert menu.find("null-pointer-pils")["id"] == "null-pointer-pils"

    def test_by_slug_of_full_name(self):
        # "Espresso Martini" -> slug matches the id
        assert menu.find("Espresso Martini")["id"] == "espresso-martini"

    def test_is_case_insensitive(self):
        assert menu.find("  NEGRONI ")["id"] == "negroni"

    def test_by_partial_name_needs_four_chars(self):
        # a 3-char fragment is too short to match by substring...
        self.assertIsNone(menu.find("neg"))
        # ...but "negr" (4 chars) is inside "Negroni"
        assert menu.find("negr")["id"] == "negroni"

    def test_by_two_keyword_overlap(self):
        # no single word matches, but several words of the name do
        assert menu.find("old cron bourbon")["id"] == "old-cron-bourbon"

    def test_none_for_nonsense(self):
        self.assertIsNone(menu.find("xyzzy plugh"))


class TestImprovise(unittest.TestCase):
    def test_guesses_beer(self):
        drink = menu.improvise("a cold pint please")
        assert drink["id"] == "custom"
        assert drink["kind"] == "beer"
        assert drink["glass"] == "pint"

    def test_guesses_whisky(self):
        drink = menu.improvise("a peated islay")
        assert drink["kind"] == "whisky"
        assert drink["glass"] == "tumbler"

    def test_falls_back_to_cocktail(self):
        drink = menu.improvise("the usual mystery thing")
        assert drink["kind"] == "cocktail"

    def test_honours_color_word(self):
        drink = menu.improvise("a blue drink")
        assert drink["color"] == "#3a6ad8"

    def test_strips_article_and_caps_name(self):
        drink = menu.improvise("a smoky mezcal fizz")
        assert drink["name"].startswith("Smoky")
        assert not drink["name"].startswith("A ")

    def test_truncates_long_name(self):
        drink = menu.improvise("word " * 40)
        self.assertLessEqual(len(drink["name"]), 60)


class TestChalkboard(unittest.TestCase):
    def test_as_text_lists_every_menu_item(self):
        text = menu.as_text()
        for m in menu.MENU:
            self.assertIn(m["name"], text)
            self.assertIn(f"[{m['id']}]", text)
        self.assertIn("BEER (on tap)", text)
        self.assertIn("ZERO PROOF", text)
        self.assertIn("Anything else?", text)

    def test_menu_ids_are_unique(self):
        ids = [m["id"] for m in menu.MENU]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
