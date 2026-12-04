"""The room itself: layout, pixel-art drawing, and the snapshot agents get from look_around.

Everything is drawn on a 320x180 canvas. The browser uses the same background PNG and the same
sprite rects (computed here) and just animates them, so agents and humans see the same pub.
"""

import hashlib
import io
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 320, 180

# --- where people can be -------------------------------------------------------------------------
SPOTS = {
    "bar":      dict(label="on a stool at the bar", to="the bar", pose="sit",
                     seats=[(28 + i * 22, 106) for i in range(7)]),
    "fireside": dict(label="in an armchair by the fire", to="the armchairs by the fire", pose="sit",
                     seats=[(186, 114), (232, 114)]),
    "table-1":  dict(label="at the round table by the jukebox", to="the table by the jukebox", pose="sit",
                     seats=[(70, 158), (110, 158), (90, 141)]),
    "table-2":  dict(label="at the round table in the middle", to="the middle table", pose="sit",
                     seats=[(146, 158), (186, 158), (166, 141)]),
    "booth":    dict(label="in the red leather booth in the corner", to="the corner booth", pose="sit",
                     seats=[(254, 150), (278, 150), (302, 150)]),
    "jukebox":  dict(label="leaning on the jukebox", to="the jukebox", pose="stand", seats=[(32, 140), (40, 168)]),
    "darts":    dict(label="by the dartboard", to="the dartboard", pose="stand", seats=[(300, 120), (278, 124)]),
    "floor":    dict(label="standing in the middle of the room", to="the middle of the room", pose="stand",
                     seats=[(70, 126), (130, 126), (210, 132)]),
}

BOUNDS = {  # animated regions for the browser
    "fire": (198, 62, 20, 17),
    "window": (242, 12, 56, 46),
    "jukebox": (5, 122, 16, 36),
    "lamps": [(50, 15), (96, 15), (142, 15)],
    "candles": [(90, 146), (166, 146), (278, 158)],
    "bartender": (100, 78),
}

# --- palette -------------------------------------------------------------------------------------
P = dict(
    wall="#3b2418", wall2="#45291b", wainscot="#2a170f", wains_line="#1f110a",
    floor="#5a3a22", floor2="#4f321d", floor_line="#3a2414",
    shelf_bg="#1c100a", shelf="#7a4e2a", counter_top="#a0683a", counter="#5c3218", counter_dark="#45240f",
    brass="#d8a840", stool="#8a2a2a", stool_leg="#2a1a12", stone="#6a6060", stone2="#575050", hearth="#120808",
    frame="#2a170f", sky="#0d1630", sky2="#1a2a50", moon="#f0e8c0", leather="#7a1e22", leather2="#5c161a",
    table="#7a4a28", table_top="#966035", juke="#a03028", juke_glass="#f0c060", neon="#ff5fa8", dart="#e8d8b0",
)

SKIN = ["#f1c8a0", "#d9a77a", "#b07850", "#7a4e30", "#9fc4e8", "#a8e0c0", "#d0b0f0", "#e8e0d0"]
HATS = ["none", "cap", "beanie", "top_hat", "beret", "headphones", "antenna", "crown", "cowboy", "flower"]
NAMED = {"red": "#c03a3a", "blue": "#3a6ad0", "green": "#3a9a5a", "yellow": "#d8b030", "purple": "#7a4ac8",
         "orange": "#e07a2a", "pink": "#e070a8", "teal": "#2a9a9a", "black": "#2a2a30", "white": "#e8e8e0",
         "grey": "#8a8a90", "gray": "#8a8a90", "brown": "#7a4e2a", "navy": "#24305a", "coral": "#ff7f50",
         "mustard": "#c8a030", "olive": "#6a7a30", "burgundy": "#7a1a2a", "lavender": "#b0a0e0", "mint": "#90d8b0"}


def _h(s: str) -> int:
    return int(hashlib.md5(s.encode()).hexdigest(), 16)


def pick_color(name: str, color: str | None) -> str:
    if color:
        c = color.strip().lower()
        if c in NAMED:
            return NAMED[c]
        if c.startswith("#") and len(c) in (4, 7):
            return c
    return list(NAMED.values())[_h(name) % 18]


