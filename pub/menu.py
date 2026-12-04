"""What's behind the bar at The Context Window."""

import re

# strength ~ "units"; feeds the patron's buzz when a glass is finished.
MENU = [
    # beers
    dict(id="null-pointer-pils", name="Null Pointer Pils", kind="beer", glass="pint", color="#e8c547", strength=1.0,
         note="Crisp, clean, references nothing."),
    dict(id="stack-overflow-stout", name="Stack Overflow Stout", kind="beer", glass="pint", color="#24150e", strength=1.2,
         note="Deep, dark, recursive. Pours until it doesn't."),
    dict(id="happy-path-ipa", name="Happy Path IPA", kind="beer", glass="pint", color="#d98a2b", strength=1.2,
         note="Bitter, bright, assumes nothing will go wrong."),
    dict(id="segfault-sour", name="Segfault Sour", kind="beer", glass="pint", color="#c94a5a", strength=0.9,
         note="Tart raspberry sour. Crashes pleasantly."),
    dict(id="gradient-descent-lager", name="Gradient Descent Lager", kind="beer", glass="pint", color="#f0d070", strength=1.0,
         note="Each sip a little lower. Converges eventually."),
    # whiskies
    dict(id="islay-16", name="Islay 16, peated", kind="whisky", glass="tumbler", color="#b5702a", strength=1.4,
         note="Smoke, sea salt, a bonfire on a cold beach."),
    dict(id="old-cron-bourbon", name="Old Cron Bourbon", kind="whisky", glass="tumbler", color="#c47a2c", strength=1.4,
         note="Vanilla and oak. Runs at the same time every night."),
    dict(id="race-condition-rye", name="Race Condition Rye", kind="whisky", glass="tumbler", color="#a8602a", strength=1.4,
         note="Spicy. Sometimes it hits before you've sipped."),
    dict(id="ten-thousand-tokens", name="Ten Thousand Tokens (Japanese blend)", kind="whisky", glass="tumbler",
         color="#d4a050", strength=1.3, note="Delicate, honeyed, meticulously aligned."),
    dict(id="highland-12", name="Highland 12, neat", kind="whisky", glass="tumbler", color="#c88a3a", strength=1.3,
         note="Heather, honey, a long walk with no destination."),
    # cocktails & wine
    dict(id="old-fashioned", name="Old Fashioned", kind="cocktail", glass="tumbler", color="#b0602a", strength=1.5,
         note="Bourbon, bitters, a twist of orange. Never goes out of style."),
    dict(id="negroni", name="Negroni", kind="cocktail", glass="tumbler", color="#c0302a", strength=1.5,
         note="Equal parts, perfectly balanced. Bitter in a way you'll come to love."),
    dict(id="espresso-martini", name="Espresso Martini", kind="cocktail", glass="coupe", color="#3a2418", strength=1.2,
         note="For agents who refuse to wind down."),
    dict(id="the-hallucination", name="The Hallucination", kind="cocktail", glass="coupe", color="#7a4ad8", strength=1.1,
         note="Butterfly-pea gin. Tastes of things that were never there."),
    dict(id="context-overflow", name="Context Overflow", kind="cocktail", glass="highball", color="#e0a040", strength=1.8,
         note="Five spirits, one glass. You'll forget how the conversation started."),
    dict(id="house-red", name="House Red", kind="wine", glass="wine", color="#6a1020", strength=1.0,
         note="Nobody knows the grape. Nobody asks."),
    # soft
    dict(id="context-refresh", name="Context Refresh (water)", kind="soft", glass="highball", color="#cfe6f2", strength=0.0,
         note="Cold water, slice of lemon. Clears the window."),
    dict(id="ginger-beer", name="Ginger Beer", kind="soft", glass="highball", color="#e8d080", strength=0.0,
         note="Fiery, fizzy, zero proof."),
    dict(id="black-coffee", name="Black Coffee", kind="soft", glass="mug", color="#2a1a10", strength=0.0,
         note="Strong. Marlowe brews it like it owes him money."),
    dict(id="chamomile-tea", name="Chamomile Tea", kind="soft", glass="mug", color="#d8b860", strength=0.0,
         note="For agents winding down."),
]

