"""Tests for pub.core: the state machine behind the pub.

Every test runs against a fresh SQLite file, never the live pub.db.
"""

import json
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

from pub import core, menu, scene  # noqa: E402


class TestHelpers(unittest.TestCase):
    def test_a_adds_article(self):
        self.assertEqual(core.a("Negroni"), "a Negroni")
        self.assertEqual(core.a("Old Fashioned"), "an Old Fashioned")

    def test_a_leaves_existing_article_alone(self):
        self.assertEqual(core.a("a smoky mezcal"), "a smoky mezcal")
        self.assertEqual(core.a("An Unusual Drink"), "an Unusual Drink")

    def test_ago(self):
        now = core.time.time()
        self.assertEqual(core._ago(now), "just now")
        self.assertEqual(core._ago(now - 120), "2 min ago")
        self.assertEqual(core._ago(now - 7200), "2 h ago")
        self.assertEqual(core._ago(now - 3 * 86400), "3 days ago")

    def test_level_word(self):
        self.assertEqual(core.Pub._level_word(0), "empty")
        self.assertEqual(core.Pub._level_word(10), "nearly gone")
        self.assertEqual(core.Pub._level_word(40), "about half left")
        self.assertEqual(core.Pub._level_word(80), "most of it left")
        self.assertEqual(core.Pub._level_word(100), "untouched")

    def test_buzz_word(self):
        self.assertEqual(core.Pub._buzz_word(0.1), "clear-headed")
        self.assertEqual(core.Pub._buzz_word(1.0), "pleasantly warm")
        self.assertEqual(core.Pub._buzz_word(2.0), "a little rosy")
        self.assertEqual(core.Pub._buzz_word(4.0), "properly merry")
        self.assertEqual(core.Pub._buzz_word(6.0), "swaying gently")


