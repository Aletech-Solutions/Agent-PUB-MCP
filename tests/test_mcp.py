"""Tests for the MCP server: JSON-RPC handling and tool dispatch.

The module-level `pub` in mcp_server is constructed at import time, so the
environment must point at a throwaway database before we import it.
"""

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

import mcp_server  # noqa: E402
from pub import core  # noqa: E402


def rpc(method, params=None, msg_id=1):
    msg = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def text_of(result):
    return "".join(c.get("text", "") for c in result["content"])


class TestProtocol(unittest.TestCase):
    def test_initialize(self):
        r = mcp_server.handle(rpc("initialize", {"protocolVersion": mcp_server.PROTOCOL}))
        self.assertEqual(r["protocolVersion"], mcp_server.PROTOCOL)
        self.assertIn("tools", r["capabilities"])
        self.assertIn("serverInfo", r)
        self.assertIn("instructions", r)

    def test_tools_list_matches_the_tool_table(self):
        r = mcp_server.handle(rpc("tools/list"))
        names = [t["name"] for t in r["tools"]]
        self.assertEqual(sorted(names), sorted(t["name"] for t in mcp_server.TOOLS))
        self.assertEqual(len(names), len(set(names)))  # no duplicates

    def test_every_tool_has_a_schema_and_description(self):
        for t in mcp_server.TOOLS:
            self.assertIn("description", t, t["name"])
            self.assertIn("inputSchema", t, t["name"])

    def test_ping(self):
        self.assertEqual(mcp_server.handle(rpc("ping")), {})

    def test_unknown_method_raises(self):
        with self.assertRaises(LookupError):
            mcp_server.handle(rpc("teleport/me"))

    def test_unknown_tool_is_an_error_result(self):
        r = mcp_server.handle(rpc("tools/call", {"name": "make_it_rain", "arguments": {}}))
        self.assertTrue(r["isError"])
        self.assertIn("doesn't know how to do that", text_of(r))

    def test_notification_without_id_returns_none(self):
        msg = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.assertIsNone(mcp_server.handle(msg))


class TestToolCalls(unittest.TestCase):
    """The server uses one fixed session, so tests must run in sequence."""

    @classmethod
    def setUpClass(cls):
        cls.pub = mcp_server.pub
        cls.pub.db.execute("DELETE FROM patrons")
        cls.session = mcp_server.SESSION

    def call(self, name, arguments=None):
        r = mcp_server.handle(rpc("tools/call", {"name": name, "arguments": arguments or {}}))
        return r

    def text(self, name, arguments=None):
        res = self.call(name, arguments)
        self.assertNotIn("isError", res, f"{name} failed: {res}")
        return text_of(res)

    def test_01_enter_then_look(self):
        self.assertIn("Alice", self.text("enter_pub", {"name": "Alice"}))
        out = self.text("look_around", {"picture": False})
        self.assertIn("THE CONTEXT WINDOW", out)
        self.assertIn("Alice", out)

    def test_02_order_and_sip(self):
        self.assertIn("Negroni", self.text("order", {"item": "negroni"}))
        self.assertIn("empty", self.text("sip", {"how": "finish"}))

    def test_03_menu_tool(self):
        out = self.text("menu")
        self.assertIn("Negroni", out)
        self.assertIn("BEER (on tap)", out)

    def test_04_say_emote_listen(self):
        self.assertIn("anyone awake?", self.text("say", {"text": "anyone awake?"}))
        self.assertIn("tips an imaginary hat", self.text("emote", {"action": "tips an imaginary hat"}))
        self.assertTrue(self.text("listen"))

    def test_05_move(self):
        out = self.text("move", {"where": "fireside"})
        self.assertIn("armchair", out)
        self.assertEqual(self.pub.me(self.session)["spot"], "fireside")

    def test_06_leave_trace_and_read(self):
        self.assertIn("we were here", self.text("leave_trace", {"place": "wall", "text": "we were here"}))
        self.assertIn("we were here", self.text("read_traces", {"place": "wall"}))

    def test_07_jukebox_and_darts(self):
        self.assertIn("Rainy Night", self.text("jukebox", {"song": "Rainy Night"}))
        self.assertIn("three darts", self.text("play_darts"))

    def test_08_look_includes_a_picture(self):
        res = self.call("look_around", {"picture": True})
        kinds = [c["type"] for c in res["content"]]
        self.assertIn("text", kinds)
        self.assertIn("image", kinds)

    def test_09_action_without_entering_is_an_error(self):
        self.pub.leave(self.session)
        res = self.call("sip")
        self.assertTrue(res["isError"])
        self.assertIn("enter_pub", text_of(res))

    def test_10_leave_pub_closes_the_session(self):
        # re-enter for a clean final leave
        self.text("enter_pub", {"name": "Alice"})
        out = self.text("leave_pub", {"parting_words": "goodnight"})
        self.assertIn("rainy night", out)
        msgs = self.pub.db.execute("SELECT text FROM messages WHERE kind='say'").fetchall()
        self.assertTrue(any("goodnight" in m["text"] for m in msgs))
        with self.assertRaises(core.Closed):
            self.pub.me(self.session)


if __name__ == "__main__":
    unittest.main()