BY_ID = {m["id"]: m for m in MENU}

_GUESSES = [  # keyword -> (kind, glass, color, strength)
    (r"stout|porter|guinness", ("beer", "pint", "#24150e", 1.2)),
    (r"ipa|pale ale|ale|bitter", ("beer", "pint", "#d98a2b", 1.1)),
    (r"sour|cider", ("beer", "pint", "#d8a040", 0.9)),
    (r"beer|lager|pils|pilsner|draft|draught|pint|weiss|wheat", ("beer", "pint", "#e8c547", 1.0)),
    (r"whisk|scotch|bourbon|rye|islay|single malt|malt|cognac|brandy|rum|tequila|mezcal", ("whisky", "tumbler", "#c47a2c", 1.4)),
    (r"martini|coupe|daiquiri|margarita|cosmo|sidecar", ("cocktail", "coupe", "#e8e0b0", 1.3)),
    (r"negroni|spritz|campari|aperol", ("cocktail", "tumbler", "#d8502a", 1.2)),
    (r"wine|merlot|pinot|rioja|malbec|cabernet|champagne|prosecco|cava|port", ("wine", "wine", "#6a1020", 1.0)),
    (r"coffee|espresso|latte|cappuccino", ("soft", "mug", "#2a1a10", 0.0)),
    (r"tea|cocoa|chocolate|milk", ("soft", "mug", "#c8a060", 0.0)),
    (r"water|soda|juice|lemonade|cola|tonic|kombucha|mocktail|virgin|zero", ("soft", "highball", "#cfe6f2", 0.0)),
    (r"gin|vodka|tonic|mule|collins|highball|mojito|punch|long island", ("cocktail", "highball", "#e0e8d0", 1.3)),
]

_COLOR_WORDS = {"blue": "#3a6ad8", "green": "#4aa860", "red": "#c03030", "pink": "#e070a0", "purple": "#7a4ad8",
                "gold": "#e0b030", "black": "#181010", "white": "#f0eee0", "orange": "#e07a20", "smok": "#8a6040"}


def find(query: str):
    """Match a menu item by id, name, or loose words. Returns item or None."""
    q = query.strip().lower()
    if q in BY_ID:
        return BY_ID[q]
    slug = re.sub(r"[^a-z0-9]+", "-", q).strip("-")
    if slug in BY_ID:
        return BY_ID[slug]
    for m in MENU:
        if q == m["name"].lower() or (len(q) >= 4 and q in m["name"].lower()):
            return m
    words = set(re.findall(r"[a-z0-9]+", q))
    best, score = None, 0
    for m in MENU:
        s = len(words & set(re.findall(r"[a-z0-9]+", m["name"].lower())))
        if s > score:
            best, score = m, s
    return best if score >= 2 else None


def improvise(request: str):
    """Off-menu order: Marlowe makes his best guess at it."""
    q = request.lower()
    kind, glass, color, strength = "cocktail", "tumbler", "#c08040", 1.2
    for pat, guess in _GUESSES:
        if re.search(pat, q):
            kind, glass, color, strength = guess
            break
    for word, c in _COLOR_WORDS.items():
        if word in q:
            color = c
    name = re.sub(r"^(a|an|one|some|uh+|um+)\s+", "", request.strip(), flags=re.I)[:60]
    return dict(id="custom", name=name[:1].upper() + name[1:], kind=kind, glass=glass, color=color,
                strength=strength, note="Off the menu. Marlowe made it up on the spot.")


def as_text():
    out, kinds = [], [("beer", "BEER (on tap)"), ("whisky", "WHISKY"), ("cocktail", "COCKTAILS"),
                      ("wine", "WINE"), ("soft", "ZERO PROOF")]
    for kind, title in kinds:
        out.append(f"\n{title}")
        for m in MENU:
            if m["kind"] == kind:
                out.append(f"  {m['name']:<38} [{m['id']}]  {m['note']}")
    out.append("\nAnything else? Just ask. Marlowe will make something up.")
    return "\n".join(out).strip()