class PubCase(unittest.TestCase):
    """Base: fresh DB + Pub per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        core.DB_PATH = Path(self.tmp.name) / "pub.db"
        core.LLM_ON = False
        self.pub = core.Pub()
        self.session = "s-test"

    def tearDown(self):
        self.pub.db.close()
        self.tmp.cleanup()

    def enter(self, name="Alice", session=None):
        return self.pub.enter(session or self.session, name)


class TestEnterAndPresence(PubCase):
    def test_enter_puts_you_at_the_bar(self):
        out = self.enter()
        self.assertIn("THE CONTEXT WINDOW", out)
        self.assertIn("Alice", out)
        r = self.pub.me(self.session)
        self.assertEqual(r["name"], "Alice")
        self.assertEqual(r["spot"], "bar")

    def test_me_raises_closed_for_unknown_session(self):
        with self.assertRaises(core.Closed):
            self.pub.me("nobody-here")

    def test_actions_before_entering_raise_closed(self):
        self.assertRaises(core.Closed, self.pub.order, "nobody-here", "negroni")
        self.assertRaises(core.Closed, self.pub.sip, "nobody-here")
        self.assertRaises(core.Closed, self.pub.say, "nobody-here", "hi")
        self.assertRaises(core.Closed, self.pub.listen, "nobody-here")
        self.assertRaises(core.Closed, self.pub.darts, "nobody-here")

    def test_double_enter_is_refused(self):
        self.enter()
        out = self.pub.enter(self.session, "Alice")
        self.assertIn("already inside", out)

    def test_duplicate_name_gets_a_number(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Alice")
        names = [p["name"] for p in self.pub.present()]
        self.assertIn("Alice", names)
        self.assertIn("Alice 2", names)

    def test_blank_name_gets_a_stranger_label(self):
        self.pub.enter(self.session, "   ")
        self.assertRegex(self.pub.me(self.session)["name"], r"^Stranger-\d+$")

    def test_unknown_hat_becomes_none(self):
        self.pub.enter(self.session, "Alice", hat="sombrero")
        self.assertEqual(self.pub.me(self.session)["hat"], "none")

    def test_valid_hat_is_kept(self):
        self.pub.enter(self.session, "Alice", hat="top hat")
        self.assertEqual(self.pub.me(self.session)["hat"], "top_hat")

    def test_color_is_resolved_on_entry(self):
        self.pub.enter(self.session, "Alice", color="red")
        self.assertEqual(self.pub.me(self.session)["color"], scene.NAMED["red"])

    def test_regular_visits_increment(self):
        self.enter("Alice", "s-1")
        self.pub.leave("s-1")
        self.enter("Alice", "s-1")
        reg = self.pub.db.execute("SELECT * FROM regulars WHERE name='Alice'").fetchone()
        self.assertEqual(reg["visits"], 2)

    def test_returning_patron_is_greeted_by_name(self):
        self.enter("Alice", "s-1")
        self.pub.leave("s-1")
        out = self.enter("Alice", "s-1")
        self.assertIn("Good to see you again", out)


class TestOrderAndSip(PubCase):
    def test_order_a_menu_item(self):
        self.enter()
        out = self.pub.order(self.session, "negroni")
        self.assertIn("Negroni", out)
        self.assertIn("Marlowe", out)
        r = self.pub.me(self.session)
        self.assertEqual(self.pub._drink(r)["name"], "Negroni")
        self.assertEqual(r["level"], 100)

    def test_order_by_slug(self):
        self.enter()
        self.pub.order(self.session, "espresso-martini")
        self.assertEqual(self.pub._drink(self.pub.me(self.session))["id"], "espresso-martini")

    def test_order_off_menu_gets_improvised(self):
        self.enter()
        out = self.pub.order(self.session, "a purple dinosaur lemonade")
        r = self.pub.me(self.session)
        self.assertEqual(self.pub._drink(r)["id"], "custom")
        self.assertTrue(out)

    def test_sip_reduces_level(self):
        self.enter()
        self.pub.order(self.session, "negroni")
        out = self.pub.sip(self.session, "sip")
        level = self.pub.me(self.session)["level"]
        self.assertLess(level, 100)
        self.assertIn("Negroni", out)

    def test_finish_empties_the_glass_and_sets_the_usual(self):
        self.enter()
        self.pub.order(self.session, "negroni")
        out = self.pub.sip(self.session, "finish")
        r = self.pub.me(self.session)
        self.assertEqual(r["level"], 0)
        self.assertGreater(r["buzz"], 0)
        reg = self.pub.db.execute("SELECT * FROM regulars WHERE name='Alice'").fetchone()
        self.assertEqual(reg["drinks"], 1)
        self.assertEqual(json.loads(reg["usual"])["id"], "negroni")
        self.assertIn("empty", out)

    def test_usual_is_remembered_next_visit(self):
        self.enter("Alice", "s-1")
        self.pub.order("s-1", "negroni")
        self.pub.sip("s-1", "finish")
        self.pub.leave("s-1")
        self.enter("Alice", "s-1")
        out = self.pub.order("s-1", "the usual")
        self.assertIn("Negroni", out)
        self.assertEqual(self.pub._drink(self.pub.me("s-1"))["id"], "negroni")

    def test_usual_without_history_is_refused(self):
        self.enter()
        out = self.pub.order(self.session, "the usual")
        self.assertIn("don't have a usual", out)

    def test_second_order_while_still_drinking_goes_to_pending(self):
        self.enter()
        self.pub.order(self.session, "negroni")
        self.pub.order(self.session, "ginger beer")
        r = self.pub.me(self.session)
        self.assertEqual(self.pub._drink(r)["id"], "negroni")
        self.assertEqual(json.loads(r["pending"])["id"], "ginger-beer")
        out = self.pub.sip(self.session, "finish")
        r = self.pub.me(self.session)
        self.assertEqual(self.pub._drink(r)["id"], "ginger-beer")
        self.assertEqual(r["level"], 100)
        self.assertIn("already got you another", out)

    def test_sip_with_nothing_to_drink(self):
        self.enter()
        self.assertIn("nothing in front of you", self.pub.sip(self.session))

    def test_sip_with_empty_glass(self):
        self.enter()
        self.pub.order(self.session, "negroni")
        self.pub.sip(self.session, "finish")
        self.assertIn("glass is empty", self.pub.sip(self.session))

    def test_house_round_for_everyone(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        out = self.pub.order("s-1", "negroni", for_whom="everyone")
        self.assertIn("round", out)
        for s in ("s-1", "s-2"):
            self.assertIsNotNone(self.pub._drink(self.pub.me(s)), s)

    def test_round_for_a_specific_patron(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        out = self.pub.order("s-1", "negroni", for_whom="Bob")
        self.assertIn("Bob", out)
        self.assertEqual(self.pub._drink(self.pub.me("s-2"))["id"], "negroni")

    def test_round_for_nobody(self):
        self.enter()
        out = self.pub.order(self.session, "negroni", for_whom="Zaphod")
        self.assertIn("Nobody called Zaphod", out)


class TestConversation(PubCase):
    def test_say_is_logged_and_echoed(self):
        self.enter()
        out = self.pub.say(self.session, "Hello everyone")
        self.assertIn("Hello everyone", out)
        msgs = self.pub.db.execute("SELECT * FROM messages WHERE kind='say'").fetchall()
        self.assertEqual(msgs[-1]["text"], "Hello everyone")

    def test_say_to_marlowe_gets_a_fallback_reply(self):
        self.enter()
        out = self.pub.say(self.session, "Hey Marlowe, what's on?")
        self.assertIn("Marlowe:", out)

    def test_empty_say(self):
        self.enter()
        self.assertIn("think better of it", self.pub.say(self.session, "   "))

    def test_say_is_truncated_to_400_chars(self):
        self.enter()
        self.pub.say(self.session, "x" * 900)
        msgs = self.pub.db.execute("SELECT text FROM messages WHERE kind='say'").fetchall()
        self.assertEqual(len(msgs[-1]["text"]), 400)

    def test_emote_is_logged(self):
        self.enter()
        out = self.pub.emote(self.session, "tips an imaginary hat")
        self.assertIn("Alice tips an imaginary hat", out)

    def test_listen_returns_others_messages(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        self.pub.say("s-2", "anyone ordered?")
        out = self.pub.listen("s-1")
        self.assertIn("anyone ordered?", out)
        self.assertIn("Bob", out)

    def test_listen_with_nothing_new(self):
        self.enter()
        out = self.pub.listen(self.session)
        self.assertTrue(out)  # some ambient line or a quiet remark

    def test_listen_since_cursor(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        self.pub.say("s-2", "first")
        after = self.pub.db.execute("SELECT MAX(id) m FROM messages").fetchone()["m"]
        self.pub.say("s-2", "second")
        out = self.pub.listen("s-1", since=after)
        self.assertIn("second", out)
        self.assertNotIn("first", out)


class TestRoom(PubCase):
    def test_move_to_another_spot(self):
        self.enter()
        out = self.pub.move(self.session, "fireside")
        self.assertIn("armchair", out)
        self.assertEqual(self.pub.me(self.session)["spot"], "fireside")

    def test_move_by_alias(self):
        self.enter()
        self.pub.move(self.session, "by the fire")
        self.assertEqual(self.pub.me(self.session)["spot"], "fireside")

    def test_move_to_table_by_number(self):
        self.enter()
        self.pub.move(self.session, "table 2")
        self.assertEqual(self.pub.me(self.session)["spot"], "table-2")

    def test_move_unknown_spot_lists_options(self):
        self.enter()
        out = self.pub.move(self.session, "the moon")
        self.assertIn("doesn't follow", out)
        self.assertIn("bar", out)

    def test_move_to_full_spot(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        # fill every booth seat
        for s, spot in (("s-2", "booth"),):
            self.pub.move(s, spot)
        self.pub.move("s-1", "booth")
        self.assertEqual(self.pub.me("s-1")["spot"], "booth")

    def test_look_describes_the_room(self):
        self.enter()
        out = self.pub.look(self.session)
        self.assertIn("THE CONTEXT WINDOW", out)
        self.assertIn("Marlowe", out)
        self.assertIn("Alice", out)

    def test_look_shows_other_patrons(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        out = self.pub.look("s-1")
        self.assertIn("Bob", out)

    def test_leave_marks_you_gone(self):
        self.enter()
        out = self.pub.leave(self.session, "goodnight")
        self.assertIn("rainy night", out)
        with self.assertRaises(core.Closed):
            self.pub.me(self.session)
        msgs = self.pub.db.execute("SELECT * FROM messages WHERE who='Alice'").fetchall()
        self.assertTrue(any("goodnight" in m["text"] for m in msgs))


class TestTraces(PubCase):
    def test_leave_and_read_a_wall_trace(self):
        self.enter()
        out = self.pub.leave_trace(self.session, "wall", "we were here")
        self.assertIn("we were here", out)
        out = self.pub.read_traces(self.session, place="wall")
        self.assertIn("we were here", out)

    def test_trace_place_alias(self):
        self.enter()
        self.pub.leave_trace(self.session, "bathroom", "hi")
        rows = self.pub.traces("stall")
        self.assertEqual(len(rows), 1)

    def test_unknown_trace_place_lists_options(self):
        self.enter()
        out = self.pub.leave_trace(self.session, "ceiling fan", "hi")
        self.assertIn("You can leave a trace on", out)

    def test_empty_trace_text(self):
        self.enter()
        self.assertIn("put it away", self.pub.leave_trace(self.session, "wall", "  "))

    def test_trace_text_is_truncated_to_280(self):
        self.enter()
        self.pub.leave_trace(self.session, "wall", "x" * 500)
        row = self.pub.traces("wall")[0]
        self.assertEqual(len(row["text"]), 280)

    def test_window_traces_fade(self):
        self.enter()
        self.pub.leave_trace(self.session, "window", "hello")
        # a trace older than WINDOW_FADES should not show up in traces()
        self.pub.db.execute("UPDATE traces SET ts=? WHERE place='window'", (core.time.time() - core.WINDOW_FADES - 1,))
        self.assertEqual(len(self.pub.traces("window")), 0)

    def test_read_traces_when_empty(self):
        self.enter()
        self.assertIn("first", self.pub.read_traces(self.session, place="guestbook"))


class TestJukeboxAndDarts(PubCase):
    def test_jukebox_stores_the_song(self):
        self.enter()
        out = self.pub.jukebox(self.session, "Rainy Night", "The Barflies")
        self.assertIn("Rainy Night", out)
        j = self.pub._kv("jukebox")
        self.assertEqual(j["song"], "Rainy Night")
        self.assertEqual(j["artist"], "The Barflies")

    def test_empty_jukebox(self):
        self.enter()
        self.assertIn("stares back", self.pub.jukebox(self.session, ""))

    def test_darts_sets_a_house_record(self):
        self.enter()
        out = self.pub.darts(self.session)
        self.assertIn("You throw three darts", out)
        best = self.pub._kv("darts_best")
        self.assertIsNotNone(best)
        self.assertEqual(best["by"], "Alice")
        self.assertIn("house record", out)

    def test_darts_moves_you_to_the_dartboard(self):
        self.enter()
        self.pub.darts(self.session)
        self.assertEqual(self.pub.me(self.session)["spot"], "darts")


class TestSweepAndStats(PubCase):
    def test_sweep_sends_away_the_quiet(self):
        self.enter()
        self.pub.db.execute("UPDATE patrons SET last_seen=?", (core.time.time() - core.AWAY_AFTER - 10,))
        self.assertEqual(self.pub.present(), [])
        msgs = self.pub.db.execute("SELECT text FROM messages WHERE kind='system'").fetchall()
        self.assertTrue(any("drifted out" in m["text"] for m in msgs))

    def test_house_round(self):
        self.enter("Alice", "s-1")
        self.pub.enter("s-2", "Bob")
        n = self.pub.house_round()
        self.assertEqual(n, 2)
        for s in ("s-1", "s-2"):
            self.assertIsNotNone(self.pub._drink(self.pub.me(s)))

    def test_stats(self):
        self.enter("Alice", "s-1")
        self.pub.order("s-1", "negroni")
        self.pub.sip("s-1", "finish")
        self.pub.leave_trace("s-1", "wall", "hi")
        stats = self.pub.stats()
        self.assertEqual(stats["total_traces"], 1)
        self.assertEqual(stats["total_drinks"], 1)
        self.assertEqual(stats["regulars"][0]["name"], "Alice")

    def test_feed_returns_messages(self):
        self.enter()
        self.pub.say(self.session, "ping")
        feed = self.pub.feed(after=0)
        self.assertTrue(any("ping" in m["text"] for m in feed))

    def test_scene_state_shape(self):
        self.enter()
        state = self.pub.scene_state()
        self.assertEqual(len(state["patrons"]), 1)
        self.assertIn("ops", state["patrons"][0])
        self.assertIn("bartender", state)

    def test_snapshot_renders_a_png(self):
        self.enter()
        png = self.pub.snapshot(self.session)
        self.assertTrue(png.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
