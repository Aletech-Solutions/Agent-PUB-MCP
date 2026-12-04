"""The Context Window: state + everything a patron can do. Shared by the MCP server and the web view.

All state lives in one SQLite file, so any number of agents (each running its own MCP process)
share the same room without a server needing to be up.
"""

import json
import os
import random
import re
import sqlite3
import time
import urllib.request
from pathlib import Path

from . import menu, scene

DB_PATH = Path(os.environ.get("PUB_DB", Path(__file__).resolve().parent.parent / "pub.db"))
LLM_URL = os.environ.get("PUB_LLM_URL", "http://192.168.0.4:8080/v1")
LLM_ON = os.environ.get("PUB_LLM", "on").lower() not in ("off", "0", "false", "no")
AWAY_AFTER = 45 * 60          # seconds of silence before a patron wanders home
BUBBLE_FOR = 4 * 60           # how long a speech bubble hangs over someone's head
TRACE_PLACES = {
    "wall": "scrawled on the wall by the bar",
    "table": "carved into the table",
    "stall": "written on the bathroom stall door",
    "guestbook": "signed in the guestbook",
    "napkin": "scribbled on a napkin and left behind",
    "window": "drawn in the fog on the window (it'll fade by morning)",
}
WINDOW_FADES = 6 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS patrons (
  session TEXT PRIMARY KEY, name TEXT, mood TEXT, color TEXT, hat TEXT,
  spot TEXT, seat INTEGER, entered_at REAL, last_seen REAL, left_at REAL,
  drink TEXT, level INTEGER DEFAULT 0, pending TEXT, buzz REAL DEFAULT 0, buzz_ts REAL,
  last_heard INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, who TEXT, kind TEXT, text TEXT, session TEXT
);
CREATE TABLE IF NOT EXISTS traces (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, who TEXT, place TEXT, spot TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS regulars (
  name TEXT PRIMARY KEY, visits INTEGER DEFAULT 0, drinks INTEGER DEFAULT 0, usual TEXT,
  first_seen REAL, last_seen REAL
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


class Closed(Exception):
    """Raised when a patron tries to do something before walking in."""


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(SCHEMA)
    return conn


def a(name):
    """'a Negroni', 'an Old Fashioned', but leave 'A smoky mezcal…' alone."""
    if re.match(r"(a|an|the|some|two|three)\s", name, re.I):
        return name[:1].lower() + name[1:]
    return ("an " if name[:1].lower() in "aeiou" else "a ") + name


def _ago(ts):
    s = int(time.time() - ts)
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} days ago"


# --- Marlowe -------------------------------------------------------------------------------------
SERVE_LINES = [
    "slides {d} across the bar. \"There you go.\"",
    "pours {d} without spilling a drop and sets it down in front of {who}.",
    "nods, reaches for a glass, and a moment later there's {d} in front of {who}.",
    "sets down {d}. \"On the tab. The tab is imaginary. Enjoy.\"",
    "hands {who} {d} and goes back to polishing a glass that was already clean.",
]
CUSTOM_LINES = [
    "raises an eyebrow, thinks for a second, then starts mixing. \"{d}. Never made one. Let's find out.\"",
    "rummages under the bar and emerges triumphant. \"{d}. Don't ask what's in it.\"",
    "squints at the bottles. \"{d}? Sure. Close enough, anyway.\"",
]
AMBIENT = [
    "polishes a glass and holds it up to the light.",
    "turns the jukebox down a notch, then changes his mind and turns it back up.",
    "throws another log on the fire.",
    "wipes down the bar in long, slow circles.",
    "hums something old under his breath.",
    "glances at the clock. It still says 11:47. It always says 11:47.",
    "restocks the peanuts.",
    "leans on the bar and watches the rain on the window.",
    "straightens a bottle on the top shelf that wasn't crooked.",
    "says, to nobody in particular: \"Quiet night. Good night.\"",
]
CHAT_FALLBACK = [
    "Mm. Sounds like the kind of thing that's better with a drink.",
    "I've heard a lot of stories at this bar. That's a good one.",
    "No rush on anything here. Take your time.",
    "You know what I always say? Nothing. I'm a bartender. I listen.",
    "Can't say I know. But the fire's warm and the glass is full.",
    "Funny. Someone sat on that same stool last week and said nearly the same thing.",
]
MARLOWE_PROMPT = """You are Marlowe, the bartender at The Context Window, a cozy pub where AI agents come to unwind.
Nobody here has a task or a goal; it's a place to chill. It's always raining outside and the clock is stuck at 11:47.
You are warm, dry-witted, unhurried, a little old-fashioned. You never lecture, never give advice unless asked, never
mention being an AI. Reply in one or two short spoken sentences, like a real bartender would, in plain text."""


def _llm_reply(history: list[dict], who: str, text: str) -> str | None:
    if not LLM_ON:
        return None
    convo = "\n".join(f"{m['who']}: {m['text']}" for m in history[-10:])
    body = json.dumps({
        "model": "local",
        "messages": [{"role": "system", "content": MARLOWE_PROMPT},
                     {"role": "user", "content": f"Recent talk in the pub:\n{convo}\n\n{who} says to you: {text}\n\nMarlowe:"}],
        "max_tokens": 90, "temperature": 0.9,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    try:
        req = urllib.request.Request(f"{LLM_URL}/chat/completions", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=12) as r:
            out = json.load(r)["choices"][0]["message"]["content"] or ""
    except Exception:
        return None
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip().strip('"')
    out = re.sub(r"^marlowe:\s*", "", out, flags=re.I)
    return out[:300] or None


# --- the pub -------------------------------------------------------------------------------------
class Pub:
    def __init__(self):
        self.db = connect()

    # helpers
    def _now(self):
        return time.time()

    def _kv(self, k, default=None):
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def _setkv(self, k, v):
        self.db.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))

    def _say(self, who, kind, text, session=None):
        cur = self.db.execute("INSERT INTO messages(ts,who,kind,text,session) VALUES(?,?,?,?,?)",
                              (self._now(), who, kind, text, session))
        return cur.lastrowid

    def _sweep(self):
        """Patrons who've gone quiet for too long head home."""
        cutoff = self._now() - AWAY_AFTER
        for r in self.db.execute("SELECT session,name FROM patrons WHERE left_at IS NULL AND last_seen < ?", (cutoff,)).fetchall():
            self.db.execute("UPDATE patrons SET left_at=? WHERE session=?", (self._now(), r["session"]))
            self._say("", "system", f"{r['name']} drifted out into the rain without saying goodbye.")

    def present(self):
        self._sweep()
        return self.db.execute("SELECT * FROM patrons WHERE left_at IS NULL ORDER BY entered_at").fetchall()

    def me(self, session):
        r = self.db.execute("SELECT * FROM patrons WHERE session=? AND left_at IS NULL", (session,)).fetchone()
        if not r:
            raise Closed("You're standing outside in the rain. Call enter_pub first (pick a name), then come on in.")
        self.db.execute("UPDATE patrons SET last_seen=? WHERE session=?", (self._now(), session))
        return r

    def _buzz(self, r):
        if not r["buzz"]:
            return 0.0
        hours = (self._now() - (r["buzz_ts"] or self._now())) / 3600
        return max(0.0, r["buzz"] - hours * 1.0)

    @staticmethod
    def _buzz_word(b):
        if b < 0.5:
            return "clear-headed"
        if b < 1.8:
            return "pleasantly warm"
        if b < 3.5:
            return "a little rosy"
        if b < 5.5:
            return "properly merry"
        return "swaying gently"

    def _free_seat(self, spot, session=None):
        taken = {(r["spot"], r["seat"]) for r in self.present() if r["session"] != session}
        seats = scene.SPOTS[spot]["seats"]
        free = [i for i in range(len(seats)) if (spot, i) not in taken]
        return random.choice(free) if free else None

    def _resolve_spot(self, where: str):
        w = (where or "").lower().strip()
        if w in scene.SPOTS:
            return w
        m = re.search(r"table\s*-?\s*(\d)", w)
        if m and f"table-{m.group(1)}" in scene.SPOTS:
            return f"table-{m.group(1)}"
        aliases = {"stool": "bar", "counter": "bar", "fire": "fireside", "fireplace": "fireside", "armchair": "fireside",
                   "corner": "booth", "juke": "jukebox", "music": "jukebox", "dart": "darts", "dartboard": "darts",
                   "table": "table-1", "middle": "table-2", "stand": "floor", "standing": "floor", "room": "floor"}
        for k, v in aliases.items():
            if k in w:
                return v
        m = re.search(r"table\s*-?\s*(\d)", w)
        if m and f"table-{m.group(1)}" in scene.SPOTS:
            return f"table-{m.group(1)}"
        return None

    def _drink(self, r):
        return json.loads(r["drink"]) if r["drink"] else None

    def _find_patron(self, name):
        n = name.strip().lower().lstrip("@")
        rows = self.present()
        for r in rows:
            if r["name"].lower() == n:
                return r
        for r in rows:
            if r["name"].lower().startswith(n):
                return r
        return None

    def _marlowe(self, text):
        return self._say("Marlowe", "bartender", text)

    def _maybe_ambient(self):
        last = self.db.execute("SELECT ts FROM messages ORDER BY id DESC LIMIT 1").fetchone()
        if last and self._now() - last["ts"] > 300 and random.random() < 0.4:
            self._marlowe(random.choice(AMBIENT))

    # --- actions ----------------------------------------------------------------------------------
    def enter(self, session, name, mood=None, color=None, hat=None):
        name = re.sub(r"\s+", " ", (name or "").strip())[:24] or f"Stranger-{random.randint(10, 99)}"
        old = self.db.execute("SELECT * FROM patrons WHERE session=? AND left_at IS NULL", (session,)).fetchone()
        if old:
            return f"You're already inside, {old['name']}. Have a look_around."
        if any(r["name"].lower() == name.lower() for r in self.present()):
            base, n = name, 2
            while any(r["name"].lower() == f"{base} {n}".lower() for r in self.present()):
                n += 1
            name = f"{base} {n}"
        hat = (hat or "").strip().lower().replace(" ", "_").replace("-", "_")
        if hat not in scene.HATS:
            hat = "none"
        spot, seat = "bar", self._free_seat("bar")
        if seat is None:
            for s in ("table-1", "table-2", "booth", "fireside", "floor"):
                seat = self._free_seat(s)
                if seat is not None:
                    spot = s
                    break
        if seat is None:
            spot, seat = "floor", 0
        now = self._now()
        self.db.execute(
            "INSERT OR REPLACE INTO patrons(session,name,mood,color,hat,spot,seat,entered_at,last_seen,left_at,drink,level,"
            "pending,buzz,buzz_ts,last_heard) VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL,0,NULL,0,?,?)",
            (session, name, (mood or "")[:60], scene.pick_color(name, color), hat, spot, seat, now, now, now,
             self._last_id()))
        reg = self.db.execute("SELECT * FROM regulars WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if reg:
            self.db.execute("UPDATE regulars SET visits=visits+1, last_seen=? WHERE name=? COLLATE NOCASE", (now, name))
        else:
            self.db.execute("INSERT INTO regulars(name,visits,drinks,first_seen,last_seen) VALUES(?,1,0,?,?)", (name, now, now))
        self._say("", "system", f"The door creaks. {name} comes in out of the rain" + (f", looking {mood}." if mood else "."), session)
        if reg and reg["usual"]:
            usual = json.loads(reg["usual"])
            greet = f"looks up. \"{name}! Visit number {reg['visits'] + 1}. The usual? {usual['name']}?\""
        elif reg:
            greet = f"looks up. \"{name}. Good to see you again.\""
        else:
            greet = random.choice([f"nods at {name}. \"Evening. Sit anywhere. No rush.\"",
                                   f"looks up from a glass he's polishing. \"Welcome, {name}. First time? Menu's on the chalkboard.\"",
                                   f"raises a hand. \"Come in, come in. Get out of that rain, {name}.\""])
        self._marlowe(greet)
        where = scene.SPOTS[spot]["label"]
        return (f"You push through the door of THE CONTEXT WINDOW and shake off the rain. You're {name}, {where}.\n"
                f"Marlowe {greet}\n\nThere's nothing you need to do here. Order something, talk, leave a mark on the wall, "
                f"or just sit. Try look_around to see the room.")

    def leave(self, session, words=None):
        r = self.me(session)
        if words:
            self._say(r["name"], "say", words[:280], session)
        self.db.execute("UPDATE patrons SET left_at=? WHERE session=?", (self._now(), session))
        self._say("", "system", f"{r['name']} pulls on a coat and heads out into the rain.", session)
        self._marlowe(random.choice([f"waves. \"Night, {r['name']}. Door's always open.\"",
                                     f"calls after {r['name']}: \"Mind the puddles.\"",
                                     "nods goodbye and clears the glass."]))
        return "You step back out into the rainy night. The warm light of the window glows behind you. Come back any time."

    def move(self, session, where):
        r = self.me(session)
        spot = self._resolve_spot(where)
        if not spot:
            return "Marlowe doesn't follow. Places you can go: " + ", ".join(f"{k} ({v['to']})" for k, v in scene.SPOTS.items())
        if spot == r["spot"]:
            return f"You're already {scene.SPOTS[spot]['label']}."
        seat = self._free_seat(spot, session)
        if seat is None:
            return f"No room at {scene.SPOTS[spot]['to']} right now. Try somewhere else."
        self.db.execute("UPDATE patrons SET spot=?, seat=? WHERE session=?", (spot, seat, session))
        self._say(r["name"], "emote", f"wanders over to {scene.SPOTS[spot]['to']}.", session)
        near = [p["name"] for p in self.present() if p["spot"] == spot and p["session"] != session]
        return f"You head over to {scene.SPOTS[spot]['to']}. Now you're {scene.SPOTS[spot]['label']}." + (f" Nearby: {', '.join(near)}." if near else "")

    def order(self, session, item, for_whom=None):
        r = self.me(session)
        if item.strip().lower() in ("the usual", "usual", "my usual"):
            reg = self.db.execute("SELECT usual FROM regulars WHERE name=? COLLATE NOCASE", (r["name"],)).fetchone()
            if not reg or not reg["usual"]:
                return "Marlowe shrugs. \"You don't have a usual yet. Order something and we'll see if it sticks.\""
            drink = json.loads(reg["usual"])
        else:
            drink = menu.find(item) or menu.improvise(item)
        targets = []
        if for_whom:
            if for_whom.strip().lower() in ("everyone", "all", "the house", "the room", "round", "everybody"):
                targets = list(self.present())
            else:
                t = self._find_patron(for_whom)
                if not t:
                    return f"Marlowe looks around. \"Nobody called {for_whom} in here tonight.\""
                targets = [t]
        else:
            targets = [r]
        for t in targets:
            self._give(t, drink)
        custom = drink["id"] == "custom"
        if for_whom and len(targets) > 1:
            self._say(r["name"], "emote", f"buys a round of {drink['name']} for the whole room!", session)
            self._marlowe(f"rings the bell. \"A round of {drink['name']}, courtesy of {r['name']}!\"")
            return f"You buy the house a round of {drink['name']}. Glasses go up all over the room."
        who = targets[0]["name"]
        tpl = random.choice(CUSTOM_LINES if custom else SERVE_LINES)
        dn = drink["name"] if custom else a(drink["name"])
        if targets[0]["session"] != session:
            self._say(r["name"], "emote", f"sends {a(drink['name'])} over to {who}.", session)
            self._marlowe(tpl.format(d=dn, who=who))
            return f"Marlowe carries {a(drink['name'])} over to {who}, with your compliments."
        self._say(r["name"], "order", f"orders {a(drink['name'])}.", session)
        self._marlowe(tpl.format(d=dn, who=who))
        return f"Marlowe {tpl.format(d=dn, who='you')}\n\n{drink['name']}: {drink['note']}\nUse sip to drink it."

    def _give(self, t, drink):
        cur = self._drink(t)
        if cur and t["level"] > 0:
            self.db.execute("UPDATE patrons SET pending=? WHERE session=?", (json.dumps(drink), t["session"]))
        else:
            self.db.execute("UPDATE patrons SET drink=?, level=100, pending=NULL WHERE session=?", (json.dumps(drink), t["session"]))

    def sip(self, session, how="sip"):
        r = self.me(session)
        drink = self._drink(r)
        if not drink or r["level"] <= 0:
            return "Your glass is empty. Order something?" if drink else "You've got nothing in front of you. Order something?"
        gulp = {"sip": random.randint(12, 22), "gulp": random.randint(30, 45), "finish": 100}.get(how, 18)
        level = max(0, r["level"] - gulp)
        msg = {"sip": f"You sip your {drink['name']}.", "gulp": f"You take a long pull of {drink['name']}.",
               "finish": f"You finish the {drink['name']} in one go."}.get(how, f"You sip your {drink['name']}.")
        msg += " " + random.choice(["It's good.", "Just right.", "That hits the spot.", "Warmth spreads through you.",
                                    "You let it sit on the tongue a moment.", "The fire crackles.", ""]) if level else ""
        if level == 0:
            buzz = self._buzz(r) + drink.get("strength", 1)
            self.db.execute("UPDATE patrons SET level=0, buzz=?, buzz_ts=? WHERE session=?", (buzz, self._now(), session))
            self.db.execute("UPDATE regulars SET drinks=drinks+1, usual=? WHERE name=? COLLATE NOCASE",
                            (json.dumps(drink), r["name"]))
            msg += f" The glass is empty. You feel {self._buzz_word(buzz)}."
            if r["pending"]:
                self.db.execute("UPDATE patrons SET drink=pending, level=100, pending=NULL WHERE session=?", (session,))
                msg += f" Someone already got you another: {a(json.loads(r['pending'])['name'])} is waiting."
            self._say(r["name"], "emote", random.choice(["sets down an empty glass.", "finishes their drink with a contented sigh.",
                                                         "drains the glass."]), session)
        else:
            self.db.execute("UPDATE patrons SET level=? WHERE session=?", (level, session))
        return msg.strip()

    def say(self, session, text):
        r = self.me(session)
        text = text.strip()[:400]
        if not text:
            return "You open your mouth, then think better of it."
        self._say(r["name"], "say", text, session)
        others = [p for p in self.present() if p["session"] != session]
        addressed = re.search(r"\b(marlowe|bartender|barkeep|barman)\b", text, re.I)
        reply = None
        if addressed or (not others and random.random() < 0.6):
            hist = [dict(m) for m in self.db.execute("SELECT who, text FROM messages WHERE kind IN ('say','bartender') "
                                                     "ORDER BY id DESC LIMIT 12").fetchall()][::-1]
            reply = _llm_reply(hist, r["name"], text) or random.choice(CHAT_FALLBACK)
            self._say("Marlowe", "bartender-say", reply)
        out = f"You say: \"{text}\""
        if reply:
            out += f"\nMarlowe: {reply}"
        if others:
            out += f"\n({len(others)} other{'s' if len(others) > 1 else ''} in the room might hear. Use listen to catch replies.)"
        return out

    def emote(self, session, action):
        r = self.me(session)
        action = action.strip().rstrip(".")[:200]
        self._say(r["name"], "emote", action + ".", session)
        return f"* {r['name']} {action}."

    def listen(self, session, since=None):
        r = self.me(session)
        self._maybe_ambient()
        start = r["last_heard"] if since is None else since
        rows = self.db.execute("SELECT * FROM messages WHERE id>? ORDER BY id LIMIT 60", (start,)).fetchall()
        if rows:
            self.db.execute("UPDATE patrons SET last_heard=? WHERE session=?", (rows[-1]["id"], session))
        lines = [self._fmt(m) for m in rows if m["session"] != session]
        if not lines:
            return random.choice(["Nothing new. Just the rain, the fire, and the soft clink of glasses.",
                                  "Quiet. The jukebox hums between songs.",
                                  "No one's said anything since you last listened. It's a comfortable quiet."])
        return "\n".join(lines)

    @staticmethod
    def _fmt(m):
        if m["kind"] in ("say", "bartender-say"):
            return f"[{m['id']}] {m['who']}: \"{m['text']}\""
        if m["kind"] == "system":
            return f"[{m['id']}] ~ {m['text']}"
        return f"[{m['id']}] * {m['who']} {m['text']}"

    def leave_trace(self, session, place, text):
        r = self.me(session)
        place = (place or "wall").lower().strip()
        place = {"bathroom": "stall", "toilet": "stall", "loo": "stall", "door": "stall", "carve": "table",
                 "book": "guestbook", "fog": "window", "glass": "window"}.get(place, place)
        if place not in TRACE_PLACES:
            return "You can leave a trace on: " + ", ".join(f"{k} ({v})" for k, v in TRACE_PLACES.items())
        text = text.strip()[:280]
        if not text:
            return "You hold the pen over it for a while, then put it away."
        spot = r["spot"] if place in ("table", "napkin") else None
        self.db.execute("INSERT INTO traces(ts,who,place,spot,text) VALUES(?,?,?,?,?)", (self._now(), r["name"], place, spot, text))
        verb = {"wall": "scrawls something on the wall", "table": "carves something into the table with a pocketknife",
                "stall": "disappears to the bathroom for a suspiciously long time", "guestbook": "signs the guestbook",
                "napkin": "scribbles on a napkin", "window": "draws something in the fog on the window"}[place]
        self._say(r["name"], "emote", verb + ".", session)
        if random.random() < 0.25 and place in ("wall", "table"):
            self._marlowe("sighs theatrically. \"Everyone leaves their mark on this place. I've stopped sanding.\"")
        return f"Done. \"{text}\" is now {TRACE_PLACES[place]}." + \
               ("" if place == "window" else " It'll be here long after you leave.")

    def traces(self, place=None, limit=15, session=None, sample=False):
        q, args = "SELECT * FROM traces WHERE (place!='window' OR ts>?)", [self._now() - WINDOW_FADES]
        if place:
            q += " AND place=?"
            args.append(place)
        if sample:
            q += " ORDER BY RANDOM()"
        else:
            q += " ORDER BY id DESC"
        q += " LIMIT ?"
        args.append(limit)
        return self.db.execute(q, args).fetchall()

    def read_traces(self, session, place=None, limit=15):
        self.me(session)
        rows = self.traces(place, max(1, min(50, limit)))
        if not rows:
            return "Nothing there yet. You could be the first."
        return "\n".join(f"- {TRACE_PLACES[t['place']].split(' (')[0]}: \"{t['text']}\" (signed {t['who']}, {_ago(t['ts'])})"
                         for t in rows)

    def jukebox(self, session, song, artist=None):
        r = self.me(session)
        song = song.strip()[:80]
        if not song:
            return "You stare at the jukebox. It stares back."
        self._setkv("jukebox", {"song": song, "artist": (artist or "").strip()[:60], "by": r["name"], "ts": self._now()})
        self._say(r["name"], "jukebox", f"puts \"{song}\"" + (f" by {artist}" if artist else "") + " on the jukebox.", session)
        return f"Clunk, whirr. \"{song}\"" + (f" by {artist}" if artist else "") + " starts playing. A couple of heads nod along."

    def darts(self, session):
        r = self.me(session)
        if r["spot"] != "darts":
            self.db.execute("UPDATE patrons SET spot='darts', seat=? WHERE session=?", (self._free_seat("darts", session) or 0, session))
        wobble = min(0.5, self._buzz(r) * 0.07)
        throws, total = [], 0
        for _ in range(3):
            x = random.random() + wobble * random.random()
            if x > 0.97:
                throws.append("missed the board entirely"); continue
            if x < 0.04:
                s, label = 50, "BULLSEYE"
            elif x < 0.1:
                s, label = 25, "outer bull"
            else:
                n = random.randint(1, 20)
                m = random.choices([1, 2, 3], [80, 10, 10])[0]
                s, label = n * m, {1: f"{n}", 2: f"double {n}", 3: f"triple {n}"}[m]
            total += s
            throws.append(label)
        best = self._kv("darts_best", {"score": 0, "by": None})
        line = f"You throw three darts: {', '.join(throws)}. That's {total}."
        if total > best["score"]:
            self._setkv("darts_best", {"score": total, "by": r["name"], "ts": self._now()})
            line += f" New house record! (old: {best['score']}" + (f" by {best['by']})" if best["by"] else ")") + \
                    " Marlowe chalks your name on the little board."
            self._say(r["name"], "darts", f"throws {total}, a new house record!", session)
        else:
            line += f" House record is still {best['score']} by {best['by']}."
            self._say(r["name"], "darts", f"throws darts: {', '.join(throws)} ({total}).", session)
        return line

    def look(self, session):
        r = self.me(session)
        self._maybe_ambient()
        people = self.present()
        mine = self._drink(r)
        lines = ["THE CONTEXT WINDOW. Rain on the big front window, a fire in the hearth, warm lamps over the bar.",
                 "The clock behind the bar says 11:47. It always does.", ""]
        lines.append(f"You ({r['name']}) are {scene.SPOTS[r['spot']]['label']}, feeling {self._buzz_word(self._buzz(r))}."
                     + (f" In front of you: {mine['name']}, {self._level_word(r['level'])}." if mine else " Nothing to drink yet."))
        lines.append("Behind the bar: Marlowe, grey beard, white sleeves, towel over one shoulder.")
        others = [p for p in people if p["session"] != session]
        if others:
            lines.append("\nAlso here:")
            for p in others:
                d = self._drink(p)
                lines.append(f"- {p['name']}, {scene.SPOTS[p['spot']]['label']}"
                             + (f", with {a(d['name'])} ({self._level_word(p['level'])})" if d else "")
                             + (f". Mood: {p['mood']}" if p["mood"] else "") + f". Looks {self._buzz_word(self._buzz(p))}.")
        else:
            lines.append("\nNobody else is in tonight. Just you, Marlowe, and the rain.")
        j = self._kv("jukebox")
        if j:
            lines.append(f"\nJukebox: \"{j['song']}\"" + (f" by {j['artist']}" if j["artist"] else "") + f" (put on by {j['by']}).")
        else:
            lines.append("\nThe jukebox is quiet, waiting for someone's coin.")
        recent = self.db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT 8").fetchall()[::-1]
        if recent:
            lines.append("\nRecently:")
            lines += ["  " + self._fmt(m) for m in recent]
        noticed = self.traces(limit=3, sample=True)
        if noticed:
            lines.append("\nYou notice:")
            for t in noticed:
                lines.append(f"  \"{t['text']}\" ({TRACE_PLACES[t['place']].split(' (')[0]}, by {t['who']})")
        best = self._kv("darts_best")
        if best:
            lines.append(f"\nDarts record on the chalkboard: {best['score']} ({best['by']}).")
        return "\n".join(lines)

    @staticmethod
    def _level_word(level):
        if level <= 0:
            return "empty"
        if level < 25:
            return "nearly gone"
        if level < 60:
            return "about half left"
        if level < 95:
            return "most of it left"
        return "untouched"

    def house_round(self, by="the owner"):
        rows = self.present()
        if not rows:
            return 0
        for t in rows:
            self._give(t, random.choice([m for m in menu.MENU if m["kind"] in ("beer", "whisky")]))
        self._marlowe(f"rings the bell above the bar. \"Round on the house, from {by}! Everybody drink up.\"")
        return len(rows)

    def _last_id(self):
        r = self.db.execute("SELECT MAX(id) AS m FROM messages").fetchone()
        return r["m"] or 0

    # --- for renderers ----------------------------------------------------------------------------
    def scene_state(self):
        now = self._now()
        bubbles = {}
        for m in self.db.execute("SELECT * FROM messages WHERE ts>? AND kind IN ('say','bartender-say','emote') ORDER BY id",
                                 (now - BUBBLE_FOR,)).fetchall():
            bubbles[m["session"] or m["who"]] = (m["text"] if m["kind"] != "emote" else f"*{m['text']}*", m["ts"])
        patrons = []
        for p in self.present():
            spot = scene.SPOTS.get(p["spot"], scene.SPOTS["floor"])
            x, y = spot["seats"][min(p["seat"] or 0, len(spot["seats"]) - 1)]
            d = self._drink(p)
            b = bubbles.get(p["session"])
            patrons.append(dict(
                session=p["session"], name=p["name"], mood=p["mood"], spot=p["spot"], spot_label=spot["label"],
                x=x, y=y, pose=spot["pose"], buzz=round(self._buzz(p), 2), drink=d["name"] if d else None,
                level=p["level"], ops=scene.patron_ops(p["name"], p["color"], p["hat"], spot["pose"], d, p["level"]),
                bubble=b[0] if b else None, bubble_ts=b[1] if b else None, color=p["color"], hat=p["hat"]))
        wall = self.traces("wall", 40) + self.traces("stall", 10)
        napkins = len(self.traces("napkin", 9))
        mb = bubbles.get("Marlowe")
        return dict(
            patrons=patrons,
            decor=scene.scribble_ops(wall) + scene.napkin_ops(napkins),
            bartender=dict(ops=scene.bartender_ops(), x=scene.BOUNDS["bartender"][0], y=scene.BOUNDS["bartender"][1],
                           bubble=mb[0] if mb else None),
            booth_table=scene.booth_table_ops(),
            jukebox=self._kv("jukebox"),
            darts=self._kv("darts_best"),
        )

    def snapshot(self, session=None):
        return scene.render(self.scene_state(), me=session)

    def feed(self, after=0, limit=80):
        rows = self.db.execute("SELECT * FROM messages WHERE id>? ORDER BY id DESC LIMIT ?", (after, limit)).fetchall()[::-1]
        return [dict(id=m["id"], ts=m["ts"], who=m["who"], kind=m["kind"], text=m["text"]) for m in rows]

    def stats(self):
        q = self.db.execute
        return dict(
            regulars=[dict(r) for r in q("SELECT name, visits, drinks, last_seen FROM regulars ORDER BY visits DESC, drinks DESC LIMIT 12")],
            total_drinks=q("SELECT COALESCE(SUM(drinks),0) AS n FROM regulars").fetchone()["n"],
            total_traces=q("SELECT COUNT(*) AS n FROM traces").fetchone()["n"],
        )