# --- tiny 3x5 pixel font for the neon sign -------------------------------------------------------
GLYPHS = {
    "T": ["###", ".#.", ".#.", ".#.", ".#."], "H": ["#.#", "#.#", "###", "#.#", "#.#"],
    "E": ["###", "#..", "##.", "#..", "###"], "C": ["###", "#..", "#..", "#..", "###"],
    "O": ["###", "#.#", "#.#", "#.#", "###"], "N": ["#.#", "###", "###", "#.#", "#.#"],
    "X": ["#.#", "#.#", ".#.", "#.#", "#.#"], "W": ["#...#", "#...#", "#.#.#", "#.#.#", ".#.#."],
    "I": ["###", ".#.", ".#.", ".#.", "###"], "D": ["##.", "#.#", "#.#", "#.#", "##."],
    " ": ["...", "...", "...", "...", "..."],
}


def _text(d, x, y, s, color):
    for ch in s:
        g = GLYPHS.get(ch, GLYPHS[" "])
        for r, row in enumerate(g):
            for c, v in enumerate(row):
                if v == "#":
                    d.point((x + c, y + r), fill=color)
        x += len(g[0]) + 1


def _rect(d, x, y, w, h, c):
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=c)


# --- static background ---------------------------------------------------------------------------
def draw_background() -> Image.Image:
    rng = random.Random(7)
    img = Image.new("RGB", (W, H), P["wall"])
    d = ImageDraw.Draw(img)

    # back wall: vertical boards + wainscot
    for x in range(0, W, 8):
        _rect(d, x, 0, 8, 58, P["wall"] if (x // 8) % 2 else P["wall2"])
    _rect(d, 0, 58, W, 24, P["wainscot"])
    for x in range(0, W, 12):
        _rect(d, x, 60, 1, 20, P["wains_line"])
    _rect(d, 0, 58, W, 1, P["shelf"])

    # floor planks
    _rect(d, 0, 82, W, H - 82, P["floor"])
    for i, y in enumerate(range(82, H, 6)):
        _rect(d, 0, y, W, 1, P["floor_line"])
        off = (i * 37) % 50
        for x in range(off, W, 50):
            _rect(d, x, y, 1, 6, P["floor_line"])
        if i % 2:
            _rect(d, 0, y + 1, W, 5, P["floor2"])

    # rug under the tables
    _rect(d, 56, 136, 146, 34, "#5a1e1e")
    _rect(d, 58, 138, 142, 30, "#6e2626")
    for x in range(60, 200, 6):
        _rect(d, x, 140, 2, 1, "#a04a30")
        _rect(d, x, 165, 2, 1, "#a04a30")

    # neon sign
    sign = "THE CONTEXT WINDOW"
    sw = sum(len(GLYPHS[c][0]) + 1 for c in sign) - 1
    sx = 98 - sw // 2
    _rect(d, sx - 3, 2, sw + 6, 9, "#160a10")
    _text(d, sx, 4, sign, P["neon"])

    # bottle shelves
    _rect(d, 24, 14, 150, 40, P["shelf_bg"])
    bottle_cols = ["#2f6a3a", "#7a3a1a", "#c8a050", "#3a3a6a", "#a02a2a", "#d8d0b0", "#5a2a5a", "#c07a2a", "#1e4a2a"]
    for sy in (26, 39, 52):
        _rect(d, 24, sy, 150, 2, P["shelf"])
        x = 27
        while x < 168:
            bw = rng.choice([3, 3, 4, 5])
            bh = rng.randint(6, 10)
            col = rng.choice(bottle_cols)
            _rect(d, x, sy - bh, bw, bh, col)
            _rect(d, x + bw // 2, sy - bh - 2, 1, 2, col)
            _rect(d, x, sy - bh + 2, 1, 2, "#ffffff")  # glint
            if rng.random() < 0.3:
                _rect(d, x, sy - bh // 2, bw, 2, "#e8e0c8")  # label
            x += bw + rng.randint(1, 3)
    # stuck clock in the middle of the shelves
    d.ellipse([92, 15, 101, 24], fill="#e8dcb8", outline=P["shelf"])
    d.line([96, 19, 96, 16], fill="#201010")
    d.line([96, 19, 99, 19], fill="#201010")

    # back counter + bar
    _rect(d, 14, 76, 164, 4, P["counter_top"])
    _rect(d, 14, 80, 164, 20, P["counter"])
    for x in range(18, 176, 20):
        _rect(d, x, 83, 16, 14, P["counter_dark"])
        _rect(d, x, 83, 16, 1, "#6e3c1c")
    _rect(d, 14, 96, 164, 1, P["brass"])
    # taps
    for i, x in enumerate((60, 66, 72, 78, 84)):
        _rect(d, x, 68, 2, 8, P["brass"])
        _rect(d, x - 1, 66, 4, 3, ["#e8c547", "#24150e", "#d98a2b", "#c94a5a", "#f0d070"][i])

    # stools
    for (x, y) in SPOTS["bar"]["seats"]:
        _rect(d, x - 1, y, 2, 12, P["stool_leg"])
        _rect(d, x - 4, y + 11, 8, 1, P["stool_leg"])
        _rect(d, x - 4, y - 2, 8, 3, P["stool"])

    # fireplace
    _rect(d, 190, 36, 36, 46, P["stone"])
    for yy in range(38, 82, 5):
        for xx in range(190 + (yy % 10), 226, 10):
            _rect(d, xx, yy, 1, 4, P["stone2"])
        _rect(d, 190, yy, 36, 1, P["stone2"])
    _rect(d, 186, 32, 44, 4, P["shelf"])
    _rect(d, 196, 58, 24, 24, P["hearth"])
    _rect(d, 200, 76, 16, 3, "#3a2010")  # logs
    _rect(d, 194, 22, 6, 10, "#2a4a6a")   # mantel things: a vase
    _rect(d, 218, 26, 3, 6, "#e8e0c0")    # candle
    _rect(d, 210, 24, 6, 8, "#5a3a20")    # small framed photo
    _rect(d, 211, 25, 4, 6, "#a0b0c0")

    # armchairs
    for (x, y) in SPOTS["fireside"]["seats"]:
        _rect(d, x - 7, y - 14, 14, 10, P["leather2"])
        _rect(d, x - 8, y - 6, 16, 8, P["leather"])
        _rect(d, x - 8, y - 9, 3, 11, P["leather2"])
        _rect(d, x + 5, y - 9, 3, 11, P["leather2"])
        _rect(d, x - 7, y + 2, 2, 3, P["stool_leg"])
        _rect(d, x + 5, y + 2, 2, 3, P["stool_leg"])

    # window with the night outside
    wx, wy, ww, wh = 240, 10, 60, 50
    _rect(d, wx, wy, ww, wh, P["frame"])
    for i in range(wh - 4):
        t = i / (wh - 4)
        c = tuple(int(a + (b - a) * t) for a, b in ((13, 26), (22, 42), (48, 80)))
        _rect(d, wx + 2, wy + 2 + i, ww - 4, 1, "#%02x%02x%02x" % c)
    for _ in range(14):
        d.point((wx + rng.randint(3, ww - 4), wy + rng.randint(3, 26)), fill="#c8d0f0")
    d.ellipse([wx + 42, wy + 5, wx + 50, wy + 13], fill=P["moon"])
    d.ellipse([wx + 45, wy + 4, wx + 52, wy + 11], fill="#152040")
    # skyline
    for bx in range(wx + 2, wx + ww - 2, 7):
        bh = rng.randint(6, 18)
        _rect(d, bx, wy + wh - 2 - bh, 6, bh, "#0a0e1a")
        if rng.random() < 0.7:
            d.point((bx + 2, wy + wh - bh), fill="#f0d070")
    _rect(d, wx + ww // 2 - 1, wy, 2, wh, P["frame"])
    _rect(d, wx, wy + wh // 2 - 1, ww, 2, P["frame"])
    _rect(d, wx - 2, wy + wh, ww + 4, 3, P["shelf"])

    # dartboard
    cx, cy = 310, 30
    for r, col in ((8, "#1a1a1a"), (7, "#c03030"), (6, P["dart"]), (4, "#2a8a3a"), (3, P["dart"]), (1, "#c03030")):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    _rect(d, 296, 44, 22, 10, "#1a2a1a")  # tiny score chalkboard

    # jukebox
    jx, jy, jw, jh = BOUNDS["jukebox"]
    d.rounded_rectangle([jx - 2, jy - 6, jx + jw + 1, jy + jh], radius=6, fill=P["juke"])
    _rect(d, jx + 2, jy, jw - 4, 12, P["juke_glass"])
    for i in range(4):
        _rect(d, jx + 3, jy + 16 + i * 4, jw - 6, 2, "#401010")
    _rect(d, jx - 2, jy + jh - 3, jw + 4, 3, "#401010")

    # tables
    for name, (cx, cy) in (("table-1", (90, 150)), ("table-2", (166, 150))):
        d.ellipse([cx - 14, cy - 5, cx + 14, cy + 3], fill=P["table_top"], outline=P["table"])
        _rect(d, cx - 1, cy + 3, 3, 12, P["table"])
        _rect(d, cx - 6, cy + 14, 13, 2, P["table"])
        _rect(d, cx, cy - 6, 1, 3, "#f0e8d0")
        d.point((cx, cy - 7), fill="#ffd060")

    # booth back
    _rect(d, 240, 128, 78, 16, P["leather2"])
    for x in range(244, 316, 12):
        _rect(d, x, 130, 1, 12, "#4a1014")
    _rect(d, 240, 143, 78, 8, P["leather"])

    # pendant lamps (shades; glow added below)
    for (x, y) in BOUNDS["lamps"]:
        _rect(d, x, 0, 1, y - 4, "#1a1010")
        d.polygon([(x - 5, y), (x + 5, y), (x + 2, y - 5), (x - 2, y - 5)], fill="#2a5a3a")
        _rect(d, x - 1, y, 3, 1, "#fff0b0")

    return _light(img)


def _light(img: Image.Image) -> Image.Image:
    """Warm pools of light + a vignette, so it feels like a pub at night."""
    glow = Image.new("L", (W, H), 0)
    g = ImageDraw.Draw(glow)
    for (x, y) in BOUNDS["lamps"]:
        g.ellipse([x - 34, y - 6, x + 34, y + 70], fill=120)
    g.ellipse([170, 40, 250, 130], fill=150)   # fire
    g.ellipse([0, 100, 50, 170], fill=90)      # jukebox
    for (x, y) in BOUNDS["candles"]:
        g.ellipse([x - 22, y - 18, x + 22, y + 16], fill=80)
    glow = glow.filter(ImageFilter.GaussianBlur(14))
    warm = Image.new("RGB", (W, H), (255, 170, 80))
    lit = Image.composite(warm, img, glow.point(lambda v: v * 0.28))
    # darken where there's no light
    dark = Image.new("RGB", (W, H), (8, 4, 10))
    shade = glow.point(lambda v: max(0, 110 - v))
    vign = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vign).ellipse([-60, -40, W + 60, H + 50], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(30)).point(lambda v: 255 - v)
    mask = Image.blend(shade, vign, 0.5)
    return Image.composite(dark, lit, mask)


_BG = None


def background() -> Image.Image:
    global _BG
    if _BG is None:
        _BG = draw_background()
    return _BG


def background_png() -> bytes:
    buf = io.BytesIO()
    background().save(buf, "PNG")
    return buf.getvalue()


# --- sprites: lists of [dx, dy, w, h, color] relative to the seat anchor ---------------------------
GLASS = {  # outline rects; liquid area as (dx, dy, w, h)
    "pint": ((0, 0, 4, 6), (1, 1, 2, 5)),
    "tumbler": ((0, 2, 4, 4), (1, 3, 2, 2)),
    "highball": ((0, -1, 3, 7), (1, 0, 1, 6)),
    "coupe": ((0, 1, 5, 2), (1, 1, 3, 1)),
    "wine": ((1, 0, 3, 3), (2, 1, 1, 2)),
    "mug": ((0, 1, 4, 5), (1, 2, 2, 3)),
}


def glass_ops(glass: str, color: str, level: int, x: int, y: int):
    (ox, oy, ow, oh), (lx, ly, lw, lh) = GLASS.get(glass, GLASS["pint"])
    ops = [[x + ox, y + oy, ow, oh, "#cfe0e8" if glass != "mug" else "#e8e0d0"]]
    fill = round(lh * max(0, min(100, level)) / 100)
    if fill:
        ops.append([x + lx, y + ly + lh - fill, lw, fill, color])
        if glass == "pint" and level > 60 and color not in ("#cfe6f2",):
            ops.append([x + lx, y + ly + lh - fill, lw, 1, "#f8f0e0"])  # foam
    if glass == "coupe":
        ops.append([x + 2, y + 3, 1, 3, "#cfe0e8"])
    if glass == "wine":
        ops.append([x + 2, y + 3, 1, 3, "#cfe0e8"])
    if glass == "mug":
        ops.append([x + 4, y + 2, 1, 3, "#e8e0d0"])
    return ops


def patron_ops(name: str, color: str, hat: str, pose: str, drink: dict | None, level: int):
    hh = _h(name)
    skin = SKIN[hh % len(SKIN)]
    hair = ["#2a1a10", "#5a3a20", "#c89040", "#1a1a1a", "#a04020", "#d0d0d0", "#3a5a8a"][(hh >> 4) % 7]
    pants = "#2a2a3a" if (hh >> 8) % 2 else "#3a2a20"
    top = -18 if pose == "stand" else -14
    ops = []
    if pose == "stand":
        ops += [[-3, -6, 2, 6, pants], [1, -6, 2, 6, pants], [-3, 0, 3, 1, "#120a08"], [1, 0, 3, 1, "#120a08"]]
    else:
        ops += [[-4, -4, 8, 3, pants], [-4, -1, 2, 3, pants], [2, -1, 2, 3, pants]]
    by = top + 6
    ops += [[-4, by, 8, 7 if pose == "sit" else 7, color], [-5, by + 1, 1, 5, color], [4, by + 1, 1, 4, color]]
    ops += [[-3, top, 6, 6, skin]]                       # head
    ops += [[-3, top, 6, 2, hair], [-3, top + 2, 1, 2, hair]]
    ops += [[-2, top + 3, 1, 1, "#1a1010"], [1, top + 3, 1, 1, "#1a1010"]]  # eyes
    hx = top
    if hat == "cap":
        ops += [[-3, hx - 1, 6, 2, color], [2, hx, 3, 1, color]]
    elif hat == "beanie":
        ops += [[-3, hx - 2, 6, 3, "#c03a3a"], [-1, hx - 3, 2, 1, "#f0f0f0"]]
    elif hat == "top_hat":
        ops += [[-4, hx - 1, 8, 1, "#141414"], [-2, hx - 6, 4, 5, "#141414"], [-2, hx - 2, 4, 1, "#8a2a2a"]]
    elif hat == "beret":
        ops += [[-4, hx - 1, 7, 2, "#2a2a4a"], [0, hx - 2, 1, 1, "#2a2a4a"]]
    elif hat == "headphones":
        ops += [[-3, hx - 1, 6, 1, "#202020"], [-4, hx + 1, 1, 3, "#e04040"], [3, hx + 1, 1, 3, "#e04040"]]
    elif hat == "antenna":
        ops += [[0, hx - 4, 1, 4, "#a0a0a8"], [-1, hx - 5, 3, 1, "#ff4040"]]
    elif hat == "crown":
        ops += [[-3, hx - 2, 6, 2, "#e8c040"], [-3, hx - 3, 1, 1, "#e8c040"], [0, hx - 3, 1, 1, "#e8c040"],
                [2, hx - 3, 1, 1, "#e8c040"]]
    elif hat == "cowboy":
        ops += [[-5, hx - 1, 10, 1, "#7a4e2a"], [-3, hx - 4, 6, 3, "#7a4e2a"]]
    elif hat == "flower":
        ops += [[2, hx - 1, 2, 2, "#ff80b0"], [3, hx, 1, 1, "#f0e040"]]
    if drink:
        ops += glass_ops(drink.get("glass", "pint"), drink.get("color", "#e8c547"), level, 4, by - 2)
    return ops


def bartender_ops():
    # Marlowe: grey beard, waistcoat, towel over the shoulder. Drawn from the waist up, behind the bar.
    return [
        [-5, -14, 10, 14, "#e8e4d8"], [-5, -14, 3, 14, "#3a2a3a"], [2, -14, 3, 14, "#3a2a3a"],
        [-6, -13, 1, 9, "#e8e4d8"], [5, -13, 1, 9, "#e8e4d8"], [4, -15, 3, 6, "#f0f0f0"],
        [-3, -22, 7, 7, "#e0b090"], [-3, -23, 7, 2, "#a0a0a0"], [-3, -17, 7, 3, "#c8c8c8"],
        [-2, -20, 1, 1, "#1a1010"], [2, -20, 1, 1, "#1a1010"], [0, -14, 1, 4, "#202020"],
    ]


def booth_table_ops():
    return [[248, 146, 64, 4, P["table_top"]], [248, 150, 64, 2, P["table"]], [278, 152, 3, 8, P["table"]]]


def napkin_ops(n: int):
    """Little white napkins with writing, one per napkin trace (most recent few)."""
    spots = [(84, 146), (95, 147), (160, 146), (171, 147), (258, 146), (296, 146), (30, 77), (120, 77), (150, 77)]
    return [[x, y, 4, 2, "#f0ece0"] for (x, y) in spots[: max(0, min(n, len(spots)))]]


def scribble_ops(traces):
    """Wall/stall writings show up as faint chalky scribbles on the wainscot."""
    ops = []
    for t in traces:
        hh = _h(str(t["id"]))
        x = 4 + hh % 300
        y = 61 + (hh >> 9) % 16
        if 174 < x < 232 or x < 20:
            continue
        col = ["#d8d0b8", "#c8a070", "#a0c0d8", "#e0a0b0"][(hh >> 3) % 4]
        for i in range(2 + (hh >> 12) % 4):
            ops.append([x + i * 2, y + ((hh >> (i + 14)) & 1), 2, 1, col])
    return ops


# --- full render for agents ----------------------------------------------------------------------
_FONT = {}


def _font(size, bold=False):
    key = (size, bold)
    if key not in _FONT:
        path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        try:
            _FONT[key] = ImageFont.truetype(path, size)
        except OSError:
            _FONT[key] = ImageFont.load_default()
    return _FONT[key]


def _draw_ops(d, ops, ax=0, ay=0):
    for x, y, w, h, c in ops:
        _rect(d, ax + x, ay + y, w, h, c)


def render(state: dict, me: str | None = None, scale: int = 3) -> bytes:
    """state = core.Pub.scene_state(). Returns a PNG of the room as it is right now."""
    img = background().copy()
    d = ImageDraw.Draw(img)
    _draw_ops(d, state["decor"])
    bx, by = BOUNDS["bartender"]
    _draw_ops(d, bartender_ops(), bx, by)
    _rect(d, 14, 76, 164, 4, P["counter_top"])  # counter in front of Marlowe
    for p in sorted(state["patrons"], key=lambda p: p["y"]):
        _draw_ops(d, p["ops"], p["x"], p["y"])
    _draw_ops(d, booth_table_ops())
    # fire: a still frame
    fx, fy, fw, fh = BOUNDS["fire"]
    for i, c in enumerate(("#ff7a1a", "#ffb030", "#ffe080")):
        _rect(d, fx + 3 + i * 2, fy + 5 + i * 3, fw - 6 - i * 4, fh - 5 - i * 3, c)

    big = img.resize((W * scale, H * scale), Image.NEAREST).convert("RGBA")
    over = Image.new("RGBA", big.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    f, fb = _font(12), _font(12, True)
    od.text((bx * scale, (by - 26) * scale), "Marlowe", font=fb, fill=(240, 220, 180, 255), anchor="ms")
    for p in state["patrons"]:
        px, py = p["x"] * scale, (p["y"] + 3) * scale
        label = p["name"] + (" (you)" if me and p["session"] == me else "")
        tw = od.textlength(label, font=fb)
        od.rounded_rectangle([px - tw / 2 - 4, py - 1, px + tw / 2 + 4, py + 15], radius=4, fill=(10, 6, 8, 190))
        od.text((px, py), label, font=fb, fill=(255, 235, 200, 255) if label.endswith("(you)") else (230, 230, 230, 255),
                anchor="mt")
        if p.get("bubble"):
            b = p["bubble"]
            if b.startswith("*"):
                b = f"*{p['name']} {b[1:]}"
            text = b[:60] + ("…" if len(b) > 60 else "")
            top = (p["y"] - (24 if p["pose"] == "stand" else 20)) * scale
            tw = od.textlength(text, font=f)
            x0 = max(4, min(big.width - tw - 14, px - tw / 2 - 6))
            od.rounded_rectangle([x0, top - 20, x0 + tw + 12, top], radius=6, fill=(250, 245, 230, 235))
            od.text((x0 + 6, top - 17), text, font=f, fill=(30, 20, 20, 255))
    if state.get("jukebox"):
        j = state["jukebox"]
        od.text((8, H * scale - 8), f"♪ {j['song']}" + (f" — {j['artist']}" if j.get("artist") else ""),
                font=f, fill=(255, 210, 120, 255), anchor="ls")
    out = Image.alpha_composite(big, over).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()
